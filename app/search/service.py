"""Ablauf einer Suche. Was verbunden ist, wird benutzt:

- ohne KI: Volltext
- mit Embedding: zusätzlich Vektorsuche, zusammengeführt per RRF
- mit Reranker: die besten Kandidaten bewerten, weitere Abschnitte der besten Dokumente nachziehen
- mit Antwort-KI: die besten Abschnitte als Quellen für die Antwort bereitstellen

Fällt ein KI-Dienst während einer Suche aus, läuft sie ohne ihn weiter und nennt ihn in `degraded`.
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.ai.clients import AiClients
from app.config import Settings
from app.search.fulltext import AccessScope, Hit, assemble_hits, fulltext_chunks
from app.search.hybrid import (
    ChunkRow,
    distinct_texts,
    load_chunks,
    rerank_input,
    rrf_fuse,
    search_exactly,
    sibling_chunk_ids,
    text_key,
    vector_search,
    within_budget,
)

log = logging.getLogger("kc.search")


@dataclass
class SearchOutcome:
    query_id: int
    hits: list[Hit]
    ranked: list[tuple[ChunkRow, float | None]]  # Abschnitte in Rangfolge, mit Score des Rerankers
    context_chunk_ids: list[int]  # Quellen für die Antwort-KI; leer, wenn es keine Antwort geben soll
    answerable: bool
    mode: str
    t_search_ms: int
    t_rerank_ms: int
    degraded: list[str] = field(default_factory=list)


def _ms(start: float) -> int:
    return round((time.perf_counter() - start) * 1000)


async def followup_chunks(engine: AsyncEngine, ranked: list[ChunkRow], settings: Settings, scope: AccessScope,
                          source_ids: list[int] | None) -> list[ChunkRow]:
    """Nachziehen: weitere Abschnitte der besten Dokumente, die noch nicht bewertet sind.

    Die Suche findet ein Dokument oft über den Abschnitt, der Firma oder Kunde nennt; die Antwort steht dann
    in einem anderen Abschnitt desselben Dokuments, der es nicht unter die Kandidaten geschafft hat. Zurück
    kommen höchstens search_followup_max Abschnitte aus den ersten search_followup_docs Dokumenten, je
    Dokument die nächsten zu den Fundstellen zuerst, ohne Texte, die schon bewertet sind.
    """
    documents = list(dict.fromkeys(row.document_id for row in ranked))[: settings.search_followup_docs]
    seen = {row.id for row in ranked}
    ids: list[int] = []
    async with engine.connect() as conn:
        for document_id in documents:
            hit_ords = [row.ord for row in ranked if row.document_id == document_id]
            ids += await sibling_chunk_ids(conn, document_id, hit_ords, seen, settings.search_followup_per_doc,
                                           scope, source_ids)
        ids = ids[: settings.search_followup_max]
        rows = await load_chunks(conn, ids, scope, source_ids)
    known = {text_key(row.text) for row in ranked}
    result: list[ChunkRow] = []
    for chunk_id in ids:
        row = rows.get(chunk_id)
        if row is None or text_key(row.text) in known:
            continue
        known.add(text_key(row.text))
        result.append(row)
    return result


def context_chunks(ranked: list[tuple[ChunkRow, float | None]], settings: Settings) -> list[int]:
    """Die Quellen für die Antwort-KI: die besten Abschnitte, höchstens top_k und context_max_chars Zeichen.

    Mit Reranker bleiben Abschnitte weg, deren Score unter context_min_share des besten liegt: Sie tragen selten
    etwas bei, verlängern aber die Wartezeit. Ohne Reranker gibt es keinen Score, dann zählt nur die Rangfolge.
    """
    ranked = [(row, score) for row, score in ranked if row.ki]  # nicht aus Quellen der Stufe „Volltext“
    best = ranked[0][1] if ranked else None
    floor = best * settings.context_min_share if best is not None else None
    rows = [row for row, score in ranked if floor is None or score is None or score >= floor]
    return [row.id for row in within_budget(rows, settings.context_max_chars, settings.top_k)]


async def run_search(*, engine: AsyncEngine, ai: AiClients, settings: Settings, question: str, scope: AccessScope,
                     source_ids: list[int] | None = None, user_id: int | None = None) -> SearchOutcome:
    degraded: list[str] = []
    started = time.perf_counter()

    async def by_fulltext() -> tuple[list[tuple[int, int]], str | None]:
        async with engine.connect() as conn:
            return await fulltext_chunks(conn, question, settings.search_fulltext_k, scope, source_ids)

    async def by_vector() -> list[int]:
        if ai.embed is None:
            return []
        try:
            query_vector = await ai.embed.embed_query(question)
            async with engine.connect() as conn:
                exact = await search_exactly(conn, settings.search_vector_index_from)
                return await vector_search(conn, query_vector, settings.search_vector_k, scope, source_ids,
                                           exact=exact, candidates=settings.search_vector_candidates)
        except Exception as exc:
            log.warning("Embedding nicht verfügbar, Suche läuft über Volltext", extra={"error_type": type(exc).__name__})
            degraded.append("embed")
            return []

    (fulltext_rows, highlight), vector_ids = await asyncio.gather(by_fulltext(), by_vector())
    fulltext_ids = [chunk_id for chunk_id, _ in fulltext_rows]
    order = [chunk_id for chunk_id, _ in rrf_fuse([vector_ids, fulltext_ids], k=settings.rrf_k)] if vector_ids else fulltext_ids
    async with engine.connect() as conn:
        rows = await load_chunks(conn, order, scope, source_ids)
    use_reranker = ai.rerank is not None
    # Gleichlautende Abschnitte erst nach dem Laden entfernen: sonst belegen Kopien die Plätze im Reranking
    ordered = distinct_texts([rows[i] for i in order if i in rows],
                             settings.rerank_candidates if use_reranker else len(order))
    t_search_ms = _ms(started)

    started = time.perf_counter()
    ranked: list[tuple[ChunkRow, float | None]] = [(row, None) for row in ordered]
    reranked = False
    if use_reranker and ordered:
        try:
            scores = await ai.rerank.rerank(question, [rerank_input(row) for row in ordered])
            scored = sorted(zip(ordered, scores, strict=True), key=lambda pair: -pair[1])
            if settings.search_followup_docs > 0:
                more = await followup_chunks(engine, [row for row, _ in scored], settings, scope, source_ids)
                if more:
                    more_scores = await ai.rerank.rerank(question, [rerank_input(row) for row in more])
                    # stabile Sortierung: bei gleichem Score bleibt der Abschnitt aus der Suche vorn
                    scored = sorted(scored + list(zip(more, more_scores, strict=True)), key=lambda pair: -pair[1])
            ranked, reranked = scored, True
        except Exception as exc:
            log.warning("Reranker nicht verfügbar, Rangfolge ohne ihn", extra={"error_type": type(exc).__name__})
            degraded.append("rerank")
    t_rerank_ms = _ms(started)  # beide Reranking-Durchgänge und das Laden der nachgezogenen Abschnitte

    # Ohne Reranker gibt es keinen Score, an dem sich "nichts Passendes" festmachen ließe
    # Für die Antwort zählt der beste Abschnitt, aus dem die KI antworten darf (Stufe „Volltext und KI“)
    ki_scores = [score for row, score in ranked if row.ki]
    answerable = bool(ki_scores) and (not reranked or ki_scores[0] >= settings.min_rerank_score)
    context_chunk_ids = context_chunks(ranked, settings) if answerable and ai.llm is not None else []
    mode = ("hybrid" if vector_ids else "volltext") + ("+rerank" if reranked else "")

    async with engine.connect() as conn:
        hits = await assemble_hits(conn, question, [(row.id, row.document_id) for row, _ in ranked], highlight, scope,
                                   source_ids=source_ids, max_hits=settings.search_max_hits)
    async with engine.begin() as conn:  # Fragen stehen nur hier, nicht im Container-Log
        query_id = (
            await conn.execute(
                text("INSERT INTO query_log (user_id, question, t_search_ms, t_rerank_ms, hits, mode, source_ids) "
                     "VALUES (:u, :q, :ts, :tr, :h, :m, CAST(:src AS bigint[])) RETURNING id"),
                {"u": user_id, "q": question, "ts": t_search_ms, "tr": t_rerank_ms if reranked else None,
                 "h": len(hits), "m": mode, "src": context_chunk_ids},
            )
        ).scalar_one()
    return SearchOutcome(query_id, hits, ranked, context_chunk_ids, answerable, mode, t_search_ms, t_rerank_ms, degraded)
