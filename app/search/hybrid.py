"""Bausteine der Suche mit KI: Vektorsuche, Laden von Abschnitten, Zusammenführen der Ranglisten.

Auch hier baut jede Abfrage ihre WHERE-Bedingung über scope_sql() aus fulltext.py.
"""

import time
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.search.fulltext import FROM_DOCUMENTS, NOT_TAKEN, AccessScope, scope_sql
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
    ki: bool = field(compare=False, default=True)  # Stufe „Volltext und KI“: Die KI darf daraus antworten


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


VECTOR_DIMENSIONS = 1024  # wie chunks.embedding
EF_SEARCH_MAX = 1000  # Obergrenze von hnsw.ef_search; tiefer sucht der Index über hnsw.iterative_scan weiter
# Der Index trifft die vorderen Plätze sicherer als die hinteren. Gemessen gegen die genaue Suche (C-117): Liegen
# die gesuchten 50 im vorderen Achtel der gelieferten Abschnitte, stimmen 99 % überein, im vorderen Sechzehntel 99,6 %.
TRUSTED_SHARE = 8
MAX_CANDIDATES = 3_200  # tiefer wird im Index nicht gesucht: Dann ist der Weg über die Kurz-Vektoren billiger
# Vorauswahl über die Kurz-Vektoren: Unter so vielen lagen in der Messung 99,8 % der genauen ersten 50 und alle der
# ersten 10 (2000: 99,1 %).
SHORT_CANDIDATES = 4_000


def vector_sql(where: str) -> str:
    """Genaue Vektorsuche: Die Frage wird mit jedem Abschnitt verglichen, den der Benutzer sehen darf.

    Die Dauer wächst mit dem Bestand; ab search_vector_index_from Abschnitten sucht indexed_vector_sql vor.
    """
    return f"""
        SELECT c.id FROM chunks c JOIN {FROM_DOCUMENTS} ON d.id = c.document_id
        WHERE c.embedding IS NOT NULL AND d.status = 'ok' AND {where}
        ORDER BY c.embedding <=> CAST(:qvec AS vector), c.id
        LIMIT :limit
        """


def short_vector_sql(where: str) -> str:
    """Vektorsuche über die Kurz-Vektoren, für großen Bestand, wenn der Index nicht weiterhilft.

    Der Index kennt keine Rechte. Liegt das Thema der Frage in einem Teil des Bestands, den der Benutzer nicht sieht,
    liefert er nichts Brauchbares. Dann werden alle sichtbaren Abschnitte verglichen, aber nur über ihren Kurz-Vektor
    (1 Bit je Wert, Spalte embedding_bits, aus dem Index chunks_embedding_bits_idx gelesen): Das ist um ein Vielfaches
    billiger als der volle Vektor. Für die :candidates nächsten wird der Abstand genau nachgerechnet. Sieht der
    Benutzer weniger Abschnitte, ist das Ergebnis das der genauen Suche.

    Der Weg ist festgelegt: erst die sichtbaren Dokumente, dann deren Abschnitte. Dem Planer fehlt die Angabe, wie
    wenig ein Benutzer sieht; er läse sonst die ganze Tabelle. (OFFSET 0 hält die Unterabfragen getrennt.)
    """
    return f"""
        WITH near AS MATERIALIZED (
            SELECT c.id
            FROM (SELECT d.id FROM {FROM_DOCUMENTS} WHERE d.status = 'ok' AND {where} OFFSET 0) v
            CROSS JOIN LATERAL (
                SELECT c.id, c.embedding_bits FROM chunks c
                WHERE c.document_id = v.id AND c.embedding_bits IS NOT NULL OFFSET 0
            ) c
            ORDER BY c.embedding_bits <~> binary_quantize(CAST(:qvec AS vector))::bit({VECTOR_DIMENSIONS})
            LIMIT :candidates
        )
        SELECT c.id FROM near n JOIN chunks c ON c.id = n.id
        ORDER BY c.embedding <=> CAST(:qvec AS vector), c.id
        LIMIT :limit
        """


def indexed_vector_sql(where: str) -> str:
    """Vektorsuche über den Index, in zwei Schritten.

    Innen holt der Index chunks_embedding_half_hnsw die :candidates nächsten Abschnitte des ganzen Bestands, ohne
    Verbund und ohne Rechtefilter: Nur so nimmt der Planer den Index zuverlässig. Der Index rechnet mit halber
    Genauigkeit und findet nur ungefähr die nächsten; deshalb werden mehr Abschnitte geholt als gebraucht. Außen
    gilt der Rechtefilter wie überall, und für die sichtbaren Abschnitte wird der Abstand mit dem vollen Vektor
    nachgerechnet.

    Die erste Zeile des Ergebnisses (rank 0) nennt, wie viele Abschnitte der Index geliefert hat (seen), wie viele
    davon der Benutzer sehen darf (visible) und wie viele der sichtbaren auf den ersten :front Plätzen des Index
    liegen (front). Danach folgen die Treffer in der Reihenfolge des genauen Abstands.
    """
    return f"""
        WITH near AS MATERIALIZED (
            SELECT c.id, c.document_id
            FROM chunks c
            WHERE c.embedding IS NOT NULL
            ORDER BY c.embedding::halfvec({VECTOR_DIMENSIONS}) <=> CAST(:qvec AS halfvec({VECTOR_DIMENSIONS}))
            LIMIT :candidates
        ), placed AS MATERIALIZED (
            SELECT id, document_id, row_number() OVER () AS place FROM near
        ), allowed AS MATERIALIZED (
            SELECT c.id, c.place FROM placed c JOIN {FROM_DOCUMENTS} ON d.id = c.document_id
            WHERE d.status = 'ok' AND {where}
        )
        SELECT 0 AS rank, 0 AS id, (SELECT count(*) FROM near) AS seen, (SELECT count(*) FROM allowed) AS visible,
               (SELECT count(*) FROM allowed WHERE place <= :front) AS front
        UNION ALL
        (SELECT row_number() OVER (ORDER BY c.embedding <=> CAST(:qvec AS vector), c.id), c.id, 0, 0, 0
         FROM allowed a JOIN chunks c ON c.id = a.id
         ORDER BY 1 LIMIT :limit)
        """


async def _indexed_search(conn: AsyncConnection, limit: int, where: str, params: dict,
                          candidates: int) -> list[int] | None:
    """Die `limit` nächsten sichtbaren Abschnitte über den Index. None: Für diesen Benutzer reicht die Vorauswahl
    nicht (er sieht zu wenig von dem, was der Frage am nächsten liegt) – dann über die Kurz-Vektoren suchen.

    Sieht der Benutzer nur einen Teil des Bestands, liegen seine Treffer weiter hinten in der Vorauswahl. Dann wird
    einmal tiefer gesucht, so tief, dass sie wieder im sicheren vorderen Teil liegen.
    """
    await conn.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
    depth = min(MAX_CANDIDATES, max(candidates, limit * TRUSTED_SHARE))
    while True:
        await conn.execute(text(f"SET LOCAL hnsw.ef_search = {min(depth, EF_SEARCH_MAX)}"))
        result = await conn.execute(text(indexed_vector_sql(where)),
                                    {**params, "candidates": depth, "front": depth // TRUSTED_SHARE})
        rows = sorted(result, key=lambda found: found.rank)
        seen, visible, front, hits = rows[0].seen, rows[0].visible, rows[0].front, [found.id for found in rows[1:]]
        if seen < min(depth, EF_SEARCH_MAX):  # der Bestand hat weniger Vektoren: Alle sind verglichen
            return hits
        if front >= limit:  # die gesuchten liegen im vorderen Teil, den der Index sicher trifft
            return hits
        if seen < depth or depth >= MAX_CANDIDATES or not visible:  # der Index gibt nicht mehr her
            return None
        needed = limit * TRUSTED_SHARE * seen / visible  # bei gleichem Anteil sichtbarer Abschnitte
        if needed > MAX_CANDIDATES:
            return None
        depth = min(MAX_CANDIDATES, max(2 * depth, int(needed * 1.5)))


async def vector_search(conn: AsyncConnection, query_vector: list[float], limit: int, scope: AccessScope,
                        source_ids: list[int] | None = None, *, exact: bool = True, candidates: int = 800) -> list[int]:
    """Die `limit` Abschnitte, die der Frage am nächsten liegen.

    exact=True vergleicht die Frage mit jedem sichtbaren Abschnitt. exact=False ist für großen Bestand: Vorauswahl
    über den Index, ersatzweise über die Kurz-Vektoren, die Abstände der Vorauswahl werden genau nachgerechnet.
    """
    where, params = scope_sql(scope, source_ids)
    where = f"{where} AND {NOT_TAKEN}"
    params = {**params, "qvec": "[" + ",".join(f"{x:.7g}" for x in query_vector) + "]", "limit": limit}
    if exact:
        result = await conn.execute(text(vector_sql(where)), params)
        return [row.id for row in result]
    found = await _indexed_search(conn, limit, where, params, candidates)
    if found is None:
        result = await conn.execute(text(short_vector_sql(where)),
                                    {**params, "candidates": max(SHORT_CANDIDATES, limit * TRUSTED_SHARE)})
        found = [row.id for row in result]
    return found


_chunk_count: tuple[float, int] | None = None  # (Zeitpunkt, Abschnitte) je Prozess


async def search_exactly(conn: AsyncConnection, index_from: int, *, max_age_s: float = 300.0) -> bool:
    """Genau suchen (jeden Abschnitt vergleichen) oder über den Index? Kleine Bestände genau, große über den Index.

    Gezählt wird nicht: Die Schätzung der Datenbank zur Größe der Tabelle genügt und wird alle fünf Minuten gelesen.
    """
    global _chunk_count
    if index_from <= 0:
        return True
    now = time.monotonic()
    if _chunk_count is None or now - _chunk_count[0] > max_age_s:
        estimate = await conn.scalar(text("SELECT reltuples::bigint FROM pg_class WHERE oid = 'chunks'::regclass"))
        _chunk_count = (now, max(0, estimate or 0))  # -1: noch nie gezählt
    return _chunk_count[1] < index_from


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
                   d.mtime, d.depth = 'ki' AS ki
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
    was der Rechtefilter schon durchgelassen hat. Darf die KI nur aus einer der Kopien antworten (Stufe der
    Quelle), nimmt diese den Platz der besser platzierten ein.
    """
    seen: dict[str, int] = {}
    result: list[ChunkRow] = []
    for row in rows:
        key = text_key(row.text)
        if key in seen:
            if row.ki and not result[seen[key]].ki:
                result[seen[key]] = row
            continue
        if len(result) == limit:
            continue  # nur noch nach Kopien für die KI sehen
        seen[key] = len(result)
        result.append(row)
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
