"""Grenzen für die Größe von Anfragen.

Ohne sie nähme die Anwendung beliebig große Anfragen an: Formulare und JSON liest sie ganz in den Arbeitsspeicher,
Uploads legt sie zuerst als temporäre Datei ab – und bei vielen Adressen, bevor die Anmeldung geprüft ist (FastAPI
liest den Inhalt, bevor es die Abhängigkeiten einer Route auflöst).

- Wer nicht angemeldet ist (keine gültige Sitzung, kein gültiger API-Schlüssel), schickt höchstens ANON_BYTES.
  Das reicht für Anmeldung, Code und Passkey.
- Anfragen ohne Datei (Formular, JSON): bis REQUEST_MAX_MB.
- Anfragen mit Dateien (multipart): zusammen bis UPLOAD_REQUEST_MAX_MB. Die einzelne Datei begrenzt weiter
  UPLOAD_MAX_MB. Ausgenommen ist das Hochladen einer Sicherung (nur Administratoren, beliebig groß).

Gezählt wird, was wirklich ankommt, nicht nur die Angabe Content-Length. Abgelehnt wird mit 413 an der Stelle, an
der die Anwendung den Inhalt liest: So antwortet sie mit ihrer Fehlerseite bzw. mit JSON an der Schnittstelle.
"""

from fastapi import HTTPException
from starlette.requests import Request

from app import apikeys
from app.auth.deps import SESSION_COOKIE
from app.auth.service import load_session

ANON_BYTES = 1 << 20
UNLIMITED = ("/verwaltung/wartung/hochladen",)  # Sicherung hochladen (app/web/maintenance_pages.py)
TOO_LARGE = "Die Anfrage ist zu groß."


def limit_for(path: str, content_type: str, settings) -> int | None:
    """Höchste Größe in Bytes; None: unbegrenzt."""
    if content_type.lower().startswith("multipart/"):
        return None if path in UNLIMITED else settings.upload_request_max_mb << 20
    return settings.request_max_mb << 20


async def signed_in(request: Request) -> bool:
    state = request.app.state
    api = request.url.path == apikeys.API_PREFIX or request.url.path.startswith(apikeys.API_PREFIX + "/")
    token = apikeys.token_from(request.headers) if api else request.cookies.get(SESSION_COOKIE)
    if not token:
        return False
    async with state.engine.begin() as conn:
        if api:
            return await apikeys.session_for(conn, token) is not None
        return await load_session(conn, token, state.settings.session_hours) is not None


class BodyLimit:
    """Reines ASGI: zählt die ankommenden Bytes mit und bricht das Lesen ab, sobald eine Grenze überschritten ist."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        limit = limit_for(scope["path"], request.headers.get("content-type", ""), request.app.state.settings)
        declared = request.headers.get("content-length", "")
        received = int(declared) if declared.isdigit() else 0  # die Angabe gilt schon vor dem ersten Byte
        known: bool | None = None

        async def check() -> None:
            nonlocal known
            if limit is not None and received > limit:
                raise HTTPException(413, f"Die Anfrage ist größer als {limit >> 20} MB")
            if received > ANON_BYTES:
                if known is None:
                    known = await signed_in(request)
                if not known:
                    raise HTTPException(413, TOO_LARGE)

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
