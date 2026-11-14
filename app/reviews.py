"""Turnusmäßige Überprüfungen von Dokumenten der Ablage.

Je Dokument: Turnus in Monaten, verantwortliche Person, nächster Termin. „Überprüft“ trägt Datum, Person
und Bemerkung ins Protokoll ein und setzt den nächsten Termin. Vor dem Termin und bei Überfälligkeit
entstehen Mitteilungen (create_due_notifications).

Alle Funktionen arbeiten in der Transaktion des Aufrufers und bekommen das heutige Datum übergeben.
"""

import logging
from datetime import date, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.auth.service import User
from app.notify import add_notification

log = logging.getLogger("kc.reviews")
LINK = "/ueberpruefungen"


class ReviewError(ValueError):
    """Eingabe abgelehnt; die Meldung ist für die Oberfläche bestimmt."""


class NotAllowed(Exception):
    """Der Benutzer darf diese Überprüfung nicht erledigen."""


def status_of(next_due: date, today: date, notice_days: int) -> str:
    if next_due < today:
        return "overdue"
    return "due" if next_due <= today + timedelta(days=notice_days) else "planned"


def german_date(value: date) -> str:
    return value.strftime("%d.%m.%Y")


async def _add_months(conn: AsyncConnection, start: date, months: int) -> date:
    """Monate addieren wie der Kalender: aus dem 31. Januar plus ein Monat wird der letzte Februartag."""
    return (
        await conn.execute(text("SELECT (CAST(:d AS date) + make_interval(months => :m))::date"), {"d": start, "m": months})
    ).scalar_one()


async def set_review(conn: AsyncConnection, *, document_id: int, interval_months: int, responsible_id: int,
                     next_due: date | None, user: User, today: date) -> date:
    """Überprüfung für ein Dokument der Ablage anlegen oder ändern. Liefert den nächsten Termin."""
    doc = (
        await conn.execute(
            text("SELECT d.filename FROM documents d WHERE d.id = :id AND d.folder_id IS NOT NULL"), {"id": document_id}
        )
    ).one_or_none()
    if doc is None:
        raise ReviewError("Überprüfungen gibt es nur für Dokumente der Ablage.")
    if not 1 <= interval_months <= 120:
        raise ReviewError("Der Turnus muss zwischen 1 und 120 Monaten liegen.")
    responsible = (
        await conn.execute(text("SELECT id FROM users WHERE id = :id AND active"), {"id": responsible_id})
    ).one_or_none()
    if responsible is None:
        raise ReviewError("Die verantwortliche Person gibt es nicht oder sie ist gesperrt.")
    if next_due is None:
        next_due = await _add_months(conn, today, interval_months)
    elif next_due < today:
        raise ReviewError("Der nächste Termin liegt in der Vergangenheit.")

    previous = (
        await conn.execute(text("SELECT responsible_id FROM reviews WHERE document_id = :d"), {"d": document_id})
    ).one_or_none()
    await conn.execute(
        text(
            "INSERT INTO reviews (document_id, interval_months, responsible_id, next_due, created_by) "
            "VALUES (:d, :m, :r, :due, :u) ON CONFLICT (document_id) DO UPDATE SET "
            "interval_months = EXCLUDED.interval_months, responsible_id = EXCLUDED.responsible_id, "
            "next_due = EXCLUDED.next_due, notified_due = NULL, last_overdue_notice = NULL"
        ),
        {"d": document_id, "m": interval_months, "r": responsible_id, "due": next_due, "u": user.id},
    )
    newly_assigned = previous is None or previous.responsible_id != responsible_id
    if newly_assigned and responsible_id != user.id:
        await add_notification(
            conn, responsible_id, "review_assigned", f"Sie sind verantwortlich für die Überprüfung von „{doc.filename}“",
            f"Nächster Termin: {german_date(next_due)}, danach alle {interval_months} Monate. "
            f"Eingetragen von {user.display_name}.", LINK,
        )
    return next_due


async def remove_review(conn: AsyncConnection, document_id: int) -> None:
    await conn.execute(text("DELETE FROM reviews WHERE document_id = :d"), {"d": document_id})


async def mark_reviewed(conn: AsyncConnection, *, document_id: int, user: User, note: str, today: date) -> date:
    """Überprüfung erledigen: ins Protokoll eintragen und den nächsten Termin setzen.

    Erledigen darf die verantwortliche Person und jeder ab der Rolle Redakteur.
    """
    review = (
        await conn.execute(
            text("SELECT interval_months, responsible_id, next_due FROM reviews WHERE document_id = :d FOR UPDATE"),
            {"d": document_id},
        )
    ).one_or_none()
    if review is None:
        raise ReviewError("Für dieses Dokument ist keine Überprüfung eingerichtet.")
    if not (user.has("redakteur") or review.responsible_id == user.id):
        raise NotAllowed
    next_due = await _add_months(conn, today, review.interval_months)
    await conn.execute(
        text("INSERT INTO review_log (document_id, reviewed_by, due, next_due, note) VALUES (:d, :u, :due, :next, :note)"),
        {"d": document_id, "u": user.id, "due": review.next_due, "next": next_due, "note": note.strip()[:2000] or None},
    )
    await conn.execute(
        text("UPDATE reviews SET next_due = :next, notified_due = NULL, last_overdue_notice = NULL WHERE document_id = :d"),
        {"next": next_due, "d": document_id},
    )
    return next_due


async def list_reviews(conn: AsyncConnection, *, user: User, only_mine: bool) -> list:
    """Überprüfungen nach Termin. Wer nicht mindestens Redakteur ist, sieht nur die eigenen."""
    mine = only_mine or not user.has("redakteur")
    result = await conn.execute(
        text(
            "SELECT r.document_id, r.interval_months, r.next_due, r.responsible_id, d.filename, d.ext, d.folder_id, "
            "u.display_name AS responsible, u.active AS responsible_active, "
            "l.reviewed_at AS last_reviewed_at, lu.display_name AS last_reviewed_by, l.note AS last_note "
            "FROM reviews r JOIN documents d ON d.id = r.document_id "
            "LEFT JOIN users u ON u.id = r.responsible_id "
            "LEFT JOIN LATERAL (SELECT reviewed_at, reviewed_by, note FROM review_log WHERE document_id = r.document_id "
            "                   ORDER BY reviewed_at DESC, id DESC LIMIT 1) l ON true "
            "LEFT JOIN users lu ON lu.id = l.reviewed_by "
            "WHERE (NOT :mine OR r.responsible_id = :uid) ORDER BY r.next_due, lower(d.filename)"
        ),
        {"mine": mine, "uid": user.id},
    )
    return result.mappings().all()


async def _recipients(conn: AsyncConnection, responsible_id: int | None) -> list[int]:
    """Die verantwortliche Person; gibt es sie nicht mehr oder ist sie gesperrt, alle Administratoren."""
    if responsible_id is not None:
        active = (await conn.execute(text("SELECT 1 FROM users WHERE id = :id AND active"), {"id": responsible_id})).first()
        if active:
            return [responsible_id]
    return list((await conn.execute(text("SELECT id FROM users WHERE role = 'admin' AND active ORDER BY id"))).scalars())


async def create_due_notifications(conn: AsyncConnection, *, today: date, notice_days: int, repeat_days: int) -> int:
    """Mitteilungen für bald fällige und überfällige Überprüfungen anlegen. Liefert ihre Zahl.

    Je Termin gibt es eine Vorankündigung; ist der Termin überschritten, eine Erinnerung und danach alle
    repeat_days Tage eine weitere (0: nur eine). Die Vermerke werden in derselben Anweisung gesetzt, die die
    Überprüfungen auswählt; zwei gleichzeitige Läufe erzeugen deshalb keine doppelten Mitteilungen.
    """
    created = 0
    due = await conn.execute(
        text(
            "UPDATE reviews r SET notified_due = r.next_due FROM documents d "
            "WHERE d.id = r.document_id AND r.next_due >= :today AND r.next_due <= :until "
            "AND r.notified_due IS DISTINCT FROM r.next_due "
            "RETURNING r.responsible_id, r.next_due, d.filename"
        ),
        {"today": today, "until": today + timedelta(days=notice_days)},
    )
    for row in due.all():
        for user_id in await _recipients(conn, row.responsible_id):
            await add_notification(conn, user_id, "review_due", f"Überprüfung fällig: „{row.filename}“",
                                   f"Fällig am {german_date(row.next_due)}.", LINK)
            created += 1
    overdue = await conn.execute(
        text(
            "UPDATE reviews r SET last_overdue_notice = :today FROM documents d "
            "WHERE d.id = r.document_id AND r.next_due < :today AND (r.last_overdue_notice IS NULL "
            "  OR (:repeat > 0 AND r.last_overdue_notice <= CAST(:today AS date) - :repeat)) "
            "RETURNING r.responsible_id, r.next_due, d.filename"
        ),
        {"today": today, "repeat": repeat_days},
    )
    for row in overdue.all():
        for user_id in await _recipients(conn, row.responsible_id):
            await add_notification(conn, user_id, "review_overdue", f"Überprüfung überfällig: „{row.filename}“",
                                   f"War fällig am {german_date(row.next_due)}.", LINK)
            created += 1
    return created
