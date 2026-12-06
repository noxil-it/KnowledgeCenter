"""Bausteine der Suche mit KI: Vektorsuche, Laden von Abschnitten, Zusammenführen der Ranglisten.

Auch hier baut jede Abfrage ihre WHERE-Bedingung über scope_sql() aus fulltext.py.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.search.fulltext import FROM_DOCUMENTS, AccessScope, scope_sql
from shared.passage import LOCATION_SQL, passage_input


@dataclass(frozen=True)
class ChunkRow:
    id: int
    document_id: int
    ord: int
    heading_path: str | None
    page: int | None
    text: str
    filename: str
    ext: str
    location: str  # Freigabe mit Ordner bzw. Ordner der Ablage; steht in der Quellenangabe
    mtime: object = field(compare=False, default=None)


def rrf_fuse(rankings: Sequence[Sequence[int]], k: int = 60) -> list[tuple[int, float]]:
    """Reciprocal Rank Fusion: Ranglisten von IDs zu einer Liste (id, score) zusammenführen.

    Jede Liste trägt 1 / (k + Rang) bei, Rang ab 1. Bei gleichem Score entscheidet der beste Einzelrang,
    danach die ID, damit das Ergebnis stabil ist.
    """
    scores: dict[int, float] = {}
    best_rank: dict[int, int] = {}
    for ranking in rankings:
        seen = set()
        for rank, item in enumerate(ranking, start=1):
            if item in seen:  # doppelte ID innerhalb einer Liste zählt nur einmal
                continue
            seen.add(item)
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
            best_rank[item] = min(best_rank.get(item, rank), rank)
    return sorted(scores.items(), key=lambda pair: (-pair[1], best_rank[pair[0]], pair[0]))


def vector_sql(where: str, exact: bool) -> str:
    """Abfrage der Vektorsuche.

    exact=True vergleicht die Frage mit jedem Abschnitt. Ein HNSW-Index findet nur ungefähr die nächsten
    Nachbarn und lässt bei Beständen mit vielen fast gleichen Dateien spürbar oft den besten Abschnitt aus.
    Das "+ 0" verhindert, dass der Planer den Index für die Sortierung nimmt.
    """
    distance = "c.embedding <=> CAST(:qvec AS vector)"
    return f"""
        SELECT c.id FROM chunks c JOIN {FROM_DOCUMENTS} ON d.id = c.document_id
        WHERE c.embedding IS NOT NULL AND d.status = 'ok' AND {where}
        ORDER BY {f"({distance}) + 0" if exact else distance}
        LIMIT :limit
        """


async def vector_search(conn: AsyncConnection, query_vector: list[float], limit: int, scope: AccessScope,
                        source_ids: list[int] | None = None, *, exact: bool = True, ef_search: int = 100) -> list[int]:
    where, params = scope_sql(scope, source_ids)
    if not exact:
        # Mit Filter liefert der HNSW-Index sonst zu wenige Treffer: weitersuchen, bis limit erreicht ist
        await conn.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
        await conn.execute(text(f"SET LOCAL hnsw.ef_search = {int(ef_search)}"))
    result = await conn.execute(
        text(vector_sql(where, exact)),
        {**params, "qvec": "[" + ",".join(f"{x:.7g}" for x in query_vector) + "]", "limit": limit},
    )
    return [row.id for row in result]


async def load_chunks(conn: AsyncConnection, chunk_ids: list[int], scope: AccessScope,
                      source_ids: list[int] | None = None) -> dict[int, ChunkRow]:
    """Abschnitte samt Angaben zum Dokument laden. Der Rechtefilter gilt auch hier: IDs, die der Benutzer
    nicht sehen darf, fehlen im Ergebnis (wichtig für /api/answer, das IDs vom Client bekommt)."""
    if not chunk_ids:
        return {}
    where, params = scope_sql(scope, source_ids)
    result = await conn.execute(
        text(
            f"""
            SELECT c.id, c.document_id, c.ord, c.heading_path, c.page, c.text, d.filename, d.ext,
                   {LOCATION_SQL} AS location,
                   d.mtime
            FROM chunks c JOIN {FROM_DOCUMENTS} ON d.id = c.document_id LEFT JOIN folders f ON f.id = d.folder_id
            WHERE c.id = ANY(CAST(:ids AS bigint[])) AND d.status = 'ok' AND {where}
            """
        ),
        {**params, "ids": chunk_ids},
    )
    return {row.id: ChunkRow(*row) for row in result}


async def sibling_chunk_ids(conn: AsyncConnection, document_id: int, hit_ords: list[int], exclude: set[int],
                            limit: int, scope: AccessScope, source_ids: list[int] | None = None) -> list[int]:
    """Weitere Abschnitte eines Dokuments, die nächsten zu den Fundstellen (`hit_ords`) zuerst.

    Für das Nachziehen. Auch hier gilt der Rechtefilter: Für ein Dokument, das der Benutzer nicht sehen darf,
    kommt nichts zurück.
    """
    where, params = scope_sql(scope, source_ids)
    result = await conn.execute(
        text(f"SELECT c.id, c.ord FROM chunks c JOIN {FROM_DOCUMENTS} ON d.id = c.document_id "
             f"WHERE c.document_id = :document_id AND d.status = 'ok' AND {where}"),
        {**params, "document_id": document_id},
    )
    rest = sorted(
        (min((abs(row.ord - hit) for hit in hit_ords), default=0), row.ord, row.id)
        for row in result
        if row.id not in exclude
    )
    return [chunk_id for _, _, chunk_id in rest[:limit]]


def text_key(value: str) -> str:
    return " ".join(value.split()).casefold()


def distinct_texts(rows: list[ChunkRow], limit: int) -> list[ChunkRow]:
    """Die ersten `limit` Abschnitte mit verschiedenem Text, Reihenfolge bleibt erhalten.

    Liegt dieselbe Datei mehrfach im Bestand, sind ihre Abschnitte wortgleich. Ohne diesen Schritt bekäme
    die KI denselben Text mehrfach als Quelle. Es gewinnt die besser platzierte Fundstelle; geprüft wird nur,
    was der Rechtefilter schon durchgelassen hat.
    """
    seen: set[str] = set()
    result: list[ChunkRow] = []
    for row in rows:
        key = text_key(row.text)
        if key in seen:
            continue
        seen.add(key)
        result.append(row)
        if len(result) == limit:
            break
    return result


def within_budget(rows: Sequence[ChunkRow], max_chars: int, limit: int | None = None) -> list[ChunkRow]:
    """Quellen für die Antwort-KI in Rangfolge, bis `limit` erreicht oder die Textmenge `max_chars` voll ist.

    Die Antwort-KI liest jede Quelle ganz, bevor das erste Wort kommt, und ihr Kontext ist begrenzt. Der erste
    Abschnitt kommt immer mit und wird nötigenfalls gekürzt. Ein weiterer, der nicht mehr ganz hineinpasst,
    bleibt weg; ein kürzerer dahinter kann noch folgen. max_chars=0: ohne Grenze.
    """
    result: list[ChunkRow] = []
    used = 0
    for row in rows:
        if limit is not None and len(result) >= limit:
            break
        if max_chars > 0 and not result and len(row.text) > max_chars:
            row = replace(row, text=row.text[:max_chars].rstrip() + " …")
        elif max_chars > 0 and used + len(row.text) > max_chars:
            continue
        result.append(row)
        used += len(row.text)
    return result


def rerank_input(row: ChunkRow) -> str:
    """Text eines Abschnitts für den Reranker: derselbe, mit dem der Indexer den Vektor rechnet (Ordner mit
    Dateiname und der Überschriftenpfad stehen vor dem Text, siehe shared/passage.py)."""
    return passage_input(row.location, row.filename, row.heading_path, row.text)
