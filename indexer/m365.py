"""Dateien aus Microsoft 365 abgleichen: SharePoint-Seiten und Teams sowie das OneDrive aller Benutzer.

Der Indexer liest mit der App-Registrierung des Kunden (Client-Credentials, nur lesend) über Microsoft Graph:

1. Laufwerke finden. SharePoint: alle Seiten (ohne persönliche OneDrive-Seiten und ohne ausgenommene) und deren
   Dokumentbibliotheken; zu jeder Seite, die zu einer Microsoft-365-Gruppe gehört (Teams), wird die Gruppe
   gemerkt. OneDrive: das Laufwerk jedes aktiven Benutzers (ohne Gäste und ohne ausgenommene); sein Besitzer
   darf alles darin sehen.
2. Je Laufwerk die Änderungen seit dem letzten Abgleich holen (Delta), regelmäßig auch alles (für Rechte,
   die sich ohne Änderung an der Datei geändert haben).
3. Je Datei die Rechte holen und in Kennungen übersetzen: u:<Benutzer>, g:<Gruppe>, org (alle im Mandanten).
   Was sich nicht übersetzen lässt (eigene SharePoint-Gruppen), gibt niemandem Zugriff und wird gezählt.
4. Neue und geänderte Dateien zum Indexieren vormerken; gelöschte entfernen.

Gelesen wird nur. Microsoft bremst zu viele Anfragen (429/503); dann wird wie verlangt gewartet.
"""

import logging
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath
from urllib.parse import quote

import httpx

from shared import tls

log = logging.getLogger("kc.indexer.m365")

LOGIN = "https://login.microsoftonline.com"
GRAPH = "https://graph.microsoft.com/v1.0"
DELTA_PREFER = "deltashowsharingchanges, deltashowremovedasdeleted, deltatraversepermissiongaps"
SUPPORTED_EXTS = {".pdf", ".docx", ".xlsx", ".pptx", ".txt", ".md", ".html", ".htm"}
MAX_RETRIES = 6


class GraphError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class GraphClient:
    """Microsoft Graph mit dem Zugriff der App-Registrierung (synchron, für den Indexer)."""

    def __init__(self, tenant: str, client_id: str, client_secret: str, *, transport=None, sleep=time.sleep):
        self.tenant, self.client_id, self.client_secret = tenant, client_id, client_secret
        self._http = httpx.Client(transport=transport, verify=tls.context(), timeout=60, follow_redirects=True)
        self._token, self._token_until = "", 0.0
        self._sleep = sleep

    def close(self) -> None:
        self._http.close()

    def _auth(self) -> dict:
        if time.time() > self._token_until - 60:
            response = self._http.post(f"{LOGIN}/{self.tenant}/oauth2/v2.0/token", data={
                "grant_type": "client_credentials", "client_id": self.client_id, "client_secret": self.client_secret,
                "scope": "https://graph.microsoft.com/.default"})
            if response.status_code != 200:
                raise GraphError(response.status_code, "Kein Zugriff auf Microsoft Graph: Anmeldung der App abgelehnt")
            data = response.json()
            self._token, self._token_until = data["access_token"], time.time() + int(data.get("expires_in", 3600))
        return {"Authorization": f"Bearer {self._token}"}

    def request(self, method: str, url: str, headers: dict | None = None, **kwargs) -> httpx.Response:
        url = url if url.startswith("http") else GRAPH + url
        for attempt in range(MAX_RETRIES):
            response = self._http.request(method, url, headers={**self._auth(), **(headers or {})}, **kwargs)
            if response.status_code in (429, 503, 504) and attempt < MAX_RETRIES - 1:
                wait = float(response.headers.get("Retry-After") or 2 ** attempt)
                log.info("Microsoft bremst, warte", extra={"sekunden": wait})
                self._sleep(min(wait, 120))
                continue
            if response.status_code >= 400:
                raise GraphError(response.status_code, _message(response))
            return response
        raise GraphError(response.status_code, _message(response))

    def get(self, url: str, headers: dict | None = None) -> dict:
        return self.request("GET", url, headers).json()

    def pages(self, url: str, headers: dict | None = None) -> Iterator[dict]:
        """Seiten einer Liste; die letzte trägt @odata.deltaLink, falls es eine Delta-Abfrage ist."""
        while url:
            page = self.get(url, headers)
            yield page
            url = page.get("@odata.nextLink")

    def items(self, url: str) -> Iterator[dict]:
        for page in self.pages(url):
            yield from page.get("value", [])

    def download(self, drive_id: str, item_id: str, target: Path, written=None) -> None:
        """written: wird nach jedem Stück mit dessen Länge aufgerufen (Platz prüfen, Fortschritt vermerken)."""
        url = f"{GRAPH}/drives/{quote(drive_id)}/items/{quote(item_id)}/content"
        with self._http.stream("GET", url, headers=self._auth()) as response:
            if response.status_code >= 400:
                response.read()
                raise GraphError(response.status_code, _message(response))
            with target.open("wb") as handle:
                for chunk in response.iter_bytes(1 << 20):
                    handle.write(chunk)
                    if written:
                        written(len(chunk))


def _message(response: httpx.Response) -> str:
    try:
        error = response.json().get("error", {})
        text = f"{error.get('code', '')}: {error.get('message', '')}".strip(": ")
    except ValueError:
        text = response.text[:200]
    if response.status_code == 403:
        return ("Microsoft verweigert den Zugriff. Der App fehlen Leserechte für Seiten und Dateien: unter "
                "Anbindungen › Microsoft 365 „Schlüssel erneuern“ wählen, das trägt sie nach.")
    return f"Microsoft Graph {response.status_code} {text}"[:500]


# --- Rechte -----------------------------------------------------------------------------------------

# Nummern der Seitengruppen, die SharePoint einer Teamwebsite beim Anlegen gibt (principalId in der Seite)
OWNERS_GROUP, MEMBERS_GROUP = "3", "5"


def map_permission(permission: dict, site_group: str | None, logins: dict[str, str] | None = None,
                   links_for_everyone: bool = True) -> tuple[set[str], int]:
    """Ein Recht aus Graph in Kennungen übersetzen. Liefert (Kennungen, Zahl nicht übersetzbarer Einträge).

    site_group: die Microsoft-365-Gruppe der Seite (Teams), falls es eine gibt. Eine solche Seite hat drei
    Seitengruppen, die SharePoint beim Anlegen mit festen Nummern vergibt: Besitzer (3), Besucher (4) und
    Mitglieder (5). Die Mitglieder-Gruppe mit Schreibrecht sind die Mitglieder der Microsoft-365-Gruppe (g:…),
    die Besitzer-Gruppe ihre Besitzer (go:…). Die Besuchergruppe und jede eigene Seitengruppe lassen sich über
    Graph nicht auflösen und geben deshalb niemandem Zugriff, auch mit Schreibrecht nicht (B-42).
    logins: Anmeldename (UPN, klein) -> Objekt-ID der Benutzer im Mandanten. Damit lassen sich SharePoint-Benutzer
    ohne Objekt-ID („i:0#.f|membership|anna@firma.de“) zuordnen; wer darin fehlt (z. B. extern), bleibt zu.
    links_for_everyone: ob ein Link für die Organisation (oder für jeden) die Datei für alle auffindbar macht. Für
    OneDrive nicht: Dort teilt man so meist mit einzelnen Kollegen; Microsoft zeigt die Datei auch nur dem, der
    den Link hat. Ausdrückliche Freigaben an Personen, Gruppen oder „Jeder außer externen Benutzern“ gelten.
    """
    found: set[str] = set()
    unresolved = 0
    link = permission.get("link") or {}
    if link.get("scope") in ("organization", "anonymous") and links_for_everyone:
        found.add("org")
    identities = []
    if permission.get("grantedToV2") or permission.get("grantedTo"):
        identities.append(permission.get("grantedToV2") or permission.get("grantedTo"))
    identities += permission.get("grantedToIdentitiesV2") or permission.get("grantedToIdentities") or []
    roles = set(permission.get("roles") or [])
    for identity in identities:
        user, group = identity.get("user") or {}, identity.get("group") or {}
        site_user, site_grp = identity.get("siteUser") or {}, identity.get("siteGroup")
        if user.get("id"):
            found.add(f"u:{user['id'].lower()}")
        elif group.get("id"):
            found.add(f"g:{group['id'].lower()}")
        elif site_grp is not None:
            number = str(site_grp.get("id") or "")
            if site_group and number == MEMBERS_GROUP and roles & {"owner", "write"}:
                found.add(f"g:{site_group.lower()}")
            elif site_group and number == OWNERS_GROUP and "owner" in roles:
                found.add(f"go:{site_group.lower()}")
            else:
                unresolved += 1
        elif site_user:
            login = (site_user.get("loginName") or "").lower()
            if "spo-grid-all-users" in login or login.startswith("c:0(.s|true"):
                found.add("org")  # „Jeder außer externen Benutzern“ bzw. „Jeder“
            elif "federateddirectoryclaimprovider|" in login:
                group = login.rsplit("|", 1)[-1]  # Microsoft-365-Gruppe; mit _o nur ihre Besitzer
                found.add("go:" + group.removesuffix("_o") if group.endswith("_o") else "g:" + group)
            elif "|membership|" in login and (oid := (logins or {}).get(login.rsplit("|", 1)[-1])):
                found.add(f"u:{oid}")  # Benutzer des Mandanten über seinen Anmeldenamen
            else:
                unresolved += 1
        elif identity.get("application") or identity.get("device"):
            continue  # Apps und Geräte suchen nicht
        else:
            unresolved += 1
    return found, unresolved


# --- Laufwerke --------------------------------------------------------------------------------------

@dataclass
class Drive:
    drive_id: str
    site_id: str | None
    name: str
    location: str  # zum Anzeigen: „Seite / Bibliothek“
    web_url: str | None
    site_group: str | None = None  # Microsoft-365-Gruppe der Seite (Teams)
    owner: str | None = None  # Besitzer eines OneDrive: sieht alles darin


def is_personal_site(site: dict) -> bool:
    return "-my.sharepoint.com" in (site.get("webUrl") or "").lower() or bool(site.get("isPersonalSite"))


def excluded(site: dict, patterns: list[str]) -> bool:
    """Ausnahmen: Teil der Adresse oder des Namens, ohne Groß-/Kleinschreibung."""
    haystack = f"{site.get('webUrl', '')} {site.get('displayName', '')}".lower()
    return any(p in haystack for p in patterns)


def group_sites(graph: GraphClient) -> dict[str, str]:
    """Seite -> Microsoft-365-Gruppe, für alle Gruppen mit Teamwebsite."""
    mapping: dict[str, str] = {}
    for group in graph.items("/groups?$filter=groupTypes/any(c:c eq 'Unified')&$select=id&$top=999"):
        try:
            site = graph.get(f"/groups/{group['id']}/sites/root?$select=id")
        except GraphError as exc:
            if exc.status in (400, 404):  # Gruppe ohne Seite (noch nicht angelegt)
                continue
            raise
        mapping[site["id"].lower()] = group["id"].lower()
    return mapping


def sharepoint_drives(graph: GraphClient, exclude: list[str]) -> list[Drive]:
    groups = group_sites(graph)
    drives: list[Drive] = []
    for site in graph.items("/sites/getAllSites?$select=id,displayName,webUrl,isPersonalSite&$top=999"):
        if is_personal_site(site) or excluded(site, exclude):
            continue
        try:
            libraries = list(graph.items(f"/sites/{site['id']}/drives?$select=id,name,webUrl,driveType"))
        except GraphError as exc:
            if exc.status in (403, 404):  # Seite ohne Zugriff oder gelöscht
                log.warning("Seite übersprungen", extra={"status": exc.status})
                continue
            raise
        for library in libraries:
            if library.get("driveType", "documentLibrary") != "documentLibrary":
                continue
            drives.append(Drive(library["id"], site["id"], library.get("name") or "Dokumente",
                                f"{site.get('displayName') or 'SharePoint'} / {library.get('name') or 'Dokumente'}",
                                library.get("webUrl"), groups.get(site["id"].lower())))
    return drives


@dataclass
class TenantUser:
    oid: str
    name: str
    upn: str
    mail: str
    guest: bool = False


def tenant_users(graph: GraphClient) -> list[TenantUser]:
    """Alle Benutzer des Mandanten (für OneDrive und zum Zuordnen von Anmeldenamen), Kennungen klein."""
    users = []
    for u in graph.items("/users?$select=id,displayName,userPrincipalName,mail,accountEnabled,userType&$top=999"):
        if u.get("accountEnabled") is False:
            continue
        users.append(TenantUser(u["id"].lower(), u.get("displayName") or u.get("userPrincipalName") or "",
                                (u.get("userPrincipalName") or "").lower(), (u.get("mail") or "").lower(),
                                guest=u.get("userType") == "Guest"))
    return users


def owned_groups(graph: GraphClient, object_id: str) -> set[str]:
    """Microsoft-365- und Sicherheitsgruppen, deren Besitzer der Benutzer ist. Verweigert Microsoft die Auskunft,
    gilt er nirgends als Besitzer: Er findet dann, was er als Mitglied findet."""
    try:
        return {g["id"].lower() for g in graph.items(
            f"/users/{quote(object_id)}/ownedObjects/microsoft.graph.group?$select=id&$top=999")}
    except GraphError as exc:
        if exc.status in (400, 403, 404):
            log.warning("Gruppen in Besitz nicht abrufbar", extra={"status": exc.status})
            return set()
        raise


def login_map(users: list[TenantUser]) -> dict[str, str]:
    return {u.upn: u.oid for u in users if u.upn}


def user_excluded(user: TenantUser, patterns: list[str]) -> bool:
    """Ausnahmen für OneDrive: Teil von Anmeldename, E-Mail-Adresse oder Name, ohne Groß-/Kleinschreibung."""
    haystack = f"{user.upn} {user.mail} {user.name}".lower()
    return any(p in haystack for p in patterns)


def onedrive_drives(graph: GraphClient, users: list[TenantUser], exclude: list[str]) -> list[Drive]:
    """Das OneDrive jedes Mitglieds. Wer keins hat (keine Lizenz, nie angemeldet), wird übersprungen."""
    drives: list[Drive] = []
    denied = tried = 0
    for user in users:
        if user.guest or user_excluded(user, exclude):
            continue
        tried += 1
        try:
            drive = graph.get(f"/users/{quote(user.oid)}/drive?$select=id,name,webUrl,driveType")
        except GraphError as exc:
            if exc.status in (400, 404):  # kein OneDrive vorhanden
                continue
            if exc.status == 403:  # gesperrtes OneDrive; fehlen die Rechte ganz, trifft es alle (siehe unten)
                denied += 1
                continue
            raise
        if drive.get("driveType", "business") not in ("business", "personal"):
            continue
        drives.append(Drive(drive["id"], None, "OneDrive", f"OneDrive von {user.name}", drive.get("webUrl"),
                            owner=user.oid))
    if denied and denied == tried:
        raise GraphError(403, "Microsoft verweigert den Zugriff auf OneDrive. Der App fehlen Leserechte für "
                              "Dateien: unter Anbindungen › Microsoft 365 „Schlüssel erneuern“ wählen, das trägt sie nach.")
    return drives


def item_location(drive: Drive, item: dict) -> str:
    """„Seite / Bibliothek / Ordner“ aus parentReference.path („/drives/x/root:/Ordner/Unterordner“)."""
    path = (item.get("parentReference") or {}).get("path") or ""
    folder = path.split("root:", 1)[1].strip("/") if "root:" in path else ""
    return " / ".join([drive.location, *[p for p in folder.split("/") if p]])


def content_marker(item: dict) -> str:
    """Erkennungszeichen des Inhalts: Ändert es sich, wird die Datei neu gelesen."""
    hashes = (item.get("file") or {}).get("hashes") or {}
    value = hashes.get("quickXorHash") or hashes.get("sha256Hash") or item.get("cTag") or item.get("eTag") or ""
    return f"m365:{value}"


def parse_time(value: str | None) -> datetime:
    return datetime.fromisoformat((value or "1970-01-01T00:00:00Z").replace("Z", "+00:00")).replace(microsecond=0)


def supported(item: dict, max_bytes: int) -> bool:
    return PurePosixPath(item.get("name", "")).suffix.lower() in SUPPORTED_EXTS and not item["name"].startswith("~$") \
        and int(item.get("size") or 0) <= max_bytes
