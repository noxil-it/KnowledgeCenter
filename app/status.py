"""Stand der verbundenen Dienste für die Übersicht der Verwaltung.

Alle Prüfungen laufen gleichzeitig und jede höchstens CHECK_TIMEOUT_S Sekunden. Die Übersicht wartet nicht darauf:
Sie lädt sofort und holt den Stand nach (current_status); das Ergebnis gilt CACHE_S Sekunden, bis jemand neu prüfen
lässt oder Einstellungen ändert. Geprüft wird nur lesend: anmelden, auflisten, nachfragen, nie etwas ändern.
"""

import asyncio
import os
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI
from sqlalchemy import text

from app import licensing, notify
from app.auth.kerberos import KerberosLogin
from app.auth.ldap import LdapAuthenticator
from app.auth.oidc import OidcClient
from app.config import Settings
from app.connections import connection_url
from app.m365 import secret_days_left
from shared import smb, tls

CHECK_TIMEOUT_S = 5.0
CACHE_S = 60.0  # so lange gilt ein Ergebnis, ohne dass neu geprüft wird


@dataclass
class Status:
    group: str
    label: str
    state: str  # ok, fehler, aus, hinweis
    message: str
    link: str = ""


async def _timed(coro, timeout: float = CHECK_TIMEOUT_S):
    """Liefert (ok, Ergebnis oder Fehlermeldung)."""
    try:
        return True, await asyncio.wait_for(coro, timeout)
    except TimeoutError:
        return False, f"keine Antwort nach {timeout:.0f} Sekunden"
    except Exception as exc:
        return False, smb.describe(exc) if isinstance(exc, smb.SmbError) else f"{type(exc).__name__}: {str(exc)[:160]}"


async def _http_alive(http, base_url: str) -> str:
    """Antwortet der Dienst? Jede HTTP-Antwort unter 500 zählt."""
    response = await http.get(base_url.rstrip("/") + "/health", timeout=CHECK_TIMEOUT_S)
    if response.status_code >= 500:
        raise RuntimeError(f"meldet Fehler {response.status_code}")
    return "erreichbar"


async def _tcp_alive(host: str, port: int) -> str:
    _, writer = await asyncio.open_connection(host, port)
    writer.close()
    await writer.wait_closed()
    return "Server erreichbar"


def _mount_alive(path: Path) -> str:
    entries = os.listdir(path)
    return f"eingehängter Ordner lesbar ({len(entries)} Einträge oben)"


async def _source_status(app: FastAPI, source) -> Status:
    link = connection_url("freigaben")
    label = source.name
    if not source.enabled:
        return Status("Freigaben", label, "aus", "ausgeschaltet", link)
    if source.access == "smb":
        try:
            target = smb.target_from_stored(source.smb, app.state.box)
        except smb.SmbError as exc:
            return Status("Freigaben", label, "fehler", str(exc), link)
        ok, result = await _timed(asyncio.to_thread(smb.check, target))
        message = f"{target.location}: " + ("erreichbar" if ok else result)
    else:
        ok, result = await _timed(asyncio.to_thread(_mount_alive, Path(app.state.settings.shares_dir) / source.root))
        message = result if ok else "eingehängter Ordner nicht erreichbar"
    if ok and source.last_status == "error":
        return Status("Freigaben", label, "hinweis", f"{message} · letzter Abgleich mit Fehler: {source.last_error}", link)
    return Status("Freigaben", label, "ok" if ok else "fehler", message, link)


async def _m365_files_status(app: FastAPI) -> list[Status]:
    link = connection_url("m365dateien")
    async with app.state.engine.connect() as conn:
        rows = (await conn.execute(text(
            "SELECT s.id, s.name, s.root, s.enabled, "
            "(SELECT count(*) FROM documents d WHERE d.source_id = s.id) AS documents, "
            "(SELECT count(*) FROM documents d WHERE d.source_id = s.id AND NOT EXISTS "
            " (SELECT 1 FROM document_access a WHERE a.document_id = d.id)) AS hidden, "
            "(SELECT count(*) FROM m365_drives m WHERE m.source_id = s.id) AS drives, "
            "(SELECT count(*) FROM m365_drives m WHERE m.source_id = s.id AND m.last_error IS NOT NULL) AS drive_errors, "
            "r.status AS last_status, r.error AS last_error, r.finished_at "
            "FROM sources s LEFT JOIN LATERAL (SELECT status, error, finished_at FROM index_runs WHERE source_id = s.id "
            "ORDER BY id DESC LIMIT 1) r ON true WHERE s.kind = 'm365' ORDER BY s.id"))).all()
    entries = []
    for row in rows:
        if not row.enabled:
            entries.append(Status("Microsoft 365", row.name, "aus", "nicht eingeschaltet", link))
            continue
        drives = f"{row.drives} OneDrive-Speicher" if row.root == "onedrive" else f"{row.drives} Bibliotheken"
        counts = f"{drives}, {row.documents} Dateien"
        if row.hidden:
            counts += f", davon {row.hidden} für niemanden sichtbar (Rechte nicht auflösbar)"
        if row.last_status is None:
            entries.append(Status("Microsoft 365", row.name, "hinweis", "eingeschaltet, erster Abgleich steht aus", link))
        elif row.last_status == "error":
            entries.append(Status("Microsoft 365", row.name, "fehler", f"letzter Abgleich: {row.last_error}", link))
        elif row.last_status == "running":
            entries.append(Status("Microsoft 365", row.name, "ok", f"Abgleich läuft · {counts}", link))
        else:
            state = "hinweis" if row.drive_errors or row.hidden else "ok"
            entries.append(Status("Microsoft 365", row.name, state, f"{counts}", link))
    return entries


async def _ai_status(app: FastAPI, s: Settings) -> list[Status]:
    link = connection_url("ki")
    http = app.state.http

    async def one(label: str, url: str, model: str, external: bool) -> Status:
        if not url:
            return Status("KI", label, "aus", "nicht verbunden; die Suche läuft ohne diesen Dienst", link)
        if external:
            return Status("KI", label, "hinweis", f"{model} außer Haus; Fragen und Textabschnitte gehen an den "
                                                  "Anbieter (wird hier nicht geprüft)", link)
        ok, result = await _timed(_http_alive(http, url))
        detail = f"{model} · " if model else ""
        return Status("KI", label, "ok" if ok else "fehler", detail + (result if ok else f"nicht erreichbar ({result})"), link)

    # die drei Dienste gleichzeitig: Ein abgeschalteter hält die anderen nicht auf
    return list(await asyncio.gather(one("Bedeutungssuche", s.embed_base_url, s.embed_model, False),
                                     one("Reranker", s.rerank_base_url, "", False),
                                     one("Antwort-KI", s.llm_base_url, s.llm_model, s.llm_external)))


async def _oidc_status(app: FastAPI, s: Settings) -> Status:
    link = connection_url("oidc")
    if not (s.oidc_issuer and s.oidc_client_id):
        return Status("Anmeldung", "Microsoft 365", "aus", "nicht eingerichtet", link)
    if not s.oidc_login:
        return Status("Anmeldung", "Microsoft 365", "aus", "abgeschaltet, Microsoft 365 nur angebunden", link)
    ok, result = await _timed(OidcClient(app.state.http, s).metadata())
    if not ok:
        return Status("Anmeldung", "Microsoft 365", "fehler", f"Anbieter nicht erreichbar ({result})", link)
    if not s.app_base_url:
        return Status("Anmeldung", "Microsoft 365", "hinweis", "Anbieter erreichbar, aber die Adresse der Anwendung fehlt; "
                                                               "die Anmeldung bleibt aus", connection_url("allgemein"))
    days = secret_days_left(s)
    if days is not None and days < 0:
        return Status("Anmeldung", "Microsoft 365", "fehler", "Der geheime Schlüssel ist abgelaufen; „Schlüssel erneuern“", link)
    if days is not None and days <= 28:
        return Status("Anmeldung", "Microsoft 365", "hinweis",
                      f"Anmeldung eingeschaltet; der Schlüssel läuft in {days} Tagen ab („Schlüssel erneuern“)", link)
    until = f", Schlüssel gültig bis {s.m365_secret_expires[8:10]}.{s.m365_secret_expires[5:7]}.{s.m365_secret_expires[:4]}" if days is not None else ""
    return Status("Anmeldung", "Microsoft 365", "ok", f"Anbieter erreichbar, Anmeldung eingeschaltet{until}", link)


async def _ldap_status(s: Settings) -> Status:
    link = connection_url("ldap")
    if not (s.ldap_url and s.ldap_base_dn):
        return Status("Anmeldung", "Active Directory", "aus", "nicht eingerichtet", link)
    ok, result = await _timed(asyncio.to_thread(LdapAuthenticator(s).check))
    return Status("Anmeldung", "Active Directory", "ok" if ok else "fehler", result if ok else f"{result}", link)


async def _kerberos_status(s: Settings) -> list[Status]:
    """Anmeldung ohne Eingabe: eine Zeile nur, wenn sie eingeschaltet ist."""
    if not s.kerberos_enabled:
        return []
    ok, result = await _timed(asyncio.to_thread(KerberosLogin(s).check))
    state = "fehler" if not ok else "hinweis" if "Achtung:" in result else "ok"
    return [Status("Anmeldung", "Ohne Eingabe (Kerberos)", state, f"{result}", connection_url("kerberos"))]


async def virus_status(s: Settings) -> Status:
    from app import virus

    link = connection_url("virenschutz")
    if not s.virus_scan:
        return Status("Sicherheit", "Virenprüfung", "aus", "ausgeschaltet; Uploads werden nicht geprüft", link)
    ok, result = await _timed(virus.version(s))
    if not ok:
        return Status("Sicherheit", "Virenprüfung", "fehler", f"ClamAV {result}; Uploads werden abgelehnt", link)
    name, stamp = result
    if stamp is None:
        return Status("Sicherheit", "Virenprüfung", "ok", name, link)
    age = (datetime.now(UTC) - stamp).days
    message = f"{name}, Signaturen vom {stamp:%d.%m.%Y}"
    if age > virus.SIGNATURES_OLD_DAYS:
        return Status("Sicherheit", "Virenprüfung", "hinweis",
                      f"{message}: seit {age} Tagen nicht aktualisiert (Verbindung von clamav nach außen prüfen)", link)
    return Status("Sicherheit", "Virenprüfung", "ok", message, link)


def _ca_status() -> list[Status]:
    """Eigene Zertifikate: das des Proxys (compose.https.yml) und die Zertifizierungsstellen aus CA_DIR, wie sie
    beim Start geladen wurden. Ohne Dateien keine Zeile."""
    server, own = tls.server_summary(), tls.summary(tls.loaded())
    return ([Status("Sicherheit", "HTTPS-Zertifikat", *server)] if server else []) + (
        [Status("Sicherheit", "Eigene Zertifizierungsstellen", *own)] if own else [])


async def _notify_status() -> list[Status]:
    """Nur solange Mitteilungen für alle abgeschaltet sind (NOTIFY_MODE): damit es nach der Einrichtung auffällt."""
    if not notify.mail_off():
        return []
    message = ("abgeschaltet: Es entstehen keine Mitteilungen, E-Mails und Teams-Karten" if notify.muted()
               else "ohne E-Mail: Mitteilungen erscheinen nur in der Anwendung")
    return [Status("Mitteilungen", "Mitteilungen an alle", "hinweis", message, connection_url("mitteilungen"))]


async def _mail_status(app: FastAPI, s: Settings) -> Status:
    link = connection_url("email")
    if not app.state.mailer.enabled:
        return Status("Mitteilungen", "E-Mail-Versand", "aus", "nicht eingerichtet; Mitteilungen nur in der Anwendung", link)
    ok, result = await _timed(_tcp_alive(s.smtp_host, s.smtp_port))
    if not ok:
        return Status("Mitteilungen", "E-Mail-Versand", "fehler", f"{s.smtp_host}: nicht erreichbar ({result})", link)
    async with app.state.engine.connect() as conn:
        failed = (await conn.execute(text(
            "SELECT count(*) FROM notifications WHERE mail_status = 'failed' AND mailed_at > now() - interval '7 days'"
        ))).scalar_one()
    if failed:
        return Status("Mitteilungen", "E-Mail-Versand", "hinweis",
                      f"{s.smtp_host} erreichbar, aber {failed} E-Mails sind in den letzten sieben Tagen nicht "
                      "hinausgegangen (Einzelheiten im Log der App)", link)
    return Status("Mitteilungen", "E-Mail-Versand", "ok", f"{s.smtp_host} erreichbar", link)


async def service_status(app: FastAPI) -> list[Status]:
    s: Settings = app.state.settings
    async with app.state.engine.connect() as conn:
        sources = (await conn.execute(text(
            "SELECT s.id, s.name, s.root, s.enabled, s.access, s.smb, r.status AS last_status, r.error AS last_error "
            "FROM sources s LEFT JOIN LATERAL (SELECT status, error FROM index_runs WHERE source_id = s.id "
            "ORDER BY id DESC LIMIT 1) r ON true WHERE s.kind = 'share' ORDER BY lower(s.name)"))).all()
    results = await asyncio.gather(
        *(_source_status(app, source) for source in sources),
        _m365_files_status(app),
        _ai_status(app, s), _oidc_status(app, s), _ldap_status(s), _kerberos_status(s),
        _notify_status(), _mail_status(app, s),
        virus_status(s),
    )
    flat: list[Status] = []
    for item in results:
        flat.extend(item if isinstance(item, list) else [item])
    flat.extend(_ca_status())
    if found := licensing.summary(getattr(app.state, "license", None), licensing.today()):
        flat.append(Status("Lizenz", "Lizenz", *found, licensing.PAGE))
    if not sources:
        flat.insert(0, Status("Freigaben", "Freigaben", "aus", "keine Freigabe eingebunden", connection_url("freigaben")))
    return flat


def cached_status(app: FastAPI) -> tuple[list[Status], datetime] | None:
    """Der zuletzt geprüfte Stand mit seinem Zeitpunkt, solange er noch gilt; sonst None."""
    cached = getattr(app.state, "status_cache", None)
    if cached is None or time.monotonic() - cached[0] >= CACHE_S:
        return None
    return cached[1], cached[2]


async def current_status(app: FastAPI, *, fresh: bool = False) -> tuple[list[Status], datetime]:
    """Stand der Dienste und wann er geprüft wurde. Geprüft wird nur, wenn kein gültiges Ergebnis vorliegt oder
    fresh es verlangt; gleichzeitige Aufrufe teilen sich eine Prüfung."""
    lock = getattr(app.state, "status_lock", None)
    if lock is None:
        lock = app.state.status_lock = asyncio.Lock()
    async with lock:
        cached = None if fresh else cached_status(app)
        if cached is None:
            cached = (await service_status(app), datetime.now(UTC))
            app.state.status_cache = (time.monotonic(), *cached)
        return cached


def forget_status(app: FastAPI) -> None:
    """Nach Änderungen an Anbindungen oder Quellen: Die Übersicht prüft beim nächsten Aufruf neu."""
    app.state.status_cache = None
