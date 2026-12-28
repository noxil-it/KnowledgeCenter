"""Grenzen für die Größe von Anfragen.

Ohne sie nähme die Anwendung beliebig große Anfragen an: Formulare und JSON liest sie ganz in den Arbeitsspeicher,
Uploads legt sie zuerst als temporäre Datei ab – und bei vielen Adressen, bevor die Anmeldung geprüft ist (FastAPI
liest den Inhalt, bevor es die Abhängigkeiten einer Route auflöst).

- Wer nicht angemeldet ist (keine gültige Sitzung, kein gültiger API-Schlüssel), schickt höchstens ANON_BYTES.
  Das reicht für Anmeldung, Code und Passkey.
- Anfragen ohne Datei (Formular, JSON): bis REQUEST_MAX_MB.
- Anfragen mit Dateien (multipart): zusammen bis UPLOAD_REQUEST_MAX_MB. Die einzelne Datei begrenzt weiter
  UPLOAD_MAX_MB. Ausgenommen ist das Hochladen einer Sicherung, und nur für Administratoren: Für alle anderen
  gilt auch an dieser Adresse die Grenze, sonst füllte jede Sitzung die Platte, bevor die Route sie abweist (B-45).

Gezählt wird, was wirklich ankommt, nicht nur die Angabe Content-Length. Abgelehnt wird mit 413 an der Stelle, an
der die Anwendung den Inhalt liest: So antwortet sie mit ihrer Fehlerseite bzw. mit JSON an der Schnittstelle.
"""

from fastapi import HTTPException
from starlette.requests import Request

from app import apikeys
from app.auth.deps import SESSION_COOKIE
from app.auth.service import load_session
from app.digits import is_number

ANON_BYTES = 1 << 20
UNLIMITED = ("/verwaltung/wartung/hochladen",)  # Sicherung hochladen (app/web/maintenance_pages.py)
TOO_LARGE = "Die Anfrage ist zu groß."


def limit_for(path: str, content_type: str, settings) -> int:
    """Höchste Größe in Bytes. Für Administratoren gilt sie an den Adressen aus UNLIMITED nicht."""
    if content_type.lower().startswith("multipart/"):
        return settings.upload_request_max_mb << 20
    return settings.request_max_mb << 20


async def role_of(request: Request) -> str:
    """Stufe des angemeldeten Kontos; leer: nicht angemeldet (keine gültige Sitzung, kein gültiger Schlüssel)."""
    state = request.app.state
    api = request.url.path == apikeys.API_PREFIX or request.url.path.startswith(apikeys.API_PREFIX + "/")
    token = apikeys.token_from(request.headers) if api else request.cookies.get(SESSION_COOKIE)
    if not token:
        return ""
    async with state.engine.begin() as conn:
        if api:
            return "api" if await apikeys.session_for(conn, token, state.settings.api_key_login_days) is not None else ""
        session = await load_session(conn, token)
        return session.user.role if session is not None else ""


class BodyLimit:
    """Reines ASGI: zählt die ankommenden Bytes mit und bricht das Lesen ab, sobald eine Grenze überschritten ist."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        content_type = request.headers.get("content-type", "")
        limit = limit_for(scope["path"], content_type, request.app.state.settings)
        unlimited = scope["path"] in UNLIMITED and content_type.lower().startswith("multipart/")
        declared = request.headers.get("content-length", "")
        received = int(declared) if is_number(declared) else 0  # die Angabe gilt schon vor dem ersten Byte
        role: str | None = None

        async def check() -> None:
            nonlocal role
            too_big = HTTPException(413, f"Die Anfrage ist größer als {limit >> 20} MB")
            if received > limit and not unlimited:
                raise too_big
            if received > ANON_BYTES:
                if role is None:
                    role = await role_of(request)
                if not role:
                    raise HTTPException(413, TOO_LARGE)
                if received > limit and role != "admin":
                    raise too_big

        counted = 0

        async def limited():
            nonlocal received, counted
            await check()
            message = await receive()
            if message["type"] == "http.request":
                counted += len(message.get("body") or b"")
                if counted > received:
                    received = counted
                    await check()
            return message

        await self.app(scope, limited, send)
