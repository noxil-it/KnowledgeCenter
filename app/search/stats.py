"""Auswertung der Suche aus dem Suchprotokoll (query_log): Was wird gesucht, was wird nicht gefunden (C-60).

Gezeigt werden nur Summen je Suchanfrage, keine Namen: Die Auswertung soll Lücken im Bestand zeigen, nicht, wer
was gesucht hat. Gleiche Anfragen zählen zusammen (Groß- und Kleinschreibung und Leerzeichen egal).
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

PERIODS = ((7, "7 Tage"), (30, "30 Tage"), (90, "90 Tage"), (365, "1 Jahr"))
NORMALIZED = "lower(regexp_replace(btrim(question), '\\s+', ' ', 'g'))"


async def overview(conn: AsyncConnection, days: int, limit: int = 25) -> dict:
    since = {"d": days}
    window = "created_at >= now() - make_interval(days => :d)"
    totals = (await conn.execute(text(
        "SELECT count(*) AS searches, count(*) FILTER (WHERE coalesce(hits, 0) = 0) AS empty, "
        "count(*) FILTER (WHERE feedback = 1) AS good, count(*) FILTER (WHERE feedback = -1) AS bad, "
        f"count(DISTINCT user_id) AS people, count(DISTINCT {NORMALIZED}) AS distinct_questions "
        f"FROM query_log WHERE {window}"), since)).mappings().one()

    async def grouped(condition: str, order: str) -> list:
        return (await conn.execute(text(
            f"SELECT min(question) AS question, count(*) AS searches, count(DISTINCT user_id) AS people, "
            "round(avg(coalesce(hits, 0))) AS hits, count(*) FILTER (WHERE feedback = -1) AS bad, "
            f"max(created_at) AS last_at FROM query_log WHERE {window} AND {condition} GROUP BY {NORMALIZED} "
            f"ORDER BY {order}, max(created_at) DESC LIMIT :l"), {**since, "l": limit})).mappings().all()

    return {
        "totals": dict(totals),
        "empty_share": round(100 * totals["empty"] / totals["searches"]) if totals["searches"] else 0,
        "top": await grouped("true", "count(*) DESC"),
        # nie etwas gefunden: Hier fehlt Wissen oder es heißt im Bestand anders
        "empty": await grouped("coalesce(hits, 0) = 0", "count(*) DESC"),
        "bad": await grouped("feedback = -1", "count(*) FILTER (WHERE feedback = -1) DESC"),
    }
