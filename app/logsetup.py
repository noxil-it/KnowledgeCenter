"""Strukturiertes JSON-Logging mit Request-ID.

Fragen und Dokumentinhalte gehören nicht ins Container-Log (nur in query_log).
Geloggt werden deshalb nur Methode, Pfad ohne Query-String, Status und Dauer.
"""

import json
import logging
import re
import sys
import time
import uuid
from contextvars import ContextVar
from datetime import UTC, datetime

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
# Adresse des Aufrufers für das Protokoll (app/audit.py). Hinter einem Reverse-Proxy nur richtig, wenn dessen
# Adresse in FORWARDED_ALLOW_IPS steht (uvicorn übernimmt dann X-Forwarded-For).
client_ip_var: ContextVar[str] = ContextVar("client_ip", default="")

_STANDARD_ATTRS = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}
_VALID_REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
# Die Anzeige des Schwarzen Bretts ohne Anmeldung trägt ihren Schlüssel in der Adresse (/anzeige/<Schlüssel>/…) und
# ruft alle paar Sekunden ab: Im Log stünde er sonst in jeder Zeile, lesbar für alle, die Logs lesen dürfen (B-73).
_DISPLAY = re.compile(r"^(/anzeige/)[^/]+")


def logged_path(path: str) -> str:
    """Der Pfad, wie er im Zugriffslog steht: ohne den Schlüssel der Anzeige."""
    return _DISPLAY.sub(r"\1…", path)

access_log = logging.getLogger("kc.access")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        request_id = request_id_var.get()
        if request_id:
            entry["request_id"] = request_id
        entry.update({k: v for k, v in record.__dict__.items() if k not in _STANDARD_ATTRS})
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


def setup_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    # uvicorn bringt eigene Handler mit; alles soll durch den JSON-Handler laufen
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    # ersetzt durch kc.access (ohne Query-String, mit Request-ID)
    uvicorn_access = logging.getLogger("uvicorn.access")
    uvicorn_access.handlers.clear()
    uvicorn_access.propagate = False
    # httpx protokolliert sonst jede ausgehende Anfrage (auch jede Health-Abfrage) mit URL
    logging.getLogger("httpx").setLevel(logging.WARNING)


class RequestContextMiddleware:
    """Setzt die Request-ID (Header X-Request-ID) und schreibt eine Zugriffszeile je Anfrage.

    Reines ASGI statt BaseHTTPMiddleware, damit gestreamte Antworten (SSE) nicht gepuffert werden.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = dict(scope["headers"]).get(b"x-request-id", b"").decode("latin-1")
        request_id = incoming if _VALID_REQUEST_ID.fullmatch(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        ip_token = client_ip_var.set((scope.get("client") or ("",))[0] or "")
        start = time.perf_counter()
        status = 500

        async def send_with_request_id(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message = {
                    **message,
                    "headers": [*message.get("headers", []), (b"x-request-id", request_id.encode("ascii"))],
                }
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            access_log.info(
                "request",
                extra={
                    "method": scope["method"],
                    "path": logged_path(scope["path"]),
                    "status": status,
                    "duration_ms": round((time.perf_counter() - start) * 1000),
                },
            )
            request_id_var.reset(token)
            client_ip_var.reset(ip_token)
