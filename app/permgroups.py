"""Berechtigungsgruppen: die Gruppen, über die Zugriff vergeben wird, und wer über sie entscheidet (C-148).

Zwei Bereiche, jeder mit eigenem Schalter (permreq_ad, permreq_m365; Microsoft 365 zählt nur, wenn auch die
Dateneigentümer von dort abgleichen, owners_m365 – siehe areas):

- **Active Directory**: alle Gruppen unter den eingetragenen Organisationseinheiten (permreq_ad_bases, eine oder
  mehrere; leer: die Suchbasis der Anmeldung). Gelesen werden Name, Eintrag (DN), Beschreibung und „Verwaltet von“
  (managedBy) mit Name und E-Mail-Adresse der dort eingetragenen Person.
- **Microsoft 365**: Teams und Microsoft-365-Gruppen mit ihren Besitzern.

Dazu die Personen beider Verzeichnisse, für die sich Zugriff beantragen lässt.

**Wer entscheidet** (permreq_owner_source):

- `verzeichnis` (Vorgabe): die Person aus „Verwaltet von“ bzw. der erste Besitzer der Gruppe in Microsoft 365.
- `modul`: der erste Dateneigentümer des Ortes, zu dem die Gruppe gehört (app/owners.py). Eine Gruppe aus dem Active
  Directory gehört zu einem Ort, wenn sie ihm einzeln zugeordnet ist oder ihr Name mit seinem „Namensanfang der
  Gruppen“ beginnt (der längste Anfang gilt, einzeln zugeordnet geht vor); eine Gruppe aus Microsoft 365 gehört zu
  ihrem Ort aus dem Abgleich der Dateneigentümer.

Es zählt immer genau eine Person. Hat sie keine E-Mail-Adresse oder kein Konto in der Anwendung, ist für die Gruppe
niemand zuständig: Dann entscheidet, wer Administrator ist oder wem das Antragsformular gehört (flows.may_act).

**Regeln** für alle Gruppen (Muster mit * und ?, ohne Groß- und Kleinschreibung): nicht zur Auswahl, nie beantragbar,
Begleitgruppen (Endung des Namens: kommt von selbst dazu, wenn eine Gruppe mit demselben Namensanfang beantragt wird)
und Anzeigenamen (Teil des Namens ersetzen; der Eintrag im Verzeichnis bleibt).

Die Anwendung liest nur. Mitgliedschaften trägt im Verzeichnis ein, wer einen Antrag umsetzt (app/flows.py).
"""

import asyncio
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from fnmatch import fnmatchcase

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import org, owners, syncjobs
from app.auth.ldap import PAGED
from app.config import Settings
from app.m365 import GRAPH, M365Error
from shared.ntacl import sid_text

log = logging.getLogger("kc.permgroups")

AREAS = (("ad", "Active Directory"), ("m365", "Microsoft 365"))
AREA_LABELS = dict(AREAS)
OWNER_SOURCES = (("verzeichnis", "Verzeichnis: „Verwaltet von“ (managedBy) bzw. Besitzer der Gruppe"),
                 ("modul", "Dateneigentümer: erster Eintrag am Ort der Gruppe"))
PAGES = 200  # je 500: höchstens 100.000 Einträge je Organisationseinheit
M365_KINDS = {"team": "Teams", "gruppe": "Microsoft-365-Gruppe"}


class PermGroupError(RuntimeError):
    """Abgleich oder Abfrage nicht möglich, mit einer Meldung für die Oberfläche."""


@dataclass(frozen=True)
class Group:
    key: str
    name: str
    dn: str = ""
    path: str = ""
    description: str = ""
    owner_name: str = ""
    owner_email: str = ""


@dataclass(frozen=True)
class Member:
    key: str
    name: str
    email: str = ""
    login: str = ""
    title: str = ""
    department: str = ""
    dn: str = ""
    sid: str = ""  # Kennung des Kontos im Active Directory (C-299)


def areas(settings: Settings) -> tuple[str, ...]:
    """Eingeschaltete Bereiche, in fester Reihenfolge. Microsoft 365 nur, wenn auch die Dateneigentümer Teams und
    Gruppen von dort abgleichen (owners_m365, C-301): Ist das aus, fragt nichts nach Gruppen aus Microsoft 365."""
    return tuple(key for key, on in (("ad", settings.permreq_ad),
                                     ("m365", settings.permreq_m365 and settings.owners_m365)) if on)


def bases(settings: Settings) -> list[str]:
    """Organisationseinheiten mit den Berechtigungsgruppen; ohne Eintrag die Suchbasis der Anmeldung."""
    found = list(dict.fromkeys(line.strip() for line in settings.permreq_ad_bases.splitlines() if line.strip()))
    return found or ([settings.ldap_base_dn] if settings.ldap_base_dn else [])


def scope_of(settings: Settings) -> str:
    """Wie weit eine gewählte Organisationseinheit reicht: mit allen untergeordneten oder nur sie selbst."""
    return "SUBTREE" if settings.permreq_ad_subtree else "LEVEL"


# --- Regeln -------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Rules:
    hide: tuple[str, ...] = ()
    never: tuple[str, ...] = ()
    companion: tuple[str, ...] = ()
    rename: tuple[tuple[str, str], ...] = ()

    def hidden(self, name: str) -> bool:
        return _matches(name, self.hide)

    def barred(self, name: str) -> bool:
        return _matches(name, self.never)

    def ending(self, name: str) -> str:
        """Die Endung, die den Namen zur Begleitgruppe macht (klein), sonst leer."""
        low = name.lower()
        return next((end for end in self.companion if low.endswith(end) and len(low) > len(end)), "")

    def display(self, name: str) -> str:
        """Anzeigename, ohne Groß- und Kleinschreibung: Steht links der ganze Name, gilt allein diese Zeile; sonst
        ersetzt jede Zeile ihren Teil des Namens, in der eingetragenen Reihenfolge."""
        low = name.lower()
        for old, new in self.rename:
            if old.lower() == low:
                return new
        for old, new in self.rename:
            name = re.sub(re.escape(old), lambda _m, new=new: new, name, flags=re.IGNORECASE)
        return name


def _lines(raw: str) -> list[str]:
    return [line.strip() for line in raw.splitlines() if line.strip()]


def _matches(name: str, patterns: tuple[str, ...]) -> bool:
    low = name.lower()
    return any(fnmatchcase(low, pattern) for pattern in patterns)


def rename_pairs(raw: str) -> list[tuple[str, str]]:
    """Zeilen „von => nach“; ValueError mit der Zeile, die nicht passt."""
    pairs = []
    for line in _lines(raw):
        old, arrow, new = line.partition("=>")
        if not arrow or not old.strip() or not new.strip():
            raise ValueError(line)
        pairs.append((old.strip(), new.strip()))
    return pairs


def rules(settings: Settings) -> Rules:
    try:
        rename = tuple(rename_pairs(settings.permreq_rename))
    except ValueError:
        rename = ()
    return Rules(tuple(p.lower() for p in _lines(settings.permreq_hide)),
                 tuple(p.lower() for p in _lines(settings.permreq_never)),
                 tuple(p.lower() for p in _lines(settings.permreq_companion)), rename)


def companions(chosen: list[dict], everything: list[dict], rule: Rules) -> list[dict]:
    """Begleitgruppen zu den gewählten Gruppen: Der Name ohne die Endung ist der Name einer gewählten Gruppe oder
    deren Anfang bis zu einer Wortgrenze (`Einkauf` + `_auflisten` zu `Einkauf_lesen`), verglichen
    ohne Trennzeichen wie bei den Orten. Nur im selben Bereich; was nie beantragbar ist, kommt auch so nicht dazu."""
    have = {g["id"] for g in chosen}
    names = [(g["area"], _starts(g["name"])) for g in chosen]
    found = []
    for group in everything:
        end = rule.ending(group["name"])
        if not end or group["id"] in have or rule.barred(group["name"]):
            continue
        base = plain(group["name"][:-len(end)])
        if base and any(area == group["area"] and base in starts for area, starts in names):
            found.append(group)
            have.add(group["id"])
    return found


# --- Active Directory lesen (blockiert: in einem eigenen Faden aufrufen) ---------------------------------

def split_dn(dn: str) -> list[str]:
    """Teile eines Eintrags; ein maskiertes Komma (\\,) trennt nicht."""
    parts, current, skip = [], "", False
    for char in dn:
        if skip:
            current += char
            skip = False
        elif char == "\\":
            current += char
            skip = True
        elif char == ",":
            parts.append(current.strip())
            current = ""
        else:
            current += char
    parts.append(current.strip())
    return [p for p in parts if p]


def _plain(value: str) -> str:
    """Wert eines Teils ohne Maskierung: „Müller\\, Anna“ -> „Müller, Anna“."""
    out, i = "", 0
    while i < len(value):
        if value[i] == "\\" and i + 2 < len(value) + 1:
            pair = value[i + 1:i + 3]
            if len(pair) == 2 and all(c in "0123456789abcdefABCDEF" for c in pair):
                out += chr(int(pair, 16))
                i += 3
                continue
            out += value[i + 1:i + 2]
            i += 2
            continue
        out += value[i]
        i += 1
    return out


def ou_path(dn: str) -> str:
    """Organisationseinheiten eines Eintrags von oben nach unten: „Gruppen / Dateiserver“."""
    units = [_plain(part[3:]) for part in split_dn(dn) if part[:3].upper() == "OU="]
    return " / ".join(reversed(units))


def units_below(dn: str, base_list: list[str]) -> list[str]:
    """Organisationseinheiten einer Gruppe unterhalb ihrer gewählten Organisationseinheit, von oben nach unten
    (für den Baum im Antrag). Bei mehreren gewählten steht der Name der gewählten vorn; liegt die Gruppe unter
    keiner, alle ihre Organisationseinheiten."""
    parts = split_dn(dn)[1:]
    low = [part.lower() for part in parts]
    best: list[str] = []
    for base in base_list:
        wanted = [part.lower() for part in split_dn(base)]
        if wanted and low[-len(wanted):] == wanted and len(wanted) > len(best):
            best = wanted
    inner = parts[:len(parts) - len(best)] if best else parts
    names = [_plain(part[3:]) for part in reversed(inner) if part[:3].upper() == "OU="]
    if best and len(base_list) > 1:
        names.insert(0, cn_of(",".join(parts[len(parts) - len(best):])))
    return names


def cn_of(dn: str) -> str:
    first = (split_dn(dn) or [""])[0]
    return _plain(first.split("=", 1)[-1]) if "=" in first else first


def _first(attributes: dict, name: str) -> str:
    """Wert eines Felds als Text; das Verzeichnis liefert Listen, je nach Schema auch einzelne Werte."""
    values = next((v for k, v in attributes.items() if k.lower() == name.lower()), None)
    if isinstance(values, (list, tuple)):
        values = values[0] if values else ""
    if isinstance(values, bytes):
        return values.decode("utf-8", "replace").strip()
    return str(values).strip() if values is not None else ""


def _guid(attributes: dict) -> str:
    """objectGUID als Text, klein; das Verzeichnis liefert sie als Bytes oder schon formatiert."""
    value = next((v for k, v in attributes.items() if k.lower() == "objectguid"), None)
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    if isinstance(value, bytes) and len(value) == 16:
        return str(uuid.UUID(bytes_le=value))
    return str(value).strip("{} ").lower() if value else ""


def _sid(attributes: dict) -> str:
    """objectSid als Text `S-1-5-…`; das Verzeichnis liefert sie als Bytes oder schon formatiert."""
    value = next((v for k, v in attributes.items() if k.lower() == "objectsid"), None)
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    return sid_text(value) or ""


def _bound(authenticator):
    s = authenticator.settings
    if not authenticator.enabled:
        raise PermGroupError("Das Active Directory ist nicht angebunden (Anbindungen › Anmeldung).")
    try:
        conn = authenticator._connect(s.ldap_bind_dn, s.ldap_bind_password)
        accepted = conn.bind()
    except Exception as exc:  # Name nicht auflösbar, Verbindung abgelehnt, Zertifikat, Zeitüberschreitung
        log.warning("Active Directory nicht erreichbar", extra={"grund": str(exc)[:200]})
        raise PermGroupError(f"Das Active Directory ist nicht erreichbar ({str(exc)[:120] or type(exc).__name__}).") from None
    if not accepted:
        conn.unbind()
        raise PermGroupError("Das Dienstkonto wurde vom Active Directory abgelehnt.")
    return conn


def _search(conn, base: str, query: str, attributes: list[str], scope: str = "SUBTREE"):
    """Alle Einträge unter base, seitenweise: (DN, Felder). scope LEVEL: nur die unmittelbar in base."""
    cookie = None
    for _ in range(PAGES):
        conn.search(base, query, search_scope=scope, attributes=attributes, paged_size=500, paged_cookie=cookie)
        for entry in conn.entries:
            yield entry.entry_dn, entry.entry_attributes_as_dict
        controls = (conn.result or {}).get("controls") or {}
        cookie = ((controls.get(PAGED) or {}).get("value") or {}).get("cookie")
        if not cookie:
            break


def _read(conn, dn: str, attributes: list[str]) -> dict | None:
    """Ein einzelner Eintrag; None, wenn es ihn nicht gibt oder das Dienstkonto ihn nicht lesen darf."""
    if not conn.search(dn, "(objectClass=*)", search_scope="BASE", attributes=attributes) or not conn.entries:
        return None
    return conn.entries[0].entry_attributes_as_dict


def domain_root(dn: str) -> str:
    """Wurzel der Domäne zu einem Eintrag: „OU=Benutzer,DC=firma,DC=local“ -> „DC=firma,DC=local“; sonst leer."""
    return ",".join(part for part in split_dn(dn) if part[:3].upper() == "DC=")


def ldap_units(authenticator) -> list[tuple[str, str]]:
    """Organisationseinheiten der ganzen Domäne zur Auswahl: (DN, Pfad), nach Pfad sortiert. Die
    Berechtigungsgruppen liegen oft neben der Suchbasis der Anmeldung, nicht darunter. Gibt die Wurzel dem
    Dienstkonto nichts, bleibt es bei denen unter der Suchbasis."""
    base = authenticator.settings.ldap_base_dn
    conn = _bound(authenticator)
    try:
        found: list[tuple[str, str]] = []
        for start in dict.fromkeys(b for b in (domain_root(base), base) if b):
            found = [(dn, ou_path(dn)) for dn, _ in _search(conn, start, "(objectClass=organizationalUnit)", ["ou"])]
            if found:
                break
    finally:
        conn.unbind()
    return sorted(found, key=lambda unit: unit[1].lower())


def unit_tree(units: list[tuple[str, str]]) -> list[dict]:
    """Die Organisationseinheiten als Baum für die Auswahl, von oben nach unten: dn, key (klein), name, depth,
    parent (key der übergeordneten, sonst leer) und children (hat untergeordnete)."""
    by_key = {dn.lower(): dn for dn, _ in units}
    below: dict[str, list[str]] = {}
    for key, dn in by_key.items():
        parent = ",".join(split_dn(dn)[1:]).lower()
        below.setdefault(parent if parent in by_key else "", []).append(key)
    found: list[dict] = []

    def walk(parent: str, depth: int) -> None:
        for key in sorted(below.get(parent, ()), key=lambda k: (cn_of(by_key[k]).lower(), k)):
            found.append({"dn": by_key[key], "key": key, "name": cn_of(by_key[key]), "depth": depth, "parent": parent,
                          "children": key in below})
            walk(key, depth + 1)

    walk("", 0)
    return found


def fetch_ad(authenticator, settings: Settings) -> tuple[list[Group], list[Member]]:
    """Gruppen unter den eingetragenen Organisationseinheiten mit „Verwaltet von“, dazu alle aktiven Benutzer."""
    units = bases(settings)
    if not units:
        raise PermGroupError("Keine Organisationseinheit für die Berechtigungsgruppen eingetragen.")
    conn = _bound(authenticator)
    try:
        raw: dict[str, tuple[str, dict]] = {}
        for base in units:
            before = len(raw)
            for dn, attributes in _search(conn, base, "(objectClass=group)",
                                          ["cn", "description", "managedBy", "objectGUID"], scope_of(settings)):
                raw.setdefault(_guid(attributes) or dn.lower(), (dn, attributes))
            if len(raw) == before and (conn.result or {}).get("result") not in (0, None):
                raise PermGroupError(f"Organisationseinheit nicht lesbar: {base} "
                                     f"({(conn.result or {}).get('description') or 'unbekannter Fehler'}).")
        managers: dict[str, tuple[str, str]] = {}
        groups = []
        for key, (dn, attributes) in raw.items():
            manager = _first(attributes, "managedBy")
            if manager and manager.lower() not in managers:
                person = _read(conn, manager, ["displayName", "cn", "mail"]) or {}
                managers[manager.lower()] = (_first(person, "displayName") or _first(person, "cn") or cn_of(manager),
                                             _first(person, "mail"))
            owner = managers.get(manager.lower(), ("", ""))
            groups.append(Group(key, _first(attributes, "cn") or cn_of(dn), dn, ou_path(dn),
                                _first(attributes, "description")[:300], owner[0], owner[1]))
        people = []
        for dn, attributes in _search(conn, settings.ldap_base_dn, org.LDAP_FILTER,
                                      ["displayName", "cn", "mail", "userPrincipalName", "title", "department",
                                       "objectSid"]):
            people.append(Member(dn.lower(), _first(attributes, "displayName") or _first(attributes, "cn") or cn_of(dn),
                                 _first(attributes, "mail"), _first(attributes, "userPrincipalName"),
                                 _first(attributes, "title"), _first(attributes, "department"), dn,
                                 _sid(attributes)))
    finally:
        conn.unbind()
    return groups, people


def ad_memberships(authenticator, settings: Settings, dn: str, *, nested: bool) -> set[str]:
    """Einträge (DN, klein) der Berechtigungsgruppen, in denen das Konto Mitglied ist. nested: auch über
    verschachtelte Gruppen (so, wie der Zugriff tatsächlich wirkt); sonst nur unmittelbar."""
    from ldap3.utils.conv import escape_filter_chars

    rule = ":1.2.840.113556.1.4.1941:" if nested else ""
    query = f"(&(objectClass=group)(member{rule}={escape_filter_chars(dn)}))"
    conn = _bound(authenticator)
    try:
        return {found.lower() for base in bases(settings)
                for found, _ in _search(conn, base, query, ["cn"], scope_of(settings))}
    finally:
        conn.unbind()


# --- Microsoft 365 lesen --------------------------------------------------------------------------------

async def fetch_m365(app) -> tuple[list[Group], list[Member]]:
    """Teams und Microsoft-365-Gruppen mit ihrem ersten Besitzer, dazu die Mitglieder des Mandanten. Ein Besitzer
    ohne Postfach hat keine E-Mail-Adresse: Dann steht sein Anmeldename, an dem sich sein Konto wiederfindet."""
    raw = await owners._list(app, owners.GROUPS_URL, "Gruppen") or []
    gate = asyncio.Semaphore(owners.PARALLEL)

    async def one(group: dict) -> Group:
        async with gate:
            people = await owners._group_owners(app, group["id"])
        first = people[0] if people else None
        kind = "team" if "Team" in (group.get("resourceProvisioningOptions") or []) else "gruppe"
        return Group(group["id"].lower(), (group.get("displayName") or "").strip() or group["id"], "", M365_KINDS[kind],
                     "", first.name if first else "", (first.email or first.login) if first else "")

    groups = list(await asyncio.gather(*(one(g) for g in raw if g.get("id"))))
    people = [Member(p.key, p.name, p.email, p.login, p.title, p.department, sid=p.sid)
              for p in await org.fetch_m365(app)]
    return groups, people


async def m365_memberships(app, user_id: str, *, nested: bool) -> set[str]:
    """Nummern (klein) der Gruppen, in denen das Konto Mitglied ist."""
    kind = "transitiveMemberOf" if nested else "memberOf"
    found = await owners._list(app, f"{GRAPH}/users/{user_id}/{kind}/microsoft.graph.group?$select=id&$top=999",
                               "Gruppen der Person", tolerate=(404,))
    if found is None:
        raise PermGroupError("Dieses Konto gibt es in Microsoft 365 nicht mehr.")
    return {g["id"].lower() for g in found if g.get("id")}


async def memberships(app, area: str, person: dict, *, nested: bool) -> set[str]:
    """Schlüssel, an dem sich die Gruppen einer Person wiederfinden: im Active Directory der Eintrag (DN, klein),
    in Microsoft 365 die Nummer. Passt zu `member_key` der Gruppen aus catalog()."""
    try:
        if area == "ad":
            return await asyncio.to_thread(ad_memberships, app.state.ldap, app.state.settings, person["dn"], nested=nested)
        return await m365_memberships(app, person["external_key"], nested=nested)
    except (PermGroupError, M365Error):
        raise
    except Exception as exc:
        log.warning("Mitgliedschaften nicht lesbar", extra={"bereich": area, "grund": str(exc)[:200]})
        raise PermGroupError(f"{AREA_LABELS[area]} ist gerade nicht erreichbar; die Gruppen der Person lassen sich "
                             "nicht lesen.") from None


# --- Abgleich -------------------------------------------------------------------------------------------

async def fetch(app) -> dict[str, tuple[list[Group], list[Member]]]:
    settings: Settings = app.state.settings
    found = {}
    if "ad" in areas(settings):
        found["ad"] = await asyncio.to_thread(fetch_ad, app.state.ldap, settings)
        if not found["ad"][0]:
            raise PermGroupError("Unter den eingetragenen Organisationseinheiten steht keine Gruppe; es wurde nichts "
                                 "geändert.")
    if "m365" in areas(settings):
        found["m365"] = await fetch_m365(app)
    if not found:
        raise PermGroupError("Weder Active Directory noch Microsoft 365 ist für Berechtigungsgruppen eingeschaltet.")
    return found


async def store(conn: AsyncConnection, found: dict[str, tuple[list[Group], list[Member]]]) -> dict[str, int]:
    """Abgleich in die Datenbank schreiben (in der Transaktion des Aufrufers). Die Zuordnung zu einem Ort bleibt.
    Ein ausgeschalteter Bereich verliert seine Gruppen und Personen."""
    now = datetime.now(UTC)
    for area, (groups, people) in found.items():
        for g in groups:
            await conn.execute(text(
                "INSERT INTO permission_groups (area, external_key, name, dn, path, description, owner_name, owner_email, "
                "synced_at) VALUES (:a, :k, :n, :dn, :p, :d, :on, :oe, :now) ON CONFLICT (area, external_key) DO UPDATE "
                "SET name = EXCLUDED.name, dn = EXCLUDED.dn, path = EXCLUDED.path, description = EXCLUDED.description, "
                "owner_name = EXCLUDED.owner_name, owner_email = EXCLUDED.owner_email, synced_at = EXCLUDED.synced_at"),
                {"a": area, "k": g.key, "n": g.name[:300], "dn": g.dn, "p": g.path[:500], "d": g.description,
                 "on": g.owner_name[:200], "oe": g.owner_email[:200], "now": now})
        for p in people:
            await conn.execute(text(
                "INSERT INTO permission_people (area, external_key, name, email, login, title, department, dn, sid, "
                "synced_at) VALUES (:a, :k, :n, :e, :l, :t, :d, :dn, :sid, :now) ON CONFLICT (area, external_key) "
                "DO UPDATE SET name = EXCLUDED.name, email = EXCLUDED.email, login = EXCLUDED.login, "
                "title = EXCLUDED.title, department = EXCLUDED.department, dn = EXCLUDED.dn, sid = EXCLUDED.sid, "
                "synced_at = EXCLUDED.synced_at"),
                {"a": area, "k": p.key, "n": p.name[:200], "e": p.email[:200], "l": p.login[:200], "t": p.title[:200],
                 "d": p.department[:200], "dn": p.dn, "sid": p.sid[:200], "now": now})
    removed = (await conn.execute(text("DELETE FROM permission_groups WHERE synced_at < :now"), {"now": now})).rowcount
    await conn.execute(text("DELETE FROM permission_people WHERE synced_at < :now"), {"now": now})
    await conn.execute(text("INSERT INTO meta (key, value) VALUES ('permreq_synced_at', :v) "
                            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"), {"v": now.isoformat()})
    groups = [g for area_groups, _ in found.values() for g in area_groups]
    return {"ad": len(found.get("ad", ([], []))[0]), "m365": len(found.get("m365", ([], []))[0]),
            "personen": sum(len(people) for _, people in found.values()),
            "ohne": sum(not g.owner_email for g in groups), "entfernt": removed}


async def sync(app) -> dict[str, int]:
    found = await fetch(app)
    async with app.state.engine.begin() as conn:
        counts = await store(conn, found)
    log.info("Berechtigungsgruppen abgeglichen", extra=counts)
    return counts


def next_due(settings: Settings, last: syncjobs.State, now: datetime) -> datetime | None:
    """Nach Plan einmal täglich zur eingestellten Uhrzeit; None: kein Abgleich nach Plan."""
    if not areas(settings) or not settings.permreq_sync_time:
        return None
    return syncjobs.daily_due(settings.permreq_sync_time, last, now)


JOB = syncjobs.Job("permreq", "Berechtigungsgruppen", sync, next_due, known_errors=(PermGroupError, M365Error))


# --- Lesen für die Seiten -------------------------------------------------------------------------------

def plain(name: str) -> str:
    """Nur Buchstaben und Ziffern, klein: So werden Namensanfang und Gruppenname verglichen, damit Trennzeichen
    (`_`, `-`, Leerzeichen, `\\`, `>`) keine Rolle spielen."""
    return "".join(ch for ch in name.lower() if ch.isalnum())


def _starts(name: str) -> list[str]:
    """Alle Anfänge eines Gruppennamens, die an einer Wortgrenze enden, in der Form von plain(); der längste zuerst.
    Eine Wortgrenze ist jedes Zeichen, das weder Buchstabe noch Ziffer ist, und der Wechsel von klein zu groß
    (FsEinkaufLesen): Die Schreibweise der Gruppen ist Sache des Hauses, nicht der Anwendung."""
    found, word, last = [], "", ""
    for ch in name:
        if ch.isalnum():
            if word and last.islower() and ch.isupper():
                found.append(word)
            word += ch.lower()
        elif word and (not found or found[-1] != word):
            found.append(word)
        last = ch
    if word and (not found or found[-1] != word):
        found.append(word)
    return found[::-1]


def _place_of(group: dict, explicit: dict[int, dict], prefixes: dict[str, dict], m365: dict[str, dict],
              display: str = "", patterns: tuple[tuple[str, dict], ...] = ()) -> dict | None:
    """Ort der Dateneigentümer, zu dem die Gruppe gehört. Der Namensanfang gilt für den Namen im Verzeichnis und
    für den Anzeigenamen (display): Orte heißen oft wie die Anzeige, nicht wie die Gruppe im Verzeichnis (B-39).
    Es gilt der längste Anfang, der an einer Wortgrenze endet; Trennzeichen zählen nicht (B-40)."""
    if group["area"] == "m365":
        return m365.get(f"g:{group['external_key']}")
    if group["location_id"] in explicit:
        return explicit[group["location_id"]]
    names = list(dict.fromkeys((group["name"], display or group["name"])))
    best = ""
    for name in names:
        best = max(best, next((start for start in _starts(name) if start in prefixes), ""), key=len)
    # ein eingetragenes Muster (mit * oder ?) gilt für den ganzen Namen; es zählt, wie viel es festlegt
    weight, place = len(best), prefixes.get(best) if best else None
    for pattern, target in patterns:
        if len(plain(pattern)) >= max(weight, 1) and any(fnmatchcase(name.lower(), pattern) for name in names):
            weight, place = len(plain(pattern)), target
    return place


async def _places(conn: AsyncConnection) -> tuple[dict[int, dict], dict[str, dict], dict[str, dict], tuple]:
    """Orte der Dateneigentümer mit ihrem ersten Eigentümer (Reihenfolge wie in der Liste), die Namensanfänge
    (in der Form von plain()), über die Gruppen zu ihnen gehören, und die eingetragenen Muster (Muster klein, Ort),
    das genaueste zuerst."""
    first: dict[int, dict] = {}
    for o in (await conn.execute(text(
            "SELECT location_id, name, email FROM data_owners ORDER BY position, lower(name), id"))).mappings():
        first.setdefault(o["location_id"], {"name": o["name"], "email": o["email"]})
    explicit, m365 = {}, {}
    stated: dict[str, dict] = {}
    patterns: list[tuple[str, dict]] = []
    by_name: dict[str, list[dict]] = {}
    for r in (await conn.execute(text(
            "SELECT id, source, external_key, kind, name, path, group_prefix FROM data_locations ORDER BY id"))).mappings():
        place = {"id": r["id"], "name": r["name"], "owner": first.get(r["id"])}
        explicit[r["id"]] = place
        if any(sign in r["group_prefix"] for sign in "*?"):
            patterns.append((" ".join(r["group_prefix"].split()).lower(), place))
        elif plain(r["group_prefix"]):
            stated.setdefault(plain(r["group_prefix"]), place)
        elif r["source"] == "hand" and r["kind"] == "verzeichnis":
            # ohne eingetragenen Namensanfang: der Name des Verzeichnisses und sein Pfad, auch ab jedem Ordner darin
            # (C-157, B-40): „Einkauf > Archiv“ oder Einkauf\Archiv passt auf Einkauf_Archiv_lesen
            for start in dict.fromkeys([plain(r["name"]), *folder_starts(r["path"] or "")]):
                if start:
                    by_name.setdefault(start, []).append(place)
        if r["source"] == "m365" and r["external_key"]:
            m365[r["external_key"]] = place
    # ein Anfang aus Name oder Pfad zählt nur, wenn er auf genau einen Ort zeigt (zwei Ordner „Archiv“: keiner);
    # der eingetragene geht ihm vor
    prefixes = {start: places[0] for start, places in by_name.items() if len(places) == 1}
    prefixes.update(stated)
    patterns.sort(key=lambda item: -len(plain(item[0])))
    return explicit, prefixes, m365, tuple(patterns)


def folder_starts(path: str) -> list[str]:
    """Namensanfänge aus einem Pfad, in der Form von plain(): die Ordner ab jeder Stelle bis zum letzten, der
    längste zuerst (a\\b\\c: abc, bc, c). Für eine Adresse (https://…) keine."""
    if "://" in path:
        return []
    parts = [plain(part) for part in re.split(r"[\\/]+", path.strip())]
    parts = [part for part in parts if part]
    return ["".join(parts[i:]) for i in range(len(parts))]


async def catalog(conn: AsyncConnection, settings: Settings, only: str | None = None) -> list[dict]:
    """Alle Gruppen der eingeschalteten Bereiche, wie Antrag und Übersicht sie brauchen: Anzeigename, Ort, wer
    entscheidet, und was die Regeln über sie sagen. Nach Bereich, Pfad und Name sortiert."""
    wanted = [a for a in areas(settings) if only in (None, a)]
    if not wanted:
        return []
    rule = rules(settings)
    module = settings.permreq_owner_source == "modul"
    explicit, prefixes, m365, patterns = await _places(conn) if module else ({}, {}, {}, ())
    accounts = {e for e in (await conn.execute(text(  # wie account_is: E-Mail, bei Microsoft 365 der Anmeldename
        "SELECT lower(email) FROM users WHERE active AND email IS NOT NULL AND email <> '' AND NOT email_self UNION "
        "SELECT lower(username) FROM users WHERE active AND auth_provider = 'oidc'"))).scalars()}
    found = []
    for r in (await conn.execute(text(
            "SELECT id, area, external_key, name, dn, path, description, owner_name, owner_email, location_id "
            "FROM permission_groups WHERE area = ANY(:a)"), {"a": wanted})).mappings():
        group = dict(r)
        place = _place_of(group, explicit, prefixes, m365, rule.display(r["name"]), patterns) if module else None
        if module:
            owner = (place or {}).get("owner") or {}
            group["owner_name"], group["owner_email"] = owner.get("name", ""), owner.get("email", "")
        group.update(
            display=rule.display(r["name"]), place=place["name"] if place else "", place_id=place["id"] if place else None,
            section=(place["name"] if place else "") if module and r["area"] == "ad" else r["path"],
            member_key=r["dn"].lower() if r["area"] == "ad" else r["external_key"],
            hidden=rule.hidden(r["name"]), barred=rule.barred(r["name"]), companion=bool(rule.ending(r["name"])),
            has_account=bool(group["owner_email"]) and group["owner_email"].lower() in accounts)
        found.append(group)
    return sorted(found, key=lambda g: (g["area"] != "ad", g["section"].lower(), g["display"].lower(), g["id"]))


_PERSON = "id, area, external_key, name, email, login, title, department, dn, sid"


async def people(conn: AsyncConnection, settings: Settings, area: str) -> list[dict]:
    if area not in areas(settings):
        return []
    return [dict(r) for r in (await conn.execute(text(
        f"SELECT {_PERSON} FROM permission_people WHERE area = :a ORDER BY lower(name), id"), {"a": area})).mappings()]


async def person(conn: AsyncConnection, settings: Settings, area: str, person_id: int) -> dict | None:
    if area not in areas(settings):
        return None
    row = (await conn.execute(text(
        f"SELECT {_PERSON} FROM permission_people WHERE id = :p AND area = :a"),
        {"p": person_id, "a": area})).mappings().one_or_none()
    return dict(row) if row else None


# --- Dieselbe Person in beiden Verzeichnissen (C-299) -----------------------------------------------------

def _twin_keys(p: dict) -> list[str]:
    """Woran sich dieselbe Person im anderen Verzeichnis erkennen lässt, das Verlässlichste zuerst (wie in der
    Telefonliste, phones.twin_of)."""
    return [key for key in (p["sid"] and f"sid:{p['sid']}", p["email"] and f"adresse:{p['email'].lower()}",
                            p["login"] and f"adresse:{p['login'].lower()}") if key]


def twins(first: list[dict], second: list[dict]) -> dict[int, dict]:
    """Je Person aus first (Nummer) ihr Konto in second: gleiche Kennung aus dem Active Directory (so gleicht die
    Synchronisierung die Konten ab), sonst gleiche E-Mail-Adresse oder gleicher Anmeldename, auch über Kreuz. Nennen
    beide eine Kennung und sie ist verschieden, sind es zwei Konten – auch bei gleicher Adresse. Jedes Konto aus
    second gehört zu höchstens einer Person."""
    index: dict[str, dict] = {}
    for p in second:
        for key in _twin_keys(p):
            index.setdefault(key, p)
    found, taken = {}, set()
    for p in first:
        for key in _twin_keys(p):
            twin = index.get(key)
            if twin is not None and twin["id"] not in taken and not (p["sid"] and twin["sid"] and p["sid"] != twin["sid"]):
                found[p["id"]] = twin
                taken.add(twin["id"])
                break
    return found


async def everyone(conn: AsyncConnection, settings: Settings) -> list[dict]:
    """Die Personen aller eingeschalteten Verzeichnisse, jede einmal: Wer in beiden steht, mit dem Eintrag aus dem
    Active Directory. Jeder Eintrag trägt unter accounts sein Konto je Verzeichnis ({"ad": …, "m365": …}; fehlt
    eines, hat die Person dort keines)."""
    ad, m365 = await people(conn, settings, "ad"), await people(conn, settings, "m365")
    pairs = twins(ad, m365)
    paired = {twin["id"] for twin in pairs.values()}
    found = [{**p, "accounts": {"ad": p, **({"m365": pairs[p["id"]]} if p["id"] in pairs else {})}} for p in ad]
    found += [{**p, "accounts": {"m365": p}} for p in m365 if p["id"] not in paired]
    return sorted(found, key=lambda p: (p["name"].lower(), p["id"]))


async def sync_state(conn: AsyncConnection) -> syncjobs.State:
    return await syncjobs.state(conn, JOB)


# --- Zuordnung zum Ort (nur mit permreq_owner_source = modul) ------------------------------------------

def uses_places(settings: Settings) -> bool:
    """Gruppen aus dem Active Directory werden Orten der Dateneigentümer zugeordnet."""
    return settings.permreq_ad and settings.permreq_owner_source == "modul"


async def assigned(conn: AsyncConnection, location_id: int) -> list[str]:
    """Namen der Gruppen, die dem Ort einzeln zugeordnet sind."""
    return list((await conn.execute(text(
        "SELECT name FROM permission_groups WHERE area = 'ad' AND location_id = :l ORDER BY lower(name)"),
        {"l": location_id})).scalars())


async def assign(conn: AsyncConnection, location_id: int, prefix: str, names: list[str]) -> None:
    """Namensanfang und einzeln zugeordnete Gruppen eines Ortes ersetzen. PermGroupError: Gruppe unbekannt."""
    wanted = list(dict.fromkeys(" ".join(n.split()) for n in names if n.strip()))
    known = {r.name.lower(): r.id for r in await conn.execute(text(
        "SELECT id, name FROM permission_groups WHERE area = 'ad'"))}
    missing = [n for n in wanted if n.lower() not in known]
    if missing:
        raise PermGroupError(f"Die Gruppe „{missing[0]}“ gibt es unter den Berechtigungsgruppen nicht.")
    ids = [known[n.lower()] for n in wanted]
    await conn.execute(text("UPDATE data_locations SET group_prefix = :p WHERE id = :l"),
                       {"p": " ".join(prefix.split())[:200], "l": location_id})
    await conn.execute(text("UPDATE permission_groups SET location_id = NULL WHERE location_id = :l "
                            "AND NOT (id = ANY(:ids))"), {"l": location_id, "ids": ids})
    await conn.execute(text("UPDATE permission_groups SET location_id = :l WHERE id = ANY(:ids)"),
                       {"l": location_id, "ids": ids})


async def by_place(conn: AsyncConnection, settings: Settings) -> dict[int, list[str]]:
    """Anzeigenamen der Gruppen je Ort (einzeln zugeordnet oder über den Namensanfang)."""
    found: dict[int, list[str]] = {}
    for group in await catalog(conn, settings, "ad") if uses_places(settings) else []:
        if group["place_id"]:
            found.setdefault(group["place_id"], []).append(group["display"])
    return found


# --- Konten und Auswahl für Anträge (app/formpicks.py, app/flows.py) ---------------------------------------

MAX_GROUPS = 200  # so viele Gruppen fasst ein Antrag


def account_is(address: str) -> str:
    """SQL: Das Konto `o` gehört zu dieser Adresse (klein). Es zählt seine E-Mail-Adresse, außer einer selbst
    eingetragenen (B-59); bei Konten aus Microsoft 365 auch der Anmeldename, denn ohne Postfach liefert Microsoft
    keine E-Mail-Adresse."""
    return (f"((o.email IS NOT NULL AND NOT o.email_self AND lower(o.email) = {address}) "
            f"OR (o.auth_provider = 'oidc' AND lower(o.username) = {address}))")


async def addresses_of(conn: AsyncConnection, user_id: int) -> set[str]:
    """Adressen (klein), unter denen dieses Konto als Eigentümer oder Empfänger eingetragen sein kann. Eine selbst
    eingetragene Adresse zählt nicht, bis die Verwaltung sie bestätigt hat (B-68): `is_listed` prüft nur im Moment
    des Eintragens – wer sich die Adresse eines künftigen Eigentümers vorab eintrug, entschied später über dessen
    Gruppen."""
    row = (await conn.execute(text("SELECT CASE WHEN email_self THEN '' ELSE coalesce(email, '') END AS email, username, "
                                   "auth_provider FROM users WHERE id = :u"), {"u": user_id})).one_or_none()
    if row is None:
        return set()
    found = {row.email.strip().lower(), row.username.strip().lower() if row.auth_provider == "oidc" else ""}
    return found - {""}


async def is_listed(conn: AsyncConnection, email: str, user_id: int) -> bool:
    """Steht diese Adresse als Eigentümer einer Gruppe, als Person im Verzeichnis oder an einer offenen Position
    eines Antrags, ohne schon die des Kontos zu sein? Dann darf sich niemand sie selbst eintragen (Konto ›
    E-Mail-Adresse): Mit ihr käme die Entscheidung über fremde Gruppen."""
    return bool((await conn.execute(text(
        "SELECT 1 FROM users u WHERE u.id = :u AND lower(coalesce(u.email, '')) <> :e AND ("
        "EXISTS (SELECT 1 FROM permission_groups g WHERE lower(g.owner_email) = :e) OR "
        "EXISTS (SELECT 1 FROM permission_people p WHERE lower(p.email) = :e OR lower(p.login) = :e) OR "
        "EXISTS (SELECT 1 FROM data_owners d WHERE lower(d.email) = :e) OR "
        "EXISTS (SELECT 1 FROM form_items i WHERE lower(i.owner_email) = :e "
        "        AND i.state = 'ausstehend'))"), {"u": user_id, "e": email.strip().lower()})).scalar_one_or_none())


async def offer(conn: AsyncConnection, settings: Settings, area: str, held: set[str],
                theirs: set[str] | None = None) -> dict:
    """Was sich für eine Person beantragen lässt. held: ihre Gruppen (auch verschachtelt); theirs: die Gruppen der
    Person, deren Rechte sie bekommen soll („Wie eine andere Person“), sonst None.

    groups: die Auswahl; open: alles, was die Person noch nicht hat und beantragbar ist (für Begleitgruppen)."""
    groups = await catalog(conn, settings, area)
    free = [g for g in groups if g["member_key"] not in held and not g["barred"]]
    if theirs is None:
        choice = [g for g in free if not g["hidden"] and not g["companion"]]
    else:
        choice = [g for g in free if g["member_key"] in theirs]
    return {"groups": choice, "open": free, "held": sum(g["member_key"] in held for g in groups)}
