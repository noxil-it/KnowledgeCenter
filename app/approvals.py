"""Genehmigung von Anträgen: Ein Formular mit „Genehmigung“ geht nach dem Absenden an die nächste vorgesetzte
Person, die genehmigen darf (C-59).

Wer genehmigen darf, steht im Organigramm an der Person (org_people.can_approve). Vorgesetzte einer Person, vom
Nächsten zum Entferntesten:

1. ihre Vorgesetzten laut Verzeichnis (manager_key), Stufe um Stufe;
2. die Leitungen ihrer Abteilung und der Abteilungen darüber;
3. die Geschäftsführung der Gesellschaft ihrer Abteilung.

Genommen wird die erste Person daraus, die genehmigen darf und ein aktives Konto hat (dieselbe E-Mail-Adresse).
Gibt es keine, entscheidet, wem das Formular gehört. Den eigenen Antrag entscheidet niemand selbst.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.auth.service import User
from app.notify import add_notification

STATES = {"offen": "offen", "genehmigt": "genehmigt", "abgelehnt": "abgelehnt"}
MAX_LEVELS = 12


def person_keys(people: dict[int, dict]) -> dict[tuple, int]:
    return {(p["source"], p["external_key"]): p["id"] for p in people.values() if p["external_key"]}


def superiors(person_id: int, people: dict[int, dict], units: dict[int, dict], leads: dict[int, list[int]],
              by_key: dict[tuple, int] | None = None) -> list[int]:
    """Vorgesetzte einer Person in der Reihenfolge der Nähe (ohne sie selbst, jede nur einmal). `by_key` (aus
    person_keys) lässt sich mitgeben, wenn viele Personen nacheinander gefragt werden."""
    by_key = person_keys(people) if by_key is None else by_key
    found: list[int] = []

    def add(candidate: int | None) -> None:
        if candidate and candidate != person_id and candidate in people and candidate not in found:
            found.append(candidate)

    current = people[person_id]
    for _ in range(MAX_LEVELS):  # Vorgesetzte laut Verzeichnis
        boss = by_key.get((current["source"], current["manager_key"])) if current["manager_key"] else None
        if not boss or boss in found or boss == person_id:
            break
        add(boss)
        current = people[boss]
    unit = units.get(people[person_id]["unit_id"])
    company = None
    for _ in range(MAX_LEVELS):  # Leitungen der Abteilungen nach oben
        if unit is None:
            break
        add(unit["lead_id"])
        company = company or unit["company_id"]
        unit = units.get(unit["parent_id"])
    for lead in leads.get(company, []):
        add(lead)
    return found


async def structure(conn: AsyncConnection) -> tuple[dict[int, dict], dict[int, dict], dict[int, list[int]]]:
    """Was superiors() braucht: Personen (E-Mail klein geschrieben), Abteilungen, Geschäftsführung je Gesellschaft."""
    people = {r["id"]: dict(r) for r in (await conn.execute(text(
        "SELECT id, source, external_key, manager_key, unit_id, lower(email) AS email, can_approve FROM org_people "
        "WHERE NOT hidden AND NOT vacant"))).mappings()}
    units = {r["id"]: dict(r) for r in (await conn.execute(text(
        "SELECT id, parent_id, lead_id, company_id FROM org_units WHERE NOT hidden"))).mappings()}
    leads: dict[int, list[int]] = {}
    for row in await conn.execute(text("SELECT company_id, person_id FROM org_company_leads ORDER BY id")):
        leads.setdefault(row.company_id, []).append(row.person_id)
    return people, units, leads


async def approver_for(conn: AsyncConnection, user_id: int) -> int | None:
    """Konto der vorgesetzten Person mit Genehmigungsrecht für dieses Konto; None, wenn es keine gibt."""
    email = (await conn.execute(text("SELECT CASE WHEN email_self THEN NULL ELSE lower(email) END FROM users WHERE id = :u"), {"u": user_id})).scalar_one_or_none()
    if not email:
        return None
    people, units, leads = await structure(conn)
    me = next((p["id"] for p in people.values() if p["email"] == email), None)
    if me is None:
        return None
    accounts = {r.email: r.id for r in await conn.execute(text(
        "SELECT lower(email) AS email, id FROM users WHERE active AND email IS NOT NULL AND email <> '' "
        "AND NOT email_self"))}
    for candidate in superiors(me, people, units, leads):
        person = people[candidate]
        account = accounts.get(person["email"]) if person["email"] else None
        if person["can_approve"] and account and account != user_id:
            return account
    return None


async def submitted(conn: AsyncConnection, form, response_id: int, user: User) -> str:
    """Nach dem Absenden eines Antrags: Genehmigung anfordern. Liefert, bei wem er liegt (Name)."""
    approver = await approver_for(conn, user.id)
    target = approver or (form["owner_id"] if form["owner_id"] != user.id else None)
    await conn.execute(text("UPDATE form_responses SET approval = 'offen', approver_id = :a WHERE id = :r"),
                       {"a": approver, "r": response_id})
    if target:
        await add_notification(conn, target, "antrag_neu", f"Antrag zu genehmigen: {form['title']}",
                               f"Von {user.display_name}.", f"/formulare/antrag/{response_id}")
        return (await conn.execute(text("SELECT display_name FROM users WHERE id = :u"), {"u": target})).scalar_one()
    return "der Verwaltung"


_ROW = ("SELECT r.id, r.form_id, r.user_id, r.created_at, r.approval, r.approver_id, r.decided_at, r.decision_note, "
        "f.title, f.owner_id, u.display_name AS requester, a.display_name AS approver, d.display_name AS decider "
        "FROM form_responses r JOIN forms f ON f.id = r.form_id LEFT JOIN users u ON u.id = r.user_id "
        "LEFT JOIN users a ON a.id = r.approver_id LEFT JOIN users d ON d.id = r.decided_by "
        "WHERE r.approval IS NOT NULL")


def may_decide(row, user: User) -> bool:
    """Entscheiden dürfen: bei wem der Antrag liegt, wem das Formular gehört, Administratoren. Nie den eigenen."""
    if row["user_id"] == user.id:
        return False
    return user.has("admin") or user.id in (row["approver_id"], row["owner_id"])


def may_see(row, user: User) -> bool:
    return row["user_id"] == user.id or may_decide(row, user)


async def get(conn: AsyncConnection, response_id: int) -> dict | None:
    row = (await conn.execute(text(_ROW + " AND r.id = :r"), {"r": response_id})).mappings().one_or_none()
    return dict(row) if row else None


async def pending_for(conn: AsyncConnection, user: User) -> list[dict]:
    """Offene Anträge, die diese Person entscheiden soll: ihr zugewiesene und, ohne Zuweisung, die ihrer Formulare
    (Administratoren: alle ohne Zuweisung)."""
    rows = (await conn.execute(text(
        _ROW + " AND r.approval = 'offen' AND r.user_id IS DISTINCT FROM :u AND (r.approver_id = :u "
        "OR (r.approver_id IS NULL AND (f.owner_id = :u OR :admin))) ORDER BY r.id"),
        {"u": user.id, "admin": user.has("admin")})).mappings().all()
    return [dict(r) for r in rows]


async def mine(conn: AsyncConnection, user_id: int, limit: int = 30) -> list[dict]:
    rows = (await conn.execute(text(_ROW + " AND r.user_id = :u ORDER BY r.id DESC LIMIT :l"),
                               {"u": user_id, "l": limit})).mappings().all()
    return [dict(r) for r in rows]


async def decide(conn: AsyncConnection, response_id: int, user: User, approve: bool, note: str) -> dict | None:
    """Genehmigen oder ablehnen und die antragstellende Person benachrichtigen. None: nicht erlaubt oder schon
    entschieden."""
    row = await get(conn, response_id)
    if row is None or row["approval"] != "offen" or not may_decide(row, user):
        return None
    state = "genehmigt" if approve else "abgelehnt"
    await conn.execute(text("UPDATE form_responses SET approval = :s, decided_by = :u, decided_at = now(), "
                            "decision_note = :n WHERE id = :r AND approval = 'offen'"),
                       {"s": state, "u": user.id, "n": note.strip()[:500], "r": response_id})
    if row["user_id"]:
        await add_notification(conn, row["user_id"], "antrag_entschieden", f"Antrag {state}: {row['title']}",
                               (f"Von {user.display_name}. " + note.strip()[:300]).strip(),
                               f"/formulare/antrag/{response_id}")
    return {**row, "approval": state}
