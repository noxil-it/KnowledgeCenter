"""Telefonliste: Nummern aus Microsoft 365 und Active Directory, ergänzt um Einträge von Hand.

Aus den Verzeichnissen kommen nur dienstliche Nummern (Microsoft 365: businessPhones, mobilePhone; Active
Directory: telephoneNumber, mobile, ipPhone). Private Nummern (homePhone) werden nie gelesen, deaktivierte Konten
und Gäste nicht übernommen, Konten ohne Nummer auch nicht. Steht ein Konto in beiden Quellen (gleiche
E-Mail-Adresse), gilt der Eintrag der bevorzugten Quelle; was dort leer ist, ergänzt die andere.

Einträge von Hand (Personen ohne Konto, Räume, Funktionsnummern) fasst der Abgleich nicht an.
"""

import asyncio
import json
import logging
import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import syncjobs
from app.auth.ldap import group_name
from app.config import Settings
from app.m365 import GRAPH, M365Error, app_token

log = logging.getLogger("kc.phones")

KINDS = (("person", "Person"), ("raum", "Raum"), ("funktion", "Funktion"))
SOURCE_LABELS = {"m365": "M365", "ldap": "AD", "hand": "Manuell"}
SOURCE_NAMES = {"m365": "Microsoft 365", "ldap": "Active Directory", "hand": "Manuell"}
SORTS = ("durchwahl", "name", "abteilung")
LDAP_FILTER = "(&(objectCategory=person)(objectClass=user)(!(userAccountControl:1.2.840.113556.1.4.803:=2)))"
LDAP_ATTRIBUTES = ["displayName", "cn", "title", "department", "physicalDeliveryOfficeName", "l", "mail",
                   "telephoneNumber", "mobile", "ipPhone", "memberOf"]


class PhoneError(RuntimeError):
    """Abgleich nicht möglich, mit einer Meldung für die Oberfläche."""


@dataclass(frozen=True)
class Record:
    source: str
    key: str
    name: str
    title: str = ""
    department: str = ""
    location: str = ""
    landline: str = ""
    mobile: str = ""
    extension: str = ""
    email: str = ""


# --- Nummern ------------------------------------------------------------------------------------------

def digits(value: str | None) -> str:
    return re.sub(r"\D", "", value or "")


def extension_of(landline: str, extension: str, settings: Settings) -> str:
    """Durchwahl: das Feld ipPhone, wenn so eingestellt und gepflegt, sonst die letzten Ziffern der Festnetznummer."""
    if settings.phone_ext_source == "ipphone" and extension.strip():
        return extension.strip()
    return digits(landline)[-max(1, min(6, settings.phone_ext_digits)):]


def tel_link(number: str) -> str:
    cleaned = re.sub(r"[^\d+]", "", number or "")
    return f"tel:{cleaned}" if digits(cleaned) else ""


def _number_key(ext: str) -> tuple:
    return (0, int(ext), ext) if ext.isdigit() else (1, 0, ext.lower())


def sort_rows(rows: list[dict], order: str, group_sites: bool) -> list[dict]:
    """Nach Durchwahl (Einträge ohne Festnetz am Ende), Name oder Abteilung; auf Wunsch je Standort."""
    def key(r: dict) -> tuple:
        by_ext = (not r["ext"], _number_key(r["ext"]), r["name"].lower())
        if order == "name":
            inner: tuple = (r["name"].lower(),)
        elif order == "abteilung":
            inner = (not r["department"], r["department"].lower(), *by_ext)
        else:
            inner = by_ext
        return ((not r["location"], r["location"].lower()) if group_sites else (), *inner)
    return sorted(rows, key=key)


def initials(name: str, kind: str) -> str:
    if kind != "person":
        return "R" if kind == "raum" else "F"
    parts = [p for p in re.split(r"[\s.,-]+", name) if p]
    return "".join(p[0] for p in parts[:2]).upper() or "?"


def vcard(row: dict) -> str:
    def esc(value: str) -> str:
        return value.replace("\\", "\\\\").replace("\r", "").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")
    lines = ["BEGIN:VCARD", "VERSION:3.0", f"FN:{esc(row['name'])}", f"N:{esc(row['name'])};;;;"]
    if row["title"]:
        lines.append(f"TITLE:{esc(row['title'])}")
    if row["department"]:
        lines.append(f"ORG:;{esc(row['department'])}")
    if row["landline"]:
        lines.append(f"TEL;TYPE=WORK,VOICE:{esc(row['landline'])}")
    if row["mobile"]:
        lines.append(f"TEL;TYPE=CELL:{esc(row['mobile'])}")
    if row["email"]:
        lines.append(f"EMAIL;TYPE=WORK:{esc(row['email'])}")
    return "\r\n".join([*lines, "END:VCARD", ""])


# --- Lesen für die Seiten -----------------------------------------------------------------------------

async def list_rows(conn: AsyncConnection, settings: Settings, user_id: int) -> list[dict]:
    """Alle Einträge, wie die Liste sie zeigt: mit Durchwahl, Anruf-Verweis und ausgeblendeter Mobilnummer."""
    result = await conn.execute(text(
        "SELECT e.id, e.source, e.kind, e.name, e.title, e.department, e.location, e.landline, e.mobile, e.extension, "
        "e.email, e.updated_at, e.created_at, w.display_name AS updated_name, "
        "EXISTS (SELECT 1 FROM users u WHERE u.hide_mobile AND e.email <> '' AND lower(u.email) = lower(e.email)) "
        "AS hidden, EXISTS (SELECT 1 FROM phone_favorites f WHERE f.entry_id = e.id AND f.user_id = :u) AS fav "
        "FROM phone_entries e LEFT JOIN users w ON w.id = e.updated_by"), {"u": user_id})
    rows = []
    for r in result.mappings():
        mobile = "" if r["hidden"] and settings.phone_hide_mobile and r["source"] != "hand" else r["mobile"]
        ext = extension_of(r["landline"], r["extension"], settings)
        rows.append({
            "id": r["id"], "source": r["source"], "source_label": SOURCE_LABELS[r["source"]], "kind": r["kind"],
            "name": r["name"], "title": r["title"], "department": r["department"], "location": r["location"],
            "landline": r["landline"], "mobile": mobile, "email": r["email"], "ext": ext, "fav": r["fav"],
            "ini": initials(r["name"], r["kind"]), "tel": tel_link(r["landline"] or mobile),
            "hand": r["source"] == "hand", "created_at": r["created_at"],
            "note": (f"Von Hand gepflegt · {r['updated_name'] or 'unbekannt'} · {r['updated_at']:%d.%m.%Y}"
                     if r["source"] == "hand" else f"Aus {SOURCE_NAMES[r['source']]} · Änderungen dort pflegen"),
            "text": " ".join([r["name"], r["title"], r["department"], r["location"], ext, digits(r["landline"]),
                              digits(mobile)]).lower(),
        })
    return rows


async def stamp(conn: AsyncConnection) -> str:
    """Ändert sich, sobald sich an der Liste etwas getan hat (Abgleich, Versuch, Eintrag von Hand): daran merkt eine
    offene Seite, dass sie sich neu laden soll."""
    return (await conn.execute(text(
        "SELECT concat_ws('|', (SELECT value FROM meta WHERE key = 'phone_synced_at'), "
        "(SELECT value FROM meta WHERE key = 'phone_sync_tried_at'), count(*), max(updated_at)) FROM phone_entries"
    ))).scalar_one()


async def sync_state(conn: AsyncConnection) -> dict:
    """Stand des Abgleichs: letzter Erfolg (at), Einträge je Quelle (counts), letzter Versuch und dessen Fehler."""
    counts = (await conn.execute(text("SELECT value FROM meta WHERE key = 'phone_sync_counts'"))).scalar_one_or_none()
    last = await syncjobs.state(conn, JOB)
    return {"at": last.synced_at, "counts": json.loads(counts or "{}"), "tried_at": last.tried_at, "error": last.error}


# --- Aus den Verzeichnissen lesen ---------------------------------------------------------------------

async def _graph_pages(app, url: str, what: str) -> list[dict]:
    headers = {"Authorization": f"Bearer {await app_token(app)}", "ConsistencyLevel": "eventual"}
    items: list[dict] = []
    for _ in range(100):
        response = await app.state.http.get(url, headers=headers, timeout=20)
        if response.status_code == 403:
            raise M365Error(f"Microsoft verweigert das Lesen der {what}: unter Anbindungen › Microsoft 365 "
                            "„Schlüssel erneuern“ wählen, das trägt das Recht nach.")
        response.raise_for_status()
        data = response.json()
        items += data.get("value", [])
        url = data.get("@odata.nextLink")
        if not url:
            break
    return items


async def fetch_m365(app, exclude_group: str = "") -> tuple[list[Record], bool]:
    """Aktive Mitglieder des Mandanten mit dienstlicher Nummer. Zweiter Wert: Ausschlussgruppe gefunden."""
    excluded: set[str] = set()
    found = False
    if exclude_group:
        name = exclude_group.replace("'", "''")
        groups = await _graph_pages(app, f"{GRAPH}/groups?$filter=displayName eq '{name}'&$select=id", "Gruppen")
        for g in groups:
            found = True
            members = await _graph_pages(app, f"{GRAPH}/groups/{g['id']}/transitiveMembers?$select=id&$top=999",
                                         "Gruppen")
            excluded |= {m["id"].lower() for m in members if m.get("id")}
    users = await _graph_pages(
        app, f"{GRAPH}/users?$select=id,displayName,jobTitle,department,officeLocation,mail,businessPhones,"
             "mobilePhone,accountEnabled,userType&$top=999", "Benutzer")
    records = []
    for u in users:
        if u.get("accountEnabled") is False or u.get("userType") == "Guest" or u["id"].lower() in excluded:
            continue
        landline = next((p.strip() for p in (u.get("businessPhones") or []) if p and p.strip()), "")
        mobile = (u.get("mobilePhone") or "").strip()
        if not (landline or mobile):
            continue
        records.append(Record("m365", u["id"].lower(), u.get("displayName") or u.get("mail") or u["id"],
                              (u.get("jobTitle") or "").strip(), (u.get("department") or "").strip(),
                              (u.get("officeLocation") or "").strip(), landline, mobile, "",
                              (u.get("mail") or "").strip()))
    return records, found


def fetch_ldap(authenticator, exclude_group: str = "") -> tuple[list[Record], bool]:
    """Aktive Benutzer unter der Suchbasis mit dienstlicher Nummer, seitenweise. Blockiert (Netzwerk)."""
    from ldap3.utils.conv import escape_filter_chars

    s = authenticator.settings
    conn = authenticator._connect(s.ldap_bind_dn, s.ldap_bind_password)
    records = []
    found = False
    wanted = exclude_group.strip().lower()
    try:
        if not conn.bind():
            raise PhoneError("Das Dienstkonto wurde vom Active Directory abgelehnt.")
        if wanted:
            found = bool(conn.search(s.ldap_base_dn, f"(&(objectClass=group)(cn={escape_filter_chars(exclude_group)}))",
                                     attributes=["cn"]))
        cookie = None
        for _ in range(1000):
            conn.search(s.ldap_base_dn, LDAP_FILTER, attributes=LDAP_ATTRIBUTES, paged_size=500, paged_cookie=cookie)
            for entry in conn.entries:
                a = entry.entry_attributes_as_dict

                def first(name: str, a: dict = a) -> str:
                    values = a.get(name) or []
                    return str(values[0]).strip() if values else ""

                if wanted and any(group_name(str(dn)) == wanted for dn in a.get("memberOf") or []):
                    continue
                landline, mobile = first("telephoneNumber"), first("mobile")
                if not (landline or mobile):
                    continue
                records.append(Record("ldap", entry.entry_dn.lower(), first("displayName") or first("cn"),
                                      first("title"), first("department"),
                                      first("physicalDeliveryOfficeName") or first("l"), landline, mobile,
                                      first("ipPhone"), first("mail")))
            controls = (conn.result or {}).get("controls") or {}
            cookie = ((controls.get("1.2.840.113556.1.4.319") or {}).get("value") or {}).get("cookie")
            if not cookie:
                break
    finally:
        conn.unbind()
    return records, found


def merge(first: list[Record], second: list[Record]) -> list[Record]:
    """Zwei Quellen zusammenführen: gleiche E-Mail-Adresse = dasselbe Konto. `first` hat Vorrang, Lücken füllt
    der Eintrag aus `second`."""
    other = {r.email.lower(): r for r in second if r.email}
    used = set()
    merged = []
    for r in first:
        twin = other.get(r.email.lower()) if r.email else None
        if twin:
            used.add(twin.email.lower())
            r = replace(r, **{f: getattr(r, f) or getattr(twin, f)
                              for f in ("title", "department", "location", "landline", "mobile", "extension")})
        merged.append(r)
    return merged + [r for r in second if not r.email or r.email.lower() not in used]


async def fetch(app) -> tuple[list[Record], dict[str, int]]:
    s: Settings = app.state.settings
    group = s.phone_exclude_group.strip()
    by_source: dict[str, list[Record]] = {}
    found = False
    if s.phone_m365:
        by_source["m365"], hit = await fetch_m365(app, group)
        found |= hit
    if s.phone_ldap:
        if not app.state.ldap.enabled:
            raise PhoneError("Active Directory ist nicht eingerichtet (Anbindungen › Active Directory).")
        by_source["ldap"], hit = await asyncio.to_thread(fetch_ldap, app.state.ldap, group)
        found |= hit
    if not by_source:
        raise PhoneError("Für die Telefonliste ist keine Quelle gewählt.")
    if group and not found:
        raise PhoneError(f"Die Gruppe „{group}“ gibt es im Verzeichnis nicht; es wurde nichts geändert.")
    order = ["ldap", "m365"] if s.phone_prefer == "ldap" else ["m365", "ldap"]
    records = merge(by_source.get(order[0], []), by_source.get(order[1], []))
    return records, {source: sum(r.source == source for r in records) for source in by_source}


async def store(conn: AsyncConnection, records: list[Record], counts: dict[str, int]) -> dict[str, int]:
    """Abgleich in die Datenbank schreiben (in der Transaktion des Aufrufers)."""
    now = datetime.now(UTC)
    for r in records:
        await conn.execute(text(
            "INSERT INTO phone_entries (source, external_key, name, title, department, location, landline, mobile, "
            "extension, email, synced_at, updated_at) VALUES (:s, :k, :n, :t, :d, :l, :f, :m, :x, :e, :now, :now) "
            "ON CONFLICT (source, external_key) DO UPDATE SET name = EXCLUDED.name, title = EXCLUDED.title, "
            "department = EXCLUDED.department, location = EXCLUDED.location, landline = EXCLUDED.landline, "
            "mobile = EXCLUDED.mobile, extension = EXCLUDED.extension, email = EXCLUDED.email, "
            "synced_at = EXCLUDED.synced_at, updated_at = EXCLUDED.updated_at"),
            {"s": r.source, "k": r.key, "n": r.name, "t": r.title, "d": r.department, "l": r.location,
             "f": r.landline, "m": r.mobile, "x": r.extension, "e": r.email, "now": now})
    removed = (await conn.execute(text(
        "DELETE FROM phone_entries WHERE source IN ('m365', 'ldap') AND (synced_at IS NULL OR synced_at < :now)"),
        {"now": now})).rowcount
    for key, value in (("phone_synced_at", now.isoformat()), ("phone_sync_counts", json.dumps(counts))):
        await conn.execute(text("INSERT INTO meta (key, value) VALUES (:k, :v) "
                                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"), {"k": key, "v": value})
    return {"eintraege": len(records), "entfernt": removed}


async def sync(app) -> dict[str, int]:
    records, counts = await fetch(app)
    if not records:
        raise PhoneError("Die Verzeichnisse lieferten keine Nummern; es wurde nichts geändert.")
    async with app.state.engine.begin() as conn:
        result = await store(conn, records, counts)
    log.info("Telefonliste abgeglichen", extra={**counts, **result})
    return result


def next_due(settings: Settings, last: syncjobs.State, now: datetime) -> datetime | None:
    """Nach Plan alle phone_sync_minutes Minuten, gerechnet ab dem letzten Versuch (auch einem gescheiterten)."""
    if not (settings.phone_m365 or settings.phone_ldap) or settings.phone_sync_minutes <= 0:
        return None
    done = [t for t in (last.synced_at, last.tried_at) if t]
    return max(done) + timedelta(minutes=settings.phone_sync_minutes) if done else now


JOB = syncjobs.Job("phone", "Telefonliste", sync, next_due, known_errors=(PhoneError, M365Error))
