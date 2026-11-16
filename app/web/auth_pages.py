"""Anmelden (lokal, über OpenID Connect oder LDAP), Abmelden und das eigene Konto."""

import asyncio
import hmac
import json
import logging
import secrets
from urllib.parse import quote, unquote

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import text

from app.auth.deps import SESSION_COOKIE, csrf_protect, current_session
from app.auth.external import ExternalIdentity, LoginRefused, map_role, provision
from app.auth.oidc import LoginAttempt, OidcError
from app.auth.service import (
    Session,
    authenticate,
    create_session,
    delete_session,
    delete_user_sessions,
    load_session,
    password_problem,
    set_password,
    verify_password,
)
from app.m365 import with_m365_principals
from app.web.common import redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.auth")
LOGIN_CSRF_COOKIE = "kc_login"
OIDC_COOKIE = "kc_oidc"


def _safe_target(target: str | None) -> str:
    """Nur Ziele innerhalb der Anwendung; sonst ließe sich die Anmeldung für Weiterleitungen missbrauchen."""
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return "/"


def _login_page(request: Request, *, target: str, error: str | None = None, username: str = "", status_code: int = 200):
    token = request.cookies.get(LOGIN_CSRF_COOKIE) or secrets.token_urlsafe(24)
    response = render(
        request, "login.html",
        {"login_token": token, "target": target, "error": error, "username": username,
         "has_users": request.app.state.has_users, "oidc_enabled": request.app.state.oidc.enabled,
         "oidc_label": request.app.state.settings.oidc_label, "ldap_enabled": request.app.state.ldap.enabled},
        status_code=status_code,
    )
    settings = request.app.state.settings
    response.set_cookie(LOGIN_CSRF_COOKIE, token, max_age=3600, httponly=True, samesite="strict",
                        secure=settings.cookie_secure)
    return response


@router.get("/anmelden")
async def login_page(request: Request, weiter: str = "/"):
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        async with request.app.state.engine.begin() as conn:
            if await load_session(conn, token, request.app.state.settings.session_hours):
                return RedirectResponse(_safe_target(weiter), status_code=303)
    return _login_page(request, target=_safe_target(weiter))


@router.post("/anmelden")
async def login(request: Request, username: str = Form(""), password: str = Form(""), login_token: str = Form(""),
                weiter: str = Form("/")):
    state = request.app.state
    target = _safe_target(weiter)
    cookie_token = request.cookies.get(LOGIN_CSRF_COOKIE, "")
    if not cookie_token or not hmac.compare_digest(cookie_token, login_token):
        return _login_page(request, target=target, username=username, status_code=400,
                           error="Die Anmeldeseite war abgelaufen. Bitte versuchen Sie es noch einmal.")
    name = username.strip().lower()
    if state.throttle.locked(name):
        return _login_page(request, target=target, username=username, status_code=429,
                           error="Zu viele Fehlversuche. Bitte warten Sie einige Minuten.")
    async with state.engine.begin() as conn:
        user = await authenticate(conn, name, password)
        is_local = user is not None or (await conn.execute(
            text("SELECT 1 FROM users WHERE username = :u AND auth_provider = 'local'"), {"u": name})).first() is not None
    if user is None and not is_local and state.ldap.enabled:
        # kein lokales Konto mit diesem Namen: am Verzeichnis versuchen
        try:
            identity = await asyncio.to_thread(state.ldap.authenticate, name, password)
        except Exception as exc:
            log.error("Verzeichnis nicht erreichbar", extra={"error_type": type(exc).__name__})
            return _login_page(request, target=target, username=username, status_code=503,
                               error="Das Verzeichnis ist gerade nicht erreichbar. Bitte versuchen Sie es später noch einmal.")
        if identity is not None:
            s = state.settings
            try:
                user = await _provision(request, identity, map_role(identity.groups, s.ldap_admin_groups,
                                                                    s.ldap_editor_groups, s.ldap_default_role))
            except LoginRefused as exc:
                return _login_page(request, target=target, username=username, status_code=403, error=str(exc))
    if user is None:
        state.throttle.failed(name)
        return _login_page(request, target=target, username=username, status_code=401,
                           error="Benutzername oder Kennwort stimmt nicht.")
    state.throttle.succeeded(name)
    response = await _signed_in(request, user, "/konto" if user.must_change_password else target)
    response.delete_cookie(LOGIN_CSRF_COOKIE)
    return response


async def _provision(request: Request, identity: ExternalIdentity, role: str | None):
    async with request.app.state.engine.begin() as conn:
        return await provision(conn, identity, role)


async def _signed_in(request: Request, user, target: str) -> RedirectResponse:
    """Sitzung anlegen und mit dem Sitzungs-Cookie weiterleiten."""
    settings = request.app.state.settings
    async with request.app.state.engine.begin() as conn:
        token = await create_session(conn, user.id, settings.session_hours)
    response = RedirectResponse(target, status_code=303)
    response.set_cookie(SESSION_COOKIE, token, max_age=settings.session_hours * 3600, httponly=True,
                        samesite="lax", secure=settings.cookie_secure)
    return response


@router.get("/anmelden/oidc")
async def oidc_start(request: Request, weiter: str = "/"):
    """Zum Anbieter weiterleiten. Zustand, Zufallszahl und PKCE-Wert liegen bis zur Rückkehr in einem Cookie."""
    oidc = request.app.state.oidc
    if not oidc.enabled:
        return RedirectResponse("/anmelden", status_code=303)
    attempt = LoginAttempt.new(_safe_target(weiter))
    try:
        url = await oidc.authorization_url(attempt)
    except Exception as exc:
        log.error("Anmeldedienst nicht erreichbar", extra={"error_type": type(exc).__name__})
        return _login_page(request, target=attempt.target, status_code=503,
                           error="Der Anmeldedienst ist gerade nicht erreichbar. Bitte versuchen Sie es später noch einmal.")
    response = RedirectResponse(url, status_code=303)
    response.set_cookie(OIDC_COOKIE, quote(json.dumps(attempt.__dict__)), max_age=600, httponly=True, samesite="lax",
                        secure=request.app.state.settings.cookie_secure)
    return response


@router.get("/anmelden/oidc/callback")
async def oidc_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    app_state = request.app.state
    try:
        attempt = LoginAttempt(**json.loads(unquote(request.cookies.get(OIDC_COOKIE, ""))))
    except (ValueError, TypeError):
        attempt = None
    failure = None
    if not app_state.oidc.enabled or attempt is None or not code or error:
        failure = "Die Anmeldung wurde abgebrochen oder ist abgelaufen. Bitte versuchen Sie es noch einmal."
    elif not hmac.compare_digest(state, attempt.state):
        failure = "Die Anmeldung konnte nicht zugeordnet werden. Bitte versuchen Sie es noch einmal."
    user = None
    if failure is None:
        s = app_state.settings
        try:
            identity = await app_state.oidc.identity(code, attempt)
            identity = await with_m365_principals(request.app, identity)
            user = await _provision(request, identity, map_role(identity.groups, s.oidc_admin_groups,
                                                                s.oidc_editor_groups, s.oidc_default_role))
        except LoginRefused as exc:
            failure = str(exc)
        except (OidcError, Exception) as exc:  # Einzelheiten ins Log, nicht auf die Seite
            log.warning("Anmeldung über den Anmeldedienst fehlgeschlagen",
                        extra={"error_type": type(exc).__name__, "grund": str(exc)[:200] if isinstance(exc, OidcError) else None})
            failure = "Die Anmeldung über den Anmeldedienst ist fehlgeschlagen. Bitte versuchen Sie es noch einmal."
    if failure is not None:
        response = _login_page(request, target=attempt.target if attempt else "/", error=failure, status_code=400)
    else:
        response = await _signed_in(request, user, attempt.target)
    response.delete_cookie(OIDC_COOKIE)
    return response


@router.post("/abmelden", dependencies=[Depends(csrf_protect)])
async def logout(request: Request, session: Session = Depends(current_session)):
    async with request.app.state.engine.begin() as conn:
        await delete_session(conn, session.token_hash)
    response = RedirectResponse("/anmelden", status_code=303)
    response.delete_cookie(SESSION_COOKIE)
    return response


@router.get("/konto")
async def account_page(request: Request, session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        row = (await conn.execute(text("SELECT email, hide_mobile FROM users WHERE id = :id"),
                                  {"id": session.user.id})).one()
    email = row.email
    return render(request, "account.html",
                  {"min_length": request.app.state.settings.password_min_length, "email": email or "",
                   "hide_mobile": row.hide_mobile, "may_hide_mobile": request.app.state.settings.phone_hide_mobile,
                   "mail_enabled": request.app.state.mailer.enabled, "is_local": session.user.auth_provider == "local"},
                  session=session, active="account")


@router.post("/konto/email", dependencies=[Depends(csrf_protect)])
async def change_email(request: Request, session: Session = Depends(current_session), email: str = Form("")):
    email = email.strip()
    if email and ("@" not in email or len(email) > 254 or any(ch.isspace() for ch in email)):
        return redirect("/konto", error="Das ist keine gültige E-Mail-Adresse.")
    async with request.app.state.engine.begin() as conn:
        await conn.execute(text("UPDATE users SET email = NULLIF(:e, '') WHERE id = :id"),
                           {"e": email, "id": session.user.id})
    return redirect("/konto", ok="E-Mail-Adresse gespeichert." if email else "E-Mail-Adresse entfernt.")


@router.post("/konto/kennwort", dependencies=[Depends(csrf_protect)])
async def change_password(request: Request, session: Session = Depends(current_session), current: str = Form(""),
                          new: str = Form(""), repeat: str = Form("")):
    settings = request.app.state.settings
    if session.user.auth_provider != "local":
        return redirect("/konto", error="Ihr Kennwort verwaltet der Anmeldedienst Ihres Unternehmens.")
    async with request.app.state.engine.begin() as conn:
        stored = (await conn.execute(text("SELECT password_hash FROM users WHERE id = :id"),
                                     {"id": session.user.id})).scalar_one()
        if not verify_password(stored, current):
            return redirect("/konto", error="Das bisherige Kennwort stimmt nicht.")
        if new != repeat:
            return redirect("/konto", error="Die beiden neuen Kennwörter sind verschieden.")
        if new == current:
            return redirect("/konto", error="Das neue Kennwort muss sich vom bisherigen unterscheiden.")
        problem = password_problem(new, settings)
        if problem:
            return redirect("/konto", error=problem)
        await set_password(conn, session.user.id, new, must_change_password=False)
        # andere Sitzungen dieses Benutzers enden, diese bleibt
        await delete_user_sessions(conn, session.user.id, keep=session.token_hash)
    return redirect("/", ok="Das Kennwort ist geändert.")
