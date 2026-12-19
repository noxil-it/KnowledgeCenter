"""Nachrichten: Mitteilungen des Unternehmens an alle, eine Abteilung oder einen Standort.

Damit nichts untergeht: Jede Nachricht ist für eine Person „neu“, bis sie sie geöffnet hat; wichtige stehen oben,
bis sie ablaufen; manche verlangen eine Lesebestätigung. Redakteure und Administratoren schreiben Nachrichten,
auch aus Vorlagen, hängen Bilder an und können die Zielgruppe benachrichtigen. Eine Nachricht kann zu einem
Zeitpunkt erscheinen (C-227): Bis dahin ist sie „geplant“ (`publish_at` gesetzt) und nur für die zu sehen, die
Nachrichten schreiben; `release_due` veröffentlicht sie im Hintergrund.
"""

import logging
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import audience, richtext, teams
from app.audience import PROFILES
from app.notify import muted

log = logging.getLogger(__name__)
AUDIENCES = (("alle", "Alle"), ("abteilung", "Abteilung"), ("standort", "Standort"))
IMAGE_MAX = 5 * 1024 * 1024
IMAGES_PER_NEWS = 6
# Sichtbar für die Person `prof` (Zeile aus audience.PROFILES): an alle, an ihre Abteilung oder ihren Standort
VISIBLE = ("(n.audience = 'alle' OR (n.audience = 'abteilung' AND prof.dep <> '' AND lower(n.audience_value) = "
           "lower(prof.dep)) OR (n.audience = 'standort' AND prof.loc <> '' AND lower(n.audience_value) = lower(prof.loc)))")
# Geltend: keine Vorlage, nicht mehr geplant, nicht abgelaufen
CURRENT = "NOT n.is_template AND n.publish_at IS NULL AND (n.expires_on IS NULL OR n.expires_on >= current_date)"
PLANNED = "NOT n.is_template AND n.publish_at IS NOT NULL"
PAGE = "/nachrichten"
# Zahl der neuen Nachrichten eines Benutzers; `u` ist die Zeile aus users (für die Marke in der Seitenleiste)
UNREAD_SQL = (f"(SELECT count(*) FROM news n, ({PROFILES}) prof WHERE prof.id = u.id AND {CURRENT} AND {VISIBLE} "
              "AND NOT EXISTS (SELECT 1 FROM news_seen s WHERE s.news_id = n.id AND s.user_id = u.id))")


def _item(row) -> dict:
    return {**row, "for": "Alle" if row["audience"] == "alle" else row["audience_value"],
            "excerpt": richtext.plain(row["body"], 220)}


async def list_news(conn: AsyncConnection, user_id: int, *, everything: bool = False, planned: bool = False,
                    limit: int = 200) -> list[dict]:
    """Nachrichten für diese Person: wichtige zuerst, dann die neuesten. `everything` zeigt alle Zielgruppen,
    `planned` die geplanten aller Zielgruppen in der Reihenfolge ihres Erscheinens (für die, die schreiben)."""
    rows = (await conn.execute(text(
        "SELECT n.*, a.display_name AS author, "
        "(SELECT r.confirmed_at FROM news_reads r WHERE r.news_id = n.id AND r.user_id = :u) AS confirmed_at, "
        "EXISTS (SELECT 1 FROM news_seen s WHERE s.news_id = n.id AND s.user_id = :u) AS seen, "
        "(SELECT count(*) FROM news_reads x WHERE x.news_id = n.id) AS confirmed, "
        "(SELECT count(*) FROM news_likes k WHERE k.news_id = n.id) AS likes, "
        "(SELECT count(*) FROM news_comments c WHERE c.news_id = n.id) AS comments, "
        "(SELECT min(i.id) FROM news_images i WHERE i.news_id = n.id) AS image_id "
        f"FROM news n LEFT JOIN users a ON a.id = n.author_id, ({PROFILES}) prof "
        f"WHERE prof.id = :u AND {PLANNED if planned else CURRENT} AND (:all OR {VISIBLE}) "
        f"ORDER BY {'n.publish_at, n.id' if planned else 'n.important DESC, n.created_at DESC, n.id DESC'} LIMIT :l"),
        {"u": user_id, "all": everything or planned, "l": limit})).mappings().all()
    return [_item(r) for r in rows]


async def get_news(conn: AsyncConnection, news_id: int, user_id: int, *, everything: bool = False) -> dict | None:
    """Eine Nachricht, wenn diese Person sie sehen darf (Vorlagen und Abgelaufenes nur mit `everything`)."""
    row = (await conn.execute(text(
        "SELECT n.*, a.display_name AS author, "
        "(SELECT confirmed_at FROM news_reads r WHERE r.news_id = n.id AND r.user_id = :u) AS confirmed_at, "
        "EXISTS (SELECT 1 FROM news_likes k WHERE k.news_id = n.id AND k.user_id = :u) AS liked, "
        "(SELECT count(*) FROM news_reads x WHERE x.news_id = n.id) AS confirmed "
        f"FROM news n LEFT JOIN users a ON a.id = n.author_id, ({PROFILES}) prof "
        f"WHERE prof.id = :u AND n.id = :n AND (:all OR n.author_id = :u OR ({CURRENT} AND {VISIBLE}))"),
        {"u": user_id, "n": news_id, "all": everything})).mappings().one_or_none()
    return _item(row) if row else None


async def likes(conn: AsyncConnection, news_id: int) -> list[str]:
    """Namen derer, denen die Nachricht gefällt, die neuesten zuerst."""
    return list((await conn.execute(text(
        "SELECT u.display_name FROM news_likes k JOIN users u ON u.id = k.user_id WHERE k.news_id = :n "
        "ORDER BY k.created_at DESC, u.id"), {"n": news_id})).scalars())


async def comments(conn: AsyncConnection, news_id: int) -> list:
    return (await conn.execute(text(
        "SELECT c.id, c.body, c.created_at, c.user_id, u.display_name AS author FROM news_comments c "
        "LEFT JOIN users u ON u.id = c.user_id WHERE c.news_id = :n ORDER BY c.id"), {"n": news_id})).mappings().all()


async def image_ids(conn: AsyncConnection, news_id: int) -> list[int]:
    return list((await conn.execute(text("SELECT id FROM news_images WHERE news_id = :n ORDER BY id"),
                                    {"n": news_id})).scalars())


async def mark_seen(conn: AsyncConnection, user_id: int, news_id: int | None = None) -> None:
    """Eine Nachricht als gesehen vermerken, ohne Nummer alle, die diese Person gerade sehen kann."""
    await conn.execute(text(
        f"INSERT INTO news_seen (news_id, user_id) SELECT n.id, prof.id FROM news n, ({PROFILES}) prof "
        f"WHERE prof.id = :u AND {CURRENT} AND {VISIBLE} AND (CAST(:n AS integer) IS NULL OR n.id = :n) "
        "ON CONFLICT DO NOTHING"), {"u": user_id, "n": news_id})


async def templates(conn: AsyncConnection) -> list:
    return (await conn.execute(text(
        "SELECT n.id, n.title, n.body, n.must_confirm, n.important, n.audience, n.audience_value, n.author_id, "
        "a.display_name AS author FROM news n LEFT JOIN users a ON a.id = n.author_id WHERE n.is_template "
        "ORDER BY lower(n.title)"))).mappings().all()


async def planned_count(conn: AsyncConnection) -> int:
    return (await conn.execute(text(f"SELECT count(*) FROM news n WHERE {PLANNED}"))).scalar_one()


async def announce(conn: AsyncConnection, item, skip: int | None, author: str) -> tuple[int, int]:
    """Die Zielgruppe der Nachricht benachrichtigen (Mitteilung, mit eingerichtetem Versand auch E-Mail) und sie in
    Teams ankündigen. Liefert (benachrichtigte Personen, Karten für Teams)."""
    link = f"{PAGE}/{item['id']}"
    excerpt = richtext.plain(item["body"], 300)
    sent = await audience.notify(conn, [(item["audience"], item["audience_value"])], "news",
                                 f"Neue Nachricht: {item['title']}", excerpt, link, skip=skip,
                                 data={"titel": item["title"], "autor": author})
    await conn.execute(text("UPDATE news SET notified_at = now() WHERE id = :n"), {"n": item["id"]})
    # Teams (C-32): wichtige Nachrichten und Nachrichten an alle; eingeschränkte nur, wo der Kanal es erlaubt
    topics = (["wichtig"] if item["important"] else []) + (["nachrichten"] if item["audience"] == "alle" else [])
    posted = 0
    if topics:
        posted = await teams.post(conn, topics, ("Wichtig: " if item["important"] else "") + item["title"], excerpt, link,
                                  restricted=item["audience"] != "alle")
    return sent, posted


async def release_due(conn: AsyncConnection, now: datetime) -> dict[str, int]:
    """Geplante Nachrichten veröffentlichen, deren Zeitpunkt erreicht ist: Sie gelten ab jetzt (Datum der Nachricht
    ist der Zeitpunkt des Erscheinens), und wer benachrichtigt werden sollte, wird es jetzt. Sind Mitteilungen
    abgeschaltet, erscheint die Nachricht trotzdem – ohne Benachrichtigung."""
    due = (await conn.execute(text(
        "SELECT n.*, a.display_name AS author FROM news n LEFT JOIN users a ON a.id = n.author_id "
        f"WHERE {PLANNED} AND n.publish_at <= :now ORDER BY n.publish_at, n.id FOR UPDATE OF n SKIP LOCKED"),
        {"now": now})).mappings().all()
    done = {"released": 0, "sent": 0, "posted": 0}
    for item in due:
        try:
            async with conn.begin_nested():  # scheitert eine Nachricht, erscheinen die anderen trotzdem
                sent, posted = await _release(conn, item, now)
        except Exception as exc:  # sie bleibt geplant und wird beim nächsten Lauf wieder versucht
            log.error("Geplante Nachricht nicht veröffentlicht", extra={"news_id": item["id"]}, exc_info=exc)
            continue
        done["released"] += 1
        done["sent"] += sent
        done["posted"] += posted
    return done


async def _release(conn: AsyncConnection, item, now: datetime) -> tuple[int, int]:
    await conn.execute(text("UPDATE news SET publish_at = NULL, notify_on_publish = false, created_at = :now "
                            "WHERE id = :n"), {"now": now, "n": item["id"]})
    if item["author_id"] is not None:  # für die Verfasserin ist die eigene Nachricht nicht „neu“
        await conn.execute(text("INSERT INTO news_seen (news_id, user_id) VALUES (:n, :u) ON CONFLICT DO NOTHING"),
                           {"n": item["id"], "u": item["author_id"]})
    if item["notify_on_publish"] and not muted():
        return await announce(conn, item, item["author_id"], item["author"] or "")
    return 0, 0
