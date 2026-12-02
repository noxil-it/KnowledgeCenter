import asyncio
import logging
import mimetypes
from contextlib import asynccontextmanager, suppress
from datetime import date
from pathlib import Path
from urllib.parse import quote

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import HTTPException
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.ext.asyncio import create_async_engine

from app import (
    accounts,
    acks,
    actions,
    forms,
    itcheck,
    licensing,
    maintenance,
    org,
    owners,
    phones,
    recert,
    syncjobs,
    teams,
)
from app.admin_settings import rebuild_services, reload_settings
from app.api.health import router as health_router
from app.api.v1 import routers as api_v1_routers
from app.auth.deps import Forbidden, NotAuthenticated, PasswordChangeRequired, is_api
from app.auth.service import LoginThrottle, ensure_first_admin
from app.config import Settings, get_settings
from app.logsetup import RequestContextMiddleware, setup_logging
from app.m365 import remind_secret_expiry
from app.mailcode import MailCodes
from app.notify import deliver_pending_mails
from app.passkeys import Challenges
from app.processes import index_missing
from app.ratelimit import ApiLimiter, TooManyRequests
from app.reviews import create_due_notifications
from app.web.access_pages import router as access_router
from app.web.ack_pages import router as ack_router
from app.web.action_pages import router as action_router
from app.web.admin_pages import router as admin_router
from app.web.apikey_pages import router as apikey_router
from app.web.audit_pages import router as audit_router
from app.web.auth_pages import router as auth_router
from app.web.common import STATIC_DIR, render
from app.web.design_pages import router as design_router
from app.web.files_pages import router as files_router
from app.web.form_pages import router as form_router
from app.web.intranet_pages import router as intranet_router
from app.web.it_pages import router as it_router
from app.web.license_pages import router as license_router
from app.web.maintenance_pages import router as maintenance_router
from app.web.news_pages import router as news_router
from app.web.org_pages import router as org_router
from app.web.owner_pages import router as owner_router
from app.web.phone_pages import router as phone_router
from app.web.process_pages import router as process_router
from app.web.review_pages import router as review_router
from app.web.search_pages import router as search_router
from app.web.settings_pages import router as settings_router
from app.web.space_pages import router as space_router
from app.web.teams_pages import router as teams_router
from shared import tls
from shared.secretbox import SecretBox

mimetypes.add_type("font/woff2", ".woff2")  # fehlt in der Typliste von Python 3.12
mimetypes.add_type("application/manifest+json", ".webmanifest")
log = logging.getLogger("kc.app")
# Ohne JIT: Die Abfragen der Anwendung sind kurz, haben aber viele Unterabfragen. Auf einer frischen Datenbank
# ohne Statistik hält PostgreSQL sie für teuer und übersetzt sie bei jeder Anfrage neu, was sie um ein Vielfaches
# verlangsamt.
ENGINE_ARGS = {"options": "-c jit=off"}


SYNC_JOBS = (phones.JOB, org.JOB, accounts.JOB, owners.JOB)  # Abgleiche mit den Verzeichnissen, im Hintergrund nach Plan (app/syncjobs.py)


async def notifier_loop(app: FastAPI) -> None:
    """Im Hintergrund: fällige Überprüfungen melden und wartende E-Mails verschicken."""
    await asyncio.sleep(20)
    while True:
        settings: Settings = app.state.settings  # kann sich in der Verwaltung ändern
        try:
            licensed = await licensing.current(app)
            if not licensed.valid:  # ohne Lizenz arbeitet auch im Hintergrund nichts
                await asyncio.sleep(60)
                continue
            async with app.state.engine.begin() as conn:
                created = await licensing.remind(conn, licensed, date.today())
                created += await create_due_notifications(
                    conn, today=date.today(), notice_days=settings.review_notice_days,
                    repeat_days=settings.review_overdue_repeat_days)
                created += await remind_secret_expiry(conn, settings, date.today())
                created += await forms.send_due_reminders(conn, date.today())
                created += await acks.send_due_reminders(conn, date.today())
                created += await actions.send_due_reminders(conn, date.today())
                created += await recert.send_due_reminders(conn, settings.owners_recert_months, date.today())
            mails = await deliver_pending_mails(app.state.engine, app.state.mailer, settings)
            await teams.deliver_pending(app)  # auch Wiederholungen und Karten der fälligen Überprüfungen
            await maintenance.run_if_due(app)
            await itcheck.run_checks(app.state.engine)
            if created or mails["sent"] or mails["failed"]:
                log.info("Mitteilungen", extra={"neu": created, **mails})
        except Exception as exc:  # die Schleife darf nicht enden
            log.error("Fehler beim Prüfen der Termine", exc_info=exc)
        await asyncio.sleep(max(1, settings.notify_interval_minutes) * 60)


def read_version() -> str:
    path = Path(__file__).resolve().parent.parent / "VERSION"
    return path.read_text(encoding="utf-8").strip() if path.exists() else "unbekannt"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings: Settings = app.state.settings
    if getattr(app.state, "engine", None) is None:  # Tests setzen ihre eigene Verbindung
        app.state.engine = create_async_engine(settings.database_url, pool_pre_ping=True, connect_args=ENGINE_ARGS)
    app.state.has_users = await ensure_first_admin(app.state.engine, settings)
    await licensing.load(app)
    await reload_settings(app)  # in der Verwaltung gespeicherte Einstellungen gelten statt .env
    async with app.state.engine.begin() as conn:  # vor 0.15.0 freigegebene Prozesse in die Suche
        await index_missing(conn)
    tasks = [asyncio.create_task(notifier_loop(app)), asyncio.create_task(syncjobs.loop(app, SYNC_JOBS))]
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(asyncio.CancelledError):
                await task
        await app.state.http.aclose()
        await app.state.engine.dispose()


def _wants_json(request: Request) -> bool:
    return request.url.path.startswith("/api/")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    setup_logging(settings.log_level)

    app = FastAPI(title="NOXIL KnowledgeCenter", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.base_settings = settings  # Werte aus .env
    app.state.box = SecretBox(settings.settings_key)
    app.state.version = read_version()
    app.state.engine = None
    app.state.has_users = True
    app.state.throttle = LoginThrottle(settings.login_max_failures, settings.login_lock_minutes)
    app.state.api_limiter = ApiLimiter()
    app.state.challenges = Challenges()  # Aufgaben an Passkeys und Sicherheitsschlüssel (app/passkeys.py)
    app.state.mail_codes = MailCodes()  # Codes per E-Mail beim zweiten Schritt der Anmeldung (app/mailcode.py)
    app.state.passkeys_exist = None  # ob die Anmeldeseite „Mit Passkey anmelden“ zeigt; None: noch nicht nachgesehen
    app.state.fresh_codes = {}  # Ersatzcodes nach dem ersten Schlüssel, bis die Seite sie einmal gezeigt hat
    app.state.http = httpx.AsyncClient(verify=tls.context())
    rebuild_services(app, settings)  # Mailer, KI, Anmeldung; nach dem Start mit den Werten aus der Datenbank
    app.add_middleware(licensing.LicenseGate)  # zuerst eingehängt = innen: Jede Anfrage an eine Route kommt hier vorbei
    app.add_middleware(RequestContextMiddleware)

    @app.exception_handler(NotAuthenticated)
    async def not_authenticated(request: Request, exc: NotAuthenticated):
        if is_api(request):
            return JSONResponse({"detail": "API-Schlüssel fehlt, ist ungültig, gesperrt oder abgelaufen."},
                                status_code=401, headers={"WWW-Authenticate": "Bearer"})
        if _wants_json(request):
            return JSONResponse({"detail": "Nicht angemeldet"}, status_code=401)
        target = request.url.path if request.method == "GET" else "/"
        return RedirectResponse(f"/anmelden?weiter={quote(target)}", status_code=303)

    @app.exception_handler(TooManyRequests)
    async def too_many_requests(request: Request, exc: TooManyRequests):
        log.warning("Schnittstelle gebremst", extra={"grund": exc.message, "warten_s": exc.retry_after})
        return JSONResponse({"detail": exc.message}, status_code=429, headers={"Retry-After": str(exc.retry_after)})

    @app.exception_handler(PasswordChangeRequired)
    async def password_change_required(request: Request, exc: PasswordChangeRequired):
        if _wants_json(request):
            return JSONResponse({"detail": "Bitte zuerst das Kennwort ändern"}, status_code=403)
        return RedirectResponse("/konto", status_code=303)

    @app.exception_handler(Forbidden)
    async def forbidden(request: Request, exc: Forbidden):
        if _wants_json(request):
            return JSONResponse({"detail": exc.message}, status_code=403)
        return render(request, "error.html", {"title": "Kein Zugriff", "message": exc.message},
                      session=getattr(request.state, "session", None), status_code=403)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        if _wants_json(request):
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        title = "Nicht gefunden" if exc.status_code == 404 else "Das hat nicht geklappt"
        return render(request, "error.html", {"title": title, "message": str(exc.detail)},
                      session=getattr(request.state, "session", None), status_code=exc.status_code)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon():
        # Browser fragen danach auch ohne Verweis in der Seite; ohne Anmeldung, wie alles unter /static
        return FileResponse(STATIC_DIR / "img" / "favicon.ico", media_type="image/x-icon",
                            headers={"Cache-Control": "public, max-age=86400"})

    app.include_router(health_router)
    app.include_router(license_router)
    for api_router in api_v1_routers:  # Schnittstelle für andere Programme
        app.include_router(api_router)
    app.include_router(auth_router)
    app.include_router(intranet_router)
    app.include_router(search_router)
    app.include_router(files_router)
    app.include_router(org_router)
    app.include_router(owner_router)
    app.include_router(phone_router)
    app.include_router(form_router)
    app.include_router(space_router)
    app.include_router(it_router)
    app.include_router(news_router)
    app.include_router(process_router)
    app.include_router(review_router)
    app.include_router(ack_router)
    app.include_router(action_router)
    app.include_router(admin_router)
    app.include_router(settings_router)
    app.include_router(design_router)
    app.include_router(access_router)
    app.include_router(apikey_router)
    app.include_router(maintenance_router)
    app.include_router(audit_router)
    app.include_router(teams_router)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app
