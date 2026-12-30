import asyncio
import logging
import mimetypes
from contextlib import asynccontextmanager, suppress
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote

import httpx
from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import DataError
from sqlalchemy.ext.asyncio import create_async_engine
from starlette.exceptions import HTTPException

from app import (
    accounts,
    acks,
    actions,
    flows,
    forms,
    i18n,
    intake,
    itcheck,
    licensing,
    maintenance,
    news,
    notify,
    org,
    owners,
    permgroups,
    permreq,
    phones,
    productindex,
    recert,
    syncjobs,
    teams,
)
from app.admin_settings import rebuild_services, reload_settings
from app.api.health import router as health_router
from app.api.v1 import routers as api_v1_routers
from app.auth.deps import (
    SESSION_COOKIE,
    SIGNED_IN_COOKIE,
    Forbidden,
    NotAuthenticated,
    PasswordChangeRequired,
    current_session,
    is_api,
)
from app.auth.service import LoginThrottle, ensure_first_admin
from app.bodylimit import BodyLimit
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
from app.web.board_pages import public as board_public_router
from app.web.board_pages import router as board_router
from app.web.catalog_pages import router as catalog_router
from app.web.common import STATIC_DIR, render, user_language
from app.web.design_pages import router as design_router
from app.web.files_pages import router as files_router
from app.web.form_pages import router as form_router
from app.web.intranet_pages import router as intranet_router
from app.web.it_pages import router as it_router
from app.web.license_pages import router as license_router
from app.web.mail_template_pages import router as mail_template_router
from app.web.maintenance_pages import router as maintenance_router
from app.web.news_pages import router as news_router
from app.web.org_pages import router as org_router
from app.web.owner_pages import router as owner_router
from app.web.permreq_pages import router as permreq_router
from app.web.phone_pages import router as phone_router
from app.web.process_pages import router as process_router
from app.web.quick_pages import router as quick_router
from app.web.review_pages import router as review_router
from app.web.search_pages import router as search_router
from app.web.settings_pages import router as settings_router
from app.web.source_scope_pages import router as source_scope_router
from app.web.space_pages import router as space_router
from app.web.teams_pages import router as teams_router
from app.web.topic_pages import router as topic_router
from shared import tls
from shared.secretbox import SecretBox

mimetypes.add_type("font/woff2", ".woff2")  # fehlt in der Typliste von Python 3.12
mimetypes.add_type("application/manifest+json", ".webmanifest")
log = logging.getLogger("kc.app")
# Ohne JIT: Die Abfragen der Anwendung sind kurz, haben aber viele Unterabfragen. Auf einer frischen Datenbank
# ohne Statistik hält PostgreSQL sie für teuer und übersetzt sie bei jeder Anfrage neu, was sie um ein Vielfaches
# verlangsamt.
ENGINE_ARGS = {"options": "-c jit=off"}


SYNC_JOBS = (phones.JOB, org.JOB, accounts.JOB, owners.JOB, permgroups.JOB)  # Abgleiche mit den Verzeichnissen, im Hintergrund nach Plan (app/syncjobs.py)


async def due_reminders(app: FastAPI, licensed, today: date) -> int:
    """Mitteilungen zu allem, was nach Termin fällig ist; liefert ihre Zahl. Sind Mitteilungen abgeschaltet, wird
    nichts geprüft und nichts als erinnert vermerkt: Fälliges kommt nach dem Einschalten."""
    if notify.muted():
        return 0
    settings: Settings = app.state.settings
    async with app.state.engine.begin() as conn:
        created = await licensing.remind(conn, licensed, today)
        created += await create_due_notifications(
            conn, today=today, notice_days=settings.review_notice_days, repeat_days=settings.review_overdue_repeat_days)
        created += await remind_secret_expiry(conn, settings, today)
        created += await forms.send_due_reminders(conn, today)
        created += await flows.send_due_reminders(conn, today)
        created += await acks.send_due_reminders(conn, today)
        created += await actions.send_due_reminders(conn, today)
        created += await recert.send_due_reminders(conn, settings.owners_recert_months, today)
        created += await permreq.send_due_reminders(conn, settings, today)
    return created


async def overdue_decisions(app: FastAPI, today: date) -> int:
    """Genehmigungen, deren Frist von selbst entscheidet (C-286); liefert ihre Zahl. Das ist keine Mitteilung: Es
    geschieht auch, wenn Mitteilungen abgeschaltet sind."""
    async with app.state.engine.begin() as conn:
        return await flows.decide_overdue(conn, today)


async def release_news(app: FastAPI) -> int:
    """Geplante Nachrichten veröffentlichen, deren Zeitpunkt erreicht ist (C-227); liefert ihre Zahl."""
    async with app.state.engine.begin() as conn:
        done = await news.release_due(conn, datetime.now().astimezone())
    if done["released"]:
        productindex.kick(app)  # Suche und KI kennen die Nachricht gleich
        if done["posted"]:
            teams.kick(app)
        log.info("Geplante Nachrichten veröffentlicht", extra=done)
    return done["released"]


async def news_loop(app: FastAPI) -> None:
    """Im Hintergrund: jede Minute nachsehen, ob eine geplante Nachricht erscheinen soll."""
    await asyncio.sleep(25)
    while True:
        try:
            if (await licensing.current(app)).valid:  # ohne Lizenz arbeitet auch im Hintergrund nichts
                await release_news(app)
        except Exception as exc:  # die Schleife darf nicht enden
            log.error("Fehler beim Veröffentlichen geplanter Nachrichten", exc_info=exc)
        await asyncio.sleep(60)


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
            await overdue_decisions(app, date.today())  # vor den Meldungen „Frist überschritten“
            created = await due_reminders(app, licensed, date.today())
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
        app.state.engine = create_async_engine(settings.database_url, pool_pre_ping=True, connect_args=ENGINE_ARGS,
                                                hide_parameters=True)  # keine Inhalte in Fehlermeldungen und Logs
    app.state.has_users = await ensure_first_admin(app.state.engine, settings)
    await licensing.load(app)
    await reload_settings(app)  # in der Verwaltung gespeicherte Einstellungen gelten statt .env
    async with app.state.engine.begin() as conn:  # vor 0.15.0 freigegebene Prozesse in die Suche
        await index_missing(conn)
    tasks = [asyncio.create_task(notifier_loop(app)), asyncio.create_task(syncjobs.loop(app, SYNC_JOBS)),
             asyncio.create_task(intake.loop(app)), asyncio.create_task(productindex.loop(app)),
             asyncio.create_task(news_loop(app))]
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


# Content-Security-Policy der Seiten. Erlaubt ist nur, was die Anwendung selbst ausliefert ('self': gleich, ob sie
# unter einem Namen, einer IP-Adresse, mit oder ohne HTTPS aufgerufen wird). Skripte und Stile in der Seite und das
# Auswerten von Ausdrücken bleiben erlaubt: Alpine und die Vorlagen brauchen beides. Bilder auch als data: (Seiten
# aus Word-Dateien betten ihre Bilder so ein). Kein upgrade-insecure-requests: Die Anwendung läuft auch ohne HTTPS.
CSP = "; ".join((
    "default-src 'self'", "script-src 'self' 'unsafe-inline' 'unsafe-eval'", "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:", "font-src 'self' data:", "connect-src 'self'", "frame-src 'self'", "object-src 'none'",
    "base-uri 'self'", "form-action 'self'",
))


INVALID_VALUE = "Die Anfrage enthält einen ungültigen oder unvollständigen Wert."


def _nul_refused(exc: DataError) -> bool:
    """Ob die Datenbank ein NUL-Zeichen abgelehnt hat: in Text schon der Treiber, in JSON PostgreSQL (22P05)."""
    return "cannot contain NUL" in str(exc.orig) or getattr(exc.orig, "sqlstate", None) == "22P05"


def _wants_json(request: Request) -> bool:
    return request.url.path.startswith("/api/")


async def _session_for_page(request: Request):
    """Die Sitzung für eine Fehlerseite. Bei einer Adresse, die es nicht gibt, hat keine Route sie geladen: Ohne
    sie stünde die Fehlerseite ohne Navigation da, als wäre niemand angemeldet."""
    if getattr(request.state, "session", None) is None and request.cookies.get(SESSION_COOKIE):
        with suppress(Exception):
            await current_session(request)
    return getattr(request.state, "session", None)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    setup_logging(settings.log_level)

    app = FastAPI(title="NOXIL KnowledgeCenter", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.base_settings = settings  # Werte aus .env
    app.state.box = SecretBox(settings.settings_key)
    app.state.version = read_version()
    app.state.engine = None
    app.state.has_users = True
    app.state.throttle = LoginThrottle(settings.login_max_failures, settings.login_lock_minutes,
                                       settings.login_address_failures)
    # Nachweise in einer Sitzung und der Code-Schritt der Anmeldung zählen getrennt von den Benutzernamen: Sonst
    # sperrte ein erfundener Name wie „konto:7“ an der Anmeldeseite das Konto 7 aus (B-55)
    app.state.proofs = LoginThrottle(settings.login_max_failures, settings.login_lock_minutes)
    app.state.api_limiter = ApiLimiter()
    app.state.challenges = Challenges()  # Aufgaben an Passkeys und Sicherheitsschlüssel (app/passkeys.py)
    app.state.mail_codes = MailCodes()  # Codes per E-Mail beim zweiten Schritt der Anmeldung (app/mailcode.py)
    app.state.passkeys_exist = None  # ob die Anmeldeseite „Mit Passkey anmelden“ zeigt; None: noch nicht nachgesehen
    app.state.fresh_codes = {}  # Ersatzcodes nach dem ersten Schlüssel, bis die Seite sie einmal gezeigt hat
    app.state.http = httpx.AsyncClient(verify=tls.context())
    rebuild_services(app, settings)  # Mailer, KI, Anmeldung; nach dem Start mit den Werten aus der Datenbank
    app.add_middleware(licensing.LicenseGate)  # zuerst eingehängt = innen: Jede Anfrage an eine Route kommt hier vorbei
    app.add_middleware(BodyLimit)  # Größe der Anfragen, noch vor dem Lesen des Inhalts
    app.add_middleware(RequestContextMiddleware)

    @app.exception_handler(NotAuthenticated)
    async def not_authenticated(request: Request, exc: NotAuthenticated):
        if is_api(request):
            return JSONResponse({"detail": "API-Schlüssel fehlt, ist ungültig, gesperrt oder abgelaufen."},
                                status_code=401, headers={"WWW-Authenticate": "Bearer"})
        if _wants_json(request):
            return JSONResponse({"detail": "Nicht angemeldet"}, status_code=401)
        target = request.url.path if request.method == "GET" else "/"
        response = RedirectResponse(f"/anmelden?weiter={quote(target)}", status_code=303)
        response.delete_cookie(SIGNED_IN_COOKIE)  # Sitzung abgelaufen oder beendet: Der Merker geht mit (B-77)
        return response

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

    # Die Klasse von Starlette, nicht die gleichnamige von FastAPI (die davon erbt): Nur so kommen auch Adressen,
    # die es gar nicht gibt (404) oder die so nicht aufrufbar sind (405), auf die Fehlerseite statt als JSON.
    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        if _wants_json(request):
            detail = exc.detail
            if not request.url.path.startswith("/api/v1/"):  # Aufrufe der Seiten selbst: in der Sprache der Person
                session = getattr(request.state, "session", None)
                detail = i18n.t(detail, user_language(request, session.user if session else None))
            return JSONResponse({"detail": detail}, status_code=exc.status_code, headers=exc.headers)
        title = "Nicht gefunden" if exc.status_code == 404 else "Das hat nicht geklappt"
        message = {"Not Found": "Diese Seite gibt es nicht.",
                   "Method Not Allowed": "Diese Adresse lässt sich so nicht aufrufen."}.get(exc.detail, str(exc.detail))
        return render(request, "error.html", {"title": title, "message": message},
                      session=await _session_for_page(request), status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        """Ein Wert in der Adresse oder im Formular passt nicht (etwa ?abteilung=abc): Fehlerseite statt JSON."""
        if _wants_json(request):
            return await request_validation_exception_handler(request, exc)
        return render(request, "error.html", {"title": "Das hat nicht geklappt", "message": INVALID_VALUE},
                      session=getattr(request.state, "session", None), status_code=422)

    @app.exception_handler(DataError)
    async def refused_by_database(request: Request, exc: DataError):
        """Ein NUL-Zeichen in Formular, Adresse oder JSON (B-80): PostgreSQL nimmt es in Text nicht an. Abgelehnt
        statt entfernt: Ein Wert, der sich nach seiner Prüfung noch ändert, umginge sie. Alles andere bleibt ein
        unerwarteter Fehler."""
        if not _nul_refused(exc):
            raise exc
        log.warning("NUL-Zeichen in der Anfrage abgelehnt", extra={"path": request.url.path})
        if _wants_json(request):
            return JSONResponse({"detail": INVALID_VALUE}, status_code=422)
        return render(request, "error.html", {"title": "Das hat nicht geklappt", "message": INVALID_VALUE},
                      session=getattr(request.state, "session", None), status_code=422)

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception):
        """Unerwarteter Fehler: Die Ursache steht mit der Request-ID im Log, die Seite bleibt freundlich."""
        log.error("Unerwarteter Fehler", extra={"path": request.url.path, "error_type": type(exc).__name__}, exc_info=exc)
        if _wants_json(request):
            return JSONResponse({"detail": "Interner Fehler"}, status_code=500)
        message = "Ein unerwarteter Fehler ist aufgetreten. Bitte versuchen Sie es noch einmal."
        try:
            return render(request, "error.html", {"title": "Das hat nicht geklappt", "message": message},
                          session=getattr(request.state, "session", None), status_code=500)
        except Exception:  # auch die Fehlerseite ließ sich nicht aufbauen
            return PlainTextResponse(message, status_code=500)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if settings.csp_enabled and response.headers.get("content-type", "").startswith("text/html"):
            # Dateien haben ihre eigenen Regeln (sandbox, default-src 'none') oder keine: Die Regel gilt den Seiten.
            framed = "'self'" if response.headers["X-Frame-Options"].upper() == "SAMEORIGIN" else "'none'"
            response.headers.setdefault("Content-Security-Policy", f"{CSP}; frame-ancestors {framed}")
        if response.headers.get("content-type", "").startswith(("text/html", "application/json")):
            # Seiten und Daten gehören der angemeldeten Person: nichts für Zwischenspeicher unterwegs (B-77). Was
            # ausdrücklich etwas anderes sagt (no-store, Bilder mit ihrer Frist), behält es.
            response.headers.setdefault("Cache-Control", "private, no-cache")
        if settings.hsts_max_age > 0:  # Browser beachten das nur über HTTPS und nur unter einem Namen
            response.headers.setdefault("Strict-Transport-Security", f"max-age={settings.hsts_max_age}")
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
    app.include_router(permreq_router)
    app.include_router(phone_router)
    app.include_router(topic_router)
    app.include_router(form_router)
    app.include_router(catalog_router)
    app.include_router(space_router)
    app.include_router(it_router)
    app.include_router(news_router)
    app.include_router(quick_router)
    app.include_router(board_router)
    app.include_router(board_public_router)
    app.include_router(process_router)
    app.include_router(review_router)
    app.include_router(ack_router)
    app.include_router(action_router)
    app.include_router(admin_router)
    app.include_router(source_scope_router)
    app.include_router(settings_router)
    app.include_router(design_router)
    app.include_router(access_router)
    app.include_router(apikey_router)
    app.include_router(maintenance_router)
    app.include_router(audit_router)
    app.include_router(teams_router)
    app.include_router(mail_template_router)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app
