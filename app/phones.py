"""Telefonliste: Nummern aus Microsoft 365 und Active Directory, ergänzt um Einträge von Hand.

Aus den Verzeichnissen kommen nur dienstliche Nummern (Microsoft 365: businessPhones, mobilePhone, faxNumber; Active
Directory: telephoneNumber, mobile, ipPhone, facsimileTelephoneNumber). Private Nummern (homePhone) werden nie gelesen, deaktivierte Konten
und Gäste nicht übernommen, Konten ohne Nummer auch nicht. Steht ein Konto in beiden Quellen, erscheint es einmal:
Es gilt der Eintrag der bevorzugten Quelle; was dort leer ist, ergänzt die andere. Dasselbe Konto erkennt der
Abgleich an der Kennung aus dem Active Directory (objectSid, in Microsoft 365 onPremisesSecurityIdentifier), sonst
an der E-Mail-Adresse oder am Anmeldenamen.

Chat in Teams: Wer ein Konto in Microsoft 365 hat, bekommt dessen Anmeldenamen als Adresse für den Chat (`teams`).
Einträge aus dem Active Directory bekommen sie von ihrem Konto in Microsoft 365; dazu muss Microsoft 365 angebunden
sein. Einträge von Hand haben keine. Dasselbe Konto liefert den Status aus Teams (`m365_id`, app/presence.py).

Einträge von Hand (Personen ohne Konto, Räume, Funktionsnummern) fasst der Abgleich nicht an.

Titel, Position, Abteilung, Standort, Firma und Fax liest der Abgleich aus den üblichen Feldern der Verzeichnisse
(MAPPED); die Verwaltung kann je Quelle ein anderes Feld eintragen. Für die Kurzwahl kennen die Verzeichnisse kein
eigenes Feld, Microsoft 365 auch keines für den Titel (Dr., Prof.): Sie kommen dort nur aus einem eingetragenen. Der
Titel steht vor dem Namen (`full_name`); sortiert und zugeordnet wird nach dem Namen ohne ihn. Welche Spalten die Liste zeigt, steht in `phone_columns`.
"""

import asyncio
import json
import logging
import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import photos, presence, syncjobs
from app.auth.ldap import group_name
from app.config import Settings
from app.m365 import GRAPH, M365Error, app_token, tenant_of
from shared.ntacl import sid_text

log = logging.getLogger("kc.phones")

KINDS = (("person", "Person"), ("raum", "Raum"), ("funktion", "Funktion"))
SOURCE_LABELS = {"m365": "M365", "ldap": "AD", "hand": "Von Hand"}
SOURCE_NAMES = {"m365": "Microsoft 365", "ldap": "Active Directory", "hand": "Von Hand"}
SORTS = ("durchwahl", "name", "abteilung")
LDAP_FILTER = "(&(objectCategory=person)(objectClass=user)(!(userAccountControl:1.2.840.113556.1.4.803:=2)))"
LDAP_ATTRIBUTES = ["displayName", "cn", "mail", "telephoneNumber", "mobile", "ipPhone", "memberOf",
                   "userPrincipalName", "objectSid"]
# was Microsoft 365 über ein Konto sagt, auch ohne Nummer: daran hängen der Chat in Teams und das Erkennen
# derselben Person im Active Directory
M365_ACCOUNT = ["id", "displayName", "mail", "userPrincipalName", "onPremisesSecurityIdentifier", "accountEnabled",
                "userType"]
M365_FIELDS = [*M365_ACCOUNT, "businessPhones", "mobilePhone"]
TEAMS_CHAT = "https://teams.microsoft.com/l/chat/0/0"
# Angaben, deren Feld im Verzeichnis sich einstellen lässt: (Feld des Eintrags, Beschriftung, Vorgabe Microsoft 365,
# Vorgaben Active Directory – das erste gepflegte gilt). Einstellung: phone_attr_m365_<feld>, phone_attr_ldap_<feld>.
# Ohne Vorgabe (Kurzwahl, Eintrittsdatum im Active Directory) liest der Abgleich die Angabe nur, wenn ein Feld
# eingetragen ist. Das Eintrittsdatum (`joined`) sagt, ab wann jemand „Neu im Team“ ist. Wann das Konto angelegt
# wurde, zählt dafür nicht: Konten entstehen oft Wochen vor dem ersten Arbeitstag (B-30).
MAPPED = (("honorific", "Titel", "", ("personalTitle",)),
          ("title", "Position", "jobTitle", ("title",)),
          ("department", "Abteilung", "department", ("department",)),
          ("location", "Standort", "officeLocation", ("physicalDeliveryOfficeName", "l")),
          ("company", "Firma", "companyName", ("company",)),
          ("fax", "Fax", "faxNumber", ("facsimileTelephoneNumber",)),
          ("speed_dial", "Kurzwahl", "", ()),
          ("joined", "Eintrittsdatum", "employeeHireDate", ()))
ATTRIBUTE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,79}(\.[A-Za-z][A-Za-z0-9_-]{0,79})?")
# Private Angaben und Kennwörter liest der Abgleich nie, auch nicht über ein eingetragenes Feld
PRIVATE_ATTRIBUTES = frozenset({"homephone", "otherhomephone", "homepostaladdress", "userpassword", "unicodepwd",
                                "passwordprofile", "birthday"})
# Spalten der Liste: (Schlüssel, Überschrift, Feld der Zeile)
COLUMNS = (("durchwahl", "Durchwahl", "ext"), ("kurzwahl", "Kurzwahl", "speed_dial"), ("name", "Name", "name"),
           ("position", "Position", "title"),
           ("firma", "Firma", "company"), ("abteilung", "Abteilung", "department"), ("standort", "Standort", "location"),
           ("festnetz", "Festnetz", "landline"), ("mobil", "Mobil", "mobile"), ("fax", "Fax", "fax"),
           ("email", "E-Mail", "email"),
           ("quelle", "Quelle", "source"))
DEFAULT_COLUMNS = ("durchwahl", "kurzwahl", "name", "firma", "abteilung", "standort", "mobil", "fax", "quelle")


class PhoneError(RuntimeError):
    """Abgleich nicht möglich, mit einer Meldung für die Oberfläche."""


@dataclass(frozen=True)
class Record:
    source: str
    key: str
    name: str
    # Titel wie Dr. oder Prof. (Active Directory: personalTitle); `title` ist die Position
    honorific: str = ""
    title: str = ""
    department: str = ""
    location: str = ""
    landline: str = ""
    mobile: str = ""
    extension: str = ""
    email: str = ""
    company: str = ""
    speed_dial: str = ""
    fax: str = ""
    # seit wann es die Person im Verzeichnis gibt: Eintrittsdatum, sonst Anlage des Kontos; None: unbekannt
    joined: datetime | None = None
    # Anmeldename und Kennung aus dem Active Directory (Microsoft 365 nennt sie bei Konten, die von dort kommen):
    # daran erkennt der Abgleich dieselbe Person in beiden Quellen. Gespeichert werden sie nicht.
    upn: str = ""
    sid: str = ""
    # Adresse für den Chat in Teams: der Anmeldename in Microsoft 365, '' ohne Konto dort. None: ließ sich diesmal
    # nicht ermitteln, der gespeicherte Stand bleibt
    teams: str | None = ""
    # Kennung des Kontos in Microsoft 365, für den Status aus Teams (app/presence.py); None wie bei `teams`
    m365_id: str | None = ""


# --- Felder und Spalten -------------------------------------------------------------------------------

def attribute_error(value: str) -> str:
    """Warum sich dieses Feld nicht eintragen lässt; leer, wenn es in Ordnung ist."""
    if not ATTRIBUTE.fullmatch(value):
        return "Erwartet wird der Name eines Feldes aus dem Verzeichnis, zum Beispiel extensionAttribute1."
    if set(value.lower().split(".")) & PRIVATE_ATTRIBUTES:
        return "Private Angaben und Kennwörter werden nicht gelesen."
    return ""


def m365_attributes(settings: Settings) -> dict[str, str]:
    """Feld des Eintrags -> Eigenschaft des Benutzers in Microsoft 365 (eingetragen, sonst die Vorgabe). Angaben
    ohne Feld fehlen."""
    found = {}
    for field, _label, default, _ldap in MAPPED:
        name = getattr(settings, f"phone_attr_m365_{field}").strip() or default
        if not name:
            continue
        # die fünfzehn Zusatzfelder aus dem Active Directory liegen in Microsoft 365 eine Ebene tiefer
        if re.fullmatch(r"extensionAttribute([1-9]|1[0-5])", name, re.IGNORECASE):
            name = f"onPremisesExtensionAttributes.extensionAttribute{name[18:]}"
        found[field] = name
    return found


def ldap_attributes(settings: Settings) -> dict[str, tuple[str, ...]]:
    """Feld des Eintrags -> Attribute im Active Directory; das erste gepflegte gilt."""
    return {field: ((custom,) if (custom := getattr(settings, f"phone_attr_ldap_{field}").strip()) else defaults)
            for field, _label, _m365, defaults in MAPPED}


def custom_attributes(settings: Settings, source: str) -> list[str]:
    """Die in der Verwaltung eingetragenen Felder einer Quelle (für Meldungen)."""
    names = (getattr(settings, f"phone_attr_{source}_{field}").strip() for field, *_ in MAPPED)
    return [name for name in names if name]


def _text(value) -> str:
    """Wert aus dem Verzeichnis als kurzer Text: bei mehreren der erste, Verschachteltes und Leeres als ''."""
    if isinstance(value, (list, tuple)):
        value = next((v for v in value if v not in (None, "", b"")), "")
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    if value is None or isinstance(value, (dict, list, tuple)):
        return ""
    return " ".join(str(value).split())[:120]


_AD_TIME = re.compile(r"(\d{14})(?:[.,]\d+)?Z")
_DAY = re.compile(r"(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})|(?P<d2>\d{1,2})\.(?P<m2>\d{1,2})\.(?P<y2>\d{4})")


def _when(value) -> datetime | None:
    """Zeitpunkt aus dem Verzeichnis: Microsoft 365 nennt ihn als ISO-Text, das Active Directory als
    `20261120081530.0Z` oder schon als Zeitpunkt. Ein von Hand gepflegtes Feld trägt oft nur den Tag (`2027-01-04`,
    `04.01.2027`); er beginnt um Mitternacht nach der Uhr des Servers. Unlesbares und Leeres als None."""
    if isinstance(value, (list, tuple)):
        value = next((v for v in value if v not in (None, "", b"")), None)
    if isinstance(value, bytes):
        value = value.decode("ascii", "replace")
    if isinstance(value, str):
        value = value.strip()
        ad, day = _AD_TIME.fullmatch(value), _DAY.fullmatch(value)
        try:
            if day:
                return datetime(int(day["y"] or day["y2"]), int(day["m"] or day["m2"]),
                                int(day["d"] or day["d2"])).astimezone()
            value = datetime.strptime(ad.group(1), "%Y%m%d%H%M%S") if ad else datetime.fromisoformat(value)
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _sid(value) -> str:
    """Kennung eines Kontos (objectSid) als Text `S-1-5-…`; das Active Directory liefert sie auch als Bytes."""
    if isinstance(value, (list, tuple)):
        value = next(iter(value), None)
    return sid_text(value) or ""


def _graph_value(user: dict, path: str) -> str:
    value = user
    for part in path.split("."):
        if not isinstance(value, dict):
            return ""
        value = next((v for k, v in value.items() if k.lower() == part.lower()), None)
    return _text(value)


def columns(settings: Settings) -> list[str]:
    """Gewählte Spalten in ihrer Reihenfolge, ohne Angabe die Vorgabe. Der Name steht immer in der Liste."""
    known = {key for key, _label, _field in COLUMNS}
    chosen = list(dict.fromkeys(k for k in (part.strip() for part in settings.phone_columns.split(",")) if k in known))
    chosen = chosen or list(DEFAULT_COLUMNS)
    return chosen if "name" in chosen else ["name", *chosen]


def visible_columns(settings: Settings, rows: list[dict]) -> list[dict]:
    """Spalten, wie die Liste sie zeigt: die gewählten, ohne die, in denen bei keinem Eintrag etwas steht."""
    by_key = {key: (label, field) for key, label, field in COLUMNS}
    return [{"key": key, "label": by_key[key][0]} for key in columns(settings)
            if key == "name" or any(r[by_key[key][1]] for r in rows)]


# --- Nummern ------------------------------------------------------------------------------------------

def digits(value: str | None) -> str:
    return re.sub(r"\D", "", value or "")


def extension_of(landline: str, extension: str, settings: Settings) -> str:
    """Durchwahl: das Feld ipPhone, wenn so eingestellt und gepflegt, sonst die letzten Ziffern der Festnetznummer."""
    if settings.phone_ext_source == "ipphone" and extension.strip():
        return extension.strip()
    return digits(landline)[-max(1, min(6, settings.phone_ext_digits)):]


def teams_ready(settings: Settings) -> bool:
    """Chat in Teams anbieten: eingeschaltet und Microsoft 365 angebunden."""
    return bool(settings.phone_teams and tenant_of(settings) and settings.oidc_client_id
                and settings.oidc_client_secret)


def teams_link(settings: Settings, address: str) -> str:
    """Verweis, der in Teams den Chat mit dieser Person öffnet; leer ohne Adresse oder ohne Microsoft 365."""
    if not address or not teams_ready(settings):
        return ""
    return f"{TEAMS_CHAT}?{urlencode({'tenantId': tenant_of(settings), 'users': address})}"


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


def full_name(honorific: str, name: str) -> str:
    """Name mit vorangestelltem Titel. Steht der Titel schon im Namen vorn (manche pflegen ihn im Anzeigenamen),
    nicht noch einmal."""
    honorific = honorific.strip()
    if not honorific or name.lower().startswith(honorific.lower()):
        return name
    return f"{honorific} {name}"


def vcard(row: dict) -> str:
    def esc(value: str) -> str:
        return value.replace("\\", "\\\\").replace("\r", "").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")
    lines = ["BEGIN:VCARD", "VERSION:3.0", f"FN:{esc(row['full_name'])}",
             f"N:{esc(row['name'])};;;{esc(row['honorific'])};"]
    if row["title"]:
        lines.append(f"TITLE:{esc(row['title'])}")
    if row.get("company") or row["department"]:
        lines.append(f"ORG:{esc(row.get('company') or '')};{esc(row['department'])}".rstrip(";"))
    if row["landline"]:
        lines.append(f"TEL;TYPE=WORK,VOICE:{esc(row['landline'])}")
    if row["mobile"]:
        lines.append(f"TEL;TYPE=CELL:{esc(row['mobile'])}")
    if row.get("fax"):
        lines.append(f"TEL;TYPE=WORK,FAX:{esc(row['fax'])}")
    if row["email"]:
        lines.append(f"EMAIL;TYPE=WORK:{esc(row['email'])}")
    return "\r\n".join([*lines, "END:VCARD", ""])


# --- Lesen für die Seiten -----------------------------------------------------------------------------

async def list_rows(conn: AsyncConnection, settings: Settings, user_id: int, with_topics: bool = True) -> list[dict]:
    """Alle Einträge, wie die Liste sie zeigt: mit Durchwahl, Anruf-Verweis und ausgeblendeter Mobilnummer.
    `with_topics`: mit den Tätigkeitsfeldern (Modul „Tätigkeitsfelder“, app/topics.py)."""
    result = await conn.execute(text(
        "SELECT e.id, e.source, e.kind, e.name, e.honorific, e.title, e.department, e.location, e.landline, e.mobile, e.extension, "
        "e.email, e.company, e.speed_dial, e.fax, e.teams, e.m365_id, e.updated_at, e.created_at, "
        "w.display_name AS updated_name, "
        "EXISTS (SELECT 1 FROM users u WHERE u.hide_mobile AND NOT u.email_self AND e.email <> '' "
        "AND lower(u.email) = lower(e.email)) "
        "AS hidden, EXISTS (SELECT 1 FROM phone_favorites f WHERE f.entry_id = e.id AND f.user_id = :u) AS fav, "
        "ph.id AS photo_id, ph.version AS photo_v, coalesce(pt.topics, '{}') AS topics "
        f"FROM phone_entries e LEFT JOIN users w ON w.id = e.updated_by {photos.JOIN.format(p='e')} "
        "LEFT JOIN person_topics pt ON e.email <> '' AND pt.email = lower(e.email)"), {"u": user_id})
    rows = []
    for r in result.mappings():
        mobile = "" if r["hidden"] and settings.phone_hide_mobile and r["source"] != "hand" else r["mobile"]
        ext = extension_of(r["landline"], r["extension"], settings)
        shown_topics = list(r["topics"]) if with_topics else []
        rows.append({
            "id": r["id"], "source": r["source"], "source_label": SOURCE_LABELS[r["source"]], "kind": r["kind"],
            "name": r["name"], "honorific": r["honorific"], "full_name": full_name(r["honorific"], r["name"]),
            "title": r["title"], "department": r["department"], "location": r["location"],
            "company": r["company"], "landline": r["landline"], "mobile": mobile, "email": r["email"], "ext": ext,
            "speed_dial": r["speed_dial"], "fax": r["fax"], "fav": r["fav"], "topics": shown_topics,
            "ini": initials(r["name"], r["kind"]), "photo": photos.url("/telefonliste", r["photo_id"], r["photo_v"]),
            "tel": tel_link(r["landline"] or mobile),
            "tel_landline": tel_link(r["landline"]), "tel_mobile": tel_link(mobile),
            "teams": teams_link(settings, r["teams"]),
            "account": bool(r["m365_id"]),  # Konto in Microsoft 365: nur dann gibt es einen Status aus Teams
            "hand": r["source"] == "hand", "created_at": r["created_at"],
            "note": (f"Von Hand gepflegt · {r['updated_name'] or 'unbekannt'} · {r['updated_at']:%d.%m.%Y}"
                     if r["source"] == "hand" else f"Aus {SOURCE_NAMES[r['source']]} · Änderungen dort pflegen"),
            "text": " ".join([r["honorific"], r["name"], r["title"], r["company"], r["department"], r["location"], ext, r["speed_dial"],
                              digits(r["speed_dial"]), digits(r["landline"]), digits(mobile), digits(r["fax"]),
                              *shown_topics]).lower(),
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


def _m365_account(user: dict, **values) -> Record:
    upn = (user.get("userPrincipalName") or "").strip()
    return Record("m365", user["id"].lower(), user.get("displayName") or user.get("mail") or user["id"],
                  email=(user.get("mail") or "").strip(), upn=upn, sid=_sid(user.get("onPremisesSecurityIdentifier")),
                  teams=upn, m365_id=user["id"].lower(), **values)


def _is_member(user: dict) -> bool:
    """Aktives Konto des Mandanten, kein Gast."""
    return user.get("accountEnabled") is not False and user.get("userType") != "Guest"


async def m365_accounts(app) -> list[Record]:
    """Alle aktiven Mitglieder des Mandanten, auch ohne Nummer: Einträge aus dem Active Directory finden darin ihr
    Konto in Microsoft 365."""
    users = await _graph_pages(app, f"{GRAPH}/users?$select={','.join(M365_ACCOUNT)}&$top=999", "Benutzer")
    return [_m365_account(u) for u in users if _is_member(u)]


async def fetch_m365(app, exclude_group: str = "") -> tuple[list[Record], bool, list[Record]]:
    """Aktive Mitglieder des Mandanten mit dienstlicher Nummer. Zweiter Wert: Ausschlussgruppe gefunden. Dritter:
    alle aktiven Mitglieder, auch die ohne Nummer und die der Ausschlussgruppe (wie `m365_accounts`)."""
    settings: Settings = app.state.settings
    mapped = m365_attributes(settings)
    select = ",".join(dict.fromkeys([*M365_FIELDS, *(path.split(".")[0] for path in mapped.values())]))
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
    try:
        users = await _graph_pages(app, f"{GRAPH}/users?$select={select}&$top=999", "Benutzer")
    except httpx.HTTPStatusError as exc:
        custom = custom_attributes(settings, "m365")
        if exc.response.status_code != 400 or not custom:
            raise
        # ein unbekanntes Feld lehnt Microsoft mit der ganzen Abfrage ab
        raise PhoneError(f"Microsoft 365 kennt ein eingetragenes Feld nicht ({', '.join(custom)}); es wurde nichts "
                         "geändert. Bitte unter Anbindungen › Telefonliste prüfen.") from None
    records = []
    accounts = []
    for u in users:
        if not _is_member(u):
            continue
        accounts.append(_m365_account(u))
        if u["id"].lower() in excluded:
            continue
        landline = next((p.strip() for p in (u.get("businessPhones") or []) if p and p.strip()), "")
        mobile = (u.get("mobilePhone") or "").strip()
        if not (landline or mobile):
            continue
        values = {field: _graph_value(u, path) for field, path in mapped.items()}
        records.append(_m365_account(u, landline=landline, mobile=mobile,
                                     **{**values, "joined": _when(values.get("joined"))}))
    return records, found, accounts


def fetch_ldap(authenticator, exclude_group: str = "") -> tuple[list[Record], bool]:
    """Aktive Benutzer unter der Suchbasis mit dienstlicher Nummer, seitenweise. Blockiert (Netzwerk)."""
    from ldap3.core.exceptions import LDAPAttributeError
    from ldap3.utils.conv import escape_filter_chars

    s = authenticator.settings
    mapped = ldap_attributes(s)
    attributes = list(dict.fromkeys([*LDAP_ATTRIBUTES, *(name for names in mapped.values() for name in names)]))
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
            try:
                conn.search(s.ldap_base_dn, LDAP_FILTER, attributes=attributes, paged_size=500, paged_cookie=cookie)
            except LDAPAttributeError:
                custom = custom_attributes(s, "ldap")
                if not custom:
                    raise
                raise PhoneError(f"Das Active Directory kennt ein eingetragenes Feld nicht ({', '.join(custom)}); es "
                                 "wurde nichts geändert. Bitte unter Anbindungen › Telefonliste prüfen.") from None
            for entry in conn.entries:
                # das Verzeichnis nennt die Attribute in seiner Schreibweise, eingetragen sind sie vielleicht anders
                a = {name.lower(): values for name, values in entry.entry_attributes_as_dict.items()}

                def first(*names: str, a: dict = a) -> str:
                    return next((value for value in (_text(a.get(name.lower())) for name in names) if value), "")

                if wanted and any(group_name(str(dn)) == wanted for dn in a.get("memberof") or []):
                    continue
                landline, mobile = first("telephoneNumber"), first("mobile")
                if not (landline or mobile):
                    continue
                values = {field: first(*names) for field, names in mapped.items()}
                records.append(Record("ldap", entry.entry_dn.lower(), first("displayName", "cn"), landline=landline,
                                      mobile=mobile, extension=first("ipPhone"), email=first("mail"),
                                      upn=first("userPrincipalName"), sid=_sid(a.get("objectsid")),
                                      **{**values, "joined": _when(values.get("joined"))}))
            controls = (conn.result or {}).get("controls") or {}
            cookie = ((controls.get("1.2.840.113556.1.4.319") or {}).get("value") or {}).get("cookie")
            if not cookie:
                break
    finally:
        conn.unbind()
    return records, found


def _keys(r: Record) -> list[str]:
    """Woran sich dieselbe Person in der anderen Quelle erkennen lässt, das Verlässlichste zuerst."""
    return [key for key in (r.sid and f"sid:{r.sid}", r.email and f"adresse:{r.email.lower()}",
                            r.upn and f"adresse:{r.upn.lower()}") if key]


def _addresses(r: Record) -> set[str]:
    return {value.lower() for value in (r.email, r.upn) if value}


def twin_index(records: list[Record]) -> dict[str, Record]:
    index: dict[str, Record] = {}
    for r in records:
        for key in _keys(r):
            index.setdefault(key, r)
    return index


def twin_of(r: Record, index: dict[str, Record]) -> Record | None:
    """Dieselbe Person in der anderen Quelle: gleiche Kennung aus dem Active Directory, sonst gleiche E-Mail-Adresse
    oder gleicher Anmeldename (auch über Kreuz). Nennen beide eine Kennung und sie ist verschieden, sind es zwei
    Konten – auch bei gleicher Adresse."""
    for key in _keys(r):
        twin = index.get(key)
        if twin is not None and not (r.sid and twin.sid and r.sid != twin.sid):
            return twin
    return None


def merge(first: list[Record], second: list[Record]) -> list[Record]:
    """Zwei Quellen zusammenführen, jede Person einmal. `first` hat Vorrang, Lücken füllt der Eintrag aus
    `second` – auch beim Eintrittsdatum. Wer aus `second` übrig bleibt und eine Adresse mit einem zusammengeführten
    Paar teilt (zweites Konto derselben Person), kommt nicht in die Liste."""
    index = twin_index(second)
    used: set[int] = set()
    taken: set[str] = set()
    merged = []
    for r in first:
        twin = twin_of(r, index)
        if twin is not None:
            used.add(id(twin))
            taken |= _addresses(r) | _addresses(twin)
            r = replace(r, **{f: getattr(r, f) or getattr(twin, f)
                              for f in ("honorific", "title", "department", "location", "company", "landline", "mobile", "extension",
                                        "speed_dial", "fax", "joined", "email", "teams", "m365_id")})
        merged.append(r)
    return merged + [r for r in second if id(r) not in used and not (_addresses(r) & taken)]


def with_teams(records: list[Record], accounts: list[Record] | None) -> list[Record]:
    """Einträge aus dem Active Directory bekommen die Adresse für Teams und die Kennung für den Status von ihrem
    Konto in Microsoft 365. Ohne Liste der Konten (None) ist offen, wer eines hat: Der gespeicherte Stand bleibt."""
    if accounts is None:
        return [replace(r, teams=None, m365_id=None) for r in records]
    index = twin_index(accounts)
    return [replace(r, teams=twin.teams if twin else "", m365_id=twin.m365_id if twin else "")
            for r in records for twin in (twin_of(r, index),)]


async def fetch(app) -> tuple[list[Record], dict[str, int]]:
    s: Settings = app.state.settings
    group = s.phone_exclude_group.strip()
    by_source: dict[str, list[Record]] = {}
    found = False
    accounts: list[Record] | None = None
    if s.phone_m365:
        by_source["m365"], hit, accounts = await fetch_m365(app, group)
        found |= hit
    if s.phone_ldap:
        if not app.state.ldap.enabled:
            raise PhoneError("Active Directory ist nicht eingerichtet (Anbindungen › Active Directory).")
        by_source["ldap"], hit = await asyncio.to_thread(fetch_ldap, app.state.ldap, group)
        found |= hit
        if teams_ready(s) or presence.ready(s):
            if accounts is None:
                # nur das Active Directory ist Quelle: Die Konten aus Microsoft 365 brauchen allein der Chat in
                # Teams und der Status. Antwortet Microsoft nicht, läuft der Abgleich trotzdem.
                try:
                    accounts = await m365_accounts(app)
                except (M365Error, httpx.HTTPError) as exc:
                    log.warning("Telefonliste: Konten aus Microsoft 365 für Teams nicht gelesen",
                                extra={"error": str(exc)})
            by_source["ldap"] = with_teams(by_source["ldap"], accounts)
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
            "INSERT INTO phone_entries (source, external_key, name, honorific, title, department, location, company, landline, "
            "mobile, extension, speed_dial, fax, email, teams, m365_id, joined_at, synced_at, updated_at) "
            "VALUES (:s, :k, :n, :h, :t, :d, :l, :c, :f, :m, :x, :q, :fax, :e, COALESCE(CAST(:tm AS text), ''), "
            "COALESCE(CAST(:mid AS text), ''), :j, :now, :now) "
            "ON CONFLICT (source, external_key) DO UPDATE SET name = EXCLUDED.name, honorific = EXCLUDED.honorific, "
            "title = EXCLUDED.title, "
            "department = EXCLUDED.department, location = EXCLUDED.location, company = EXCLUDED.company, "
            "landline = EXCLUDED.landline, mobile = EXCLUDED.mobile, extension = EXCLUDED.extension, "
            "speed_dial = EXCLUDED.speed_dial, fax = EXCLUDED.fax, "
            "teams = COALESCE(CAST(:tm AS text), phone_entries.teams), "
            "m365_id = COALESCE(CAST(:mid AS text), phone_entries.m365_id), "
            "email = EXCLUDED.email, joined_at = EXCLUDED.joined_at, synced_at = EXCLUDED.synced_at, "
            "updated_at = EXCLUDED.updated_at"),
            {"s": r.source, "k": r.key, "n": r.name, "h": r.honorific[:64], "t": r.title, "d": r.department, "l": r.location, "c": r.company,
             "f": r.landline, "m": r.mobile, "x": r.extension, "q": r.speed_dial[:40], "fax": r.fax[:40],
             "e": r.email, "tm": None if r.teams is None else r.teams[:200],
             "mid": None if r.m365_id is None else r.m365_id[:64], "j": r.joined, "now": now})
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
    await photos.after_sync(app, "phone_entries")
    return result


def next_due(settings: Settings, last: syncjobs.State, now: datetime) -> datetime | None:
    """Nach Plan alle phone_sync_minutes Minuten, gerechnet ab dem letzten Versuch (auch einem gescheiterten)."""
    if not (settings.phone_m365 or settings.phone_ldap) or settings.phone_sync_minutes <= 0:
        return None
    done = [t for t in (last.synced_at, last.tried_at) if t]
    return max(done) + timedelta(minutes=settings.phone_sync_minutes) if done else now


JOB = syncjobs.Job("phone", "Telefonliste", sync, next_due, known_errors=(PhoneError, M365Error))
