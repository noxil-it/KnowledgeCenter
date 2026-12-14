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

from app import files, teams
from app.access import MEMBER, member_ids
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
        raise ReviewError(NO_REVIEW)
    await _may_manage(conn, user, document_id, review.responsible_id)
    next_due = await _add_months(conn, today, review.interval_months)
    await conn.execute(
        text("INSERT INTO review_log (document_id, reviewed_by, due, next_due, note) VALUES (:d, :u, :due, :next, :note)"),
        {"d": document_id, "u": user.id, "due": review.next_due, "next": next_due, "note": note.strip()[:2000] or None},
    )
    await conn.execute(
        text("UPDATE reviews SET next_due = :next, notified_due = NULL, last_overdue_notice = NULL WHERE document_id = :d"),
        {"next": next_due, "d": document_id},
    )
    # neuer Turnus: Die Prüfer prüfen beim nächsten Termin erneut
    await conn.execute(text("UPDATE review_reviewers SET checked_at = NULL, note = '' WHERE document_id = :d"),
                       {"d": document_id})
    await conn.execute(text("UPDATE review_groups SET checked_at = NULL, checked_by = NULL, note = '' "
                            "WHERE document_id = :d"), {"d": document_id})
    return next_due


NO_REVIEW = "Für dieses Dokument ist keine Überprüfung eingerichtet."


async def _may_manage(conn: AsyncConnection, user: User, document_id: int, responsible_id: int | None) -> None:
    """Erledigen und Prüfer festlegen dürfen die verantwortliche Person und wer Überprüfungen einrichten darf –
    der aber nicht in einem Ordner der Ablage, den er nicht sehen darf: Für ihn gibt es die Überprüfung dort nicht,
    sonst trüge er sich als Prüfer ein und sähe Dateiname, Verantwortlichen und Vermerke (B-46)."""
    if responsible_id == user.id:
        return
    if not user.can("docs.responsible"):
        raise NotAllowed
    if await files.document_closed(conn, user, document_id):
        raise ReviewError(NO_REVIEW)


async def _review(conn: AsyncConnection, document_id: int):
    row = (await conn.execute(text(
        "SELECT r.responsible_id, r.next_due, d.filename FROM reviews r JOIN documents d ON d.id = r.document_id "
        "WHERE r.document_id = :d"), {"d": document_id})).one_or_none()
    if row is None:
        raise ReviewError(NO_REVIEW)
    return row


async def set_reviewers(conn: AsyncConnection, *, document_id: int, user_ids: list[int], user: User,
                        group_ids: list[int] | None = None) -> int:
    """Prüfende eines Dokuments festlegen: einzelne Personen und Gruppen. Das dürfen die verantwortliche Person
    und wer Überprüfungen einrichten darf. Wer neu dazukommt, bekommt eine Mitteilung; wer bleibt, behält seinen
    Vermerk. Liefert die Zahl der Einträge."""
    review = await _review(conn, document_id)
    await _may_manage(conn, user, document_id, review.responsible_id)
    wanted = set((await conn.execute(text("SELECT id FROM users WHERE id = ANY(:ids) AND active"),
                                     {"ids": user_ids})).scalars())
    wanted.discard(review.responsible_id)  # die verantwortliche Person prüft ohnehin
    current = set((await conn.execute(text("SELECT user_id FROM review_reviewers WHERE document_id = :d"),
                                      {"d": document_id})).scalars())
    await conn.execute(text("DELETE FROM review_reviewers WHERE document_id = :d AND NOT (user_id = ANY(:keep))"),
                       {"d": document_id, "keep": list(wanted)})
    told = {user.id}
    body = f"Fällig am {german_date(review.next_due)}. Eingetragen von {user.display_name}."
    for user_id in sorted(wanted - current):
        await conn.execute(text("INSERT INTO review_reviewers (document_id, user_id) VALUES (:d, :u)"),
                           {"d": document_id, "u": user_id})
        if user_id not in told:
            told.add(user_id)
            await add_notification(conn, user_id, "review_assigned", f"Sie sind Prüfer für „{review.filename}“", body, LINK)
    groups = set((await conn.execute(text("SELECT id FROM user_groups WHERE id = ANY(:ids)"),
                                     {"ids": group_ids or []})).scalars())
    current_groups = set((await conn.execute(text("SELECT group_id FROM review_groups WHERE document_id = :d"),
                                             {"d": document_id})).scalars())
    await conn.execute(text("DELETE FROM review_groups WHERE document_id = :d AND NOT (group_id = ANY(:keep))"),
                       {"d": document_id, "keep": list(groups)})
    for group_id in sorted(groups - current_groups):
        await conn.execute(text("INSERT INTO review_groups (document_id, group_id) VALUES (:d, :g)"),
                           {"d": document_id, "g": group_id})
        name = (await conn.execute(text("SELECT name FROM user_groups WHERE id = :g"), {"g": group_id})).scalar_one()
        for member in await member_ids(conn, group_id):
            if member not in told:
                told.add(member)
                await add_notification(conn, member, "review_assigned",
                                       f"Ihre Gruppe {name} prüft „{review.filename}“", body, LINK)
    return len(wanted) + len(groups)


async def mark_checked(conn: AsyncConnection, *, document_id: int, user: User, note: str) -> None:
    """Jemand vermerkt, dass er das Dokument geprüft hat: als eingetragener Prüfer und für jede prüfende Gruppe,
    der er angehört (ein Vermerk gilt für die ganze Gruppe). Die verantwortliche Person erfährt es."""
    review = await _review(conn, document_id)
    note = note.strip()[:500]
    done = (await conn.execute(text(
        "UPDATE review_reviewers SET checked_at = now(), note = :n WHERE document_id = :d AND user_id = :u"),
        {"n": note, "d": document_id, "u": user.id})).rowcount
    done += (await conn.execute(text(
        "UPDATE review_groups rg SET checked_at = now(), checked_by = :u, note = :n FROM user_groups g, users u "
        f"WHERE rg.document_id = :d AND rg.checked_at IS NULL AND g.id = rg.group_id AND u.id = :u AND {MEMBER}"),
        {"n": note, "d": document_id, "u": user.id})).rowcount
    if not done:
        raise NotAllowed
    if review.responsible_id and review.responsible_id != user.id:
        await add_notification(conn, review.responsible_id, "review_checked",
                               f"{user.display_name} hat „{review.filename}“ geprüft", note, LINK)


async def list_reviews(conn: AsyncConnection, *, user: User, only_mine: bool) -> list:
    """Überprüfungen nach Termin. Wer nicht mindestens Redakteur ist, sieht nur die eigenen: die, für die er
    verantwortlich ist, und die, bei denen er als Prüfer eingetragen ist. Aus Ordnern, die die Person nicht sehen
    darf (files.closed_folders), erscheinen nur die eigenen."""
    mine = only_mine or not user.can("docs.responsible")
    own = ("(r.responsible_id = :uid OR EXISTS (SELECT 1 FROM review_reviewers x "
           "WHERE x.document_id = r.document_id AND x.user_id = :uid) OR EXISTS (SELECT 1 FROM review_groups rg "
           "JOIN user_groups g ON g.id = rg.group_id JOIN users u ON u.id = :uid "
           f"WHERE rg.document_id = r.document_id AND {MEMBER}))")
    closed = await files.closed_folders(conn, user)
    result = await conn.execute(
        text(
            "SELECT r.document_id, r.interval_months, r.next_due, r.responsible_id, d.filename, d.ext, d.folder_id, "
            "u.display_name AS responsible, u.active AS responsible_active, "
            "l.reviewed_at AS last_reviewed_at, lu.display_name AS last_reviewed_by, l.note AS last_note, "
            "coalesce((SELECT json_agg(json_build_object('id', x.user_id, 'name', xu.display_name, 'checked', "
            "x.checked_at IS NOT NULL, 'note', x.note) ORDER BY lower(xu.display_name)) FROM review_reviewers x "
            "JOIN users xu ON xu.id = x.user_id WHERE x.document_id = r.document_id), '[]') AS reviewers, "
            "coalesce((SELECT json_agg(json_build_object('id', rg.group_id, 'name', g.name, 'checked', "
            "rg.checked_at IS NOT NULL, 'note', rg.note, 'by', cu.display_name, 'member', "
            f"EXISTS (SELECT 1 FROM users u WHERE u.id = :uid AND {MEMBER})) ORDER BY lower(g.name)) "
            "FROM review_groups rg JOIN user_groups g ON g.id = rg.group_id LEFT JOIN users cu ON cu.id = rg.checked_by "
            "WHERE rg.document_id = r.document_id), '[]') AS review_groups "
            "FROM reviews r JOIN documents d ON d.id = r.document_id "
            "LEFT JOIN users u ON u.id = r.responsible_id "
            "LEFT JOIN LATERAL (SELECT reviewed_at, reviewed_by, note FROM review_log WHERE document_id = r.document_id "
            "                   ORDER BY reviewed_at DESC, id DESC LIMIT 1) l ON true "
            "LEFT JOIN users lu ON lu.id = l.reviewed_by "
            f"WHERE (NOT :mine OR {own}) AND (NOT (d.folder_id = ANY(:closed)) OR {own}) "
            "ORDER BY r.next_due, lower(d.filename)"
        ),
        {"mine": mine, "uid": user.id, "closed": list(closed)},
    )
    return result.mappings().all()


async def _recipients(conn: AsyncConnection, responsible_id: int | None, document_id: int) -> list[int]:
    """Die verantwortliche Person (gibt es sie nicht mehr oder ist sie gesperrt: alle Administratoren), die Prüfer
    und die Mitglieder der prüfenden Gruppen, die in diesem Turnus noch nicht geprüft haben."""
    reviewers = list((await conn.execute(text(
        "SELECT x.user_id FROM review_reviewers x JOIN users u ON u.id = x.user_id WHERE x.document_id = :d "
        "AND x.checked_at IS NULL AND u.active ORDER BY x.user_id"), {"d": document_id})).scalars())
    reviewers += list((await conn.execute(text(
        "SELECT DISTINCT u.id FROM review_groups rg JOIN user_groups g ON g.id = rg.group_id, users u "
        f"WHERE rg.document_id = :d AND rg.checked_at IS NULL AND u.active AND {MEMBER} ORDER BY u.id"),
        {"d": document_id})).scalars())
    first: list[int] = []
    if responsible_id is not None:
        active = (await conn.execute(text("SELECT 1 FROM users WHERE id = :id AND active"), {"id": responsible_id})).first()
        if active:
            first = [responsible_id]
    if not first:
        first = list((await conn.execute(text("SELECT id FROM users WHERE role = 'admin' AND active ORDER BY id"))).scalars())
    return list(dict.fromkeys(first + reviewers))


async def create_due_notifications(conn: AsyncConnection, *, today: date, notice_days: int, repeat_days: int) -> int:
    """Mitteilungen für bald fällige und überfällige Überprüfungen anlegen. Liefert ihre Zahl.

    Je Termin gibt es eine Vorankündigung; ist der Termin überschritten, eine Erinnerung und danach alle
    repeat_days Tage eine weitere (0: nur eine). Die Vermerke werden in derselben Anweisung gesetzt, die die
    Überprüfungen auswählt; zwei gleichzeitige Läufe erzeugen deshalb keine doppelten Mitteilungen.
    """
    created = 0
    # Dateinamen aus eingeschränkten Ordnern gehen nur an Kanäle, die Eingeschränktes ausdrücklich erlauben
    restricted = set((await conn.execute(text(files.RESTRICTED_FOLDERS))).scalars())
    due = await conn.execute(
        text(
            "UPDATE reviews r SET notified_due = r.next_due FROM documents d "
            "WHERE d.id = r.document_id AND r.next_due >= :today AND r.next_due <= :until "
            "AND r.notified_due IS DISTINCT FROM r.next_due "
            "RETURNING r.responsible_id, r.next_due, d.filename, r.document_id, d.folder_id"
        ),
        {"today": today, "until": today + timedelta(days=notice_days)},
    )
    for row in due.all():
        for user_id in await _recipients(conn, row.responsible_id, row.document_id):
            await add_notification(conn, user_id, "review_due", f"Überprüfung fällig: „{row.filename}“",
                                   f"Fällig am {german_date(row.next_due)}.", LINK,
                                   data={"dokument": row.filename, "faellig": german_date(row.next_due)})
            created += 1
        await teams.post(conn, "ueberpruefungen", f"Überprüfung fällig: „{row.filename}“",
                         f"Fällig am {german_date(row.next_due)}.", LINK, restricted=row.folder_id in restricted)
    overdue = await conn.execute(
        text(
            "UPDATE reviews r SET last_overdue_notice = :today FROM documents d "
            "WHERE d.id = r.document_id AND r.next_due < :today AND (r.last_overdue_notice IS NULL "
            "  OR (:repeat > 0 AND r.last_overdue_notice <= CAST(:today AS date) - :repeat)) "
            "RETURNING r.responsible_id, r.next_due, d.filename, r.document_id, d.folder_id"
        ),
        {"today": today, "repeat": repeat_days},
    )
    for row in overdue.all():
        for user_id in await _recipients(conn, row.responsible_id, row.document_id):
            await add_notification(conn, user_id, "review_overdue", f"Überprüfung überfällig: „{row.filename}“",
                                   f"War fällig am {german_date(row.next_due)}.", LINK,
                                   data={"dokument": row.filename, "faellig": german_date(row.next_due)})
            created += 1
        await teams.post(conn, "ueberpruefungen", f"Überprüfung überfällig: „{row.filename}“",
                         f"War fällig am {german_date(row.next_due)}.", LINK, restricted=row.folder_id in restricted)
    return created
