"""Lizenz: Schlüssel eintragen. Ohne gültige Lizenz steht die Seite jedem offen, der die Anwendung erreicht
(sonst käme niemand hinein); mit gültiger Lizenz sehen und ersetzen sie nur Administratoren."""

from fastapi import APIRouter, Form, Request

from app import licensing
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import LoginThrottle
from app.logsetup import client_ip_var
from app.web.common import redirect, render
from shared.license import MESSAGES, WARN_DAYS, LicenseError, State

router = APIRouter(include_in_schema=False)
PAGE = licensing.PAGE
MAX_TRIES, LOCK_MINUTES = 10, 10  # Versuche ohne Anmeldung je Adresse


def _throttle(app) -> LoginThrottle:
    if getattr(app.state, "license_throttle", None) is None:
        app.state.license_throttle = LoginThrottle(MAX_TRIES, LOCK_MINUTES)
    return app.state.license_throttle


def _message(state: State) -> str:
    if state.problem == "abgelaufen":
        return f"Die Lizenz ist am {state.license.expires:%d.%m.%Y} abgelaufen."
    return MESSAGES[state.problem]


def _locked_page(request: Request, state: State, error: str = "", status_code: int = 200):
    return render(request, "license.html", {"locked": True, "message": _message(state), "error": error},
                  status_code=status_code)


@router.get(PAGE)
async def license_page(request: Request):
    state = await licensing.current(request.app)
    if not state.valid:
        return _locked_page(request, state)
    session = await current_session(request)
    await require("admin")(session)
    days, warning = state.license.days_left(licensing.today()), ""
    if days is not None and days <= WARN_DAYS:
        when = "heute" if days == 0 else "morgen" if days == 1 else f"in {days} Tagen"
        warning = f"Die Lizenz läuft {when} ab. Danach ist die Anwendung gesperrt."
    return render(request, "license.html", {"locked": False, "license": state.license, "warning": warning},
                  session=session, active="admin-license")


@router.post(PAGE)
async def enter_license(request: Request, key: str = Form("")):
    app = request.app
    state = await licensing.current(app)
    user, address = None, client_ip_var.get() or "?"
    if state.valid:  # ersetzen darf nur ein Administrator
        session = await current_session(request)
        user = await require("admin")(session)
        await csrf_protect(request, session)
    elif _throttle(app).locked(address):
        return _locked_page(request, state, f"Zu viele Versuche. Bitte in {LOCK_MINUTES} Minuten erneut versuchen.", 429)
    try:
        found = await licensing.activate(app, key, user)
    except LicenseError as exc:
        if state.valid:
            return redirect(PAGE, error=str(exc))
        _throttle(app).failed(address)
        return _locked_page(request, state, str(exc), 400)
    until = f"gültig bis {found.expires:%d.%m.%Y}" if found.expires else "unbefristet"
    return redirect(PAGE if state.valid else "/", ok=f"Lizenz für {found.customer} aktiviert ({until}).")
