"""Dateneigentümer: wer für ein Verzeichnis, eine SharePoint-Seite, ein Team oder eine Microsoft-365-Gruppe
verantwortlich ist, mit E-Mail-Adresse und Telefonnummer.

Ein Ort (data_locations) hat beliebig viele Eigentümer (data_owners).

- **Microsoft 365** (Abgleich nach Plan oder auf Knopfdruck): Jede Microsoft-365-Gruppe ist ein Ort, mit Teams als
  „Teams“, sonst als „Microsoft-365-Gruppe“; ihre Besitzer in Microsoft 365 sind die Eigentümer. SharePoint-Seiten
  ohne Gruppe (Kommunikationsseiten, Seiten privater Kanäle) werden als Ort aufgenommen, aber ohne Eigentümer:
  Microsoft Graph gibt die Besitzer solcher Seiten nicht heraus. OneDrive gehört dem jeweiligen Benutzer und steht
  nicht in der Liste.
- **Verzeichnisse** eines Dateiservers trägt man von Hand ein. Windows kennt kein Feld „Dateneigentümer“: Der
  NTFS-Besitzer eines Ordners ist, wer ihn angelegt hat (meist die Administratoren). Die eingebundenen Freigaben
  stehen deshalb als Vorschlag in der Liste, sichtbar nur für die, die Dateneigentümer eintragen dürfen.

Von Hand lassen sich auch Orte aus Microsoft 365 ergänzen (weitere Eigentümer, Hinweis) oder ausblenden; das
übersteht den Abgleich. Fehlt einem Eigentümer die Telefonnummer, zeigt die Liste die aus der Telefonliste (gleiche
E-Mail-Adresse).

**Testzustand** (C-305): Ein Administrator lässt Anträge vorübergehend statt an die Dateneigentümer – und an die
Zuständigen aus eigenen Listen und Katalogen – an ein Konto gehen (stand_in), um Abläufe zu erproben. Das ist eine Umleitung, kein Ersetzen: Kein Eintrag wird geändert – weder
abgeglichene noch von Hand eingetragene Eigentümer –, mit dem Ende des Testzustands gilt wieder jeder, wie er steht.
"""

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import phones, syncjobs
from app.config import Settings
from app.m365 import GRAPH, M365Error, app_token
from shared.smb import unc_of_stored

log = logging.getLogger("kc.owners")

KINDS = (("verzeichnis", "Verzeichnis"), ("sharepoint", "SharePoint"), ("team", "Teams"),
         ("gruppe", "Microsoft-365-Gruppe"))
KIND_LABELS = dict(KINDS)
SOURCE_LABELS = {"m365": "M365", "hand": "Von Hand"}
PARALLEL = 6  # so viele Anfragen an Microsoft Graph laufen zugleich
OWNER_FIELDS = "id,displayName,mail,userPrincipalName,businessPhones,mobilePhone,accountEnabled"
GROUPS_URL = (f"{GRAPH}/groups?$filter=groupTypes/any(c:c eq 'Unified')"
              "&$select=id,displayName,resourceProvisioningOptions&$top=999")
SITES_URL = f"{GRAPH}/sites/getAllSites?$select=id,displayName,webUrl,isPersonalSite&$top=999"


class OwnerError(RuntimeError):
    """Abgleich nicht möglich, mit einer Meldung für die Oberfläche."""


@dataclass(frozen=True)
class Person:
    key: str
    name: str
    email: str = ""
    phone: str = ""
    mobile: str = ""
    login: str = ""  # Anmeldename (userPrincipalName): Konten ohne Postfach haben keine E-Mail-Adresse


@dataclass(frozen=True)
class Place:
    key: str  # g:<Gruppe> oder s:<Seite>
    kind: str
    name: str
    url: str = ""
    owners: tuple[Person, ...] = ()


# --- Aus Microsoft 365 lesen --------------------------------------------------------------------------

async def _request(app, url: str, extra: dict | None = None):
    """Eine Anfrage; bremst Microsoft (429, 503, 504), wird wie verlangt gewartet und wiederholt."""
    headers = {"Authorization": f"Bearer {await app_token(app)}", **(extra or {})}
    for attempt in range(4):
        response = await app.state.http.get(url, headers=headers, timeout=20)
        if response.status_code not in (429, 503, 504) or attempt == 3:
            break
        try:
            wait = float(response.headers.get("Retry-After") or 2 ** attempt)
        except ValueError:
            wait = 2 ** attempt
        await asyncio.sleep(min(wait, 30))
    return response


def _checked(response, what: str, tolerate: tuple[int, ...]) -> dict | None:
    if response.status_code in tolerate:
        return None
    if response.status_code == 403:
        raise M365Error(f"Microsoft verweigert das Lesen der {what}: unter Anbindungen › Microsoft 365 "
                        "„Schlüssel erneuern“ wählen, das trägt das Recht nach.")
    response.raise_for_status()
    return response.json()


async def _list(app, url: str, what: str, extra: dict | None = None, tolerate: tuple[int, ...] = ()) -> list | None:
    """Alle Seiten einer Liste. None: Microsoft hat mit einem der geduldeten Statuscodes geantwortet."""
    items: list[dict] = []
    for _ in range(200):
        data = _checked(await _request(app, url, extra), what, tolerate)
        if data is None:
            return None
        items += data.get("value", [])
        url = data.get("@odata.nextLink")
        if not url:
            break
    return items


def _person(raw: dict) -> Person | None:
    """Besitzer einer Gruppe: nur Benutzer mit aktivem Konto (keine Apps, keine gesperrten Konten)."""
    if raw.get("@odata.type", "#microsoft.graph.user") != "#microsoft.graph.user" or raw.get("accountEnabled") is False:
        return None
    mail = (raw.get("mail") or "").strip()
    name = (raw.get("displayName") or mail or raw.get("userPrincipalName") or "").strip()
    if not (raw.get("id") and name):
        return None
    landline = next((p.strip() for p in (raw.get("businessPhones") or []) if p and p.strip()), "")
    return Person(raw["id"].lower(), name, mail, landline, (raw.get("mobilePhone") or "").strip(),
                  (raw.get("userPrincipalName") or "").strip())


async def _group_owners(app, group_id: str) -> tuple[Person, ...]:
    """Besitzer der Gruppe. Die Auswahl der Felder verlangt bei dieser Abfrage die erweiterte Suche von Graph
    (ConsistencyLevel, $count); lehnt Microsoft das ab, kommt die Abfrage ohne Auswahl (liefert dieselben Felder
    bis auf den Kontostatus)."""
    base = f"{GRAPH}/groups/{group_id}/owners"
    found = await _list(app, f"{base}?$select={OWNER_FIELDS}&$count=true&$top=999", "Besitzer der Gruppen",
                        {"ConsistencyLevel": "eventual"}, tolerate=(400, 404))
    if found is None:
        found = await _list(app, base, "Besitzer der Gruppen", tolerate=(404,)) or []
    people = [p for p in map(_person, found) if p]
    return tuple(sorted(people, key=lambda p: p.name.lower()))


async def fetch_m365(app) -> list[Place]:
    """Teams, Microsoft-365-Gruppen und SharePoint-Seiten ohne Gruppe, mit den Besitzern der Gruppen."""
    groups = await _list(app, GROUPS_URL, "Gruppen") or []
    gate = asyncio.Semaphore(PARALLEL)

    async def group_place(group: dict) -> tuple[Place, str]:
        async with gate:
            owners = await _group_owners(app, group["id"])
            # Gruppe ohne Seite (noch nicht angelegt): 400 oder 404
            site = _checked(await _request(app, f"{GRAPH}/groups/{group['id']}/sites/root?$select=id,webUrl"),
                            "SharePoint-Seiten", (400, 404)) or {}
        kind = "team" if "Team" in (group.get("resourceProvisioningOptions") or []) else "gruppe"
        name = (group.get("displayName") or "").strip() or group["id"]
        return Place(f"g:{group['id'].lower()}", kind, name, site.get("webUrl") or "", owners), (site.get("id") or "").lower()

    found = await asyncio.gather(*(group_place(g) for g in groups if g.get("id")))
    places = [place for place, _site in found]
    group_sites = {site for _place, site in found if site}
    for site in await _list(app, SITES_URL, "SharePoint-Seiten") or []:
        url = site.get("webUrl") or ""
        if site.get("isPersonalSite") or "-my.sharepoint.com" in url.lower() or site["id"].lower() in group_sites:
            continue  # OneDrive gehört dem Benutzer; Seiten von Gruppen stehen schon bei der Gruppe
        places.append(Place(f"s:{site['id'].lower()}", "sharepoint", (site.get("displayName") or "").strip() or url, url))
    return places


# --- Speichern ----------------------------------------------------------------------------------------

async def store(conn: AsyncConnection, places: list[Place]) -> dict[str, int]:
    """Abgleich in die Datenbank schreiben (in der Transaktion des Aufrufers). Was von Hand ergänzt wurde (weitere
    Eigentümer, Hinweis, ausgeblendet), bleibt."""
    now = datetime.now(UTC)
    for place in places:
        location_id = (await conn.execute(text(
            "INSERT INTO data_locations (source, external_key, kind, name, path, synced_at) "
            "VALUES ('m365', :k, :kind, :n, :p, :now) ON CONFLICT (source, external_key) DO UPDATE SET "
            "kind = EXCLUDED.kind, name = EXCLUDED.name, path = EXCLUDED.path, synced_at = EXCLUDED.synced_at "
            "RETURNING id"), {"k": place.key, "kind": place.kind, "n": place.name[:200], "p": place.url, "now": now}
        )).scalar_one()
        for person in place.owners:
            # Der Rang am Ort wird von Hand belegt (save): Wer schon da ist, behält ihn, wer neu ist, kommt ans Ende
            await conn.execute(text(
                "INSERT INTO data_owners (location_id, source, external_key, name, email, phone, mobile, position) "
                "VALUES (:l, 'm365', :k, :n, :e, :f, :m, (SELECT coalesce(max(position), -1) + 1 FROM data_owners "
                "WHERE location_id = :l)) ON CONFLICT (location_id, source, external_key) "
                "DO UPDATE SET name = EXCLUDED.name, email = EXCLUDED.email, phone = EXCLUDED.phone, "
                "mobile = EXCLUDED.mobile"),
                {"l": location_id, "k": person.key, "n": person.name[:120], "e": person.email, "f": person.phone,
                 "m": person.mobile})
        await conn.execute(text("DELETE FROM data_owners WHERE location_id = :l AND source = 'm365' "
                                "AND NOT (external_key = ANY(CAST(:keys AS text[])))"),
                           {"l": location_id, "keys": [p.key for p in place.owners]})
    removed = (await conn.execute(text(
        "DELETE FROM data_locations WHERE source = 'm365' AND (synced_at IS NULL OR synced_at < :now)"),
        {"now": now})).rowcount
    await conn.execute(text("INSERT INTO meta (key, value) VALUES ('owners_synced_at', :v) "
                            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"), {"v": now.isoformat()})
    return {"orte": len(places), "teams": sum(p.kind == "team" for p in places),
            "gruppen": sum(p.kind == "gruppe" for p in places), "seiten": sum(p.kind == "sharepoint" for p in places),
            "ohne": sum(not p.owners for p in places), "entfernt": removed}


async def sync(app) -> dict[str, int]:
    places = await fetch_m365(app)
    if not places:
        raise OwnerError("Microsoft 365 lieferte keine Teams, Gruppen oder SharePoint-Seiten; es wurde nichts geändert.")
    async with app.state.engine.begin() as conn:
        counts = await store(conn, places)
    log.info("Dateneigentümer abgeglichen", extra=counts)
    return counts


def next_due(settings: Settings, last: syncjobs.State, now: datetime) -> datetime | None:
    """Nach Plan einmal täglich zur eingestellten Uhrzeit; None: kein Abgleich nach Plan."""
    if not settings.owners_m365 or not settings.owners_sync_time:
        return None
    return syncjobs.daily_due(settings.owners_sync_time, last, now)


JOB = syncjobs.Job("owners", "Dateneigentümer", sync, next_due, known_errors=(OwnerError, M365Error))


# --- Lesen für die Seiten -----------------------------------------------------------------------------

def _contact(row, settings: Settings) -> dict:
    """Ein Eigentümer, wie die Liste ihn zeigt. Eine Mobilnummer aus dem Verzeichnis oder der Telefonliste bleibt
    weg, wenn die Person sie ausgeblendet hat (Mein Konto), wie in der Telefonliste."""
    mobile = "" if row["hide"] and settings.phone_hide_mobile else row["mobile"]
    return {"id": row["id"], "name": row["name"], "email": row["email"], "phone": row["phone"], "mobile": mobile,
            "tel": phones.tel_link(row["phone"] or mobile), "source": row["source"], "hand": row["source"] == "hand"}


async def list_rows(conn: AsyncConnection, settings: Settings, *, editor: bool) -> list[dict]:
    """Alle Orte mit ihren Eigentümern, nach Namen sortiert. Für die, die eintragen dürfen, zusätzlich die
    eingebundenen Freigaben, zu denen noch nichts eingetragen ist (ohne Nummer, mit `share`)."""
    people: dict[int, list[dict]] = {}
    for o in (await conn.execute(text(
            "SELECT o.id, o.location_id, o.source, o.name, o.email, "
            "coalesce(nullif(o.phone, ''), p.landline, '') AS phone, coalesce(nullif(o.mobile, ''), p.mobile, '') AS mobile, "
            "EXISTS (SELECT 1 FROM users u WHERE u.hide_mobile AND NOT u.email_self AND o.email <> '' "
            "AND lower(u.email) = lower(o.email)) AS hide "
            "FROM data_owners o LEFT JOIN LATERAL (SELECT e.landline, e.mobile FROM phone_entries e "
            "WHERE o.email <> '' AND lower(e.email) = lower(o.email) ORDER BY e.source = 'hand', e.id LIMIT 1) p ON true "
            "ORDER BY o.position, lower(o.name), o.id"))).mappings():  # der Rang am Ort: 1., 2., 3.
        people.setdefault(o["location_id"], []).append(_contact(o, settings))
    rows = []
    for r in (await conn.execute(text(
            "SELECT l.id, l.source, l.kind, l.name, l.path, l.note, l.hidden, l.source_id, l.updated_at, s.smb, "
            "l.recert_months, l.recert_at, l.recert_by, l.created_at "
            "FROM data_locations l LEFT JOIN sources s ON s.id = l.source_id"))).mappings():
        rows.append(_row(r["id"], r["source"], r["kind"], r["name"], r["path"] or unc_of_stored(r["smb"], "") or "",
                         r["note"], r["hidden"], people.get(r["id"], [])))
        # für die Rezertifizierung (app.recert.annotate)
        rows[-1].update(recert_months=r["recert_months"], recert_at=r["recert_at"], recert_by=r["recert_by"],
                        created_at=r["created_at"])
    if editor:
        for s in (await conn.execute(text(
                "SELECT s.id, s.name, s.smb FROM sources s WHERE s.kind = 'share' "
                "AND NOT EXISTS (SELECT 1 FROM data_locations l WHERE l.source_id = s.id)"))).mappings():
            rows.append(_row(None, "hand", "verzeichnis", s["name"], unc_of_stored(s["smb"], "") or "", "", False, [],
                             share=s["id"]))
    return sorted(rows, key=lambda r: (r["name"].lower(), r["key"]))


def _row(location_id: int | None, source: str, kind: str, name: str, path: str, note: str, hidden: bool,
         owners: list[dict], share: int | None = None) -> dict:
    return {
        "id": location_id, "key": f"o{location_id}" if location_id else f"q{share}", "share": share, "source": source,
        "source_label": SOURCE_LABELS[source], "kind": kind, "kind_label": KIND_LABELS[kind], "name": name,
        "path": path, "link": path if path.lower().startswith(("https://", "http://")) else "", "note": note,
        "hidden": hidden, "owners": owners,
        "edit": f"/dateneigentuemer/eintrag/{location_id}" if location_id else f"/dateneigentuemer/eintrag?quelle={share}",
        "text": " ".join([name, path, note, KIND_LABELS[kind],
                          *(f"{o['name']} {o['email']} {o['phone']} {phones.digits(o['phone'])} {phones.digits(o['mobile'])}"
                            for o in owners)]).lower(),
    }


async def suggestions(conn: AsyncConnection, settings: Settings, user_id: int) -> list[dict]:
    """Personen zum Auswählen im Formular: die Telefonliste (ohne ausgeblendete Mobilnummern) und die Konten."""
    found: dict[str, dict] = {}
    for r in await phones.list_rows(conn, settings, user_id):
        if r["kind"] == "person":
            found.setdefault(r["name"].lower(), {"name": r["full_name"], "email": r["email"],
                                                 "phone": r["landline"] or r["mobile"]})
    for u in (await conn.execute(text(
            "SELECT display_name, plain_name, email FROM users WHERE active AND plain_name <> ''"))).mappings():
        found.setdefault(u["plain_name"].lower(), {"name": u["display_name"], "email": u["email"] or "", "phone": ""})
    return [found[key] for key in sorted(found)]  # nach dem Namen ohne Titel


async def sync_state(conn: AsyncConnection) -> syncjobs.State:
    return await syncjobs.state(conn, JOB)


# --- Von Hand pflegen ---------------------------------------------------------------------------------

async def load(conn: AsyncConnection, location_id: int) -> dict | None:
    row = (await conn.execute(text(
        "SELECT l.id, l.source, l.kind, l.name, l.path, l.note, l.hidden, l.source_id, s.smb FROM data_locations l "
        "LEFT JOIN sources s ON s.id = l.source_id WHERE l.id = :l"), {"l": location_id})).mappings().one_or_none()
    if row is None:
        return None
    owners = (await conn.execute(text(
        "SELECT id, source, name, email, phone, mobile FROM data_owners WHERE location_id = :l "
        "ORDER BY position, lower(name), id"), {"l": location_id})).mappings().all()
    return {**{k: v for k, v in row.items() if k != "smb"}, "share_path": unc_of_stored(row["smb"], "") or "",
            "owners": [dict(o) for o in owners]}


async def share(conn: AsyncConnection, source_id: int) -> dict | None:
    """Eine eingebundene Freigabe, zu der noch nichts eingetragen ist (Vorlage für das Formular)."""
    row = (await conn.execute(text(
        "SELECT s.id, s.name, s.smb FROM sources s WHERE s.id = :s AND s.kind = 'share' "
        "AND NOT EXISTS (SELECT 1 FROM data_locations l WHERE l.source_id = s.id)"), {"s": source_id})).mappings().one_or_none()
    if row is None:
        return None
    return {"id": None, "source": "hand", "kind": "verzeichnis", "name": row["name"], "path": "", "note": "",
            "hidden": False, "source_id": row["id"], "share_path": unc_of_stored(row["smb"], "") or "", "owners": []}


async def save(conn: AsyncConnection, location_id: int | None, values: dict, owners: list[dict], user_id: int,
               source_id: int | None = None) -> int | None:
    """Ort anlegen oder ändern und seine von Hand eingetragenen Eigentümer ersetzen. Bei einem Ort aus Microsoft 365
    bleiben Art, Name und Adresse, wie der Abgleich sie liefert. None: Den Ort gibt es nicht.

    owners in der Reihenfolge ihres Rangs (der erste ist der 1. Dateneigentümer): von Hand eingetragene mit name,
    email, phone; ein Besitzer aus Microsoft 365 nur mit seiner Nummer (`id`), er bekommt hier seinen Rang. Besitzer
    aus Microsoft 365, die nicht genannt sind, folgen danach in ihrer bisherigen Reihenfolge."""
    if location_id is None:
        location_id = (await conn.execute(text(
            "INSERT INTO data_locations (source, kind, name, path, note, hidden, source_id, updated_by) "
            "VALUES ('hand', :kind, :name, :path, :note, :hidden, :s, :u) RETURNING id"),
            {**values, "s": source_id, "u": user_id})).scalar_one()
    else:
        found = (await conn.execute(text(
            "UPDATE data_locations SET kind = CASE WHEN source = 'hand' THEN :kind ELSE kind END, "
            "name = CASE WHEN source = 'hand' THEN :name ELSE name END, "
            "path = CASE WHEN source = 'hand' THEN :path ELSE path END, note = :note, hidden = :hidden, "
            "updated_by = :u, updated_at = now() WHERE id = :l RETURNING id"),
            {**values, "u": user_id, "l": location_id})).scalar_one_or_none()
        if found is None:
            return None
    await conn.execute(text("DELETE FROM data_owners WHERE location_id = :l AND source = 'hand'"), {"l": location_id})
    synced = list((await conn.execute(text(
        "SELECT id FROM data_owners WHERE location_id = :l AND source = 'm365' ORDER BY position, lower(name), id"),
        {"l": location_id})).scalars())
    placed: set[int] = set()
    position = 0
    if synced and not any(owner.get("id") for owner in owners):
        # der Aufrufer kennt die Besitzer aus Microsoft 365 nicht (kein Formular der Seite): Sie bleiben vorn
        for owner_id in synced:
            await conn.execute(text("UPDATE data_owners SET position = :pos WHERE id = :i"),
                               {"pos": position, "i": owner_id})
            position += 1
        placed.update(synced)
    for owner in owners:
        if owner.get("id"):
            if owner["id"] not in synced or owner["id"] in placed:
                continue  # inzwischen nicht mehr Besitzer, oder doppelt genannt
            await conn.execute(text("UPDATE data_owners SET position = :pos WHERE id = :i"),
                               {"pos": position, "i": owner["id"]})
            placed.add(owner["id"])
        else:
            await conn.execute(text(
                "INSERT INTO data_owners (location_id, source, name, email, phone, position) "
                "VALUES (:l, 'hand', :name, :email, :phone, :pos)"),
                {"name": owner["name"], "email": owner["email"], "phone": owner["phone"], "l": location_id,
                 "pos": position})
        position += 1
    for owner_id in synced:
        if owner_id not in placed:
            await conn.execute(text("UPDATE data_owners SET position = :pos WHERE id = :i"),
                               {"pos": position, "i": owner_id})
            position += 1
    return location_id


# --- Testzustand (C-305) ----------------------------------------------------------------------------------------

TEST_KEY = "owners_test"  # in meta: {"user_id", "by", "at"}; fehlt der Schlüssel, ist der Testzustand aus


async def stand_in(conn: AsyncConnection) -> dict | None:
    """Das Konto, an das Anträge im Testzustand statt an Dateneigentümer und Zuständige aus der Auswahl gehen: {id, name, by, at}; None: aus.
    Ein gesperrtes oder gelöschtes Konto vertritt niemanden – dann gelten wieder die Dateneigentümer."""
    raw = (await conn.execute(text("SELECT value FROM meta WHERE key = :k"), {"k": TEST_KEY})).scalar_one_or_none()
    try:
        found = json.loads(raw) if raw else None
        at = datetime.fromisoformat(found["at"]) if found else None
        user_id = int(found["user_id"]) if found else 0
    except (ValueError, TypeError, KeyError):
        return None
    row = (await conn.execute(text("SELECT id, display_name AS name FROM users WHERE id = :u AND active"),
                              {"u": user_id})).mappings().one_or_none()
    return {**row, "by": str(found.get("by") or ""), "at": at} if row else None


async def start_test(conn: AsyncConnection, user_id: int, by: str) -> None:
    """Testzustand einschalten: Anträge gehen ab jetzt an dieses Konto."""
    value = json.dumps({"user_id": user_id, "by": by, "at": datetime.now(UTC).isoformat()})
    await conn.execute(text("INSERT INTO meta (key, value) VALUES (:k, :v) ON CONFLICT (key) DO UPDATE "
                            "SET value = EXCLUDED.value"), {"k": TEST_KEY, "v": value})


async def end_test(conn: AsyncConnection) -> None:
    await conn.execute(text("DELETE FROM meta WHERE key = :k"), {"k": TEST_KEY})
