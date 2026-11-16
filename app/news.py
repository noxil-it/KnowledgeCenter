"""Nachrichten: Mitteilungen des Unternehmens an alle, eine Abteilung oder einen Standort.

Damit nichts untergeht: Jede Nachricht ist für eine Person „neu“, bis sie sie geöffnet hat; wichtige stehen oben,
bis sie ablaufen; manche verlangen eine Lesebestätigung. Redakteure und Administratoren schreiben Nachrichten,
auch aus Vorlagen, hängen Bilder an und können die Zielgruppe benachrichtigen.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import richtext
from app.audience import PROFILES

AUDIENCES = (("alle", "Alle"), ("abteilung", "Abteilung"), ("standort", "Standort"))
IMAGE_MAX = 5 * 1024 * 1024
IMAGES_PER_NEWS = 6
# Sichtbar für die Person `prof` (Zeile aus audience.PROFILES): an alle, an ihre Abteilung oder ihren Standort
VISIBLE = ("(n.audience = 'alle' OR (n.audience = 'abteilung' AND prof.dep <> '' AND lower(n.audience_value) = "
           "lower(prof.dep)) OR (n.audience = 'standort' AND prof.loc <> '' AND lower(n.audience_value) = lower(prof.loc)))")
CURRENT = "NOT n.is_template AND (n.expires_on IS NULL OR n.expires_on >= current_date)"
# Zahl der neuen Nachrichten eines Benutzers; `u` ist die Zeile aus users (für die Marke in der Seitenleiste)
UNREAD_SQL = (f"(SELECT count(*) FROM news n, ({PROFILES}) prof WHERE prof.id = u.id AND {CURRENT} AND {VISIBLE} "
              "AND NOT EXISTS (SELECT 1 FROM news_seen s WHERE s.news_id = n.id AND s.user_id = u.id))")


def _item(row) -> dict:
    return {**row, "for": "Alle" if row["audience"] == "alle" else row["audience_value"],
            "excerpt": richtext.plain(row["body"], 220)}


async def list_news(conn: AsyncConnection, user_id: int, *, everything: bool = False, limit: int = 200) -> list[dict]:
    """Nachrichten für diese Person: wichtige zuerst, dann die neuesten. `everything` zeigt alle Zielgruppen."""
    rows = (await conn.execute(text(
        "SELECT n.*, a.display_name AS author, "
        "(SELECT r.confirmed_at FROM news_reads r WHERE r.news_id = n.id AND r.user_id = :u) AS confirmed_at, "
        "EXISTS (SELECT 1 FROM news_seen s WHERE s.news_id = n.id AND s.user_id = :u) AS seen, "
        "(SELECT count(*) FROM news_reads x WHERE x.news_id = n.id) AS confirmed, "
        "(SELECT min(i.id) FROM news_images i WHERE i.news_id = n.id) AS image_id "
        f"FROM news n LEFT JOIN users a ON a.id = n.author_id, ({PROFILES}) prof "
        f"WHERE prof.id = :u AND {CURRENT} AND (:all OR {VISIBLE}) "
        "ORDER BY n.important DESC, n.created_at DESC, n.id DESC LIMIT :l"),
        {"u": user_id, "all": everything, "l": limit})).mappings().all()
    return [_item(r) for r in rows]


async def get_news(conn: AsyncConnection, news_id: int, user_id: int, *, everything: bool = False) -> dict | None:
    """Eine Nachricht, wenn diese Person sie sehen darf (Vorlagen und Abgelaufenes nur mit `everything`)."""
    row = (await conn.execute(text(
        "SELECT n.*, a.display_name AS author, "
        "(SELECT confirmed_at FROM news_reads r WHERE r.news_id = n.id AND r.user_id = :u) AS confirmed_at, "
        "(SELECT count(*) FROM news_reads x WHERE x.news_id = n.id) AS confirmed "
        f"FROM news n LEFT JOIN users a ON a.id = n.author_id, ({PROFILES}) prof "
        f"WHERE prof.id = :u AND n.id = :n AND (:all OR n.author_id = :u OR ({CURRENT} AND {VISIBLE}))"),
        {"u": user_id, "n": news_id, "all": everything})).mappings().one_or_none()
    return _item(row) if row else None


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
