"""Genehmigung von Anträgen: Ein Antrag geht nach dem Absenden an die Person, die ihn genehmigt (C-59, C-232).

Wer das ist, legt das Antragsformular fest (forms.approver_kind):

- „fuehrungskraft“: die nächste vorgesetzte Person, die genehmigen darf – unabhängig von der Gesellschaft. Wer
  genehmigen darf, steht im Organigramm an der Person (org_people.can_approve). Vorgesetzte einer Person, vom
  Nächsten zum Entferntesten:
  1. ihre Vorgesetzten laut Verzeichnis (manager_key), Stufe um Stufe;
  2. die Leitungen ihrer Abteilung und der Abteilungen darüber;
  3. die Geschäftsführung der Gesellschaft ihrer Abteilung.
  Genommen wird die erste Person daraus, die genehmigen darf und ein aktives Konto hat (dieselbe E-Mail-Adresse).
- „position“: wer in der Gesellschaft der antragstellenden Person die genannte Stelle hat (forms.approver_position,
  etwa „Geschäftsführung“): die Leitung der Gesellschaft mit diesem Titel und Personen mit dieser Stelle. Ein
  Antrag aus Gesellschaft A geht nie an die Stelle in Gesellschaft B. Haben mehrere die Stelle, genügt eine.
- „person“: die im Formular je Gesellschaft eingetragenen Konten (form_approvers); ohne Eintrag für die eigene
  Gesellschaft die unter „alle übrigen“.

Findet sich niemand, entscheidet, wem das Formular gehört – nur dann (B-79). Den eigenen Antrag entscheidet niemand selbst.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.auth.service import User
from app.notify import add_notification

STATES = {"offen": "offen", "genehmigt": "genehmigt", "abgelehnt": "abgelehnt"}
KINDS = (("fuehrungskraft", "Führungskraft"), ("position", "Stelle im Organigramm"), ("person", "Bestimmte Person"))
KIND_KEYS = {key for key, _label in KINDS}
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
        "SELECT id, source, external_key, manager_key, unit_id, lower(email) AS email, can_approve, "
        "lower(btrim(title)) AS title, lower(btrim(company)) AS company FROM org_people "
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


def company_of(person: dict, units: dict[int, dict], companies: list, leads: dict[int, list[int]]) -> int | None:
    """Gesellschaft einer Person: die ihrer Abteilung (oder einer darüber), sonst die, die sie leitet, sonst die
    mit dem Namen aus dem Verzeichnis, sonst die, der die Domain ihrer E-Mail-Adresse zugeordnet ist."""
    unit = units.get(person["unit_id"])
    for _ in range(MAX_LEVELS):
        if unit is None:
            break
        if unit["company_id"]:
            return unit["company_id"]
        unit = units.get(unit["parent_id"])
    for led, persons in leads.items():
        if person["id"] in persons:
            return led
    domain = (person["email"] or "").rpartition("@")[2]
    for company in companies:
        if person["company"] and company.name == person["company"]:
            return company.id
    for company in companies:
        if domain and domain in {d.strip().lstrip("@") for d in company.domains.replace(";", ",").replace(" ", ",").split(",")}:
            return company.id
    return None


async def positions(conn: AsyncConnection) -> list[str]:
    """Stellen, die das Organigramm kennt (zum Vorschlagen im Antragsformular)."""
    return list((await conn.execute(text(
        "SELECT DISTINCT btrim(title) AS t FROM org_company_leads WHERE btrim(title) <> '' UNION "
        "SELECT DISTINCT btrim(title) FROM org_people WHERE btrim(title) <> '' AND NOT hidden ORDER BY 1"))).scalars())


async def approvers_for(conn: AsyncConnection, form, user_id: int) -> list[int]:
    """Konten, bei denen ein Antrag dieser Person mit diesem Formular liegt; leer, wenn sich niemand findet."""
    kind = form["approver_kind"]
    if kind == "fuehrungskraft":
        approver = await approver_for(conn, user_id)
        return [approver] if approver else []
    people, units, leads = await structure(conn)
    companies = (await conn.execute(text("SELECT id, lower(btrim(name)) AS name, lower(domains) AS domains "
                                         "FROM org_companies WHERE NOT hidden"))).all()
    email = (await conn.execute(text("SELECT CASE WHEN email_self THEN NULL ELSE lower(email) END FROM users WHERE id = :u"),
                                {"u": user_id})).scalar_one_or_none()
    me = next((p for p in people.values() if email and p["email"] == email), None)
    company = company_of(me, units, companies, leads) if me else None
    if kind == "person":
        rows = (await conn.execute(text(
            "SELECT a.company_id, a.user_id FROM form_approvers a JOIN users u ON u.id = a.user_id AND u.active "
            "WHERE a.form_id = :f ORDER BY u.id"), {"f": form["id"]})).all()
        chosen = [r.user_id for r in rows if company and r.company_id == company] \
            or [r.user_id for r in rows if r.company_id is None]
        return [u for u in chosen if u != user_id]
    wanted = " ".join(form["approver_position"].lower().split())
    if not wanted or (companies and company is None):
        return []  # ohne Gesellschaft ließe sich nicht sagen, wessen Stelle gemeint ist
    holders = {r.person_id for r in await conn.execute(text(
        "SELECT person_id FROM org_company_leads WHERE lower(btrim(title)) = :t "
        "AND (CAST(:c AS bigint) IS NULL OR company_id = CAST(:c AS bigint))"),
        {"t": wanted, "c": company})}
    holders |= {p["id"] for p in people.values() if p["title"] == wanted
                and (company is None or company_of(p, units, companies, leads) == company)}
    mails = sorted({people[h]["email"] for h in holders if h in people and people[h]["email"]})
    if not mails:
        return []
    return list((await conn.execute(text(
        "SELECT id FROM users WHERE active AND NOT email_self AND lower(email) = ANY(:m) AND id <> :u ORDER BY id"),
        {"m": mails, "u": user_id})).scalars())


async def submitted(conn: AsyncConnection, form, response_id: int, user: User) -> str:
    """Nach dem Absenden eines Antrags: Genehmigung anfordern. Liefert, bei wem er liegt (Namen)."""
    approvers = await approvers_for(conn, form, user.id)
    await conn.execute(text("UPDATE form_responses SET approval = 'offen', approver_id = :a WHERE id = :r"),
                       {"a": approvers[0] if approvers else None, "r": response_id})
    for approver in approvers:
        await conn.execute(text("INSERT INTO form_response_approvers (response_id, user_id) VALUES (:r, :u)"),
                           {"r": response_id, "u": approver})
    targets = approvers or ([form["owner_id"]] if form["owner_id"] and form["owner_id"] != user.id else [])
    for target in targets:
        await add_notification(conn, target, "antrag_neu", f"Antrag zu genehmigen: {form['title']}",
                               f"Von {user.display_name}.", f"/formulare/antrag/{response_id}")
    if not targets:
        return "der Verwaltung"
    names = (await conn.execute(text("SELECT display_name FROM users WHERE id = ANY(:u) ORDER BY lower(plain_name)"),
                                {"u": targets})).scalars().all()
    return " oder ".join(names)


_ROW = ("SELECT r.id, r.form_id, r.user_id, r.created_at, r.approval, r.approver_id, r.decided_at, r.decision_note, "
        "f.title, f.owner_id, u.display_name AS requester, d.display_name AS decider, "
        "(SELECT string_agg(x.display_name, ', ' ORDER BY lower(x.plain_name)) FROM form_response_approvers ra "
        "JOIN users x ON x.id = ra.user_id WHERE ra.response_id = r.id) AS approver, "
        "(SELECT array_agg(ra.user_id) FROM form_response_approvers ra WHERE ra.response_id = r.id) AS approver_ids "
        "FROM form_responses r JOIN forms f ON f.id = r.form_id LEFT JOIN users u ON u.id = r.user_id "
        "LEFT JOIN users d ON d.id = r.decided_by "
        "WHERE r.approval IS NOT NULL")


def may_decide(row, user: User) -> bool:
    """Entscheiden dürfen: bei wem der Antrag liegt, und Administratoren. Wem das Formular gehört, entscheidet nur,
    wenn der Antrag bei niemandem liegt (B-79): Sonst genehmigte, wer ein Antragsformular anlegt, an der
    Führungskraft oder der Geschäftsführung vorbei. Nie den eigenen."""
    if row["user_id"] == user.id:
        return False
    assigned = row["approver_ids"] or ()
    return user.has("admin") or user.id in assigned or (not assigned and user.id == row["owner_id"])


def may_see(row, user: User) -> bool:
    """Sehen: wer ihn gestellt hat, wer entscheidet, und wem das Formular gehört (liest die Antworten ohnehin in
    den Ergebnissen)."""
    return user.id in (row["user_id"], row["owner_id"]) or may_decide(row, user)


async def get(conn: AsyncConnection, response_id: int) -> dict | None:
    row = (await conn.execute(text(_ROW + " AND r.id = :r"), {"r": response_id})).mappings().one_or_none()
    return dict(row) if row else None


async def pending_for(conn: AsyncConnection, user: User) -> list[dict]:
    """Offene Anträge, die diese Person entscheiden soll: ihr zugewiesene und, ohne Zuweisung, die ihrer Formulare
    (Administratoren: alle ohne Zuweisung)."""
    rows = (await conn.execute(text(
        _ROW + " AND r.approval = 'offen' AND r.user_id IS DISTINCT FROM :u AND (EXISTS (SELECT 1 FROM "
        "form_response_approvers ra WHERE ra.response_id = r.id AND ra.user_id = :u) OR (NOT EXISTS (SELECT 1 FROM "
        "form_response_approvers ra WHERE ra.response_id = r.id) AND (f.owner_id = :u OR :admin))) ORDER BY r.id"),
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
    changed = (await conn.execute(text(
        "UPDATE form_responses SET approval = :s, decided_by = :u, decided_at = now(), "
        "decision_note = :n WHERE id = :r AND approval = 'offen'"),
        {"s": state, "u": user.id, "n": note.strip()[:500], "r": response_id})).rowcount
    if not changed:
        # zwei entscheiden zur selben Zeit: Die zweite Entscheidung wartet an dieser Zeile, ändert nichts mehr – und
        # meldete der antragstellenden Person trotzdem ihr Ergebnis, womöglich das Gegenteil (B-76)
        return None
    if row["user_id"]:
        await add_notification(conn, row["user_id"], "antrag_entschieden", f"Antrag {state}: {row['title']}",
                               (f"Von {user.display_name}. " + note.strip()[:300]).strip(),
                               f"/formulare/antrag/{response_id}")
    return {**row, "approval": state}
