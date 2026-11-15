"""Organigramm: Personen und Abteilungen aus Microsoft 365 oder Active Directory, von Hand ergänzt.

Aus dem Verzeichnis kommen je Person Name, Position, Abteilung, Standort, E-Mail, Telefon und der Vorgesetzte.
Daraus entstehen die Abteilungen:

- Leitung einer Abteilung ist, wer in ihr arbeitet und dessen Vorgesetzter nicht in ihr arbeitet (bei mehreren:
  wer die meisten direkt unterstellten Personen hat).
- Oberabteilung ist die Abteilung des Vorgesetzten dieser Leitung.

Was von Hand festgelegt ist (Leitung, Oberabteilung) oder nur hier gepflegt wird (Stellvertretung, Standort,
Beschreibung, Zuständigkeiten, von Hand angelegte Abteilungen und Positionen), lässt der Abgleich stehen. Personen,
die im Verzeichnis fehlen oder deaktiviert sind, entfernt er.
"""

import asyncio
import logging
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.m365 import GRAPH, M365Error, app_token

log = logging.getLogger("kc.org")

SOURCES = (("", "aus"), ("m365", "Microsoft 365"), ("ldap", "Active Directory"))
LDAP_FILTER = "(&(objectCategory=person)(objectClass=user)(!(userAccountControl:1.2.840.113556.1.4.803:=2)))"
LDAP_ATTRIBUTES = ["displayName", "cn", "title", "department", "physicalDeliveryOfficeName", "l", "mail",
                   "telephoneNumber", "manager"]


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


# --- Aus dem Verzeichnis lesen ------------------------------------------------------------------------

async def fetch_m365(app) -> list[DirectoryPerson]:
    """Alle aktiven Mitglieder des Mandanten mit Vorgesetztem (Gäste nicht)."""
    headers = {"Authorization": f"Bearer {await app_token(app)}"}
    url = (f"{GRAPH}/users?$select=id,displayName,jobTitle,department,officeLocation,mail,businessPhones,"
           "mobilePhone,accountEnabled,userType&$expand=manager($select=id)&$top=999")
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
            phones = [*(u.get("businessPhones") or []), u.get("mobilePhone") or ""]
            people.append(DirectoryPerson(
                u["id"].lower(), u.get("displayName") or u.get("mail") or u["id"], (u.get("jobTitle") or "").strip(),
                (u.get("department") or "").strip(), (u.get("officeLocation") or "").strip(), u.get("mail") or "",
                next((p for p in phones if p), ""), ((u.get("manager") or {}).get("id") or "").lower() or None))
        url = data.get("@odata.nextLink")
        if not url:
            break
    return people


def fetch_ldap(authenticator) -> list[DirectoryPerson]:
    """Alle aktiven Benutzer unter der Suchbasis, seitenweise. Blockiert (Netzwerk)."""
    s = authenticator.settings
    conn = authenticator._connect(s.ldap_bind_dn, s.ldap_bind_password)
    people = []
    try:
        if not conn.bind():
            raise RuntimeError("Das Dienstkonto wurde vom Active Directory abgelehnt.")
        cookie = None
        for _ in range(1000):
            conn.search(s.ldap_base_dn, LDAP_FILTER, attributes=LDAP_ATTRIBUTES, paged_size=500, paged_cookie=cookie)
            for entry in conn.entries:
                a = entry.entry_attributes_as_dict

                def first(name: str, a: dict = a) -> str:
                    values = a.get(name) or []
                    return str(values[0]).strip() if values else ""

                people.append(DirectoryPerson(
                    entry.entry_dn.lower(), first("displayName") or first("cn"), first("title"), first("department"),
                    first("physicalDeliveryOfficeName") or first("l"), first("mail"), first("telephoneNumber"),
                    first("manager").lower() or None))
            controls = (conn.result or {}).get("controls") or {}
            cookie = ((controls.get("1.2.840.113556.1.4.319") or {}).get("value") or {}).get("cookie")
            if not cookie:
                break
    finally:
        conn.unbind()
    return people


async def fetch(app) -> tuple[str, list[DirectoryPerson]]:
    s = app.state.settings
    if s.org_source == "m365":
        return "m365", await fetch_m365(app)
    if s.org_source == "ldap":
        if not app.state.ldap.enabled:
            raise RuntimeError("Active Directory ist nicht eingerichtet (Anbindungen › Active Directory).")
        return "ldap", await asyncio.to_thread(fetch_ldap, app.state.ldap)
    raise RuntimeError("Für das Organigramm ist keine Quelle gewählt.")


# --- Abteilungen ableiten -----------------------------------------------------------------------------

def plan_units(people: list[DirectoryPerson]) -> dict[str, tuple[str | None, str | None]]:
    """Abteilung -> (Leitung, Oberabteilung) aus Abteilung und Vorgesetzten."""
    by_key = {p.key: p for p in people}
    reports = Counter(p.manager_key for p in people if p.manager_key)
    members: dict[str, list[DirectoryPerson]] = defaultdict(list)
    for p in people:
        if p.department:
            members[p.department].append(p)
    plan = {}
    for department, staff in members.items():
        heads = [p for p in staff if not (p.manager_key in by_key and by_key[p.manager_key].department == department)]
        candidates = heads or staff
        lead = sorted(candidates, key=lambda p: (-reports[p.key], p.name.lower()))[0]
        boss = by_key.get(lead.manager_key or "")
        parent = boss.department if boss and boss.department and boss.department != department else None
        plan[department] = (lead.key, parent)
    return plan


async def store(conn: AsyncConnection, source: str, people: list[DirectoryPerson]) -> dict[str, int]:
    """Abgleich in die Datenbank schreiben (in der Transaktion des Aufrufers). Liefert Zahlen."""
    now = datetime.now(UTC)
    for p in people:
        await conn.execute(text(
            "INSERT INTO org_people (source, external_key, name, title, department, location, email, phone, "
            "manager_key, synced_at) VALUES (:s, :k, :n, :t, :d, :l, :e, :ph, :m, :now) "
            "ON CONFLICT (source, external_key) DO UPDATE SET name = EXCLUDED.name, title = EXCLUDED.title, "
            "department = EXCLUDED.department, location = EXCLUDED.location, email = EXCLUDED.email, "
            "phone = EXCLUDED.phone, manager_key = EXCLUDED.manager_key, synced_at = EXCLUDED.synced_at"),
            {"s": source, "k": p.key, "n": p.name, "t": p.title, "d": p.department, "l": p.location, "e": p.email,
             "ph": p.phone, "m": p.manager_key, "now": now})
    # wer im Verzeichnis fehlt, geht; ebenso alles aus der anderen Verzeichnisquelle, wenn sie gewechselt wurde
    removed = (await conn.execute(text(
        "DELETE FROM org_people WHERE source IN ('m365', 'ldap') AND (source <> :s OR synced_at < :now)"),
        {"s": source, "now": now})).rowcount
    plan = plan_units(people)
    for department in plan:
        await conn.execute(text("INSERT INTO org_units (name, source) VALUES (:n, 'verzeichnis') "
                                "ON CONFLICT (name) DO NOTHING"), {"n": department})
    units = {r.name: r.id for r in await conn.execute(text("SELECT id, name FROM org_units"))}
    await conn.execute(text(
        "UPDATE org_people p SET unit_id = u.id FROM org_units u WHERE p.source = :s AND u.name = p.department"),
        {"s": source})
    await conn.execute(text("UPDATE org_people SET unit_id = NULL WHERE source = :s AND department = ''"), {"s": source})
    people_ids = {r.external_key: r.id for r in await conn.execute(
        text("SELECT id, external_key FROM org_people WHERE source = :s"), {"s": source})}
    parents = {}
    for department, (lead_key, parent) in plan.items():
        parents[units[department]] = units.get(parent) if parent else None
        await conn.execute(text("UPDATE org_units SET lead_id = :l WHERE id = :u AND NOT lead_fixed"),
                           {"l": people_ids.get(lead_key), "u": units[department]})
    for unit_id, parent_id in parents.items():
        if parent_id is not None and _cycle(parents, unit_id, parent_id):
            parent_id = None
        await conn.execute(text("UPDATE org_units SET parent_id = :p WHERE id = :u AND NOT parent_fixed"),
                           {"p": parent_id, "u": unit_id})
    # Abteilungen aus dem Verzeichnis, die es dort nicht mehr gibt und an denen nichts von Hand hängt
    gone = (await conn.execute(text(
        "DELETE FROM org_units u WHERE u.source = 'verzeichnis' AND NOT (u.name = ANY(:names)) "
        "AND u.deputy_id IS NULL AND u.location = '' AND u.description = '' AND NOT u.lead_fixed "
        "AND NOT EXISTS (SELECT 1 FROM org_people p WHERE p.unit_id = u.id) "
        "AND NOT EXISTS (SELECT 1 FROM org_units c WHERE c.parent_id = u.id) "
        "AND NOT EXISTS (SELECT 1 FROM org_links l WHERE l.unit_id = u.id)"), {"names": list(plan)})).rowcount
    for key, value in (("org_synced_at", now.isoformat()), ("org_synced_from", source)):
        await conn.execute(text("INSERT INTO meta (key, value) VALUES (:k, :v) "
                                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"), {"k": key, "v": value})
    return {"personen": len(people), "abteilungen": len(plan), "entfernt": removed, "abteilungen_entfernt": gone}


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
    source, people = await fetch(app)
    if not people:
        raise RuntimeError("Das Verzeichnis lieferte keine Personen; es wurde nichts geändert.")
    async with app.state.engine.begin() as conn:
        counts = await store(conn, source, people)
    log.info("Organigramm abgeglichen", extra={"quelle": source, **counts})
    return counts


async def sync_if_due(app) -> None:
    """Für die Hintergrundschleife: abgleichen, wenn der letzte Abgleich länger als org_sync_hours her ist."""
    s = app.state.settings
    if not s.org_source or s.org_sync_hours <= 0:
        return
    async with app.state.engine.connect() as conn:
        last = (await conn.execute(text("SELECT value FROM meta WHERE key = 'org_synced_at'"))).scalar_one_or_none()
    if last and datetime.fromisoformat(last) > datetime.now(UTC) - timedelta(hours=s.org_sync_hours):
        return
    try:
        await sync(app)
    except Exception as exc:
        log.warning("Organigramm nicht abgeglichen", extra={"grund": str(exc)[:200]})
