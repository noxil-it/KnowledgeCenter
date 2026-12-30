"""Wer einen Antrag genehmigt oder umsetzt (C-59, C-232, C-259, C-262).

Ein Antrag durchläuft die Schritte seines Antragsformulars (app/flows.py). Bei wem er an einem Schritt liegt, legen
die Einträge „Zuständig“ des Schritts fest (form_step_parties, beliebig viele je Schritt, auch gemischt); jeder
Eintrag ist einer von diesen (who):

- „fuehrungskraft“: die nächste vorgesetzte Person, die genehmigen darf – unabhängig von der Gesellschaft. Wer
  genehmigen darf, steht im Organigramm an der Person (org_people.can_approve). Vorgesetzte einer Person, vom
  Nächsten zum Entferntesten:
  1. ihre Vorgesetzten laut Verzeichnis (manager_key), Stufe um Stufe;
  2. die Leitungen ihrer Abteilung und der Abteilungen darüber;
  3. die Geschäftsführung der Gesellschaft ihrer Abteilung.
  Genommen wird die erste Person daraus, die genehmigen darf und ein aktives Konto hat (dieselbe E-Mail-Adresse).
- „position“: wer in der Gesellschaft der antragstellenden Person die genannte Stelle hat (who_value, etwa
  „Geschäftsführung“): die Leitung der Gesellschaft mit diesem Titel und Personen mit dieser Stelle. Ein Antrag aus
  Gesellschaft A geht nie an die Stelle in Gesellschaft B.
- „person“: die am Eintrag je Gesellschaft eingetragenen Konten (form_approvers); ohne Eintrag für die eigene
  Gesellschaft die unter „alle übrigen“.
- „gruppe“: alle Konten der genannten Gruppe (who_value): eine Gruppe der Anwendung oder eine, die die Anmeldung aus
  dem Verzeichnis mitbringt.
- „eintrag“: wer an der gewählten Position als zuständig steht (Frageart „Auswahl mit Zuständigen“); das löst
  app/flows.py auf.

Ob eine Zustimmung genügt oder alle zustimmen müssen, sagt der Schritt (form_steps.need). Findet sich niemand,
entscheidet, wem das Formular gehört – nur dann (B-79). Den eigenen Antrag genehmigt niemand selbst; umsetzen darf
ihn auch, wer ihn gestellt hat.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import audience

KINDS = (("fuehrungskraft", "Führungskraft"), ("position", "Stelle im Organigramm"), ("person", "Bestimmte Person"),
         ("gruppe", "Gruppe"), ("eintrag", "Zuständige aus der Auswahl"))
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
        "SELECT id, source, external_key, manager_key, unit_id, lower(email) AS email, can_approve, name, "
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


async def about(conn: AsyncConnection, user_id: int) -> dict:
    """Was Bedingungen im Ablauf über die antragstellende Person wissen können (C-283): funktion (ihre Stelle),
    vorgesetzte (die Namen aller Vorgesetzten, von der nächsten an, wie superiors() sie nennt) und firma (ihre
    Gesellschaft: die aus dem Organigramm, sonst die Angabe aus dem Verzeichnis). Steht die Person nicht im
    Organigramm, kommen Stelle und Firma aus der Telefonliste; Vorgesetzte kennt dann niemand."""
    email = (await conn.execute(text("SELECT CASE WHEN email_self THEN NULL ELSE lower(email) END FROM users WHERE id = :u"),
                                {"u": user_id})).scalar_one_or_none()
    if not email:
        return {"funktion": "", "vorgesetzte": [], "firma": ""}
    people, units, leads = await structure(conn)
    me = next((p for p in people.values() if p["email"] == email), None)
    if me is None:
        listed = (await conn.execute(text(
            "SELECT btrim(title) AS title, btrim(company) AS company FROM phone_entries WHERE lower(email) = :e "
            "ORDER BY id LIMIT 1"), {"e": email})).one_or_none()
        return {"funktion": listed.title if listed else "", "vorgesetzte": [], "firma": listed.company if listed else ""}
    companies = (await conn.execute(text("SELECT id, lower(btrim(name)) AS name, lower(domains) AS domains, "
                                         "btrim(name) AS shown FROM org_companies WHERE NOT hidden"))).all()
    company = company_of(me, units, companies, leads)
    return {"funktion": me["title"], "firma": next((c.shown for c in companies if c.id == company), me["company"]),
            "vorgesetzte": list(dict.fromkeys(people[s]["name"] for s in superiors(me["id"], people, units, leads)))}


async def about_choices(conn: AsyncConnection) -> dict:
    """Was der Baukasten dazu vorschlägt: bekannte Stellen, Personen mit Leitung, Gesellschaften und Firmen."""
    bosses = (await conn.execute(text(
        "SELECT DISTINCT p.name FROM org_people p WHERE NOT p.hidden AND NOT p.vacant AND (p.can_approve "
        "OR EXISTS (SELECT 1 FROM org_units u WHERE u.lead_id = p.id) "
        "OR EXISTS (SELECT 1 FROM org_company_leads l WHERE l.person_id = p.id) "
        "OR EXISTS (SELECT 1 FROM org_people m WHERE m.source = p.source AND m.manager_key = p.external_key)) "
        "ORDER BY 1"))).scalars().all()
    firms = (await conn.execute(text(
        "SELECT btrim(name) FROM org_companies WHERE NOT hidden AND NOT is_group UNION "
        "SELECT btrim(company) FROM org_people WHERE btrim(company) <> '' AND NOT hidden UNION "
        "SELECT btrim(company) FROM phone_entries WHERE btrim(company) <> '' ORDER BY 1"))).scalars().all()
    titles = (await conn.execute(text(
        "SELECT btrim(title) FROM org_people WHERE btrim(title) <> '' AND NOT hidden UNION "
        "SELECT btrim(title) FROM org_company_leads WHERE btrim(title) <> '' UNION "
        "SELECT btrim(title) FROM phone_entries WHERE btrim(title) <> '' ORDER BY 1"))).scalars().all()
    return {"funktion": list(titles)[:500], "vorgesetzte": list(bosses)[:500], "firma": list(firms)[:500]}


async def positions(conn: AsyncConnection) -> list[str]:
    """Stellen, die das Organigramm kennt (zum Vorschlagen im Antragsformular)."""
    return list((await conn.execute(text(
        "SELECT DISTINCT btrim(title) AS t FROM org_company_leads WHERE btrim(title) <> '' UNION "
        "SELECT DISTINCT btrim(title) FROM org_people WHERE btrim(title) <> '' AND NOT hidden ORDER BY 1"))).scalars())


async def approvers_for(conn: AsyncConnection, step, user_id: int, *, include_self: bool = False) -> list[int]:
    """Konten, die ein Eintrag „Zuständig“ eines Schritts (form_step_parties) für den Antrag dieser Person meint;
    leer, wenn sich niemand findet. include_self: Die antragstellende Person zählt mit (Umsetzung), sonst nie
    (Genehmigung)."""
    kind = step["who"]
    skip = None if include_self else user_id
    if kind == "eintrag":
        return []
    if kind == "fuehrungskraft":
        approver = await approver_for(conn, user_id)
        return [approver] if approver else []
    if kind == "gruppe":
        wanted = " ".join(step["who_value"].lower().split())
        if not wanted:
            return []
        return [u for u in (await conn.execute(text(
            f"SELECT prof.id FROM ({audience.PROFILES}) prof WHERE prof.human AND :g = ANY(prof.groups) "
            "ORDER BY prof.id"), {"g": wanted})).scalars() if u != skip]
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
            "WHERE a.party_id = :s ORDER BY u.id"), {"s": step["id"]})).all()
        chosen = [r.user_id for r in rows if company and r.company_id == company] \
            or [r.user_id for r in rows if r.company_id is None]
        return [u for u in chosen if u != skip]
    wanted = " ".join(step["who_value"].lower().split())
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
    return [u for u in (await conn.execute(text(
        "SELECT id FROM users WHERE active AND NOT email_self AND lower(email) = ANY(:m) ORDER BY id"),
        {"m": mails})).scalars() if u != skip]
