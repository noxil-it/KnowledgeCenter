"""Anmelden (lokal, über OpenID Connect oder LDAP), Abmelden und das eigene Konto."""

import asyncio
import hmac
import json
import logging
import secrets
from urllib.parse import quote, unquote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import text

from app import audit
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
# Nach dem Abmelden und nach einer gescheiterten Anmeldung über den Anmeldedienst: die Anmeldeseite leitet nicht
# von selbst dorthin weiter, bis sich der Benutzer wieder angemeldet hat.
NO_SSO_COOKIE = "kc_no_sso"
NO_SSO_HOURS = 8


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


def _no_sso(request: Request, response):
    """Merken, dass die Anmeldeseite stehen bleiben soll (kein automatischer Weg zum Anmeldedienst)."""
    response.set_cookie(NO_SSO_COOKIE, "1", max_age=NO_SSO_HOURS * 3600, httponly=True, samesite="lax",
                        secure=request.app.state.settings.cookie_secure)
    return response


@router.get("/anmelden")
async def login_page(request: Request, weiter: str = "/", lokal: str = "", local: str = ""):
    """Ist der Anmeldedienst (OpenID Connect) eingerichtet, geht es von hier gleich dorthin: wer dort schon
    angemeldet ist, landet ohne Klick in der Anwendung. Die Seite selbst zeigt sich mit ?lokal=1 (Anmeldung mit
    Benutzername und Kennwort, falls der Anmeldedienst ausfällt), nach dem Abmelden und nach einem Fehlschlag."""
    token = request.cookies.get(SESSION_COOKIE)
    target = _safe_target(weiter)
    if token:
        async with request.app.state.engine.begin() as conn:
            if await load_session(conn, token, request.app.state.settings.session_hours):
                return RedirectResponse(target, status_code=303)
    if request.app.state.oidc.enabled and not (lokal or local) and not request.cookies.get(NO_SSO_COOKIE):
        return RedirectResponse(f"/anmelden/oidc?weiter={quote(target, safe='')}", status_code=303)
    return _login_page(request, target=target)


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
                await _refused(request, name, "Active Directory", str(exc))
                return _login_page(request, target=target, username=username, status_code=403, error=str(exc))
    if user is None:
        await _refused(request, name, "Active Directory" if not is_local and state.ldap.enabled else "lokal",
                       "Benutzername oder Kennwort falsch")
        state.throttle.failed(name)
        return _login_page(request, target=target, username=username, status_code=401,
                           error="Benutzername oder Kennwort stimmt nicht.")
    state.throttle.succeeded(name)
    response = await _signed_in(request, user, "/konto" if user.must_change_password else target,
                                "lokal" if user.auth_provider == "local" else "Active Directory")
    response.delete_cookie(LOGIN_CSRF_COOKIE)
    return response


async def _provision(request: Request, identity: ExternalIdentity, role: str | None):
    async with request.app.state.engine.begin() as conn:
        return await provision(conn, identity, role)


async def _refused(request: Request, name: str, how: str, reason: str) -> None:
    """Fehlgeschlagene Anmeldung ins Protokoll; das Kennwort nie."""
    await audit.record_now(request.app.state.engine, "anmeldung.fehlgeschlagen", None, name or "–",
                           actor_name=name or "unbekannt", weg=how, grund=reason)


async def _signed_in(request: Request, user, target: str, how: str) -> RedirectResponse:
    """Sitzung anlegen und mit dem Sitzungs-Cookie weiterleiten."""
    settings = request.app.state.settings
    async with request.app.state.engine.begin() as conn:
        token = await create_session(conn, user.id, settings.session_hours)
        await audit.record(conn, "anmeldung", user, user.username, weg=how)
    response = RedirectResponse(target, status_code=303)
    response.set_cookie(SESSION_COOKIE, token, max_age=settings.session_hours * 3600, httponly=True,
                        samesite="lax", secure=settings.cookie_secure)
    response.delete_cookie(NO_SSO_COOKIE)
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
        return _no_sso(request, _login_page(
            request, target=attempt.target, status_code=503,
            error="Der Anmeldedienst ist gerade nicht erreichbar. Bitte versuchen Sie es später noch einmal."))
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
    user = identity = None
    if failure is not None:
        await _refused(request, "", "Microsoft", "abgebrochen, abgelaufen oder nicht zuzuordnen")
    else:
        s = app_state.settings
        try:
            identity = await app_state.oidc.identity(code, attempt)
            identity = await with_m365_principals(request.app, identity)
            user = await _provision(request, identity, map_role(identity.groups, s.oidc_admin_groups,
                                                                s.oidc_editor_groups, s.oidc_default_role))
        except LoginRefused as exc:
            failure = str(exc)
            await _refused(request, getattr(identity, "username", ""), app_state.settings.oidc_label or "Microsoft",
                           failure)
        except (OidcError, Exception) as exc:  # Einzelheiten ins Log, nicht auf die Seite
            log.warning("Anmeldung über den Anmeldedienst fehlgeschlagen",
                        extra={"error_type": type(exc).__name__, "grund": str(exc)[:200] if isinstance(exc, OidcError) else None})
            failure = "Die Anmeldung über den Anmeldedienst ist fehlgeschlagen. Bitte versuchen Sie es noch einmal."
            await _refused(request, "", "Microsoft", f"Anmeldedienst: {type(exc).__name__}")
    if failure is not None:  # die Seite bleibt stehen, kein neuer Versuch von selbst
        response = _no_sso(request, _login_page(request, target=attempt.target if attempt else "/", error=failure,
                                                status_code=400))
    else:
        response = await _signed_in(request, user, attempt.target, "Microsoft")
    response.delete_cookie(OIDC_COOKIE)
    return response


@router.post("/abmelden", dependencies=[Depends(csrf_protect)])
async def logout(request: Request, session: Session = Depends(current_session)):
    async with request.app.state.engine.begin() as conn:
        await delete_session(conn, session.token_hash)
        await audit.record(conn, "abmeldung", session.user, session.user.username)
    response = RedirectResponse("/anmelden", status_code=303)
    response.delete_cookie(SESSION_COOKIE)
    return _no_sso(request, response)  # sonst wäre man über den Anmeldedienst sofort wieder angemeldet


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
        # Über die Adresse hängen Abteilung, Standort und der eigene Eintrag der Telefonliste am Konto: Die Adresse
        # eines anderen Kontos gäbe dessen Zielgruppen und das Ausblenden von dessen Mobilnummer (B-13)
        taken = email and (await conn.execute(text(
            "SELECT 1 FROM users WHERE lower(email) = lower(:e) AND id <> :id LIMIT 1"),
            {"e": email, "id": session.user.id})).scalar_one_or_none()
        if taken:
            return redirect("/konto", error="Diese Adresse gehört zu einem anderen Konto. Ändern kann das die Verwaltung.")
        # Adressen von Personen aus Organigramm oder Telefonliste ordnet nur die Verwaltung (oder das Verzeichnis bei
        # der Anmeldung) einem Konto zu: Sonst nähme sich jeder die Abteilung einer Person, die noch kein Konto hat
        listed = email and not session.user.has("admin") and (await conn.execute(text(
            "SELECT 1 FROM users u WHERE u.id = :id AND lower(coalesce(u.email, '')) <> lower(:e) AND ("
            "EXISTS (SELECT 1 FROM org_people p WHERE lower(p.email) = lower(:e)) OR "
            "EXISTS (SELECT 1 FROM phone_entries t WHERE lower(t.email) = lower(:e)))"),
            {"e": email, "id": session.user.id})).scalar_one_or_none()
        if listed:
            return redirect("/konto", error="Diese Adresse steht im Organigramm oder in der Telefonliste. Einem Konto "
                                            "ordnet sie die Verwaltung zu (Benutzer und Rechte).")
        await conn.execute(text("UPDATE users SET email = NULLIF(:e, '') WHERE id = :id"),
                           {"e": email, "id": session.user.id})
    return redirect("/konto", ok="E-Mail-Adresse gespeichert." if email else "E-Mail-Adresse entfernt.")


@router.post("/konto/farbmodus", dependencies=[Depends(csrf_protect)])
async def change_theme(request: Request, session: Session = Depends(current_session), theme: str = Form("")):
    """Farbmodus im Benutzerprofil merken (Schalter in der Seitenleiste), damit er auf jedem Gerät gilt."""
    if theme not in ("system", "light", "dark"):
        raise HTTPException(400, "Unbekannter Farbmodus.")
    async with request.app.state.engine.begin() as conn:
        await conn.execute(text("UPDATE users SET theme = :t WHERE id = :id"), {"t": theme, "id": session.user.id})
    return Response(status_code=204)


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
        await audit.record(conn, "kennwort.geaendert", session.user, session.user.username)
    return redirect("/", ok="Das Kennwort ist geändert.")
