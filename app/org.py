"""Organigramm: Personen und Abteilungen aus Microsoft 365 oder Active Directory, von Hand ergänzt.

Aus dem Verzeichnis kommen je Person Name, Titel (Dr., Prof.; aus demselben Feld wie in der Telefonliste), Position,
Abteilung, Standort, E-Mail, Telefon und der Vorgesetzte. Angezeigt wird der Titel vor dem Namen (display_name).
Daraus entstehen die Abteilungen:

- Leitung einer Abteilung ist, wer in ihr arbeitet und dessen Vorgesetzter nicht in ihr arbeitet (bei mehreren:
  wer die meisten direkt unterstellten Personen hat).
- Oberabteilung ist die Abteilung des Vorgesetzten dieser Leitung.

Gesellschaft einer Abteilung ist die der meisten ihrer Personen. Die Gesellschaft einer Person ergibt sich aus der
Domain ihrer E-Mail-Adresse (ohne Postfach: ihres Anmeldenamens), wenn diese Domain bei einer Gesellschaft eingetragen
ist (org_companies.domains, von Hand gepflegt), sonst aus dem Verzeichnis (Microsoft 365: companyName, Active Directory: company).
Muttergesellschaft und Beteiligungsquote werden von Hand gepflegt.
Über mehreren Gesellschaften kann eine von Hand angelegte Gruppe stehen (org_companies.is_group); die Gesellschaften
darunter pflegt der Abgleich weiter, ihre Zuordnung zur Gruppe (parent_id) lässt er stehen.

Was von Hand festgelegt ist (Leitung, Oberabteilung, Gesellschaft) oder nur hier gepflegt wird (Stellvertretung, Standort,
Beschreibung, Zuständigkeiten, von Hand angelegte Abteilungen, Stellen und Positionen), lässt der Abgleich stehen.
Personen, die im Verzeichnis fehlen oder deaktiviert sind, entfernt er; eine Position, die so eine Person hatte, ist
danach unbesetzt.

Wer gar nicht ins Organigramm soll, lässt sich vom Abgleich ausnehmen (exclusions: nach Teilen von Anmeldename,
E-Mail-Adresse oder Name, oder alle Konten ohne Lizenz); so jemand wird behandelt, als fehlte er im Verzeichnis.

Einzelne Einträge aus dem Verzeichnis, die im Organigramm nicht erscheinen sollen (Sammelpostfächer, einzelne
Abteilungen), werden ausgeblendet (hidden): Der Abgleich pflegt den Eintrag weiter, damit er nicht neu entsteht, aber
eine ausgeblendete Person zählt nicht für Abteilungen und Leitungen, und ausgeblendete Abteilungen und Gesellschaften
zeigt das Organigramm nicht.
"""

import asyncio
import logging
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import photos, syncjobs, titles
from app.config import Settings
from app.m365 import GRAPH, M365Error, app_token
from app.phones import _graph_value, ldap_attributes, m365_attributes
from shared.ntacl import sid_text

log = logging.getLogger("kc.org")

SOURCES = (("", "aus"), ("m365", "Microsoft 365"), ("ldap", "Active Directory"))
LDAP_FILTER = "(&(objectCategory=person)(objectClass=user)(!(userAccountControl:1.2.840.113556.1.4.803:=2)))"
LDAP_ATTRIBUTES = ["displayName", "cn", "title", "department", "physicalDeliveryOfficeName", "l", "mail", "userPrincipalName",
                   "telephoneNumber", "manager", "company"]


@dataclass
class DirectoryPerson:
    key: str  # Objekt-ID (Microsoft 365) oder DN (Active Directory), klein geschrieben
    name: str
    title: str = ""
    department: str = ""
    location: str = ""
    email: str = ""
    phone: str = ""
    manager_key: str | None = None
    company: str = ""
    login: str = ""  # Anmeldename (userPrincipalName); seine Domain zählt, wenn es keine E-Mail-Adresse gibt
    licensed: bool = True  # Microsoft 365: hat eine Lizenz (Konten nur für die Administration haben meist keine)
    honorific: str = ""  # Titel wie Dr. oder Prof.
    sid: str = ""  # Microsoft 365: Kennung des Kontos im Active Directory, wenn es von dort abgeglichen wird


def display_name(alias: str) -> str:
    """SQL: Name der Person mit dem Titel davor (titles.sql)."""
    return titles.sql(alias)


# --- Aus dem Verzeichnis lesen ------------------------------------------------------------------------

async def fetch_m365(app) -> list[DirectoryPerson]:
    """Alle aktiven Mitglieder des Mandanten mit Vorgesetztem (Gäste nicht)."""
    headers = {"Authorization": f"Bearer {await app_token(app)}"}
    # der Titel steht in Microsoft 365 nur in einem eingetragenen Feld (Telefonliste › Felder aus dem Verzeichnis)
    honorific = m365_attributes(app.state.settings).get("honorific", "")
    extra = f",{honorific.split('.')[0]}" if honorific else ""
    url = (f"{GRAPH}/users?$select=id,displayName,jobTitle,department,officeLocation,mail,businessPhones,"
           f"accountEnabled,userType,companyName,userPrincipalName,assignedLicenses,onPremisesSecurityIdentifier{extra}"
           "&$expand=manager($select=id)&$top=999")
    people = []
    for _ in range(100):
        response = await app.state.http.get(url, headers=headers, timeout=20)
        if response.status_code == 403:
            raise M365Error("Microsoft verweigert das Lesen der Benutzer: unter Anbindungen › Microsoft 365 "
                            "„Schlüssel erneuern“ wählen, das trägt das Recht nach.")
        response.raise_for_status()
        data = response.json()
        for u in data.get("value", []):
            if u.get("accountEnabled") is False or u.get("userType") == "Guest":
                continue
            # nur dienstliche Nummern: Die Mobilnummer steht in der Telefonliste, und dort blendet man sie aus (B-48)
            phones = u.get("businessPhones") or []
            people.append(DirectoryPerson(
                u["id"].lower(), u.get("displayName") or u.get("mail") or u["id"], (u.get("jobTitle") or "").strip(),
                (u.get("department") or "").strip(), (u.get("officeLocation") or "").strip(), u.get("mail") or "",
                next((p for p in phones if p), ""), ((u.get("manager") or {}).get("id") or "").lower() or None,
                (u.get("companyName") or "").strip(), u.get("userPrincipalName") or "",
                licensed=u.get("assignedLicenses") != [],  # fehlt die Angabe, gilt das Konto als lizenziert
                honorific=_graph_value(u, honorific)[:64] if honorific else "",
                sid=sid_text(u.get("onPremisesSecurityIdentifier") or "") or ""))
        url = data.get("@odata.nextLink")
        if not url:
            break
    return people


def fetch_ldap(authenticator) -> list[DirectoryPerson]:
    """Alle aktiven Benutzer unter der Suchbasis, seitenweise. Blockiert (Netzwerk)."""
    s = authenticator.settings
    titles = ldap_attributes(s)["honorific"]  # wie in der Telefonliste, Vorgabe personalTitle
    conn = authenticator._connect(s.ldap_bind_dn, s.ldap_bind_password)
    people = []
    try:
        if not conn.bind():
            raise RuntimeError("Das Dienstkonto wurde vom Active Directory abgelehnt.")
        cookie = None
        for _ in range(1000):
            conn.search(s.ldap_base_dn, LDAP_FILTER, attributes=list(dict.fromkeys([*LDAP_ATTRIBUTES, *titles])),
                        paged_size=500, paged_cookie=cookie)
            for entry in conn.entries:
                a = entry.entry_attributes_as_dict

                def first(name: str, a: dict = a) -> str:
                    values = a.get(name) or []
                    return str(values[0]).strip() if values else ""

                people.append(DirectoryPerson(
                    entry.entry_dn.lower(), first("displayName") or first("cn"), first("title"), first("department"),
                    first("physicalDeliveryOfficeName") or first("l"), first("mail"), first("telephoneNumber"),
                    first("manager").lower() or None, first("company"), first("userPrincipalName"),
                    honorific=next((v for v in map(first, titles) if v), "")[:64]))
            controls = (conn.result or {}).get("controls") or {}
            cookie = ((controls.get("1.2.840.113556.1.4.319") or {}).get("value") or {}).get("cookie")
            if not cookie:
                break
    finally:
        conn.unbind()
    return people


def exclusions(settings, people: list[DirectoryPerson]) -> tuple[list[DirectoryPerson], int]:
    """Wer nicht ins Organigramm soll (Einstellungen unter Anbindungen › Organigramm): Benutzer, deren Anmeldename,
    E-Mail-Adresse oder Name einen der eingetragenen Teile enthält, und auf Wunsch alle Konten ohne Lizenz. Liefert die
    übrigen Personen und die Zahl der Ausgenommenen."""
    parts = [part for part in (x.strip().lower() for x in settings.org_exclude_users.split(",")) if part]
    kept = [p for p in people
            if not (settings.org_exclude_unlicensed and not p.licensed)
            and not any(part in f"{p.login} {p.email} {p.name}".lower() for part in parts)]
    return kept, len(people) - len(kept)


async def fetch(app) -> tuple[str, list[DirectoryPerson]]:
    """Alle Personen der gewählten Quelle, noch ohne die Ausnahmen (siehe exclusions)."""
    s = app.state.settings
    if s.org_source == "m365":
        return "m365", await fetch_m365(app)
    if s.org_source == "ldap":
        if not app.state.ldap.enabled:
            raise RuntimeError("Active Directory ist nicht eingerichtet (Anbindungen › Active Directory).")
        return "ldap", await asyncio.to_thread(fetch_ldap, app.state.ldap)
    raise RuntimeError("Für das Organigramm ist keine Quelle gewählt.")


# --- Abteilungen ableiten -----------------------------------------------------------------------------

def plan_units(people: list[DirectoryPerson], groups: dict[str, tuple[str, str]] | None = None) -> dict:
    """Abteilung -> (Leitung, Oberabteilung) aus Abteilung und Vorgesetzten. Mit `groups` (Person -> Abteilung
    samt Gesellschaft, siehe company_groups) zählt diese Zuordnung statt des bloßen Namens der Abteilung."""
    def group(p: DirectoryPerson):
        return groups.get(p.key) if groups is not None else p.department or None

    by_key = {p.key: p for p in people}
    reports = Counter(p.manager_key for p in people if p.manager_key)
    members: dict = defaultdict(list)
    for p in people:
        if group(p):
            members[group(p)].append(p)
    plan = {}
    for department, staff in members.items():
        heads = [p for p in staff if not (p.manager_key in by_key and group(by_key[p.manager_key]) == department)]
        candidates = heads or staff
        lead = sorted(candidates, key=lambda p: (-reports[p.key], p.name.lower()))[0]
        boss = by_key.get(lead.manager_key or "")
        parent = group(boss) if boss and group(boss) and group(boss) != department else None
        plan[department] = (lead.key, parent)
    return plan


def email_domain(email: str) -> str:
    return email.rpartition("@")[2].strip().lower() if "@" in email else ""


def company_groups(people: list[DirectoryPerson]) -> dict[str, tuple[str, str]]:
    """Person -> (Abteilung, Gesellschaft). Eine Abteilung des Verzeichnisses ist durch Namen und Gesellschaft
    bestimmt: Führen zwei Gesellschaften beide eine „IT“, sind das zwei Abteilungen. Wer keine Gesellschaft nennt,
    zählt zur häufigsten seiner Abteilung; nennt sie niemand, bleibt die Gesellschaft leer."""
    names: dict[str, Counter] = defaultdict(Counter)
    for p in people:
        if p.department and p.company:
            names[p.department][p.company] += 1
    most = {department: sorted(c.items(), key=lambda i: (-i[1], i[0].lower()))[0][0] for department, c in names.items()}
    return {p.key: (p.department, p.company or most.get(p.department, "")) for p in people if p.department}


async def store(conn: AsyncConnection, source: str, people: list[DirectoryPerson]) -> dict[str, int]:
    """Abgleich in die Datenbank schreiben (in der Transaktion des Aufrufers). Liefert Zahlen."""
    now = datetime.now(UTC)
    # von Hand eingeordnet, aber die Abteilung gibt es nicht mehr: wieder dem Verzeichnis folgen
    await conn.execute(text("UPDATE org_people SET placed = false WHERE placed AND unit_id IS NULL"))
    known = {r.external_key: tuple(r)[1:] for r in await conn.execute(text(
        "SELECT external_key, name, CASE WHEN placed THEN NULL ELSE title END, department, location, email, phone, "
        "manager_key, company, honorific FROM org_people WHERE source = :s"), {"s": source})}
    new = changed = 0
    for p in people:
        if p.key not in known:
            new += 1
        else:
            old = known[p.key]
            changed += (p.name, p.title if old[1] is not None else None, p.department, p.location, p.email, p.phone,
                        p.manager_key, p.company, p.honorific) != old
        await conn.execute(text(
            "INSERT INTO org_people (source, external_key, name, title, department, location, email, phone, "
            "manager_key, company, honorific, synced_at) VALUES (:s, :k, :n, :t, :d, :l, :e, :ph, :m, :co, :h, :now) "
            "ON CONFLICT (source, external_key) DO UPDATE SET name = EXCLUDED.name, honorific = EXCLUDED.honorific, "
            "title = CASE WHEN org_people.placed THEN org_people.title ELSE EXCLUDED.title END, "
            "department = EXCLUDED.department, location = EXCLUDED.location, email = EXCLUDED.email, "
            "phone = EXCLUDED.phone, manager_key = EXCLUDED.manager_key, company = EXCLUDED.company, "
            "synced_at = EXCLUDED.synced_at"),
            {"s": source, "k": p.key, "n": p.name, "t": p.title, "d": p.department, "l": p.location, "e": p.email,
             "ph": p.phone, "m": p.manager_key, "co": p.company, "h": p.honorific, "now": now})
    # wer im Verzeichnis fehlt, geht; ebenso alles aus der anderen Verzeichnisquelle, wenn sie gewechselt wurde
    removed = (await conn.execute(text(
        "DELETE FROM org_people WHERE source IN ('m365', 'ldap') AND (source <> :s OR synced_at < :now)"),
        {"s": source, "now": now})).rowcount
    # wer von Hand in eine Abteilung und Stelle eingeordnet ist, bleibt dort und zählt nicht für die Ableitung
    placed = set((await conn.execute(text(
        "SELECT external_key FROM org_people WHERE source = :s AND (placed OR hidden)"), {"s": source})).scalars().all())
    derived = [p for p in people if p.key not in placed]  # auch Ausgeblendete zählen nicht
    # Gesellschaft über die E-Mail-Domain: was dort von Hand eingetragen ist, gilt vor der Angabe im Verzeichnis
    domains = {domain: r.name for r in await conn.execute(text(
        "SELECT name, domains FROM org_companies WHERE domains <> '' AND NOT hidden")) for domain in r.domains.split(",")}
    # (Konten ohne Postfach, etwa ein Administratorkonto ohne Lizenz, haben keine Adresse: dann zählt der Anmeldename)
    groups = company_groups([replace(p, company=domains.get(email_domain(p.email) or email_domain(p.login), p.company))
                             for p in derived])
    plan = plan_units(derived, groups)  # (Abteilung, Gesellschaft) -> (Leitung, Oberabteilung)
    company_plan = {group: group[1] for group in plan if group[1]}
    # Abteilung des Verzeichnisses -> Abteilung hier: die aus dem Verzeichnis (bei mehreren gleichen Namens die
    # ihrer Gesellschaft), sonst die eine von Hand angelegte gleichen Namens, sonst eine neue (von Hand angelegte
    # dürfen mehrfach gleich heißen). Eine von Hand angelegte, die von Hand zu einer anderen Gesellschaft gehört
    # als die Personen des Verzeichnisses, ist eine andere Abteilung: Zwei Gesellschaften haben oft beide eine
    # „Geschäftsführung“ oder eine „IT“. Jede Abteilung hier nimmt höchstens eine des Verzeichnisses auf.
    existing: dict[str, list] = defaultdict(list)
    by_unit = {}
    for r in await conn.execute(text(
            "SELECT u.id, u.name, u.source, u.parent_id, u.company_fixed, c.name AS company FROM org_units u "
            "LEFT JOIN org_companies c ON c.id = u.company_id ORDER BY u.id")):
        existing[r.name].append(r)
        by_unit[r.id] = r

    def fixed_company(unit) -> str | None:
        """Die Gesellschaft, zu der die Abteilung von Hand gehört: an ihr selbst festgelegt, sonst an der Abteilung
        über ihr. None: nicht von Hand bestimmt (keine Gesellschaft oder eine, die der Abgleich eingetragen hat)."""
        seen = set()
        while unit is not None and unit.id not in seen:
            seen.add(unit.id)
            if unit.company:
                return unit.company if unit.company_fixed else None
            unit = by_unit.get(unit.parent_id)
        return None

    units: dict[tuple[str, str], int] = {}
    sizes = Counter(groups.values())
    for group in sorted(plan, key=lambda g: (-sizes[g], g[1].lower())):  # die größere wählt zuerst
        department, wanted = group
        rows = [r for r in existing.get(department, []) if r.id not in units.values()]
        others = {g[1] for g in plan if g[0] == department and g != group}
        from_directory = [r for r in rows if r.source == "verzeichnis"]
        # bei gleichem Namen die der eigenen Gesellschaft; sonst eine, die keiner anderen Gesellschaft zusteht
        own = [r for r in from_directory if wanted and r.company == wanted] or \
              [r for r in from_directory if not (r.company and r.company in others)]
        by_hand = [r for r in rows if r.source != "verzeichnis"]
        fitting = [r for r in by_hand if not (wanted and fixed_company(r) not in (None, wanted))]
        same = [r for r in fitting if wanted and fixed_company(r) == wanted]
        if own:
            units[group] = own[0].id
        elif len(same) == 1 or len(fitting) == 1:
            units[group] = (same if len(same) == 1 else fitting)[0].id
        else:
            units[group] = (await conn.execute(text(
                "INSERT INTO org_units (name, source) VALUES (:n, 'verzeichnis') RETURNING id"),
                {"n": department})).scalar_one()
    await conn.execute(text("UPDATE org_people SET unit_id = NULL WHERE source = :s AND NOT placed"), {"s": source})
    for group, unit_id in units.items():
        await conn.execute(text("UPDATE org_people SET unit_id = :u WHERE source = :s AND external_key = ANY(:keys) "
                                "AND NOT placed AND NOT hidden"),
                           {"u": unit_id, "s": source, "keys": [key for key, g in groups.items() if g == group]})
    people_ids = {r.external_key: r.id for r in await conn.execute(
        text("SELECT id, external_key FROM org_people WHERE source = :s"), {"s": source})}
    parents = {}
    for group, (lead_key, parent) in plan.items():
        parents[units[group]] = units.get(parent) if parent else None
        await conn.execute(text("UPDATE org_units SET lead_id = :l WHERE id = :u AND NOT lead_fixed"),
                           {"l": people_ids.get(lead_key), "u": units[group]})
    # eine Abteilung, die der Abgleich nicht mehr füllt – von Hand angelegt, oder aus dem Verzeichnis und noch da, weil
    # von Hand etwas an ihr hängt (etwa eine dort zusätzlich eingetragene Person): Die Leitung, die er eingetragen
    # hatte, geht mit
    await conn.execute(text(
        "UPDATE org_units u SET lead_id = NULL WHERE NOT u.lead_fixed AND NOT (u.id = ANY(:taken)) "
        "AND EXISTS (SELECT 1 FROM org_people p WHERE p.id = u.lead_id AND p.source = :s AND NOT p.placed "
        "AND p.unit_id IS DISTINCT FROM u.id)"), {"taken": list(units.values()), "s": source})
    for unit_id, parent_id in parents.items():
        if parent_id is not None and _cycle(parents, unit_id, parent_id):
            parent_id = None
        await conn.execute(text("UPDATE org_units SET parent_id = :p WHERE id = :u AND NOT parent_fixed"),
                           {"p": parent_id, "u": unit_id})
    for name in sorted(set(company_plan.values())):
        await conn.execute(text("INSERT INTO org_companies (name, source) VALUES (:n, 'verzeichnis') "
                                "ON CONFLICT (name) DO NOTHING"), {"n": name})
    companies = {r.name: r.id for r in await conn.execute(text("SELECT id, name FROM org_companies WHERE NOT hidden"))}
    for group in plan:
        await conn.execute(text("UPDATE org_units SET company_id = :c WHERE id = :u AND NOT company_fixed"),
                           {"c": companies.get(group[1]), "u": units[group]})
    # Gesellschaften aus dem Verzeichnis, die keiner mehr nutzt und an denen nichts von Hand hängt
    await conn.execute(text(
        "DELETE FROM org_companies c WHERE c.source = 'verzeichnis' AND NOT (c.name = ANY(:names)) "
        "AND c.parent_id IS NULL AND c.share IS NULL AND c.location = '' AND c.description = '' "
        "AND NOT EXISTS (SELECT 1 FROM org_units u WHERE u.company_id = c.id) "
        "AND NOT EXISTS (SELECT 1 FROM org_companies k WHERE k.parent_id = c.id) "
        "AND NOT EXISTS (SELECT 1 FROM process_companies pc WHERE pc.company_id = c.id) "
        "AND NOT EXISTS (SELECT 1 FROM org_matrix m WHERE m.target_company_id = c.id) "
        "AND NOT EXISTS (SELECT 1 FROM org_positions o WHERE o.company_id = c.id)"),
        {"names": sorted(set(company_plan.values()))})
    # Abteilungen aus dem Verzeichnis, die es dort nicht mehr gibt und an denen nichts von Hand hängt
    gone = (await conn.execute(text(
        "DELETE FROM org_units u WHERE u.source = 'verzeichnis' AND NOT (u.id = ANY(:taken)) "
        "AND u.deputy_id IS NULL AND u.location = '' AND u.description = '' AND NOT u.lead_fixed AND NOT u.company_fixed "
        "AND NOT EXISTS (SELECT 1 FROM org_people p WHERE p.unit_id = u.id) "
        "AND NOT EXISTS (SELECT 1 FROM org_assignments a WHERE a.unit_id = u.id) "
        "AND NOT EXISTS (SELECT 1 FROM org_units c WHERE c.parent_id = u.id) "
        "AND NOT EXISTS (SELECT 1 FROM org_links l WHERE l.unit_id = u.id) "
        "AND NOT EXISTS (SELECT 1 FROM org_matrix m WHERE m.unit_id = u.id OR m.target_unit_id = u.id) "
        "AND NOT EXISTS (SELECT 1 FROM org_positions o WHERE o.unit_id = u.id)"),
        {"taken": list(units.values())})).rowcount
    for key, value in (("org_synced_at", now.isoformat()), ("org_synced_from", source)):
        await conn.execute(text("INSERT INTO meta (key, value) VALUES (:k, :v) "
                                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"), {"k": key, "v": value})
    await titles.apply_titles(conn)  # Konten tragen den Titel ihres Eintrags
    return {"personen": len(people), "abteilungen": len(plan), "neu": new, "geaendert": changed, "entfernt": removed,
            "abteilungen_entfernt": gone}


async def person_places(conn: AsyncConnection) -> tuple[dict[str, dict], dict[str, dict]]:
    """Wo jede Person im Organigramm steht, als Auswahl für dessen Seite: Abteilung mit Stelle, Position oder
    Gesellschaft mit Geschäftsführung; leer, wenn sie keinen Platz im Aufbau hat. Zwei Verzeichnisse: nach E-Mail
    und nach Name (nur Namen, die genau einmal vorkommen), beides klein geschrieben."""
    rows = await conn.execute(text(
        "SELECT lower(p.email) AS email, lower(p.name) AS name, p.title, u.id AS unit_id, l.company_id, "
        "l.title AS lead_title, LEAST((SELECT min(o.id) FROM org_positions o WHERE o.person_id = p.id), "
        "(SELECT min(a.position_id) FROM org_assignments a WHERE a.person_id = p.id)) AS post_id, "
        "more.unit_id AS more_unit, more.title AS more_title "
        "FROM org_people p LEFT JOIN org_units u ON u.id = p.unit_id AND NOT u.hidden "
        # ohne eigenen Platz: die erste Stelle, an der die Person von Hand eingetragen ist
        "LEFT JOIN LATERAL (SELECT a.unit_id, a.title FROM org_assignments a JOIN org_units au ON au.id = a.unit_id "
        "AND NOT au.hidden WHERE a.person_id = p.id ORDER BY a.id LIMIT 1) more ON true "
        "LEFT JOIN LATERAL (SELECT cl.company_id, cl.title FROM org_company_leads cl JOIN org_companies c "
        "ON c.id = cl.company_id AND NOT c.hidden WHERE cl.person_id = p.id ORDER BY cl.id LIMIT 1) l ON true "
        "WHERE NOT p.hidden AND NOT p.vacant ORDER BY p.id"))
    by_email: dict[str, dict] = {}
    by_name: dict[str, dict] = {}
    twice = set()
    for r in rows.mappings():
        if r["unit_id"]:
            place = {"einheit": r["unit_id"], **({"stelle": r["title"]} if r["title"] else {})}
        elif r["more_unit"]:
            place = {"einheit": r["more_unit"], **({"stelle": r["more_title"]} if r["more_title"] else {})}
        elif r["post_id"]:
            place = {"position": r["post_id"]}
        elif r["company_id"]:
            place = {"gesellschaft": r["company_id"], "stelle": r["lead_title"]}
        else:
            place = {}
        if r["email"]:
            by_email.setdefault(r["email"], place)
        if r["name"] in by_name:
            twice.add(r["name"])
        by_name[r["name"]] = place
    for name in twice:
        del by_name[name]
    return by_email, by_name


def _cycle(parents: dict[int, int | None], unit_id: int, parent_id: int) -> bool:
    seen = {unit_id}
    current: int | None = parent_id
    while current is not None:
        if current in seen:
            return True
        seen.add(current)
        current = parents.get(current)
    return False


async def sync(app) -> dict[str, int]:
    source, found = await fetch(app)
    people, excluded = exclusions(app.state.settings, found)
    if not people:
        raise RuntimeError("Das Verzeichnis lieferte keine Personen; es wurde nichts geändert." if not found else
                           f"Alle {len(found)} Personen des Verzeichnisses sind ausgenommen; es wurde nichts geändert.")
    async with app.state.engine.begin() as conn:
        counts = await store(conn, source, people)
    counts["ausgenommen"] = excluded
    log.info("Organigramm abgeglichen", extra={"quelle": source, **counts})
    await photos.after_sync(app, "org_people")
    return counts


RETRY_MINUTES = 60  # nach einem gescheiterten Abgleich: so lange bis zum nächsten Versuch


def next_due(settings: Settings, last: syncjobs.State, now: datetime) -> datetime | None:
    """Nach Plan einmal täglich zur eingestellten Uhrzeit (Ortszeit des Servers). Fällig ist der Abgleich, wenn seit
    dem letzten Termin keiner gelungen ist; nach einem Fehlschlag kommt der nächste Versuch nach RETRY_MINUTES."""
    if not settings.org_source or not settings.org_sync_time:
        return None
    hour, minute = (int(x) for x in settings.org_sync_time.split(":"))
    local = now.astimezone()
    slot = datetime.combine(local.date(), time(hour, minute)).astimezone()
    if slot > local:
        slot -= timedelta(days=1)
    if last.synced_at and last.synced_at >= slot:
        return slot + timedelta(days=1)
    if last.tried_at and last.tried_at >= slot:
        return last.tried_at + timedelta(minutes=RETRY_MINUTES)
    return slot


JOB = syncjobs.Job("org", "Organigramm", sync, next_due, known_errors=(RuntimeError, M365Error))
