"""Kenntnisnahme („gelesen und verstanden“), zuschaltbar als Modul (C-58).

Neu sind Anforderungen für Prozesse und Dokumente der Ablage: Eine Zielgruppe (app.audience) soll bestätigen, bis
wann, und eine Auswertung zeigt, wer bestätigt hat und wer fehlt. Nachrichten und Seiten der Bereiche hatten ihre
Lesebestätigung schon (news_reads, page_reads); sie erscheinen hier mit in „Offen für mich“ und in der Auswertung,
bleiben aber dort, wo sie sind.

Die Zielgruppe wird bei jeder Abfrage neu ausgewertet: Wer später dazukommt, hat die Kenntnisnahme ebenfalls offen.
"""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import audience, files
from app.access import module_states
from app.audience import PROFILES, matches
from app.auth.service import User
from app.news import CURRENT
from app.news import VISIBLE as NEWS_VISIBLE
from app.notify import add_notification

KINDS = (("prozess", "Prozess"), ("dokument", "Dokument"))
KIND_LABELS = {**dict(KINDS), "nachricht": "Nachricht", "seite": "Seite"}
MODULE = "kenntnisnahme"
PAGE = "/kenntnisnahme"


class AckError(ValueError):
    """Eingabe nicht brauchbar; der Text darf auf die Seite."""


def target_url(kind: str, ref_id: int) -> str:
    return {"prozess": f"/prozesse/{ref_id}", "dokument": f"/dokumente/{ref_id}/ansehen",
            "nachricht": f"/nachrichten/{ref_id}", "seite": f"/bereiche/seite/{ref_id}"}[kind]


@dataclass
class Item:
    source: str  # prozess | dokument | nachricht | seite
    id: int  # Anforderung (prozess, dokument) bzw. Nachricht oder Seite
    title: str
    url: str
    due_on: date | None = None
    note: str = ""
    confirmed: int = 0
    total: int = 0
    closed: bool = False

    @property
    def label(self) -> str:
        return KIND_LABELS[self.source]

    @property
    def overdue(self) -> bool:
        return self.due_on is not None and self.due_on < date.today() and not self.closed


async def _title(conn: AsyncConnection, kind: str, ref_id: int) -> str | None:
    """Name des Ziels; None, wenn es das nicht gibt oder es sich nicht eignet (Entwurf, Datei einer Freigabe)."""
    if kind == "prozess":
        from app.processes import reader_title  # gelesen wird die freigegebene Fassung, also gilt ihr Titel (B-49)

        return (await conn.execute(text(f"SELECT {reader_title('p', 'false')} FROM processes p WHERE p.id = :id "
                                        "AND p.version > 0"), {"id": ref_id})).scalar_one_or_none()
    return (await conn.execute(text("SELECT d.filename FROM documents d JOIN sources s ON s.id = d.source_id "
                                    "WHERE d.id = :id AND s.kind = 'upload'"), {"id": ref_id})).scalar_one_or_none()


async def create(conn: AsyncConnection, kind: str, ref_id: int, entries: list[tuple[str, str]], due_on: date | None,
                 note: str, user: User) -> int:
    """Kenntnisnahme verlangen und die Zielgruppe benachrichtigen."""
    if kind not in dict(KINDS):
        raise AckError("Bitte Prozess oder Dokument wählen.")
    title = await _title(conn, kind, ref_id)
    if kind != "prozess" and await files.document_closed(conn, user, ref_id):
        title = None  # in einem Ordner, den die Person nicht sehen darf: für sie gibt es das Dokument nicht
    if title is None:
        raise AckError("Den freigegebenen Prozess gibt es nicht." if kind == "prozess"
                       else "Das Dokument liegt nicht in der Ablage.")
    if not entries:
        raise AckError("Bitte angeben, wer zur Kenntnis nehmen soll.")
    request_id = (await conn.execute(
        text("INSERT INTO ack_requests (kind, ref_id, title, note, due_on, created_by) VALUES (:k, :r, :t, :n, :d, :u) "
             "RETURNING id"),
        {"k": kind, "r": ref_id, "t": title, "n": note.strip()[:500], "d": due_on, "u": user.id})).scalar_one()
    await conn.execute(text("INSERT INTO ack_audience (request_id, kind, value) VALUES (:q, :k, :v)"),
                       [{"q": request_id, "k": k, "v": v} for k, v in entries])
    await audience.notify(conn, entries, "kenntnisnahme", f"Bitte zur Kenntnis nehmen: {title}",
                          (f"Bis {due_on:%d.%m.%Y}. " if due_on else "") + note.strip()[:300], PAGE,
                          data={"titel": title, "frist": f"{due_on:%d.%m.%Y}" if due_on else "",
                                "hinweis": note.strip()[:300]})
    return request_id


# Trifft die Anforderung q auf die Person :u zu?
_MINE = (f"EXISTS (SELECT 1 FROM ack_audience r, ({PROFILES}) prof WHERE prof.id = :u AND prof.human "
         f"AND r.request_id = q.id AND {matches()})")


async def mine(conn: AsyncConnection, user: User) -> list[Item]:
    """Was diese Person noch bestätigen soll: Anforderungen, Nachrichten und Seiten mit Lesebestätigung."""
    items = [Item(r.kind, r.id, r.title, target_url(r.kind, r.ref_id), r.due_on, r.note) for r in await conn.execute(text(
        "SELECT q.id, q.kind, q.ref_id, q.title, q.due_on, q.note FROM ack_requests q WHERE q.closed_at IS NULL "
        f"AND NOT EXISTS (SELECT 1 FROM ack_confirms c WHERE c.request_id = q.id AND c.user_id = :u) AND {_MINE} "
        "ORDER BY q.due_on NULLS LAST, q.id"), {"u": user.id})]
    if user.sees("nachrichten"):
        items += [Item("nachricht", r.id, r.title, target_url("nachricht", r.id)) for r in await conn.execute(text(
            f"SELECT n.id, n.title FROM news n, ({PROFILES}) prof, LATERAL (SELECT n.audience AS kind, "
            f"n.audience_value AS value) r WHERE prof.id = :u AND n.must_confirm AND {CURRENT} AND {matches()} "
            "AND NOT EXISTS (SELECT 1 FROM news_reads x WHERE x.news_id = n.id AND x.user_id = :u) ORDER BY n.id"),
            {"u": user.id})]
    if user.sees("bereiche"):
        items += [Item("seite", r.id, r.title, target_url("seite", r.id), r.read_by) for r in await conn.execute(text(
            "SELECT pg.id, pg.title, pg.read_by FROM pages pg WHERE pg.must_confirm "
            "AND NOT EXISTS (SELECT 1 FROM page_reads x WHERE x.page_id = pg.id AND x.user_id = :u) "
            f"AND (:admin OR EXISTS (SELECT 1 FROM space_access r, ({PROFILES}) prof WHERE prof.id = :u "
            f"AND r.space_id = pg.space_id AND {matches()})) ORDER BY pg.read_by NULLS LAST, pg.id"),
            {"u": user.id, "admin": user.role == "admin"})]
    return items


async def open_for_target(conn: AsyncConnection, user: User, kind: str, ref_id: int) -> list[Item]:
    """Offene Anforderungen dieser Person zu einem Prozess oder Dokument (für den Hinweis auf dessen Seite)."""
    return [Item(r.kind, r.id, r.title, "", r.due_on, r.note) for r in await conn.execute(text(
        "SELECT q.id, q.kind, q.title, q.due_on, q.note FROM ack_requests q WHERE q.kind = :k AND q.ref_id = :r "
        "AND q.closed_at IS NULL AND NOT EXISTS (SELECT 1 FROM ack_confirms c WHERE c.request_id = q.id "
        f"AND c.user_id = :u) AND {_MINE} ORDER BY q.id"), {"u": user.id, "k": kind, "r": ref_id})]


async def confirm(conn: AsyncConnection, request_id: int, user: User) -> bool:
    """Bestätigen; nur, wer zur Zielgruppe gehört, und nur, solange die Anforderung offen ist."""
    return (await conn.execute(text(
        "INSERT INTO ack_confirms (request_id, user_id) SELECT q.id, :u FROM ack_requests q WHERE q.id = :q "
        f"AND q.closed_at IS NULL AND {_MINE} ON CONFLICT DO NOTHING RETURNING request_id"),
        {"q": request_id, "u": user.id})).first() is not None


async def _entries(conn: AsyncConnection, source: str, item_id: int) -> list[tuple[str, str]]:
    if source == "nachricht":
        sql = "SELECT audience AS kind, audience_value AS value FROM news WHERE id = :id"
    elif source == "seite":
        sql = "SELECT a.kind, a.value FROM space_access a JOIN pages pg ON pg.space_id = a.space_id WHERE pg.id = :id"
    else:
        sql = "SELECT kind, value FROM ack_audience WHERE request_id = :id"
    return [(r.kind, r.value) for r in await conn.execute(text(sql), {"id": item_id})]


_CONFIRMS = {"nachricht": "SELECT user_id, confirmed_at FROM news_reads WHERE news_id = :id",
             "seite": "SELECT user_id, created_at AS confirmed_at FROM page_reads WHERE page_id = :id",
             "prozess": "SELECT user_id, confirmed_at FROM ack_confirms WHERE request_id = :id",
             "dokument": "SELECT user_id, confirmed_at FROM ack_confirms WHERE request_id = :id"}


async def people(conn: AsyncConnection, source: str, item_id: int) -> list[dict]:
    """Auswertung: alle aus der Zielgruppe (und wer sonst bestätigt hat) mit dem Zeitpunkt der Bestätigung;
    zuerst, wer fehlt."""
    confirmed = {r.user_id: r.confirmed_at for r in await conn.execute(text(_CONFIRMS[source]), {"id": item_id})}
    ids = set(await audience.user_ids(conn, await _entries(conn, source, item_id))) | set(confirmed)
    rows = (await conn.execute(text(
        f"SELECT prof.id, prof.display_name, prof.dep FROM ({PROFILES}) prof WHERE prof.id = ANY(:ids) "
        "ORDER BY lower(prof.plain_name)"), {"ids": list(ids)})).all() if ids else []
    found = [{"id": r.id, "name": r.display_name, "department": r.dep, "confirmed_at": confirmed.get(r.id)} for r in rows]
    return sorted(found, key=lambda p: (p["confirmed_at"] is not None, p["name"].lower()))


async def visible(conn: AsyncConnection, user: User, source: str, item_id: int) -> bool:
    """Darf diese Person die Auswertung zu diesem Eintrag sehen? Wer Kenntnisnahmen verlangen darf, sieht nicht
    deshalb alles: eine Seite nur, wenn sie ihren Bereich lesen darf; eine Nachricht nur als Verfasserin oder aus
    ihrer Zielgruppe; ein Dokument nicht aus einem Ordner der Ablage, der für sie geschlossen ist; und nichts aus
    einem Modul, das für sie aus ist. Sonst nennte die Auswertung Titel und Zielgruppe fremder Bereiche (B-51)."""
    module = {"seite": "bereiche", "nachricht": "nachrichten", "prozess": "prozesse"}.get(source)
    if module and not user.sees(module):
        return False
    if user.has("admin"):
        return True
    values = {"id": item_id, "u": user.id}
    if source == "seite":
        sql = (f"SELECT 1 FROM pages pg, ({PROFILES}) prof WHERE pg.id = :id AND prof.id = :u AND EXISTS "
               f"(SELECT 1 FROM space_access r WHERE r.space_id = pg.space_id AND {matches()})")
    elif source == "nachricht":
        sql = (f"SELECT 1 FROM news n, ({PROFILES}) prof WHERE n.id = :id AND prof.id = :u "
               f"AND (n.author_id = :u OR (n.publish_at IS NULL AND {NEWS_VISIBLE}))")
    elif source == "dokument":
        ref_id = (await conn.execute(text("SELECT ref_id FROM ack_requests WHERE id = :id AND kind = 'dokument'"),
                                     values)).scalar_one_or_none()
        return ref_id is not None and not await files.document_closed(conn, user, ref_id)
    else:
        return source == "prozess"
    return (await conn.execute(text(sql), values)).first() is not None


async def request_visible(conn: AsyncConnection, user: User, request_id: int) -> bool:
    """Wie visible, für eine Anforderung (Prozess oder Dokument) über ihre Nummer."""
    kind = (await conn.execute(text("SELECT kind FROM ack_requests WHERE id = :id"), {"id": request_id})).scalar_one_or_none()
    return kind is not None and await visible(conn, user, kind, request_id)


async def find(conn: AsyncConnection, source: str, item_id: int) -> Item | None:
    """Ein Eintrag der Auswertung mit Zahlen."""
    if source in dict(KINDS):
        r = (await conn.execute(text("SELECT id, kind, ref_id, title, due_on, note, closed_at FROM ack_requests "
                                     "WHERE id = :id AND kind = :k"), {"id": item_id, "k": source})).one_or_none()
        item = Item(r.kind, r.id, r.title, target_url(r.kind, r.ref_id), r.due_on, r.note,
                    closed=r.closed_at is not None) if r else None
    elif source == "nachricht":
        r = (await conn.execute(text("SELECT id, title FROM news n WHERE id = :id AND must_confirm AND NOT is_template"),
                                {"id": item_id})).one_or_none()
        item = Item(source, r.id, r.title, target_url(source, r.id)) if r else None
    elif source == "seite":
        r = (await conn.execute(text("SELECT id, title, read_by FROM pages WHERE id = :id AND must_confirm"),
                                {"id": item_id})).one_or_none()
        item = Item(source, r.id, r.title, target_url(source, r.id), r.read_by) if r else None
    else:
        item = None
    if item is not None:
        found = await people(conn, source, item_id)
        item.total, item.confirmed = len(found), sum(1 for p in found if p["confirmed_at"])
    return item


async def overview(conn: AsyncConnection, user: User, limit: int = 200) -> list[Item]:
    """Auswertung für die, die Kenntnisnahmen verlangen dürfen: alles mit Bestätigung, Offenes zuerst."""
    keys = [(r.kind, r.id) for r in await conn.execute(text(
        "SELECT kind, id FROM ack_requests ORDER BY closed_at IS NOT NULL, due_on NULLS LAST, id DESC LIMIT :l"),
        {"l": limit})]
    if user.sees("nachrichten"):
        keys += [("nachricht", i) for i in (await conn.execute(text(
            f"SELECT n.id FROM news n WHERE n.must_confirm AND {CURRENT} ORDER BY n.id DESC LIMIT :l"),
            {"l": limit})).scalars()]
    if user.sees("bereiche"):
        keys += [("seite", i) for i in (await conn.execute(text(
            "SELECT id FROM pages WHERE must_confirm ORDER BY read_by NULLS LAST, id DESC LIMIT :l"),
            {"l": limit})).scalars()]
    items = [item for source, item_id in keys
             if await visible(conn, user, source, item_id) and (item := await find(conn, source, item_id)) is not None]
    return sorted(items, key=lambda i: (i.closed, i.total == i.confirmed))


async def close(conn: AsyncConnection, request_id: int, reopen: bool = False) -> bool:
    return (await conn.execute(text(
        "UPDATE ack_requests SET closed_at = CASE WHEN :reopen THEN NULL ELSE now() END WHERE id = :id RETURNING id"),
        {"id": request_id, "reopen": reopen})).first() is not None


async def remind(conn: AsyncConnection, request_id: int) -> int:
    """Alle erinnern, die noch nicht bestätigt haben. Liefert ihre Zahl."""
    item = (await conn.execute(text("SELECT kind, title, due_on FROM ack_requests WHERE id = :id AND closed_at IS NULL"),
                               {"id": request_id})).one_or_none()
    if item is None:
        return 0
    missing = [p["id"] for p in await people(conn, item.kind, request_id) if not p["confirmed_at"]]
    for user_id in missing:
        await add_notification(conn, user_id, "kenntnisnahme", f"Kenntnisnahme offen: {item.title}",
                                        f"Fällig war der {item.due_on:%d.%m.%Y}." if item.due_on else "", PAGE,
                               template="kenntnisnahme_erinnerung",
                               data={"titel": item.title, "frist": f"{item.due_on:%d.%m.%Y}" if item.due_on else ""})
    await conn.execute(text("UPDATE ack_requests SET reminded_at = now() WHERE id = :id"), {"id": request_id})
    return len(missing)


async def send_due_reminders(conn: AsyncConnection, today: date) -> int:
    """Für die Hintergrundschleife: einmal erinnern, sobald die Frist verstrichen ist. Nur wenn das Modul an ist."""
    if (await module_states(conn))[MODULE] == "aus":
        return 0
    due = (await conn.execute(text("SELECT id FROM ack_requests WHERE closed_at IS NULL AND reminded_at IS NULL "
                                   "AND due_on < :t ORDER BY id"), {"t": today})).scalars().all()
    return sum([await remind(conn, request_id) for request_id in due])
