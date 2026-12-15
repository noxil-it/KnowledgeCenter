"""Rezertifizierung beim Dateneigentümer: Im eingestellten Turnus bestätigt der Eigentümer, dass die Zugriffe auf
seinen Ort geprüft sind und stimmen (C-62).

Der Turnus kommt aus den Einstellungen (owners_recert_months, 0: aus) und lässt sich je Ort abweichend festlegen
(data_locations.recert_months, 0: nie). Fällig ist ein Ort, wenn seit der letzten Bestätigung (sonst seit seiner
Anlage) der Turnus verstrichen ist. Bestätigen darf ein eingetragener Eigentümer (das Konto mit derselben
E-Mail-Adresse) und wer Dateneigentümer bearbeiten darf. Die Anwendung prüft die Zugriffe nicht selbst: Sie hält
fest, wer wann bestätigt hat.
"""

import calendar
from datetime import date, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.access import module_states
from app.auth.service import User
from app.notify import add_notification

REPEAT_DAYS = 14  # Abstand der Erinnerungen, solange ein Ort fällig bleibt
PAGE = "/dateneigentuemer?art=faellig"


def add_months(day: date, months: int) -> date:
    year, month = divmod(day.month - 1 + months, 12)
    year, month = day.year + year, month + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def effective_months(own: int | None, default: int) -> int:
    return default if own is None else own


def annotate(row: dict, default_months: int, today: date, user_email: str, editor: bool) -> dict:
    """Stand der Rezertifizierung für eine Zeile der Liste (braucht recert_months, recert_at, recert_by, created_at)."""
    months = effective_months(row.get("recert_months"), default_months)
    base: datetime | None = row.get("recert_at") or row.get("created_at")
    due_on = add_months(base.date(), months) if months and base else None
    emails = {o["email"].lower() for o in row["owners"] if o["email"]}
    row["recert"] = {
        "months": months, "own_months": row.get("recert_months"), "at": row.get("recert_at"), "by": row.get("recert_by", ""),
        "due_on": due_on, "due": bool(due_on and due_on <= today and row["id"]),
        "may": bool(row["id"] and months and (editor or (user_email and user_email.lower() in emails))),
    }
    return row


async def confirm(conn: AsyncConnection, location_id: int, user: User, note: str) -> str | None:
    """Zugriffe bestätigen. Liefert den Namen des Orts; None, wenn es ihn nicht gibt oder die Person es nicht darf."""
    row = (await conn.execute(text(
        "SELECT l.name, EXISTS (SELECT 1 FROM data_owners o JOIN users u ON u.id = :u WHERE o.location_id = l.id "
        "AND o.email <> '' AND NOT u.email_self AND lower(o.email) = lower(u.email)) AS owner "
        "FROM data_locations l WHERE l.id = :l"),
        {"l": location_id, "u": user.id})).one_or_none()
    if row is None or not (row.owner or user.can("owners.edit")):
        return None
    await conn.execute(text("INSERT INTO data_recerts (location_id, user_id, name, note) VALUES (:l, :u, :n, :t)"),
                       {"l": location_id, "u": user.id, "n": user.display_name, "t": note.strip()[:500]})
    await conn.execute(text("UPDATE data_locations SET recert_at = now(), recert_by = :n, recert_reminded = NULL "
                            "WHERE id = :l"), {"l": location_id, "n": user.display_name})
    return row.name


async def history(conn: AsyncConnection, location_id: int, limit: int = 20) -> list:
    return (await conn.execute(text("SELECT confirmed_at, name, note FROM data_recerts WHERE location_id = :l "
                                    "ORDER BY confirmed_at DESC, id DESC LIMIT :n"), {"l": location_id, "n": limit})).all()


async def send_due_reminders(conn: AsyncConnection, default_months: int, today: date) -> int:
    """Für die Hintergrundschleife: Eigentümer fälliger Orte erinnern, danach alle REPEAT_DAYS Tage wieder."""
    if (await module_states(conn))["dateneigentuemer"] == "aus":
        return 0
    due = (await conn.execute(text(
        "SELECT l.id, l.name FROM data_locations l WHERE NOT l.hidden AND coalesce(l.recert_months, :m) > 0 "
        "AND (coalesce(l.recert_at, l.created_at) + make_interval(months => coalesce(l.recert_months, :m)))::date <= :t "
        "AND (l.recert_reminded IS NULL OR l.recert_reminded <= :again) ORDER BY l.id"),
        {"m": default_months, "t": today, "again": today - timedelta(days=REPEAT_DAYS)})).all()
    sent = 0
    for row in due:
        accounts = (await conn.execute(text(
            "SELECT DISTINCT u.id FROM data_owners o JOIN users u ON u.active AND NOT u.email_self "
            "AND lower(u.email) = lower(o.email) "
            "WHERE o.location_id = :l AND o.email <> ''"), {"l": row.id})).scalars().all()
        for user_id in accounts:
            await add_notification(conn, user_id, "rezertifizierung", f"Zugriffe prüfen: {row.name}",
                                   "Bitte bestätigen Sie als Dateneigentümer, dass die Zugriffe stimmen.", PAGE)
        await conn.execute(text("UPDATE data_locations SET recert_reminded = :t WHERE id = :l"), {"t": today, "l": row.id})
        sent += len(accounts)
    return sent
