"""Maßnahmenliste: Was zu tun ist, wer es tut, bis wann, und wie es steht (C-61).

Eine Maßnahme ist frei angelegt oder entsteht aus einem Risiko (Prozess), einer Überprüfung (Dokument) oder einer
Störung (IT-Infrastruktur); die Herkunft bleibt als Verweis stehen. Sie ist keine persönliche Aufgabenliste: Jede
Maßnahme hat eine verantwortliche Person, und wer Maßnahmen verwalten darf, sieht alle.

Sehen darf eine Maßnahme, wer für sie verantwortlich ist oder sie angelegt hat, und wer das Recht
„Maßnahmen verwalten“ hat. Den Stand ändert die verantwortliche Person; alles andere nur mit dem Recht.
"""

from datetime import date, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.access import HUMAN
from app.auth.service import User
from app.notify import add_notification

PAGE = "/massnahmen"
MODULE = "massnahmen"
STATES = (("offen", "offen"), ("in_arbeit", "in Arbeit"), ("erledigt", "erledigt"), ("verworfen", "verworfen"))
STATE_LABELS = dict(STATES)
OPEN = ("offen", "in_arbeit")
SOURCES = (("frei", "frei"), ("risiko", "Risiko"), ("ueberpruefung", "Überprüfung"), ("stoerung", "Störung"))
SOURCE_LABELS = dict(SOURCES)
NOTICE_DAYS = 3  # so viele Tage vor der Frist erinnert die Anwendung einmal
OVERDUE_REPEAT_DAYS = 7  # danach, solange die Maßnahme offen ist, in diesem Abstand


class ActionError(ValueError):
    """Eingabe nicht brauchbar; der Text darf auf die Seite."""


def source_url(kind: str, ref: int | None) -> str:
    if not ref:
        return ""
    return {"risiko": f"/prozesse/{ref}", "ueberpruefung": f"/dokumente/{ref}/ansehen",
            "stoerung": f"/it-infrastruktur/stoerung/{ref}"}.get(kind, "")


async def source_label(conn: AsyncConnection, user: User, kind: str, ref: int | None) -> str:
    """Name der Herkunft zum Zeitpunkt des Anlegens; ActionError, wenn es sie nicht gibt – oder wenn diese Person
    sie nicht sehen darf: Sonst nennte die Maßnahmenliste Dateinamen aus eingeschränkten Ordnern, Titel von
    Prozessen im Entwurf und Störungen jedem, der Maßnahmen verwalten darf (B-47)."""
    if kind == "frei":
        return ""
    label = await _visible_source(conn, user, kind, ref) if ref else None
    if label is None:
        raise ActionError("Die Herkunft der Maßnahme gibt es nicht (mehr).")
    return label[:300]


async def _visible_source(conn: AsyncConnection, user: User, kind: str, ref: int) -> str | None:
    from app import processes, reviews

    if kind == "risiko" and user.sees("prozesse"):
        row = (await conn.execute(text("SELECT title, status, version FROM processes WHERE id = :r"),
                                  {"r": ref})).one_or_none()
        if row is None or not (row.version > 0 or processes.sees_drafts(user)):
            return None
        title = row.title
        if row.status == "entwurf" and not processes.sees_drafts(user):  # in Arbeit: es gilt die freigegebene Fassung
            title = (await processes.released_content(conn, ref, row.version) or {}).get("title") or title
        return f"Prozess {title}"
    if kind == "ueberpruefung" and user.sees("ueberpruefungen"):
        # wie die Liste der Überprüfungen: alle nur mit dem Recht dazu, aus geschlossenen Ordnern nur die eigenen
        names = {r["document_id"]: r["filename"] for r in await reviews.list_reviews(conn, user=user, only_mine=False)}
        return f"Überprüfung {names[ref]}" if ref in names else None
    if kind == "stoerung" and user.sees("it") and user.can("it.view"):
        title = (await conn.execute(text("SELECT title FROM it_incidents WHERE id = :r"), {"r": ref})).scalar_one_or_none()
        return f"Störung {title}" if title is not None else None
    return None


async def user_by_name(conn: AsyncConnection, name: str) -> int:
    name = " ".join(name.split())
    if not name:
        raise ActionError("Bitte eine verantwortliche Person angeben.")
    ids = (await conn.execute(text(f"SELECT id FROM users WHERE active AND {HUMAN} AND lower(:n) IN (lower(display_name), lower(plain_name))"),
                              {"n": name})).scalars().all()
    if len(ids) != 1:
        raise ActionError(f"Die Person „{name}“ gibt es nicht oder nicht eindeutig.")
    return ids[0]


async def create(conn: AsyncConnection, user: User, *, title: str, description: str, responsible_id: int,
                 due_on: date | None, source_kind: str = "frei", source_ref: int | None = None) -> int:
    title = " ".join(title.split())[:300]
    if not title:
        raise ActionError("Bitte angeben, was zu tun ist.")
    if source_kind not in SOURCE_LABELS:
        raise ActionError("Unbekannte Herkunft.")
    label = await source_label(conn, user, source_kind, source_ref)
    action_id = (await conn.execute(text(
        "INSERT INTO actions (title, description, source_kind, source_ref, source_label, responsible_id, due_on, "
        "created_by) VALUES (:t, :d, :k, :r, :l, :p, :due, :u) RETURNING id"),
        {"t": title, "d": description.strip()[:2000], "k": source_kind, "r": source_ref if source_kind != "frei" else None,
         "l": label, "p": responsible_id, "due": due_on, "u": user.id})).scalar_one()
    if responsible_id != user.id:
        await add_notification(conn, responsible_id, "massnahme", f"Neue Maßnahme: {title}",
                               (f"Bis {due_on:%d.%m.%Y}. " if due_on else "") + f"Von {user.display_name}.", PAGE)
    return action_id


_ROW = ("SELECT a.*, r.display_name AS responsible, c.display_name AS creator FROM actions a "
        "LEFT JOIN users r ON r.id = a.responsible_id LEFT JOIN users c ON c.id = a.created_by")


def _item(row, today: date) -> dict:
    item = dict(row)
    item["open"] = item["status"] in OPEN
    item["overdue"] = item["open"] and item["due_on"] is not None and item["due_on"] < today
    item["state_label"] = STATE_LABELS[item["status"]]
    item["source_url"] = source_url(item["source_kind"], item["source_ref"])
    return item


async def listing(conn: AsyncConnection, user: User, view: str, today: date | None = None) -> list[dict]:
    """view: meine (offen, verantwortlich), alle (offen; ohne das Recht nur die eigenen), erledigt."""
    manager = user.can("actions.manage")
    mine = "(a.responsible_id = :u OR a.created_by = :u)"
    where = {"meine": "a.responsible_id = :u AND a.status = ANY(:open)",
             "erledigt": f"NOT a.status = ANY(:open) AND (:manager OR {mine})"}.get(
                 view, f"a.status = ANY(:open) AND (:manager OR {mine})")
    order = "a.done_at DESC NULLS LAST, a.id DESC" if view == "erledigt" else "a.due_on NULLS LAST, a.id"
    rows = (await conn.execute(text(f"{_ROW} WHERE {where} ORDER BY {order} LIMIT 500"),
                               {"u": user.id, "open": list(OPEN), "manager": manager})).mappings().all()
    return [_item(r, today or date.today()) for r in rows]


async def get(conn: AsyncConnection, action_id: int, user: User) -> dict | None:
    row = (await conn.execute(text(f"{_ROW} WHERE a.id = :id"), {"id": action_id})).mappings().one_or_none()
    if row is None or not (user.can("actions.manage") or user.id in (row["responsible_id"], row["created_by"])):
        return None
    return _item(row, date.today())


async def set_status(conn: AsyncConnection, action: dict, user: User, status: str, note: str) -> None:
    """Stand ändern: die verantwortliche Person oder wer Maßnahmen verwalten darf."""
    if status not in STATE_LABELS:
        raise ActionError("Unbekannter Stand.")
    if not (user.can("actions.manage") or user.id == action["responsible_id"]):
        raise ActionError("Den Stand ändert die verantwortliche Person.")
    closed = status not in OPEN
    await conn.execute(text(
        "UPDATE actions SET status = :s, done_at = CASE WHEN :closed THEN coalesce(done_at, now()) END, "
        "done_note = :n WHERE id = :id"), {"s": status, "closed": closed, "n": note.strip()[:500], "id": action["id"]})
    if closed and action["created_by"] and action["created_by"] != user.id:
        await add_notification(conn, action["created_by"], "massnahme",
                               f"Maßnahme {STATE_LABELS[status]}: {action['title']}",
                               (f"Von {user.display_name}. " + note.strip()[:300]).strip(), PAGE + "?ansicht=erledigt")


async def send_due_reminders(conn: AsyncConnection, today: date) -> int:
    """Für die Hintergrundschleife: einmal kurz vor der Frist und danach regelmäßig, solange die Maßnahme offen ist."""
    due = (await conn.execute(text(
        "SELECT id, title, due_on, responsible_id FROM actions WHERE status = ANY(:open) AND responsible_id IS NOT NULL "
        "AND due_on IS NOT NULL AND ((reminded_on IS NULL AND due_on <= :soon) OR (due_on < :today AND reminded_on <= :again)) "
        "ORDER BY id"), {"open": list(OPEN), "soon": today + timedelta(days=NOTICE_DAYS), "today": today,
                         "again": today - timedelta(days=OVERDUE_REPEAT_DAYS)})).all()
    for row in due:
        overdue = row.due_on < today
        await add_notification(conn, row.responsible_id, "massnahme",
                               ("Maßnahme überfällig: " if overdue else "Maßnahme fällig: ") + row.title,
                               f"Frist: {row.due_on:%d.%m.%Y}.", PAGE)
        await conn.execute(text("UPDATE actions SET reminded_on = :t WHERE id = :id"), {"t": today, "id": row.id})
    return len(due)
