"""Turnusmäßige Überprüfungen von Dokumenten der Ablage.

Je Dokument: Turnus in Monaten und nächster Termin. Verantwortlich ist die verantwortliche Person des Dokuments
(documents.responsible_id): Es gibt je Dokument nur eine, für Freigabe von Entwürfen und Überprüfung. „Überprüft“ trägt Datum, Person
und Bemerkung ins Protokoll ein und setzt den nächsten Termin. Vor dem Termin und bei Überfälligkeit
entstehen Mitteilungen (create_due_notifications).

Prüfende (einzelne Personen und Gruppen) geben je Turnus eine Rückmeldung (report): keine Änderungen, ein
Änderungsvorschlag als Text oder ein Entwurf. Den Entwurf gibt es je Dokument einmal (files.add_draft): Wer einen
hochlädt, ersetzt den wartenden; alle Beteiligten arbeiten an diesem einen Stand, bis die verantwortliche Person ihn
freigibt oder verwirft.

Alle Funktionen arbeiten in der Transaktion des Aufrufers und bekommen das heutige Datum übergeben.
"""

import logging
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import files, teams
from app.access import MEMBER, member_ids
from app.auth.service import User
from app.notify import add_notification

log = logging.getLogger("kc.reviews")
LINK = "/ueberpruefungen"
# Rückmeldung eines Prüfenden im laufenden Turnus
RESULTS = {"ohne": "Keine Änderungen", "vorschlag": "Änderungsvorschlag", "entwurf": "Entwurf hochgeladen"}
DRAFT_KIND = "review_draft"


def detail_link(document_id: int) -> str:
    return f"{LINK}/dokument/{document_id}"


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


async def set_review(conn: AsyncConnection, *, document_id: int, interval_months: int, responsible_id: int | None,
                     next_due: date | None, user: User, today: date, tell: bool = True) -> date:
    """Überprüfung für ein Dokument der Ablage anlegen oder ändern. Liefert den nächsten Termin.
    responsible_id: die verantwortliche Person des Dokuments, wird dort gesetzt; None lässt sie, wie sie ist (es
    muss dann eine geben). tell=False: keine Mitteilung an sie (set_folder schickt eine für alle Dokumente)."""
    doc = (
        await conn.execute(
            text("SELECT d.filename, d.responsible_id FROM documents d WHERE d.id = :id AND d.folder_id IS NOT NULL "
                 "FOR UPDATE"), {"id": document_id}
        )
    ).one_or_none()
    if doc is None:
        raise ReviewError("Überprüfungen gibt es nur für Dokumente der Ablage.")
    if not 1 <= interval_months <= 120:
        raise ReviewError("Der Turnus muss zwischen 1 und 120 Monaten liegen.")
    if responsible_id is None:
        responsible_id = doc.responsible_id
        if responsible_id is None:
            raise ReviewError("Bitte eine verantwortliche Person wählen.")
    elif (await conn.execute(text("SELECT id FROM users WHERE id = :id AND active"), {"id": responsible_id})).one_or_none() is None:
        raise ReviewError("Die verantwortliche Person gibt es nicht oder sie ist gesperrt.")
    if next_due is None:
        next_due = await _add_months(conn, today, interval_months)
    elif next_due < today:
        raise ReviewError("Der nächste Termin liegt in der Vergangenheit.")

    had_review = (await conn.execute(text("SELECT 1 FROM reviews WHERE document_id = :d"), {"d": document_id})).first()
    await conn.execute(
        text(
            "INSERT INTO reviews (document_id, interval_months, next_due, created_by) "
            "VALUES (:d, :m, :due, :u) ON CONFLICT (document_id) DO UPDATE SET "
            "interval_months = EXCLUDED.interval_months, "
            "next_due = EXCLUDED.next_due, notified_due = NULL, last_overdue_notice = NULL"
        ),
        {"d": document_id, "m": interval_months, "due": next_due, "u": user.id},
    )
    if doc.responsible_id != responsible_id:
        await conn.execute(text("UPDATE documents SET responsible_id = :r WHERE id = :d"),
                           {"r": responsible_id, "d": document_id})
    newly_assigned = had_review is None or doc.responsible_id != responsible_id
    if tell and newly_assigned and responsible_id != user.id:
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
            text("SELECT r.interval_months, d.responsible_id, r.next_due FROM reviews r "
                 "JOIN documents d ON d.id = r.document_id WHERE r.document_id = :d FOR UPDATE OF r"),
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
    # neuer Turnus: Die Prüfenden prüfen beim nächsten Termin erneut
    await conn.execute(text("UPDATE review_reviewers SET checked_at = NULL, note = '', result = '' "
                            "WHERE document_id = :d"), {"d": document_id})
    await conn.execute(text("UPDATE review_groups SET checked_at = NULL, checked_by = NULL, note = '', result = '' "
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
        "SELECT d.responsible_id, r.next_due, d.filename FROM reviews r JOIN documents d ON d.id = r.document_id "
        "WHERE r.document_id = :d"), {"d": document_id})).one_or_none()
    if row is None:
        raise ReviewError(NO_REVIEW)
    return row


async def set_reviewers(conn: AsyncConnection, *, document_id: int, user_ids: list[int], user: User,
                        group_ids: list[int] | None = None, told: set[int] | None = None) -> int:
    """Prüfende eines Dokuments festlegen: einzelne Personen und Gruppen. Das dürfen die verantwortliche Person
    und wer Überprüfungen einrichten darf. Wer neu dazukommt, bekommt eine Mitteilung; wer bleibt, behält seinen
    Vermerk. Liefert die Zahl der Einträge. told: Wer darin steht, bekommt keine Mitteilung; neu Eingetragene
    kommen hinzu (set_folder sammelt so über alle Dokumente und schickt je Person eine)."""
    review = await _review(conn, document_id)
    await _may_manage(conn, user, document_id, review.responsible_id)
    wanted = set((await conn.execute(text("SELECT id FROM users WHERE id = ANY(:ids) AND active"),
                                     {"ids": user_ids})).scalars())
    wanted.discard(review.responsible_id)  # die verantwortliche Person prüft ohnehin
    current = set((await conn.execute(text("SELECT user_id FROM review_reviewers WHERE document_id = :d"),
                                      {"d": document_id})).scalars())
    await conn.execute(text("DELETE FROM review_reviewers WHERE document_id = :d AND NOT (user_id = ANY(:keep))"),
                       {"d": document_id, "keep": list(wanted)})
    quiet = told is not None
    told = told if quiet else {user.id}
    body = f"Fällig am {german_date(review.next_due)}. Eingetragen von {user.display_name}."
    for user_id in sorted(wanted - current):
        await conn.execute(text("INSERT INTO review_reviewers (document_id, user_id) VALUES (:d, :u)"),
                           {"d": document_id, "u": user_id})
        if quiet:
            told.add(user_id)
        elif user_id not in told:
            told.add(user_id)
            await add_notification(conn, user_id, "review_assigned", f"Sie prüfen „{review.filename}“ mit", body,
                                   detail_link(document_id))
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
            if quiet:
                told.add(member)
            elif member not in told:
                told.add(member)
                await add_notification(conn, member, "review_assigned",
                                       f"Ihre Gruppe {name} prüft „{review.filename}“", body, detail_link(document_id))
    return len(wanted) + len(groups)


async def set_folder(conn: AsyncConnection, *, folder_ids: list[int], folder_name: str, interval_months: int,
                     responsible_id: int, next_due: date | None, user_ids: list[int], group_ids: list[int],
                     overwrite: bool, user: User, today: date) -> tuple[int, int]:
    """Überprüfung samt Prüfenden für alle Dokumente dieser Ordner einrichten. overwrite=False lässt Dokumente aus,
    die schon eine Überprüfung haben. Die verantwortliche Person und neu eingetragene Prüfende bekommen je eine
    Mitteilung für den ganzen Ordner. Liefert (eingerichtet, ausgelassen)."""
    rows = (await conn.execute(text(
        "SELECT d.id, r.document_id IS NOT NULL AS has_review, d.responsible_id FROM documents d "
        "LEFT JOIN reviews r ON r.document_id = d.id WHERE d.folder_id = ANY(:f) ORDER BY d.id"),
        {"f": folder_ids})).all()
    done, skipped, newly_responsible = 0, 0, 0
    told: set[int] = set()
    for row in rows:
        if row.has_review and not overwrite:
            skipped += 1
            continue
        await set_review(conn, document_id=row.id, interval_months=interval_months, responsible_id=responsible_id,
                         next_due=next_due, user=user, today=today, tell=False)
        await set_reviewers(conn, document_id=row.id, user_ids=user_ids, user=user, group_ids=group_ids, told=told)
        newly_responsible += not row.has_review or row.responsible_id != responsible_id
        done += 1
    count = "ein Dokument" if done == 1 else f"{done} Dokumente"
    body = f"Turnus: alle {interval_months} Monate. Eingetragen von {user.display_name}."
    if newly_responsible and responsible_id != user.id:
        await add_notification(conn, responsible_id, "review_assigned",
                               f"Sie sind verantwortlich für die Überprüfung im Ordner „{folder_name}“ ({count})", body, LINK)
    for user_id in sorted(told - {user.id, responsible_id}):
        await add_notification(conn, user_id, "review_assigned",
                               f"Sie prüfen im Ordner „{folder_name}“ mit ({count})", body, LINK)
    return done, skipped


async def set_folder_rule(conn: AsyncConnection, *, folder_id: int, interval_months: int, responsible_id: int,
                          subfolders: bool, user_ids: list[int], group_ids: list[int], user: User) -> None:
    """Regel am Ordner: Ein Dokument, das neu in den Ordner kommt, bekommt diese Überprüfung (apply_folder_rule).
    subfolders: auch in den Ordnern darunter, soweit dort keine eigene Regel steht."""
    if not 1 <= interval_months <= 120:
        raise ReviewError("Der Turnus muss zwischen 1 und 120 Monaten liegen.")
    if (await conn.execute(text("SELECT 1 FROM users WHERE id = :id AND active"), {"id": responsible_id})).first() is None:
        raise ReviewError("Die verantwortliche Person gibt es nicht oder sie ist gesperrt.")
    await conn.execute(text(
        "INSERT INTO folder_reviews (folder_id, interval_months, responsible_id, subfolders, created_by) "
        "VALUES (:f, :m, :r, :s, :u) ON CONFLICT (folder_id) DO UPDATE SET interval_months = EXCLUDED.interval_months, "
        "responsible_id = EXCLUDED.responsible_id, subfolders = EXCLUDED.subfolders"),
        {"f": folder_id, "m": interval_months, "r": responsible_id, "s": subfolders, "u": user.id})
    await conn.execute(text("DELETE FROM folder_review_users WHERE folder_id = :f"), {"f": folder_id})
    await conn.execute(text("DELETE FROM folder_review_groups WHERE folder_id = :f"), {"f": folder_id})
    await conn.execute(text(
        "INSERT INTO folder_review_users (folder_id, user_id) SELECT :f, id FROM users "
        "WHERE id = ANY(:ids) AND active AND id <> :r"), {"f": folder_id, "ids": user_ids, "r": responsible_id})
    await conn.execute(text("INSERT INTO folder_review_groups (folder_id, group_id) SELECT :f, id FROM user_groups "
                            "WHERE id = ANY(:ids)"), {"f": folder_id, "ids": group_ids})


async def remove_folder_rule(conn: AsyncConnection, folder_id: int) -> bool:
    """Die Regel des Ordners entfernen. Überprüfungen, die Dokumente schon haben, bleiben."""
    return bool((await conn.execute(text("DELETE FROM folder_reviews WHERE folder_id = :f"), {"f": folder_id})).rowcount)


async def folder_rule(conn: AsyncConnection, folder_id: int) -> dict | None:
    """Die Regel, die für neue Dokumente dieses Ordners gilt: seine eigene, sonst die nächste darüber, die Unterordner
    einschließt. own: Sie steht an diesem Ordner. picked: Prüfende wie in pick_choices (u<Nr>, g<Nr>).

    Eine Regel von oben reicht nicht in einen auf Abteilungen eingeschränkten Ordner und nicht durch ihn hindurch
    (B-70): Wer die Regel am Ordner darüber einrichtet, sieht den eingeschränkten Ordner womöglich nicht – und erführe
    als verantwortliche Person die Namen der Dateien darin. Ein solcher Ordner bekommt seine eigene Regel."""
    row = (await conn.execute(text(
        "WITH RECURSIVE up AS (SELECT id, parent_id, 0 AS depth FROM folders WHERE id = :f "
        "UNION ALL SELECT p.id, p.parent_id, up.depth + 1 FROM folders p JOIN up ON p.id = up.parent_id) "
        "SELECT fr.folder_id, fr.interval_months, fr.responsible_id, fr.subfolders, fr.created_by, f.name, "
        "up.depth = 0 AS own, u.display_name AS responsible, COALESCE(u.active, false) AS responsible_active "
        "FROM up JOIN folder_reviews fr ON fr.folder_id = up.id JOIN folders f ON f.id = fr.folder_id "
        "LEFT JOIN users u ON u.id = fr.responsible_id WHERE up.depth = 0 OR (fr.subfolders AND NOT EXISTS ("
        "SELECT 1 FROM up below JOIN folder_access a ON a.folder_id = below.id WHERE below.depth < up.depth)) "
        "ORDER BY up.depth LIMIT 1"),
        {"f": folder_id})).mappings().one_or_none()
    if row is None:
        return None
    picked = (await conn.execute(text(
        "SELECT 'u' || x.user_id AS k, u.display_name AS name, 1 AS rank, lower(u.plain_name) AS sort "
        "FROM folder_review_users x JOIN users u ON u.id = x.user_id AND u.active WHERE x.folder_id = :f UNION ALL "
        "SELECT 'g' || x.group_id, 'Gruppe ' || g.name, 0, lower(g.name) FROM folder_review_groups x "
        "JOIN user_groups g ON g.id = x.group_id WHERE x.folder_id = :f ORDER BY rank, sort"),
        {"f": row["folder_id"]})).mappings().all()
    return {**row, "picked": [{"k": p["k"], "name": p["name"]} for p in picked]}


async def apply_folder_rule(conn: AsyncConnection, *, document_ids: list[int], today: date,
                            actor_id: int | None = None) -> int:
    """Dokumente, die neu in einen Ordner gekommen sind (hochgeladen, übernommen, verschoben): Hat ihr Ordner eine
    Regel und das Dokument noch keine Überprüfung, bekommt es sie – Termin heute plus Turnus. Eine verantwortliche
    Person, die das Dokument schon hat, bleibt; fehlt sie und die der Regel ist gesperrt oder gelöscht, entsteht die
    Überprüfung ohne (zum Termin erfahren es die Administratoren). Je Person geht eine Mitteilung für alle
    Dokumente hinaus, nicht an actor_id (wer hochlädt, sieht es im Ordner). Liefert die Zahl der Dokumente."""
    rows = (await conn.execute(text(
        "SELECT d.id, d.filename, d.folder_id, d.responsible_id FROM documents d "
        "WHERE d.id = ANY(:ids) AND d.folder_id IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM reviews r WHERE r.document_id = d.id) ORDER BY d.id FOR UPDATE OF d"),
        {"ids": document_ids})).all()
    rules: dict[int, dict | None] = {}
    lead: dict[tuple[int, int], list] = {}  # (Regel, Person) -> Dokumente, für die sie verantwortlich wird
    checking: dict[tuple[int, int], list] = {}  # (Regel, Person) -> Dokumente, die sie mitprüft
    done = 0
    for row in rows:
        if row.folder_id not in rules:
            rules[row.folder_id] = await folder_rule(conn, row.folder_id)
        rule = rules[row.folder_id]
        if rule is None:
            continue
        responsible = row.responsible_id or (rule["responsible_id"] if rule["responsible_active"] else None)
        due = await _add_months(conn, today, rule["interval_months"])
        await conn.execute(text("INSERT INTO reviews (document_id, interval_months, next_due, created_by) "
                                "VALUES (:d, :m, :due, :u)"),
                           {"d": row.id, "m": rule["interval_months"], "due": due, "u": rule["created_by"]})
        if responsible is not None and row.responsible_id is None:
            await conn.execute(text("UPDATE documents SET responsible_id = :r WHERE id = :d"), {"r": responsible, "d": row.id})
        users = set((await conn.execute(text(
            "INSERT INTO review_reviewers (document_id, user_id) SELECT :d, x.user_id FROM folder_review_users x "
            "JOIN users u ON u.id = x.user_id AND u.active WHERE x.folder_id = :f AND x.user_id IS DISTINCT FROM :r "
            "RETURNING user_id"), {"d": row.id, "f": rule["folder_id"], "r": responsible})).scalars())
        for group_id in (await conn.execute(text(
                "INSERT INTO review_groups (document_id, group_id) SELECT :d, group_id FROM folder_review_groups "
                "WHERE folder_id = :f RETURNING group_id"), {"d": row.id, "f": rule["folder_id"]})).scalars():
            users.update(await member_ids(conn, group_id))
        if responsible is not None:
            lead.setdefault((rule["folder_id"], responsible), []).append((row, due))
        for user_id in users - {responsible}:
            checking.setdefault((rule["folder_id"], user_id), []).append((row, due))
        done += 1
    names = {rule["folder_id"]: (rule["name"], rule["interval_months"]) for rule in rules.values() if rule}
    for found, leading in ((lead, True), (checking, False)):
        for (rule_id, user_id), items in sorted(found.items()):
            if user_id == actor_id:
                continue
            folder_name, months = names[rule_id]
            body = f"Turnus: alle {months} Monate. Regel des Ordners „{folder_name}“."
            row, due = items[0]
            count = f"{len(items)} Dokumente"
            if len(items) > 1:
                title = (f"Sie sind verantwortlich für die Überprüfung im Ordner „{folder_name}“ ({count})" if leading
                         else f"Sie prüfen im Ordner „{folder_name}“ mit ({count})")
                await add_notification(conn, user_id, "review_assigned", title, body, LINK)
            else:
                title = (f"Sie sind verantwortlich für die Überprüfung von „{row.filename}“" if leading
                         else f"Sie prüfen „{row.filename}“ mit")
                await add_notification(conn, user_id, "review_assigned", title,
                                       f"Nächster Termin: {german_date(due)}. {body}", detail_link(row.id))
    return done


@dataclass(frozen=True)
class Part:
    """Was eine Person mit der Überprüfung eines Dokuments zu tun hat."""

    filename: str
    folder_id: int
    responsible_id: int | None  # die verantwortliche Person des Dokuments
    responsible: bool  # diese Person ist es
    reviewer: bool  # als Person eingetragen oder Mitglied einer prüfenden Gruppe

    @property
    def involved(self) -> bool:
        return self.responsible or self.reviewer


_MINE = ("(EXISTS (SELECT 1 FROM review_reviewers x WHERE x.document_id = r.document_id AND x.user_id = :uid) "
         "OR EXISTS (SELECT 1 FROM review_groups rg JOIN user_groups g ON g.id = rg.group_id JOIN users u ON u.id = :uid "
         f"WHERE rg.document_id = r.document_id AND {MEMBER}))")


async def part(conn: AsyncConnection, document_id: int, user: User) -> Part | None:
    """Die Rolle dieser Person an der Überprüfung des Dokuments; None, wenn keine eingerichtet ist."""
    row = (await conn.execute(text(
        "SELECT d.filename, d.folder_id, d.responsible_id, "
        f"{_MINE} AS reviewer FROM reviews r JOIN documents d ON d.id = r.document_id WHERE r.document_id = :d"),
        {"d": document_id, "uid": user.id})).one_or_none()
    if row is None:
        return None
    return Part(row.filename, row.folder_id, row.responsible_id, row.responsible_id == user.id, bool(row.reviewer))


async def report(conn: AsyncConnection, *, document_id: int, user: User, result: str, note: str,
                 tell: bool = True) -> None:
    """Rückmeldung eines Prüfenden: als eingetragene Person und für jede prüfende Gruppe, der er angehört (eine
    Rückmeldung gilt für die ganze Gruppe; ändern kann sie, wer sie gegeben hat). Bis die Überprüfung erledigt ist,
    lässt sich die eigene Rückmeldung ändern. Die verantwortliche Person erfährt es (tell)."""
    review = await _review(conn, document_id)
    if result not in RESULTS:
        raise ReviewError("Diese Rückmeldung gibt es nicht.")
    note = note.strip()[:2000]
    if result == "vorschlag" and not note:
        raise ReviewError("Bitte beschreiben Sie, was sich ändern soll.")
    values = {"n": note, "r": result, "d": document_id, "u": user.id}
    done = (await conn.execute(text(
        "UPDATE review_reviewers SET checked_at = now(), note = :n, result = :r WHERE document_id = :d AND user_id = :u"),
        values)).rowcount
    done += (await conn.execute(text(
        "UPDATE review_groups rg SET checked_at = now(), checked_by = :u, note = :n, result = :r "
        "FROM user_groups g, users u WHERE rg.document_id = :d AND (rg.checked_at IS NULL OR rg.checked_by = :u) "
        f"AND g.id = rg.group_id AND u.id = :u AND {MEMBER}"), values)).rowcount
    if not done:
        raise NotAllowed
    if tell and review.responsible_id and review.responsible_id != user.id:
        title = (f"{user.display_name} schlägt Änderungen an „{review.filename}“ vor" if result == "vorschlag"
                 else f"{user.display_name}: keine Änderungen an „{review.filename}“")
        await add_notification(conn, review.responsible_id, "review_checked", title, note, detail_link(document_id))


async def draft_uploaded(conn: AsyncConnection, *, document_id: int, user: User, version: int, note: str) -> None:
    """Jemand hat zur Überprüfung einen Entwurf hochgeladen: Für Prüfende ist das ihre Rückmeldung. Wer freigeben
    darf (die verantwortliche Person), erfährt, dass eine Fassung wartet; die anderen
    Prüfenden erfahren, dass es einen neuen Stand gibt, auf dem sie weiterarbeiten."""
    mine = await part(conn, document_id, user)
    if mine is None:
        raise ReviewError(NO_REVIEW)
    if mine.reviewer:
        if not note.strip():  # ohne neue Angabe bleibt stehen, was die Person schon geschrieben hat
            note = (await conn.execute(text("SELECT note FROM review_reviewers WHERE document_id = :d AND user_id = :u"),
                                       {"d": document_id, "u": user.id})).scalar_one_or_none() or ""
        try:
            await report(conn, document_id=document_id, user=user, result="entwurf", note=note, tell=False)
        except NotAllowed:  # für die Gruppe hat schon ein anderes Mitglied gemeldet
            pass
    link, data = detail_link(document_id), {"dokument": mine.filename}
    told = {user.id}
    if mine.responsible_id is not None and mine.responsible_id not in told:
        told.add(mine.responsible_id)
        await add_notification(
            conn, mine.responsible_id, "dokument_entwurf", f"Neue Fassung wartet auf Freigabe: „{mine.filename}“",
            f"{user.display_name} hat zur Überprüfung Fassung {version} als Entwurf hochgeladen. Veröffentlicht bleibt "
            "die bisherige Fassung, bis Sie den Entwurf freigeben oder verwerfen.", link, data=data)
    others = list((await conn.execute(text(
        "SELECT x.user_id FROM review_reviewers x JOIN users u ON u.id = x.user_id WHERE x.document_id = :d "
        "AND u.active ORDER BY x.user_id"), {"d": document_id})).scalars())
    others += list((await conn.execute(text(
        "SELECT DISTINCT u.id FROM review_groups rg JOIN user_groups g ON g.id = rg.group_id, users u "
        f"WHERE rg.document_id = :d AND u.active AND {MEMBER} ORDER BY u.id"), {"d": document_id})).scalars())
    for user_id in others:
        if user_id in told:
            continue
        told.add(user_id)
        await add_notification(
            conn, user_id, DRAFT_KIND, f"Neuer Entwurf zu „{mine.filename}“",
            f"{user.display_name} hat Fassung {version} als Entwurf hochgeladen. Bitte arbeiten Sie auf diesem Stand "
            "weiter.", link, data=data)


async def pick_choices(conn: AsyncConnection) -> list[dict]:
    """Auswahl für „Prüfende“: Gruppen zuerst, dann Personen. Schlüssel g<Nummer> bzw. u<Nummer>."""
    groups = (await conn.execute(text("SELECT id, name FROM user_groups ORDER BY lower(name)"))).mappings().all()
    people = (await conn.execute(text(
        "SELECT id, display_name, email FROM users WHERE active ORDER BY lower(plain_name)"))).mappings().all()
    return ([{"k": f"g{g['id']}", "name": f"Gruppe {g['name']}", "sub": ""} for g in groups]
            + [{"k": f"u{p['id']}", "name": p["display_name"], "sub": p["email"] or ""} for p in people])


async def list_reviews(conn: AsyncConnection, *, user: User, only_mine: bool, document_id: int | None = None) -> list:
    """Überprüfungen nach Termin. Wer nicht mindestens Redakteur ist, sieht nur die eigenen: die, für die er
    verantwortlich ist, und die, bei denen er als Prüfer eingetragen ist. Aus Ordnern, die die Person nicht sehen
    darf (files.closed_folders), erscheinen nur die eigenen. document_id: nur diese eine."""
    mine = only_mine or not user.can("docs.responsible")
    own = ("(d.responsible_id = :uid OR EXISTS (SELECT 1 FROM review_reviewers x "
           "WHERE x.document_id = r.document_id AND x.user_id = :uid) OR EXISTS (SELECT 1 FROM review_groups rg "
           "JOIN user_groups g ON g.id = rg.group_id JOIN users u ON u.id = :uid "
           f"WHERE rg.document_id = r.document_id AND {MEMBER}))")
    closed = await files.closed_folders(conn, user)
    result = await conn.execute(
        text(
            "SELECT r.document_id, r.interval_months, r.next_due, d.responsible_id, d.filename, d.ext, d.folder_id, "
            "d.version, "
            "u.display_name AS responsible, u.active AS responsible_active, "
            "l.reviewed_at AS last_reviewed_at, lu.display_name AS last_reviewed_by, l.note AS last_note, "
            "coalesce((SELECT json_agg(json_build_object('id', x.user_id, 'name', xu.display_name, 'checked', "
            "x.checked_at IS NOT NULL, 'note', x.note, 'result', x.result, 'at', x.checked_at) "
            "ORDER BY lower(xu.plain_name)) FROM review_reviewers x "
            "JOIN users xu ON xu.id = x.user_id WHERE x.document_id = r.document_id), '[]') AS reviewers, "
            "coalesce((SELECT json_agg(json_build_object('id', rg.group_id, 'name', g.name, 'checked', "
            "rg.checked_at IS NOT NULL, 'note', rg.note, 'result', rg.result, 'at', rg.checked_at, "
            "'by', cu.display_name, 'by_id', rg.checked_by, 'member', "
            f"EXISTS (SELECT 1 FROM users u WHERE u.id = :uid AND {MEMBER})) ORDER BY lower(g.name)) "
            "FROM review_groups rg JOIN user_groups g ON g.id = rg.group_id LEFT JOIN users cu ON cu.id = rg.checked_by "
            "WHERE rg.document_id = r.document_id), '[]') AS review_groups "
            "FROM reviews r JOIN documents d ON d.id = r.document_id "
            "LEFT JOIN users u ON u.id = d.responsible_id "
            "LEFT JOIN LATERAL (SELECT reviewed_at, reviewed_by, note FROM review_log WHERE document_id = r.document_id "
            "                   ORDER BY reviewed_at DESC, id DESC LIMIT 1) l ON true "
            "LEFT JOIN users lu ON lu.id = l.reviewed_by "
            f"WHERE (NOT :mine OR {own}) AND (NOT (d.folder_id = ANY(:closed)) OR {own}) "
            "AND (CAST(:doc AS bigint) IS NULL OR r.document_id = CAST(:doc AS bigint)) "
            "ORDER BY r.next_due, lower(d.filename)"
        ),
        {"mine": mine, "uid": user.id, "closed": list(closed), "doc": document_id},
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
            "RETURNING d.responsible_id, r.next_due, d.filename, r.document_id, d.folder_id"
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
            "RETURNING d.responsible_id, r.next_due, d.filename, r.document_id, d.folder_id"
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
