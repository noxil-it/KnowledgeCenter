"""Microsoft 365 per Anmeldung einrichten.

Ablauf: Die Anwendung holt bei Microsoft einen Gerätecode für die Einrichtungs-App von NOXIL
(M365_SETUP_CLIENT_ID, mehrinstanzenfähig, ohne Geheimnis). Ein Administrator des Kunden meldet sich damit auf
microsoft.com/devicelogin an. Mit dem so erhaltenen Zugriff legt die Anwendung über Microsoft Graph im Mandanten
des Kunden ihre eigene App-Registrierung an (Rückkehradresse, Gruppen im Token, geheimer Schlüssel,
Administratorzustimmung) und trägt Aussteller, Client-ID und Schlüssel in die Einstellungen ein.

Der Zugriff des Administrators wird nur für diesen einen Vorgang genutzt und nirgends gespeichert. Erneuern
eines ablaufenden Schlüssels läuft genauso, nur an der vorhandenen App-Registrierung.
"""

import asyncio
import logging
import re
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlparse

import httpx
import jwt
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import titles
from app.auth.oidc import CALLBACK_PATH
from app.config import Settings
from app.connections import connection_url
from shared.secretbox import SecretBox

log = logging.getLogger("kc.m365")

LOGIN = "https://login.microsoftonline.com"
GRAPH = "https://graph.microsoft.com/v1.0"
GRAPH_APP_ID = "00000003-0000-0000-c000-000000000000"  # Microsoft Graph, in jedem Mandanten gleich
SETUP_SCOPES = " ".join(f"https://graph.microsoft.com/{s}" for s in (
    "Application.ReadWrite.All", "DelegatedPermissionGrant.ReadWrite.All", "AppRoleAssignment.ReadWrite.All"))
LOGIN_SCOPES = ("openid", "profile", "email", "User.Read")  # was die Anmeldung braucht (delegiert)
GROUP_ROLE = "Group.Read.All"  # Anwendungsberechtigung: Gruppen zur Auswahl in der Verwaltung lesen
# Anwendungsberechtigungen insgesamt: Gruppen, dazu zum Indexieren Seiten und Dateien lesen und Benutzer (für
# ihre Gruppenmitgliedschaften und ihr OneDrive)
APP_ROLES = (GROUP_ROLE, "Sites.Read.All", "Files.Read.All", "User.Read.All")
# Status aus Teams in der Telefonliste (app/presence.py): nur verlangt, solange der Schalter an ist
PRESENCE_ROLE = "Presence.Read.All"
REMIND_DAYS = 28  # so lange vor Ablauf des Schlüssels erinnert die Anwendung die Administratoren
REMIND_EVERY_DAYS = 7
STATE_KEYS = ("m365_tenant_id", "m365_app_object_id", "m365_secret_key_id", "m365_secret_expires")


class M365Error(Exception):
    """Einrichtung nicht möglich oder fehlgeschlagen, mit einer Meldung für die Oberfläche."""


def setup_problem(settings: Settings, box: SecretBox) -> str:
    """Warum die Einrichtung nicht starten kann; leer, wenn alles bereit ist."""
    if not settings.m365_setup_client_id:
        return "Zuerst unten die Anwendungs-ID der Einrichtungs-App eintragen und speichern."
    url = urlparse(settings.app_base_url or "")
    if not url.netloc:
        return "Zuerst oben die Adresse der Anwendung eintragen."
    if url.scheme != "https" and url.hostname not in ("localhost", "127.0.0.1"):
        return ("Microsoft nimmt als Rückkehradresse nur https:// an. Die Anwendung braucht dafür einen Reverse-Proxy "
                "mit Zertifikat, und die Adresse der Anwendung muss mit https:// beginnen.")
    if not box.enabled:
        return f"Der Schlüssel lässt sich erst speichern, wenn SETTINGS_KEY in .env steht. {box.problem}"
    return ""


def secret_days_left(settings: Settings, today: date | None = None) -> int | None:
    if not settings.m365_secret_expires:
        return None
    try:
        expires = date.fromisoformat(settings.m365_secret_expires[:10])
    except ValueError:
        return None
    return (expires - (today or date.today())).days


# --- Microsoft Graph --------------------------------------------------------------------------------

class Graph:
    """Kleine Hülle um Graph-Aufrufe mit dem Zugriff des Administrators."""

    def __init__(self, http: httpx.AsyncClient, token: str, pause: float = 2.0):
        self._http, self._headers, self.pause = http, {"Authorization": f"Bearer {token}"}, pause

    async def call(self, method: str, path: str, body: dict | None = None, *, retries: int = 0) -> dict:
        """retries: Neu angelegte Objekte sind bei Microsoft nicht sofort überall sichtbar; dann kurz warten."""
        for attempt in range(retries + 1):
            response = await self._http.request(method, GRAPH + path, json=body, headers=self._headers, timeout=30)
            if response.status_code < 300:
                return response.json() if response.content else {}
            if attempt < retries and response.status_code in (400, 404):
                await asyncio.sleep(self.pause * (attempt + 1))
                continue
            raise M365Error(_graph_message(response))
        return {}


def _graph_message(response: httpx.Response) -> str:
    try:
        error = response.json().get("error", {})
        code, message = error.get("code", ""), error.get("message", "")
    except ValueError:
        code, message = "", response.text[:200]
    if response.status_code == 403 or code == "Authorization_RequestDenied":
        return ("Microsoft hat den Zugriff abgelehnt. Die Anmeldung braucht ein Konto mit der Rolle "
                "Anwendungsadministrator oder Globaler Administrator.")
    return f"Microsoft Graph meldet {response.status_code} {code}: {message[:200]}".strip()


@dataclass
class Registration:
    tenant_id: str
    app_id: str
    object_id: str
    secret: str
    key_id: str
    expires: date


def app_roles(settings: Settings) -> tuple[str, ...]:
    """Anwendungsberechtigungen, die die Einrichtung vergibt. Den Status aus Teams darf die Anwendung nur lesen,
    wenn er angezeigt werden soll; ein einmal vergebenes Recht nimmt die Einrichtung nicht zurück."""
    return (*APP_ROLES, PRESENCE_ROLE) if settings.phone_presence else APP_ROLES


def _app_name(base_url: str) -> str:
    host = urlparse(base_url).hostname or ""
    return f"NOXIL KnowledgeCenter ({host})" if host else "NOXIL KnowledgeCenter"


async def provision(http: httpx.AsyncClient, token: str, settings: Settings, *, pause: float = 2.0) -> Registration:
    """App-Registrierung im Mandanten anlegen oder (bei vorhandener) nachziehen und einen neuen Schlüssel holen."""
    claims = jwt.decode(token, options={"verify_signature": False})
    tenant_id = claims.get("tid")
    if not tenant_id:
        raise M365Error("Die Anmeldung hat keinen Mandanten geliefert (privates Microsoft-Konto?).")
    if settings.m365_tenant_id and settings.m365_tenant_id.lower() != str(tenant_id).lower():
        # Welcher Mandant eingerichtet wird, bestimmt das Konto, mit dem sich jemand bei Microsoft anmeldet. Ein
        # anderer Mandant hieße: Dessen Konten melden sich hier an und werden über ihre E-Mail-Adresse den
        # vorhandenen zugeordnet. Das geschieht nicht nebenbei beim „Schlüssel erneuern“ (C-189)
        raise M365Error("Die Anmeldung kam aus einem anderen Microsoft-Mandanten als dem eingerichteten. Geändert "
                        "wurde nichts. Soll die Anwendung den Mandanten wechseln: zuerst bei „Anmeldung über "
                        "Microsoft 365“ auf „Werte aus .env“, dann neu einrichten.")
    graph = Graph(http, token, pause)
    base = settings.app_base_url.rstrip("/")
    redirect_uri = base + CALLBACK_PATH

    ms_graph = await graph.call("GET", f"/servicePrincipals(appId='{GRAPH_APP_ID}')?$select=id,appRoles,oauth2PermissionScopes")
    scope_ids = {s["value"]: s["id"] for s in ms_graph.get("oauth2PermissionScopes", [])}
    role_ids = {r["value"]: r["id"] for r in ms_graph.get("appRoles", [])}
    roles = app_roles(settings)
    missing = [s for s in LOGIN_SCOPES if s not in scope_ids] + [r for r in roles if r not in role_ids]
    if missing:
        raise M365Error(f"Microsoft Graph kennt diese Berechtigungen nicht: {', '.join(missing)}")
    manifest = {
        "web": {"redirectUris": [redirect_uri], "homePageUrl": base},
        "groupMembershipClaims": "SecurityGroup",
        "requiredResourceAccess": [{"resourceAppId": GRAPH_APP_ID, "resourceAccess": [
            *({"id": scope_ids[s], "type": "Scope"} for s in LOGIN_SCOPES),
            *({"id": role_ids[r], "type": "Role"} for r in roles)]}],
    }

    application = None
    if settings.m365_app_object_id and settings.m365_tenant_id == tenant_id:
        try:
            application = await graph.call("GET", f"/applications/{settings.m365_app_object_id}?$select=id,appId,web")
        except M365Error:
            application = None  # im Mandanten gelöscht: neu anlegen
    if application is None:
        application = await graph.call("POST", "/applications", {
            "displayName": _app_name(base), "signInAudience": "AzureADMyOrg", **manifest})
    else:
        uris = sorted({*(application.get("web") or {}).get("redirectUris", []), redirect_uri})
        await graph.call("PATCH", f"/applications/{application['id']}",
                         {**manifest, "web": {"redirectUris": uris, "homePageUrl": base}})

    found = await graph.call("GET", f"/servicePrincipals?$filter=appId eq '{application['appId']}'&$select=id", retries=5)
    principal = (found.get("value") or [None])[0] or await graph.call(
        "POST", "/servicePrincipals", {"appId": application["appId"]}, retries=5)

    # Zustimmung für alle Benutzer: Anmeldung und Profil (delegiert) und Gruppen lesen (Anwendung)
    grants = await graph.call("GET", f"/oauth2PermissionGrants?$filter=clientId eq '{principal['id']}' and "
                                     f"resourceId eq '{ms_graph['id']}'", retries=5)
    scope = " ".join(LOGIN_SCOPES)
    existing = [g for g in grants.get("value", []) if g.get("consentType") == "AllPrincipals"]
    if existing:
        await graph.call("PATCH", f"/oauth2PermissionGrants/{existing[0]['id']}", {"scope": scope})
    else:
        await graph.call("POST", "/oauth2PermissionGrants", {
            "clientId": principal["id"], "consentType": "AllPrincipals", "resourceId": ms_graph["id"], "scope": scope},
            retries=5)
    assigned = await graph.call("GET", f"/servicePrincipals/{principal['id']}/appRoleAssignments", retries=5)
    have = {a.get("appRoleId") for a in assigned.get("value", [])}
    for role in roles:  # fehlende nachtragen, z. B. nach einem Update beim Erneuern des Schlüssels
        if role_ids[role] not in have:
            await graph.call("POST", f"/servicePrincipals/{ms_graph['id']}/appRoleAssignedTo", {
                "principalId": principal["id"], "resourceId": ms_graph["id"], "appRoleId": role_ids[role]},
                retries=5)

    months = max(1, min(24, settings.m365_secret_months))
    end = datetime.now(UTC).replace(microsecond=0) + timedelta(days=months * 30 - 1)
    password = await graph.call("POST", f"/applications/{application['id']}/addPassword", {
        "passwordCredential": {"displayName": "KnowledgeCenter", "endDateTime": end.isoformat().replace("+00:00", "Z")}})
    old_key = settings.m365_secret_key_id
    if old_key and application["id"] == settings.m365_app_object_id and old_key != password["keyId"]:
        try:  # den alten Schlüssel zurückziehen; schlägt das fehl, läuft er eben von selbst ab
            await graph.call("POST", f"/applications/{application['id']}/removePassword", {"keyId": old_key})
        except M365Error as exc:
            log.warning("Alter Schlüssel nicht entfernt", extra={"grund": str(exc)})
    expires = datetime.fromisoformat(password["endDateTime"].replace("Z", "+00:00")).date()
    return Registration(tenant_id, application["appId"], application["id"], password["secretText"],
                        password["keyId"], expires)


async def store_registration(conn: AsyncConnection, reg: Registration, box: SecretBox, user_id: int) -> None:
    values = {
        "oidc_issuer": (f"{LOGIN}/{reg.tenant_id}/v2.0", False),
        "oidc_client_id": (reg.app_id, False),
        "oidc_client_secret": (box.encrypt(reg.secret), True),
        "oidc_groups_claim": ("groups", False),
        "m365_tenant_id": (reg.tenant_id, False),
        "m365_app_object_id": (reg.object_id, False),
        "m365_secret_key_id": (reg.key_id, False),
        "m365_secret_expires": (reg.expires.isoformat(), False),
    }
    for key, (value, secret) in values.items():
        await conn.execute(
            text("INSERT INTO settings (key, value, secret, updated_at, updated_by) VALUES (:k, :v, :s, now(), :u) "
                 "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, secret = EXCLUDED.secret, "
                 "updated_at = now(), updated_by = EXCLUDED.updated_by"),
            {"k": key, "v": value, "s": secret, "u": user_id})
    from app import audit

    await audit.record(conn, "einstellung.geaendert", user_id, "Microsoft 365 (Einrichtung über Microsoft)",
                       felder=sorted(values))
    await conn.execute(text("DELETE FROM meta WHERE key = 'm365_secret_reminded'"))


# --- Anmeldung per Gerätecode -----------------------------------------------------------------------

@dataclass
class SetupFlow:
    """Ein laufender Einrichtungsvorgang. Lebt nur im Arbeitsspeicher der App; der Zugriff wird nie gespeichert."""

    id: str
    user_id: int
    renew: bool
    user_code: str = ""
    verification_uri: str = ""
    expires_at: float = 0.0
    state: str = "warten"  # warten, arbeitet, fertig, fehler, abgebrochen
    message: str = ""
    task: asyncio.Task | None = None
    failed_at: float = 0.0  # ein Fehler bleibt ein paar Minuten auf der Seite stehen

    def fail(self, message: str) -> None:
        self.state, self.message, self.failed_at = "fehler", message, time.time()

    @property
    def recently_failed(self) -> bool:
        return self.state == "fehler" and time.time() - self.failed_at < 600

    def as_dict(self) -> dict:
        return {"state": self.state, "message": self.message, "user_code": self.user_code,
                "verification_uri": self.verification_uri, "renew": self.renew,
                "seconds_left": max(0, int(self.expires_at - time.time()))}

    @property
    def active(self) -> bool:
        return self.state in ("warten", "arbeitet")


async def start_setup(app, user_id: int) -> SetupFlow:
    """Gerätecode holen und im Hintergrund auf die Anmeldung warten. Läuft schon einer, wird er weitergeführt."""
    current: SetupFlow | None = getattr(app.state, "m365_flow", None)
    if current is not None and current.active:
        return current
    s: Settings = app.state.settings
    problem = setup_problem(s, app.state.box)
    if problem:
        raise M365Error(problem)
    response = await app.state.http.post(f"{LOGIN}/organizations/oauth2/v2.0/devicecode", timeout=15,
                                         data={"client_id": s.m365_setup_client_id, "scope": SETUP_SCOPES})
    if response.status_code != 200:
        raise M365Error(_explain(response, "Microsoft hat keinen Code ausgegeben"))
    code = response.json()
    flow = SetupFlow(id=secrets.token_urlsafe(8), user_id=user_id, renew=bool(s.m365_app_object_id),
                     user_code=code["user_code"], verification_uri=code["verification_uri"],
                     expires_at=time.time() + int(code.get("expires_in", 900)))
    app.state.m365_flow = flow
    flow.task = asyncio.create_task(_run(app, flow, code["device_code"], float(code.get("interval", 5))))
    log.info("Einrichtung von Microsoft 365 gestartet", extra={"by": user_id, "erneuern": flow.renew})
    return flow


def _token_error(response: httpx.Response) -> str:
    try:
        return response.json().get("error", str(response.status_code))
    except ValueError:
        return str(response.status_code)


# Fehlercodes von Microsoft (AADSTS…), die auf eine falsch angelegte Einrichtungs-App hinweisen
_NOT_MULTI_TENANT = ("Microsoft findet die Einrichtungs-App unter dieser Anwendungs-ID nicht. Entweder stimmt die "
                     "Anwendungs-ID nicht, oder die App ist nur für die eigene Organisation angelegt: in Entra ID unter "
                     "App-Registrierungen › Einrichtungs-App › Authentifizierung bei „Unterstützte Kontotypen“ "
                     "„Konten in einem beliebigen Organisationsverzeichnis“ wählen.")
_NOT_PUBLIC = ("Die Einrichtungs-App erlaubt keine Anmeldung per Code: in Entra ID unter App-Registrierungen › "
               "Einrichtungs-App › Authentifizierung „Öffentliche Clientflows zulassen“ auf Ja stellen.")
AADSTS_HINTS = {"50059": _NOT_MULTI_TENANT, "50194": _NOT_MULTI_TENANT, "700016": _NOT_MULTI_TENANT,
                "7000218": _NOT_PUBLIC, "70002": _NOT_PUBLIC,
                "7000215": "Microsoft kennt den geheimen Schlüssel (noch) nicht. Kurz nach der Einrichtung dauert es "
                           "ein paar Minuten; sonst oben „Schlüssel erneuern“.",
                "7000222": "Der geheime Schlüssel ist abgelaufen: oben „Schlüssel erneuern“."}


def _explain(response: httpx.Response, what: str) -> str:
    """Fehler von login.microsoftonline.com verständlich machen; unbekannte mit Code, damit man ihn nachschlagen kann."""
    try:
        data = response.json()
    except ValueError:
        return f"{what} ({response.status_code})."
    codes = [str(c) for c in data.get("error_codes") or []]
    if not codes:
        codes = re.findall(r"AADSTS(\d+)", data.get("error_description") or "")[:1]
    for code in codes:
        if code in AADSTS_HINTS:
            return f"{AADSTS_HINTS[code]} (AADSTS{code})"
    detail = ", ".join([data.get("error", str(response.status_code)), *(f"AADSTS{c}" for c in codes)])
    return f"{what} ({detail})."


async def _run(app, flow: SetupFlow, device_code: str, interval: float) -> None:
    from app.admin_settings import reload_settings  # hier, damit es keinen Import-Kreis gibt

    s: Settings = app.state.settings
    try:
        token = None
        while token is None:
            if time.time() > flow.expires_at:
                raise M365Error("Der Code ist abgelaufen. Bitte die Einrichtung neu starten.")
            await asyncio.sleep(interval)
            response = await app.state.http.post(f"{LOGIN}/organizations/oauth2/v2.0/token", timeout=15, data={
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code", "client_id": s.m365_setup_client_id,
                "device_code": device_code})
            if response.status_code == 200:
                token = response.json()["access_token"]
                break
            error = _token_error(response)
            if error == "slow_down":
                interval += 5
            elif error != "authorization_pending":
                messages = {"authorization_declined": "Die Anmeldung wurde abgelehnt.",
                            "expired_token": "Der Code ist abgelaufen. Bitte die Einrichtung neu starten."}
                raise M365Error(messages.get(error) or _explain(response, "Anmeldung fehlgeschlagen"))
        flow.state, flow.message = "arbeitet", "Angemeldet. Die App-Registrierung wird eingerichtet …"
        registration = await provision(app.state.http, token, s, pause=getattr(app.state, "m365_pause", 2.0))
        del token
        async with app.state.engine.begin() as conn:
            await store_registration(conn, registration, app.state.box, flow.user_id)
        await reload_settings(app)
        app.state.m365_groups = None
        flow.state = "fertig"
        flow.message = (f"Eingerichtet. Der Schlüssel gilt bis {registration.expires:%d.%m.%Y}. "
                        "Die Anmeldung mit Microsoft ist jetzt eingeschaltet.")
        log.info("Microsoft 365 eingerichtet", extra={"by": flow.user_id, "erneuert": flow.renew,
                                                      "gueltig_bis": registration.expires.isoformat()})
    except asyncio.CancelledError:
        flow.state, flow.message = "abgebrochen", "Abgebrochen."
        raise
    except M365Error as exc:
        flow.fail(str(exc))
        log.warning("Einrichtung von Microsoft 365 fehlgeschlagen", extra={"grund": str(exc)})
    except Exception as exc:
        flow.state, flow.message = "fehler", f"Unerwarteter Fehler ({type(exc).__name__})."
        log.error("Einrichtung von Microsoft 365 fehlgeschlagen", exc_info=exc)


async def cancel_setup(app) -> None:
    flow: SetupFlow | None = getattr(app.state, "m365_flow", None)
    if flow is not None and flow.active and flow.task is not None:
        flow.task.cancel()
        try:
            await flow.task
        except asyncio.CancelledError:
            pass


# --- Zugriff der Anwendung (App-Registrierung, ohne Benutzer) ---------------------------------------

def tenant_of(settings: Settings) -> str:
    """Mandant aus der Einrichtung oder, bei Einrichtung von Hand, aus dem Aussteller."""
    if settings.m365_tenant_id:
        return settings.m365_tenant_id.lower()
    issuer = urlparse(settings.oidc_issuer or "")
    parts = [p for p in issuer.path.split("/") if p]
    if issuer.hostname == "login.microsoftonline.com" and parts and parts[0] not in ("common", "organizations"):
        return parts[0].lower()
    return ""


async def app_token(app) -> str:
    """Zugriffstoken der App-Registrierung für Microsoft Graph (Client-Credentials), zwischengespeichert."""
    s: Settings = app.state.settings
    tenant = tenant_of(s)
    if not (tenant and s.oidc_client_id and s.oidc_client_secret):
        raise M365Error("Microsoft 365 ist nicht eingerichtet.")
    cached = getattr(app.state, "m365_token", None)
    key = (tenant, s.oidc_client_id, s.oidc_client_secret)
    if cached and cached[0] == key and cached[1] > time.time() + 60:
        return cached[2]
    response = await app.state.http.post(f"{LOGIN}/{tenant}/oauth2/v2.0/token", timeout=10, data={
        "grant_type": "client_credentials", "client_id": s.oidc_client_id, "client_secret": s.oidc_client_secret,
        "scope": "https://graph.microsoft.com/.default"})
    if response.status_code != 200:
        raise M365Error(_explain(response, "Kein Zugriff auf Microsoft Graph"))
    data = response.json()
    app.state.m365_token = (key, time.time() + int(data.get("expires_in", 3600)), data["access_token"])
    return data["access_token"]


async def user_principals(app, object_id: str) -> tuple[str, ...]:
    return (await user_access(app, object_id))[0]


async def user_access(app, object_id: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Kennungen eines Benutzers für Dokumente aus Microsoft 365: er selbst, alle Gruppen, in denen er direkt oder
    über andere Gruppen Mitglied ist (auch Microsoft-365-Gruppen, also Teams), die Gruppen, deren Besitzer er ist
    (go:…), und org – aber nur für Mitglieder
    des Mandanten. Gäste bekommen org nicht: Freigaben für „alle in der Organisation“ und „Jeder außer externen
    Benutzern“ gelten in Microsoft 365 nicht für sie.

    Dazu die Windows-Kennungen (SID) für Freigaben mit Rechten je Datei: Sie gibt es nur, wenn das Konto und seine
    Gruppen aus dem Active Directory nach Microsoft 365 abgeglichen werden (onPremisesSecurityIdentifier)."""
    from shared.ntacl import account_sids, sid_text

    token = await app_token(app)
    headers = {"Authorization": f"Bearer {token}"}
    response = await app.state.http.get(f"{GRAPH}/users/{object_id}?$select=id,userType,onPremisesSecurityIdentifier",
                                        headers=headers, timeout=10)
    if response.status_code != 200:
        raise M365Error(_graph_message(response))
    member = response.json().get("userType") != "Guest"
    own_sid = response.json().get("onPremisesSecurityIdentifier")
    url = (f"{GRAPH}/users/{object_id}/transitiveMemberOf/microsoft.graph.group"
           "?$select=id,onPremisesSecurityIdentifier&$top=999")
    groups: set[str] = set()
    group_sids: set[str] = set()
    for _ in range(20):
        response = await app.state.http.get(url, headers=headers, timeout=10)
        if response.status_code != 200:
            raise M365Error(_graph_message(response))
        data = response.json()
        groups |= {g["id"].lower() for g in data.get("value", [])}
        group_sids |= {g["onPremisesSecurityIdentifier"] for g in data.get("value", [])
                       if g.get("onPremisesSecurityIdentifier")}
        url = data.get("@odata.nextLink")
        if not url:
            break
    # Gruppen, deren Besitzer er ist: Was in SharePoint nur den Besitzern einer Seite gehört, finden nur sie (B-42).
    # Verweigert Microsoft die Auskunft, gilt er nirgends als Besitzer
    owned: set[str] = set()
    url = f"{GRAPH}/users/{object_id}/ownedObjects/microsoft.graph.group?$select=id&$top=999"
    for _ in range(20):
        response = await app.state.http.get(url, headers=headers, timeout=10)
        if response.status_code != 200:
            if response.status_code not in (400, 403, 404):
                raise M365Error(_graph_message(response))
            log.warning("Gruppen in Besitz nicht abrufbar", extra={"status": response.status_code})
            owned = set()
            break
        data = response.json()
        owned |= {g["id"].lower() for g in data.get("value", [])}
        url = data.get("@odata.nextLink")
        if not url:
            break
    principals = tuple(sorted({*(["org"] if member else []), f"u:{object_id.lower()}", *(f"g:{g}" for g in groups),
                               *(f"go:{g}" for g in owned)}))
    return principals, account_sids(own_sid, group_sids), (sid_text(own_sid) if own_sid else None)


async def with_m365_principals(app, identity):
    """Bei der Anmeldung mit Microsoft: Kennungen für Dokumente aus Microsoft 365 an die Identität hängen.
    Nur für Benutzer aus dem eigenen Mandanten. Ist Graph nicht erreichbar, gelten die Gruppen aus dem Token
    (nur Sicherheitsgruppen) und kein org, weil sich nicht prüfen lässt, ob er Gast ist; so bleibt die Anmeldung
    möglich, ohne mehr zu zeigen als sicher erlaubt."""
    from dataclasses import replace

    tenant = tenant_of(app.state.settings)
    if identity.provider != "oidc" or not identity.object_id or not tenant or identity.tenant_id != tenant:
        return identity
    try:
        principals, sids, own_sid = await user_access(app, identity.object_id)
    except Exception as exc:
        log.warning("Gruppen aus Microsoft 365 nicht abrufbar, es gelten die Gruppen aus dem Token",
                    extra={"error_type": type(exc).__name__})
        principals = tuple(sorted({f"u:{identity.object_id.lower()}", *(f"g:{g}" for g in identity.groups)}))
        return replace(identity, m365_principals=principals)
    # Gruppen aus Graph auch für Rollen und Quellen: das Token nennt nur Sicherheitsgruppen (und höchstens 200),
    # Graph auch Microsoft-365-Gruppen (Teams)
    groups = tuple(sorted(set(identity.groups) | {p[2:] for p in principals if p.startswith("g:")}))
    return replace(identity, m365_principals=principals, groups=groups, sids=sids, sid=own_sid)


# --- Benutzer vorab übernehmen ----------------------------------------------------------------------

_OBJECT_ID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")


async def group_members(app, groups: str) -> set[str]:
    """Objekt-IDs der Mitglieder der genannten Gruppen (kommagetrennte Objekt-IDs), auch über mehrere Stufen. Was
    keine Objekt-ID ist (Rollen aus dem Token) oder was es nicht mehr gibt, zählt nicht."""
    headers = {"Authorization": f"Bearer {await app_token(app)}"}
    members: set[str] = set()
    for group in sorted({g.strip().lower() for g in groups.split(",") if _OBJECT_ID.fullmatch(g.strip().lower())}):
        url = f"{GRAPH}/groups/{group}/transitiveMembers?$select=id&$top=999"
        for _ in range(100):
            page = await app.state.http.get(url, headers=headers, timeout=15)
            if page.status_code == 404:
                break
            if page.status_code == 403:
                raise M365Error("Microsoft verweigert das Lesen der Gruppen: unter Anbindungen › Microsoft 365 "
                                "„Schlüssel erneuern“ wählen, das trägt das Recht nach.")
            page.raise_for_status()
            data = page.json()
            members |= {m["id"].lower() for m in data.get("value", []) if m.get("id")}
            url = data.get("@odata.nextLink")
            if not url:
                break
    return members


async def import_users(app, automatic: bool = False) -> dict[str, int]:
    """Alle aktiven Mitglieder des Mandanten als Benutzer anlegen, damit die Verwaltung sie vor der ersten Anmeldung
    sieht und ihnen eine Rolle geben kann. Gäste und deaktivierte Konten bleiben draußen. Angelegt wird ohne Kennung
    beim Anbieter; die erste Anmeldung findet den Benutzer über seine Objekt-ID. Liefert die Zahlen.

    Die Standardgruppe folgt den Verzeichnisgruppen für Administratoren und Redakteure, sonst gilt die Vorgabe.
    automatic (Abgleich der Konten, C-103): Wer sich nach den Gruppen nicht anmelden dürfte, wird nicht angelegt
    (von Hand übernommen kommt er als Leser in die Liste, damit die Verwaltung ihm eine feste Gruppe geben kann),
    und wen es mit derselben E-Mail-Adresse schon aus dem Active Directory gibt, auch nicht."""
    from app.auth.external import clean_username, map_role

    s: Settings = app.state.settings
    headers = {"Authorization": f"Bearer {await app_token(app)}"}
    url = f"{GRAPH}/users?$select=id,displayName,userPrincipalName,mail,accountEnabled,userType&$top=999"
    members: list[dict] = []
    for _ in range(100):  # höchstens 99.900 Benutzer
        page = await app.state.http.get(url, headers=headers, timeout=15)
        if page.status_code == 403:
            raise M365Error("Microsoft verweigert das Lesen der Benutzer: unter Anbindungen › Microsoft 365 "
                            "„Schlüssel erneuern“ wählen, das trägt das Recht nach.")
        page.raise_for_status()
        data = page.json()
        members += [u for u in data.get("value", []) if u.get("accountEnabled") is not False
                    and u.get("userType") != "Guest" and u.get("userPrincipalName") and u.get("id")]
        url = data.get("@odata.nextLink")
        if not url:
            break
    admins = await group_members(app, s.oidc_admin_groups) if members else set()
    editors = await group_members(app, s.oidc_editor_groups) if members else set()
    counts = {"neu": 0, "vorhanden": 0, "belegt": 0}
    async with app.state.engine.begin() as conn:
        elsewhere = set((await conn.execute(text(
            "SELECT lower(email) FROM users WHERE auth_provider = 'ldap' AND email IS NOT NULL AND NOT email_self"))).scalars()) \
            if automatic else set()
        for member in members:
            oid, upn = member["id"].lower(), member["userPrincipalName"]
            role = ("admin" if oid in admins else "redakteur" if oid in editors
                    else map_role((), "", "", s.oidc_default_role))
            values = {"oid": oid, "u": clean_username(upn), "n": member.get("displayName") or upn,
                      "e": member.get("mail"), "r": role or "leser"}  # gilt, bis die erste Anmeldung die Gruppen kennt
            found = (await conn.execute(text(
                "UPDATE users SET plain_name = :n, email = COALESCE(email, :e) WHERE m365_oid = :oid RETURNING id"),
                values)).first()
            if found is None:  # schon angemeldet, als die Objekt-ID noch nicht gespeichert wurde (vor 0.8.0)
                found = (await conn.execute(text(
                    "UPDATE users SET m365_oid = :oid WHERE username = :u AND auth_provider = 'oidc' "
                    "AND m365_oid IS NULL RETURNING id"), values)).first()
            if found is not None or (member.get("mail") or "").lower() in elsewhere:
                counts["vorhanden"] += 1
                continue
            if automatic and role is None:
                continue
            created = (await conn.execute(text(
                "INSERT INTO users (username, plain_name, email, role, auth_provider, m365_oid) "
                "VALUES (:u, :n, :e, :r, 'oidc', :oid) ON CONFLICT (username) DO NOTHING RETURNING id"), values)).first()
            counts["neu" if created else "belegt"] += 1
        await titles.apply_titles(conn)  # neue Konten tragen gleich den Titel aus Telefonliste/Organigramm
    if counts["neu"] or counts["belegt"] or not automatic:
        log.info("Benutzer aus Microsoft 365 übernommen", extra=counts)
    return counts


# --- Gruppen zur Auswahl ----------------------------------------------------------------------------

GROUPS_CACHE_S = 300


async def list_groups(app) -> list[tuple[str, str]] | None:
    """Gruppen des Mandanten (ID, Name) zur Auswahl: Sicherheitsgruppen und Microsoft-365-Gruppen (Teams), über die
    eigene App-Registrierung. None: nicht verfügbar; den Grund legt sie in app.state.m365_groups_problem ab."""
    s: Settings = app.state.settings
    app.state.m365_groups_problem = None
    if not (tenant_of(s) and s.oidc_client_id and s.oidc_client_secret):
        return None
    cached = getattr(app.state, "m365_groups", None)
    if cached and cached[0] == s.oidc_client_id and time.monotonic() - cached[1] < GROUPS_CACHE_S:
        return cached[2]
    http: httpx.AsyncClient = app.state.http
    try:
        headers = {"Authorization": f"Bearer {await app_token(app)}"}
        url = f"{GRAPH}/groups?$select=id,displayName,securityEnabled,groupTypes&$top=999"
        groups: list[tuple[str, str]] = []
        for _ in range(5):  # höchstens 5000 Gruppen
            page = await http.get(url, headers=headers, timeout=10)
            if page.status_code == 403:
                raise M365Error("Microsoft verweigert das Lesen der Gruppen. Kurz nach der Einrichtung dauert es oft "
                                "ein paar Minuten, bis die Rechte gelten; sonst oben „Schlüssel erneuern“.")
            page.raise_for_status()
            data = page.json()
            groups += [(g["id"], g.get("displayName") or g["id"]) for g in data.get("value", [])
                       if g.get("securityEnabled") or "Unified" in (g.get("groupTypes") or [])]  # ohne Verteiler
            url = data.get("@odata.nextLink")
            if not url:
                break
    except M365Error as exc:
        app.state.m365_groups_problem = str(exc)
        log.warning("Gruppen aus Microsoft 365 nicht abrufbar", extra={"grund": str(exc)[:200]})
        return None
    except Exception as exc:
        app.state.m365_groups_problem = f"Microsoft antwortet nicht wie erwartet ({type(exc).__name__})."
        log.warning("Gruppen aus Microsoft 365 nicht abrufbar", extra={"error_type": type(exc).__name__})
        return None
    groups.sort(key=lambda g: g[1].lower())
    app.state.m365_groups = (s.oidc_client_id, time.monotonic(), groups)
    return groups


# --- Erinnerung vor Ablauf des Schlüssels -----------------------------------------------------------

async def remind_secret_expiry(conn: AsyncConnection, settings: Settings, today: date) -> int:
    """Administratoren erinnern, wenn der Schlüssel bald abläuft (höchstens einmal je Woche). Liefert die Zahl."""
    from app.notify import add_notification

    days = secret_days_left(settings, today)
    if days is None or days > REMIND_DAYS:
        return 0
    last = (await conn.execute(text("SELECT value FROM meta WHERE key = 'm365_secret_reminded'"))).scalar_one_or_none()
    if last and (today - date.fromisoformat(last)).days < REMIND_EVERY_DAYS:
        return 0
    title = ("Der Schlüssel für die Anmeldung mit Microsoft ist abgelaufen" if days < 0 else
             f"Der Schlüssel für die Anmeldung mit Microsoft läuft in {days} Tagen ab")
    body = ("Unter Verwaltung › Anbindungen › Microsoft 365 „Schlüssel erneuern“ wählen und mit einem "
            "Administratorkonto bei Microsoft anmelden. Danach gilt er wieder zwei Jahre.")
    admins = (await conn.execute(text("SELECT id FROM users WHERE role = 'admin' AND active"))).scalars().all()
    for admin in admins:
        await add_notification(conn, admin, "m365", title, body, connection_url("oidc"))
    await conn.execute(text("INSERT INTO meta (key, value) VALUES ('m365_secret_reminded', :d) "
                            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"), {"d": today.isoformat()})
    return len(admins)
