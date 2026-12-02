"""Lizenz in der App: Stand laden und merken, Schlüssel hinterlegen, Sperre für alle Anfragen, Erinnerung.

Ohne gültige Lizenz antwortet die Anwendung nur noch mit der Seite /lizenz (dazu ihre Dateien unter /static und
die Zustandsabfrage für Docker). Die Sperre sitzt vor allen Routen (LicenseGate), nicht an den einzelnen Seiten:
Eine neue Route ist von selbst mit gesperrt. Geprüft wird der Schlüssel in shared/license.py.
"""

import logging
import time
from datetime import date

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection
from starlette.responses import JSONResponse, RedirectResponse

from app import audit
from app.access import HUMAN
from app.notify import add_notification
from shared import license as lic

log = logging.getLogger("kc.license")

PAGE = "/lizenz"
# Was ohne Lizenz erreichbar bleibt: die Seite für den Schlüssel, ihre Dateien, die Zustandsabfrage für Docker
OPEN_PATHS = frozenset({PAGE, "/favicon.ico", "/api/health"})
OPEN_PREFIXES = ("/static/",)
RELOAD_S = 60  # so oft liest die App den Schlüssel neu aus der Datenbank (Wiederherstellung, Eingriff von Hand)
RETRY_S = 5  # nach einem Fehler der Datenbank
REMIND_EVERY_DAYS = 7
LOCKED_DETAIL = "Keine gültige Lizenz. Bitte den Lizenzschlüssel unter /lizenz eintragen."


def today() -> date:
    return date.today()


def is_open(path: str) -> bool:
    return path in OPEN_PATHS or path.startswith(OPEN_PREFIXES)


async def load(app) -> lic.State:
    """Schlüssel aus der Datenbank lesen und prüfen. Ist die Datenbank nicht erreichbar, gilt der letzte Stand."""
    try:
        async with app.state.engine.connect() as conn:
            key = (await conn.execute(text(lic.TABLE_SQL))).scalar_one_or_none()
    except Exception as exc:
        log.error("Lizenz nicht lesbar", extra={"grund": type(exc).__name__})
        if getattr(app.state, "license", None) is None:
            app.state.license = lic.State(None, "datenbank")
        app.state.license_read = time.monotonic() - RELOAD_S + RETRY_S
        return app.state.license
    previous = getattr(app.state, "license", None)
    app.state.license = lic.check(key, today())
    app.state.license_raw = lic.normalize(key or "")
    app.state.license_read = time.monotonic()
    if previous is None or previous.problem != app.state.license.problem:
        found = app.state.license.license
        log.info("Lizenz geprüft", extra={"stand": app.state.license.problem or "gültig",
                                          "nummer": found.number if found else ""})
    return app.state.license


async def current(app) -> lic.State:
    """Der Stand jetzt. Der Schlüssel wird höchstens alle RELOAD_S gelesen, das Datum bei jedem Aufruf gewertet."""
    read = getattr(app.state, "license_read", None)
    if read is None or time.monotonic() - read >= RELOAD_S:
        await load(app)
    state: lic.State = app.state.license
    if state.license is not None:
        state = app.state.license = lic.judge(state.license, today())
    return state


def valid(app) -> bool:
    """Für Stellen ohne await (Abhängigkeiten der Routen): der Stand, den die Sperre für diese Anfrage geprüft hat."""
    state = getattr(app.state, "license", None)
    return state is not None and state.valid


async def activate(app, key: str, user=None) -> lic.License:
    """Schlüssel prüfen und hinterlegen; ersetzt den bisherigen. LicenseError, wenn er nicht gilt."""
    found = lic.parse(key)
    state = lic.judge(found, today())
    if state.problem == "abgelaufen":
        raise lic.LicenseError(f"Dieser Lizenzschlüssel ist am {found.expires:%d.%m.%Y} abgelaufen.")
    if state.problem:
        raise lic.LicenseError(lic.MESSAGES[state.problem])
    raw = lic.normalize(key)
    async with app.state.engine.begin() as conn:
        await conn.execute(text(
            "INSERT INTO license (id, key, entered_by) VALUES (1, :k, :b) ON CONFLICT (id) DO UPDATE "
            "SET key = EXCLUDED.key, entered_at = now(), entered_by = EXCLUDED.entered_by"),
            {"k": raw, "b": getattr(user, "username", "") or ""})
        await conn.execute(text("DELETE FROM meta WHERE key = 'license_reminded'"))
        # ohne gültige Lizenz trägt den Schlüssel ein, wer die Seite erreicht: Dann gibt es keinen Handelnden
        await audit.record(conn, "lizenz.hinterlegt", user, found.number, kunde=found.customer,
                           gueltig_bis=found.expires.isoformat() if found.expires else "unbefristet",
                           **({} if user is not None else {"actor_name": "ohne Anmeldung"}))
    app.state.license, app.state.license_raw, app.state.license_read = state, raw, time.monotonic()
    app.state.status_cache = None  # die Übersicht der Verwaltung zeigt die Lizenz
    return found


async def keep(app) -> None:
    """Nach dem Wiederherstellen einer Sicherung: Die Lizenz dieser Installation bleibt, was auch in der Sicherung
    stand. Sicherungen enthalten den Schlüssel nicht."""
    raw = getattr(app.state, "license_raw", "")
    if not raw:
        return
    async with app.state.engine.begin() as conn:
        await conn.execute(text("INSERT INTO license (id, key, entered_by) VALUES (1, :k, 'wiederherstellung') "
                                "ON CONFLICT (id) DO NOTHING"), {"k": raw})
    app.state.license_read = None


def summary(state: lic.State | None, day: date) -> tuple[str, str] | None:
    """Zeile für die Übersicht der Verwaltung: (Zustand, Text). None ohne Lizenz."""
    if state is None or state.license is None:
        return None
    found, days = state.license, state.license.days_left(day)
    base = f"{found.customer} · {found.number}"
    if days is None:
        return "ok", f"{base} · unbefristet"
    if days < 0:
        return "fehler", f"{base} · abgelaufen am {found.expires:%d.%m.%Y}"
    return ("hinweis" if days <= lic.WARN_DAYS else "ok"), f"{base} · gültig bis {found.expires:%d.%m.%Y}"


async def remind(conn: AsyncConnection, state: lic.State, day: date) -> int:
    """Administratoren erinnern, wenn die Lizenz bald abläuft (höchstens einmal je Woche). Liefert die Zahl."""
    days = state.license.days_left(day) if state.valid else None
    if days is None or days > lic.WARN_DAYS:
        return 0
    last = (await conn.execute(text("SELECT value FROM meta WHERE key = 'license_reminded'"))).scalar_one_or_none()
    if last and (day - date.fromisoformat(last)).days < REMIND_EVERY_DAYS:
        return 0
    when = "heute" if days == 0 else "morgen" if days == 1 else f"in {days} Tagen"
    title = f"Die Lizenz läuft {when} ab"
    body = (f"Gültig bis {state.license.expires:%d.%m.%Y}. Danach ist die Anwendung gesperrt, bis ein neuer "
            "Lizenzschlüssel eingetragen ist (Verwaltung › Lizenz).")
    admins = (await conn.execute(text(f"SELECT id FROM users WHERE role = 'admin' AND active AND {HUMAN}"))).scalars().all()
    for admin in admins:
        await add_notification(conn, admin, "lizenz", title, body, PAGE)
    await conn.execute(text("INSERT INTO meta (key, value) VALUES ('license_reminded', :d) "
                            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"), {"d": day.isoformat()})
    return len(admins)


class LicenseGate:
    """Lässt ohne gültige Lizenz nur die Seite für den Schlüssel durch. Reines ASGI, vor allen Routen."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        state = await current(scope["app"])
        if state.valid or (scope["type"] == "http" and is_open(scope["path"])):
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":  # WebSocket: ablehnen, ohne anzunehmen
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["path"].startswith("/api/"):
            response = JSONResponse({"detail": LOCKED_DETAIL}, status_code=403)
        else:
            response = RedirectResponse(PAGE, status_code=303)
        await response(scope, receive, send)
