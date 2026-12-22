"""Anmelden (lokal, über OpenID Connect, LDAP oder Kerberos), Abmelden und das eigene Konto."""

import asyncio
import base64
import hmac
import json
import logging
import re
import secrets
import time
from urllib.parse import quote, unquote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from sqlalchemy import text

from app import audit, i18n, mailcode, passkeys, permreq, topics, totp
from app.auth.deps import SESSION_COOKIE, SIGNED_IN_COOKIE, csrf_protect, current_session
from app.auth.external import ExternalIdentity, LoginRefused, ad_names, is_ad_entry_of, map_role, provision
from app.auth.kerberos import SCHEME, KerberosError, NoTicket, header_token
from app.auth.oidc import LoginAttempt, OidcError
from app.auth.service import (
    Session,
    authenticate,
    create_session,
    delete_session,
    delete_user_sessions,
    load_session,
    load_user,
    password_problem,
    set_password,
    verify_password,
)
from app.logsetup import client_ip_var
from app.m365 import with_m365_principals
from app.notify import single_address
from app.web.common import local_target, redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.auth")
LOGIN_CSRF_COOKIE = "kc_login"
LOGIN_TOKEN = re.compile(r"[A-Za-z0-9_-]{20,64}")
OIDC_COOKIE = "kc_oidc"
# Nach dem Abmelden und nach einer gescheiterten Anmeldung über den Anmeldedienst: die Anmeldeseite leitet nicht
# von selbst dorthin weiter, bis sich der Benutzer wieder angemeldet hat.
NO_SSO_COOKIE = "kc_no_sso"
NO_SSO_HOURS = 8
# Zwischen Kennwort und Code der Zwei-Faktor-Anmeldung: Das Kennwort war richtig, eine Sitzung gibt es noch nicht.
# Gemerkt im Arbeitsspeicher des App-Prozesses (wie die Sperre nach Fehlversuchen), gültig wenige Minuten.
CODE_COOKIE = "kc_code"
CODE_SECONDS = 300
# Aufgabe an einen Passkey oder Sicherheitsschlüssel, bis der Browser dessen Antwort schickt (app/passkeys.py)
KEY_COOKIE = "kc_schluessel"
# Einmal nach dem Anmelden: Die erste Seite öffnet sich vom Logo her (theme.js liest den Merker und löscht ihn;
# deshalb ohne httponly). Er steht für nichts und gibt keine Rechte.
OPEN_COOKIE = "kc_open"


def _safe_target(target: str | None) -> str:
    """Nur Ziele innerhalb der Anwendung; sonst ließe sich die Anmeldung für Weiterleitungen missbrauchen."""
    return local_target(target)


def _login_token(request: Request) -> str:
    """Das Token der Anmeldeseite aus dem Cookie, sonst ein neues. Ein Cookie, der nicht wie eines unserer Token
    aussieht, zählt nicht: Sein Wert steht in der Seite und darf nichts anderes sein als Buchstaben und Ziffern."""
    token = request.cookies.get(LOGIN_CSRF_COOKIE) or ""
    return token if LOGIN_TOKEN.fullmatch(token) else secrets.token_urlsafe(24)


def _same_token(cookie_token: str | None, sent: str) -> bool:
    return bool(cookie_token) and LOGIN_TOKEN.fullmatch(cookie_token) is not None \
        and hmac.compare_digest(cookie_token.encode(), sent.encode())


def _login_page(request: Request, *, target: str, error: str | None = None, username: str = "", status_code: int = 200):
    token = _login_token(request)
    response = render(
        request, "login.html",
        {"login_token": token, "target": target, "error": error, "username": username,
         "has_users": request.app.state.has_users, "oidc_enabled": request.app.state.oidc.enabled,
         "oidc_label": request.app.state.settings.oidc_label, "ldap_enabled": request.app.state.ldap.enabled,
         "kerberos_enabled": request.app.state.kerberos.enabled,
         # „Mit Passkey anmelden“ nur, wenn es Schlüssel gibt und die Adresse sie zulässt
         "passkeys": bool(request.app.state.passkeys_exist) and _party(request).usable},
        status_code=status_code,
    )
    settings = request.app.state.settings
    response.set_cookie(LOGIN_CSRF_COOKIE, token, max_age=3600, httponly=True, samesite="strict",
                        secure=settings.cookie_secure)
    return response


def _party(request: Request) -> passkeys.Party:
    return passkeys.party(request.app.state.settings.app_base_url, str(request.url))


def _no_sso(request: Request, response):
    """Merken, dass die Anmeldeseite stehen bleiben soll (kein automatischer Weg zum Anmeldedienst)."""
    response.set_cookie(NO_SSO_COOKIE, "1", max_age=NO_SSO_HOURS * 3600, httponly=True, samesite="lax",
                        secure=request.app.state.settings.cookie_secure)
    return response


@router.get("/anmelden")
async def login_page(request: Request, weiter: str = "/", lokal: str = "", local: str = ""):
    """Ist die Anmeldung ohne Eingabe (Kerberos) oder der Anmeldedienst (OpenID Connect) eingerichtet, geht es von
    hier gleich dorthin: wer dort schon angemeldet ist, landet ohne Klick in der Anwendung. Kerberos geht vor, weil
    es ohne Umweg über einen anderen Dienst auskommt. Die Seite selbst zeigt sich mit ?lokal=1 (Anmeldung mit
    Benutzername und Kennwort, falls der Anmeldedienst ausfällt), nach dem Abmelden und nach einem Fehlschlag."""
    token = request.cookies.get(SESSION_COOKIE)
    target = _safe_target(weiter)
    async with request.app.state.engine.begin() as conn:
        if token and await load_session(conn, token):
            return RedirectResponse(target, status_code=303)
        if request.app.state.passkeys_exist is None:  # gemerkt, bis ein Schlüssel dazukommt oder entfernt wird
            request.app.state.passkeys_exist = await passkeys.any_exist(conn)
    automatic = not (lokal or local) and not request.cookies.get(NO_SSO_COOKIE)
    if automatic and request.app.state.kerberos.enabled:
        return RedirectResponse(f"/anmelden/kerberos?weiter={quote(target, safe='')}", status_code=303)
    if automatic and request.app.state.oidc.enabled:
        return RedirectResponse(f"/anmelden/oidc?weiter={quote(target, safe='')}", status_code=303)
    return _login_page(request, target=target)


@router.post("/anmelden")
async def login(request: Request, username: str = Form(""), password: str = Form(""), login_token: str = Form(""),
                weiter: str = Form("/")):
    state = request.app.state
    target = _safe_target(weiter)
    cookie_token = request.cookies.get(LOGIN_CSRF_COOKIE, "")
    if not _same_token(cookie_token, login_token):
        return _login_page(request, target=target, username=username, status_code=400,
                           error="Die Anmeldeseite war abgelaufen. Bitte versuchen Sie es noch einmal.")
    name, address = username.strip().lower(), client_ip_var.get()
    if state.throttle.locked(name) or state.throttle.address_locked(address, name):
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
                user = await _provision(request, identity, map_role(
                    identity.groups, s.ldap_admin_groups, s.ldap_editor_groups, s.ldap_default_role, identity.group_dns))
            except LoginRefused as exc:
                await _refused(request, name, "Active Directory", str(exc))
                return _login_page(request, target=target, username=username, status_code=403, error=str(exc))
    if user is None:
        await _refused(request, name, "Active Directory" if not is_local and state.ldap.enabled else "lokal",
                       "Benutzername oder Kennwort falsch")
        if state.throttle.failed(name, address):
            log.warning("Anmeldung: Adresse nach vielen Fehlversuchen gesperrt", extra={"ip": address})
        return _login_page(request, target=target, username=username, status_code=401,
                           error="Benutzername oder Kennwort stimmt nicht.")
    state.throttle.succeeded(name)
    if user.auth_provider == "local" and user.second_factor:
        return _ask_code(request, user.id, target)
    response = await _signed_in(request, user, "/konto" if user.must_change_password else target,
                                "lokal" if user.auth_provider == "local" else "Active Directory")
    response.delete_cookie(LOGIN_CSRF_COOKIE)
    return response


def _pending(request: Request) -> dict:
    found = getattr(request.app.state, "pending_codes", None)
    if found is None:
        found = request.app.state.pending_codes = {}
    now = time.monotonic()
    for key in [k for k, (_, _, until) in found.items() if until < now]:
        del found[key]
    return found


def _ask_code(request: Request, user_id: int, target: str) -> RedirectResponse:
    key = secrets.token_urlsafe(32)
    _pending(request)[key] = (user_id, target, time.monotonic() + CODE_SECONDS)
    response = RedirectResponse("/anmelden/code", status_code=303)
    response.set_cookie(CODE_COOKIE, key, max_age=CODE_SECONDS, httponly=True, samesite="strict",
                        secure=request.app.state.settings.cookie_secure)
    return response


async def _code_page(request: Request, user_id: int, error: str | None = None, status_code: int = 200,
                     notice: str | None = None):
    """Zweiter Schritt nach dem Kennwort: Code der App, Schlüssel, Ersatzcode oder Code per E-Mail, je nachdem,
    was das Konto hat."""
    user, email = await _code_user(request, user_id)
    token = _login_token(request)
    response = render(request, "login_code.html", {
        "login_token": token, "error": error, "notice": notice, "has_app": user is None or user.totp,
        "has_keys": user is not None and user.keys and _party(request).usable,
        "has_mail": user is not None and _mail_possible(request, email)}, status_code=status_code)
    response.set_cookie(LOGIN_CSRF_COOKIE, token, max_age=3600, httponly=True, samesite="strict",
                        secure=request.app.state.settings.cookie_secure)
    return response


async def _code_user(request: Request, user_id: int):
    """Das Konto, das gerade auf den zweiten Schritt wartet, mit seiner E-Mail-Adresse."""
    async with request.app.state.engine.connect() as conn:
        user = await load_user(conn, user_id)
        email = (await conn.execute(text("SELECT email FROM users WHERE id = :id"), {"id": user_id})).scalar_one_or_none()
    return user, email or ""


def _mail_possible(request: Request, email: str) -> bool:
    """Code per E-Mail als Ersatz: erlaubt, Versand eingerichtet und am Konto steht eine Adresse."""
    state = request.app.state
    return state.settings.totp_mail_fallback and state.mailer.enabled and mailcode.usable(email)


@router.get("/anmelden/code")
async def code_page(request: Request):
    waiting = _pending(request).get(request.cookies.get(CODE_COOKIE, ""))
    if waiting is None:
        return RedirectResponse("/anmelden?lokal=1", status_code=303)
    return await _code_page(request, waiting[0])


@router.post("/anmelden/code")
async def check_code(request: Request, code: str = Form(""), login_token: str = Form("")):
    state = request.app.state
    cookie_token = request.cookies.get(LOGIN_CSRF_COOKIE, "")
    key = request.cookies.get(CODE_COOKIE, "")
    waiting = _pending(request).get(key)
    if waiting is None or not _same_token(cookie_token, login_token):
        return RedirectResponse("/anmelden?lokal=1", status_code=303)
    user_id, target, _ = waiting
    throttle_key = f"code:{user_id}"
    if state.proofs.locked(throttle_key):
        return await _code_page(request, user_id, "Zu viele Fehlversuche. Bitte warten Sie einige Minuten.", 429)
    state.proofs.failed(throttle_key)  # vorab gezählt: Gleichzeitige Anfragen kämen sonst alle an der Sperre vorbei
    async with state.engine.begin() as conn:
        user = await load_user(conn, user_id)
        how = await totp.verify(conn, user_id, code, state.box) if user is not None else None
    if how is None and user is not None and state.mail_codes.check(key, code):
        how = "mail"
    if user is None or how is None:
        await _refused(request, user.username if user else "", "lokal", "Code der Zwei-Faktor-Anmeldung falsch")
        return await _code_page(request, user_id, "Der Code stimmt nicht oder ist abgelaufen.", 401)
    state.proofs.succeeded(throttle_key)
    del _pending(request)[key]
    ways = {"code": "lokal mit Code", "ersatzcode": "lokal mit Ersatzcode", "mail": "lokal mit Code per E-Mail"}
    response = await _signed_in(request, user, "/konto" if user.must_change_password else target, ways[how])
    response.delete_cookie(LOGIN_CSRF_COOKIE)
    response.delete_cookie(CODE_COOKIE)
    return response


@router.post("/anmelden/code/mail")
async def mail_code(request: Request, login_token: str = Form("")):
    """Ersatz, wenn Telefon und Schlüssel fehlen: einen Code an die E-Mail-Adresse des Kontos schicken."""
    state = request.app.state
    cookie_token = request.cookies.get(LOGIN_CSRF_COOKIE, "")
    key = request.cookies.get(CODE_COOKIE, "")
    waiting = _pending(request).get(key)
    if waiting is None or not _same_token(cookie_token, login_token):
        return RedirectResponse("/anmelden?lokal=1", status_code=303)
    user_id = waiting[0]
    user, email = await _code_user(request, user_id)
    if user is None or not _mail_possible(request, email):
        return RedirectResponse("/anmelden/code", status_code=303)
    if state.proofs.locked(f"code:{user_id}"):
        return await _code_page(request, user_id, "Zu viele Fehlversuche. Bitte warten Sie einige Minuten.", 429)
    if not state.mail_codes.may_send(user_id):
        return await _code_page(request, user_id, "Es sind schon mehrere Codes unterwegs. Bitte warten Sie einige "
                                                  "Minuten.", 429)
    code = state.mail_codes.issue(key, user_id)
    subject, body = mailcode.mail_text(code)
    try:
        await asyncio.to_thread(state.mailer.send, email, subject, body, highlight=code)
    except Exception as exc:  # der Grund ins Log, nicht auf die Seite vor der Anmeldung
        state.mail_codes.drop(key)
        log.warning("Code per E-Mail nicht gesendet", extra={"user_id": user_id, "error_type": type(exc).__name__})
        return await _code_page(request, user_id, "Die E-Mail ließ sich nicht senden. Bitte einen anderen Weg "
                                                  "verwenden oder die Verwaltung fragen.", 502)
    await audit.record_now(state.engine, "zweifaktor.mailcode", user, user.username)
    return await _code_page(request, user_id, notice=f"Code an {mailcode.masked(email)} gesendet. Er gilt "
                                                     f"{mailcode.CODE_SECONDS // 60} Minuten.")


def _json(data: dict, status_code: int = 200) -> JSONResponse:
    return JSONResponse(data, status_code=status_code, headers={"Cache-Control": "no-store"})


@router.post("/anmelden/schluessel/optionen")
async def key_login_options(request: Request):
    """Aufgabe für den Schlüssel bei der Anmeldung. `schritt: "zweiter"`: nach dem Kennwort, nur die Schlüssel dieses
    Kontos. Sonst Anmeldung mit Passkey: Der Schlüssel nennt das Konto und prüft den Benutzer."""
    state = request.app.state
    try:
        body = await request.json()
    except ValueError:
        body = None
    cookie_token = request.cookies.get(LOGIN_CSRF_COOKIE, "")
    if (not isinstance(body, dict) or not cookie_token
            or not _same_token(cookie_token, str(body.get("login_token", "")))):
        return _json({"detail": "Die Anmeldeseite war abgelaufen. Bitte laden Sie die Seite neu."}, 400)
    where = _party(request)
    if not where.usable:
        return _json({"detail": "Unter dieser Adresse sind Passkeys nicht möglich."}, 400)
    if body.get("schritt") == "zweiter":
        code_key = request.cookies.get(CODE_COOKIE, "")
        waiting = _pending(request).get(code_key)
        if waiting is None:
            return _json({"detail": "Die Anmeldung ist abgelaufen. Bitte beginnen Sie noch einmal."}, 400)
        async with state.engine.connect() as conn:
            rows = await passkeys.credentials(conn, waiting[0])
        if not rows:
            return _json({"detail": "Für dieses Konto ist kein Schlüssel hinterlegt."}, 400)
        options, challenge = passkeys.authentication_options(where, rows)
        task = {"challenge": challenge, "user_id": waiting[0], "code_key": code_key}
    else:
        options, challenge = passkeys.authentication_options(where, None)
        task = {"challenge": challenge, "user_id": None, "code_key": ""}
    key = passkeys.new_key()
    state.challenges.put(key, **task)
    response = _json(options)
    response.set_cookie(KEY_COOKIE, key, max_age=passkeys.CHALLENGE_SECONDS, httponly=True, samesite="strict",
                        secure=state.settings.cookie_secure)
    return response


@router.post("/anmelden/schluessel")
async def key_login(request: Request, credential: str = Form(""), login_token: str = Form(""), weiter: str = Form("/")):
    """Antwort des Schlüssels: als zweiter Faktor nach dem Kennwort oder als Anmeldung mit Passkey."""
    state = request.app.state
    cookie_token = request.cookies.get(LOGIN_CSRF_COOKIE, "")
    task = state.challenges.pop(request.cookies.get(KEY_COOKIE, ""))
    if task is None or not _same_token(cookie_token, login_token):
        return RedirectResponse("/anmelden?lokal=1", status_code=303)
    second = task["user_id"] is not None
    target = _safe_target(weiter)
    if second:
        waiting = _pending(request).get(task["code_key"])
        if waiting is None or waiting[0] != task["user_id"]:
            return RedirectResponse("/anmelden?lokal=1", status_code=303)
        target = waiting[1]
    async with state.engine.begin() as conn:
        found = await passkeys.authenticate(conn, _party(request), task["challenge"], credential,
                                            user_id=task["user_id"])
        user = await load_user(conn, found[0]) if found else None
        asked = await load_user(conn, task["user_id"]) if second and user is None else user
    if user is None or user.auth_provider != "local":
        await _refused(request, asked.username if asked else "", "lokal",
                       "Sicherheitsschlüssel nicht anerkannt" if second else "Passkey nicht anerkannt")
        message = "Der Schlüssel wurde nicht anerkannt."
        if second:
            return await _code_page(request, task["user_id"], message, 401)
        return _login_page(request, target=target, error=message, status_code=401)
    if second:
        del _pending(request)[task["code_key"]]
    response = await _signed_in(request, user, "/konto" if user.must_change_password else target,
                                "lokal mit Sicherheitsschlüssel" if second else "Passkey")
    for cookie in (LOGIN_CSRF_COOKIE, CODE_COOKIE, KEY_COOKIE):
        response.delete_cookie(cookie)
    return response


async def _provision(request: Request, identity: ExternalIdentity, role: str | None):
    async with request.app.state.engine.begin() as conn:
        return await provision(conn, identity, role)


async def _refreshed_from_ad(request: Request, user):
    """Nach der Anmeldung über Microsoft 365 an einem Konto, das auch im Active Directory geführt wird: Rolle,
    Gruppen und Windows-Kennungen von dort holen, als hätte sich die Person am Active Directory angemeldet.
    Microsoft 365 kennt nur die dorthin abgeglichenen Gruppen und darf sie deshalb nicht setzen (B-43); ohne dieses
    Auffrischen blieben sie beim Stand der letzten Anmeldung am Active Directory, und ein dort entzogenes Recht
    griffe nie (B-56). Ist das Verzeichnis nicht erreichbar oder der Eintrag nicht zu finden, bleibt der letzte
    Stand. Ein dort deaktiviertes Konto wird abgelehnt."""
    state = request.app.state
    if not state.ldap.enabled:
        return user
    async with state.engine.connect() as conn:
        names = await ad_names(conn, user.id)
    found = None
    try:
        for name in names:
            entry = await asyncio.to_thread(state.ldap.account, name)
            if entry is None:
                continue
            async with state.engine.connect() as conn:
                if await is_ad_entry_of(conn, user.id, entry[0]):
                    found = entry
                    break
    except Exception as exc:
        log.warning("Verzeichnis nicht erreichbar: Gruppen aus dem Active Directory bleiben beim letzten Stand",
                    extra={"user_id": user.id, "error_type": type(exc).__name__})
        return user
    if found is None:
        if names:
            log.warning("Konto im Active Directory nicht gefunden: Gruppen bleiben beim letzten Stand",
                        extra={"user_id": user.id})
        return user
    identity, disabled = found
    if disabled:
        raise LoginRefused("Ihr Konto ist im Active Directory deaktiviert.")
    s = state.settings
    return await _provision(request, identity, map_role(identity.groups, s.ldap_admin_groups, s.ldap_editor_groups,
                                                        s.ldap_default_role, identity.group_dns))


async def _refused(request: Request, name: str, how: str, reason: str) -> None:
    """Fehlgeschlagene Anmeldung ins Protokoll; das Kennwort nie."""
    await audit.record_now(request.app.state.engine, "anmeldung.fehlgeschlagen", None, name or "–",
                           actor_name=name or "unbekannt", weg=how, grund=reason)


async def _refused_unnamed(request: Request, how: str, reason: str) -> None:
    """Fehlversuch ohne Namen (abgebrochener Rückruf von Microsoft, nicht anerkanntes Ticket). Solche Aufrufe
    brauchen kein Kennwort und kamen an der Bremse der Anmeldung vorbei: Jeder schrieb einen Eintrag ins Protokoll
    (B-72). Sie zählen je Adresse wie Fehlversuche mit Kennwort; ist die Adresse gesperrt, steht nichts mehr drin."""
    throttle, address = request.app.state.throttle, client_ip_var.get()
    if throttle.address_locked(address, ""):
        return
    throttle.address_failed(address)
    await _refused(request, "", how, reason)


async def _signed_in(request: Request, user, target: str, how: str) -> RedirectResponse:
    """Sitzung anlegen und mit dem Sitzungs-Cookie weiterleiten."""
    settings = request.app.state.settings
    async with request.app.state.engine.begin() as conn:
        token = await create_session(conn, user.id, settings.session_hours)
        await audit.record(conn, "anmeldung", user, user.username, weg=how)
    response = RedirectResponse(target, status_code=303)
    response.set_cookie(SESSION_COOKIE, token, max_age=settings.session_hours * 3600, httponly=True,
                        samesite="lax", secure=settings.cookie_secure)
    response.set_cookie(OPEN_COOKIE, "1", max_age=60, samesite="lax", secure=settings.cookie_secure)
    response.set_cookie(SIGNED_IN_COOKIE, "1", max_age=settings.session_hours * 3600, samesite="lax",
                        secure=settings.cookie_secure)
    response.delete_cookie(NO_SSO_COOKIE)
    return response


@router.get("/anmelden/kerberos")
async def kerberos_login(request: Request, weiter: str = "/"):
    """Anmeldung mit der Windows-Sitzung. Ohne Ticket antwortet die Seite mit 401 und „Negotiate“: Ein Browser, der
    die Anwendung zum Intranet zählt, kommt darauf mit dem Ticket wieder. Jeder andere zeigt, was mitgeschickt
    wird: die Anmeldeseite. Sie bleibt danach stehen (wie nach dem Abmelden), damit ein Gerät ohne Ticket nicht bei
    jedem Aufruf neu gefragt wird."""
    state = request.app.state
    target = _safe_target(weiter)
    if not state.kerberos.enabled:
        return RedirectResponse(f"/anmelden?weiter={quote(target, safe='')}", status_code=303)
    session_token = request.cookies.get(SESSION_COOKIE)
    if session_token:
        async with state.engine.begin() as conn:
            if await load_session(conn, session_token):
                return RedirectResponse(target, status_code=303)
    token = header_token(request.headers.get("authorization"))
    if token is None:
        response = _no_sso(request, _login_page(request, target=target, status_code=401))
        response.headers["WWW-Authenticate"] = SCHEME
        return response

    def failed(message: str | None, status_code: int):
        return _no_sso(request, _login_page(request, target=target, error=message, status_code=status_code))

    try:
        ticket = await asyncio.to_thread(state.kerberos.accept, token)
    except NoTicket:
        # kein Fehler des Benutzers und keiner fürs Protokoll: Das Gerät hat für die Anwendung kein Ticket
        log.info("Kerberos: Der Browser hat NTLM statt eines Tickets geschickt")
        return failed(None, 200)
    except KerberosError as exc:
        log.warning("Kerberos: Ticket nicht anerkannt", extra={"grund": str(exc)[:200]})
        await _refused_unnamed(request, "Kerberos", f"Ticket nicht anerkannt: {str(exc)[:160]}")
        return failed("Die Anmeldung mit der Windows-Sitzung hat nicht geklappt. Bitte melden Sie sich mit "
                      "Benutzername und Kennwort an.", 401)
    name = ticket.username.lower()
    try:
        identity = await asyncio.to_thread(state.ldap.lookup, ticket.username)
    except Exception as exc:
        log.error("Verzeichnis nicht erreichbar", extra={"error_type": type(exc).__name__})
        return failed("Das Verzeichnis ist gerade nicht erreichbar. Bitte versuchen Sie es später noch einmal.", 503)
    if identity is None:
        await _refused(request, name, "Kerberos", "Konto im Verzeichnis nicht gefunden oder deaktiviert")
        return failed("Ihr Konto wurde im Verzeichnis nicht gefunden.", 403)
    s = state.settings
    try:
        user = await _provision(request, identity, map_role(identity.groups, s.ldap_admin_groups, s.ldap_editor_groups,
                                                            s.ldap_default_role, identity.group_dns))
    except LoginRefused as exc:
        await _refused(request, name, "Kerberos", str(exc))
        return failed(str(exc), 403)
    response = await _signed_in(request, user, target, "Kerberos")
    if ticket.reply:  # damit prüft der Browser, dass die Anwendung die echte ist
        response.headers["WWW-Authenticate"] = f"{SCHEME} {base64.b64encode(ticket.reply).decode()}"
    response.delete_cookie(LOGIN_CSRF_COOKIE)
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
    elif not hmac.compare_digest(state.encode(), attempt.state.encode()):
        failure = "Die Anmeldung konnte nicht zugeordnet werden. Bitte versuchen Sie es noch einmal."
    user = identity = None
    if failure is not None:
        if attempt is not None:  # ohne begonnene Anmeldung in diesem Browser gibt es nichts zu protokollieren (B-72)
            await _refused_unnamed(request, "Microsoft", "abgebrochen, abgelaufen oder nicht zuzuordnen")
    else:
        s = app_state.settings
        try:
            identity = await app_state.oidc.identity(code, attempt)
            identity = await with_m365_principals(request.app, identity)
            user = await _provision(request, identity, map_role(identity.groups, s.oidc_admin_groups,
                                                                s.oidc_editor_groups, s.oidc_default_role))
            user = await _refreshed_from_ad(request, user)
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
        response = _no_sso(request, _login_page(request, target=_safe_target(attempt.target if attempt else "/"),
                                                error=failure, status_code=400))
    else:  # das Ziel stammt aus einem Cookie: wie jedes andere nur innerhalb der Anwendung
        response = await _signed_in(request, user, _safe_target(attempt.target), "Microsoft")
    response.delete_cookie(OIDC_COOKIE)
    return response


@router.post("/abmelden", dependencies=[Depends(csrf_protect)])
async def logout(request: Request, session: Session = Depends(current_session)):
    async with request.app.state.engine.begin() as conn:
        await delete_session(conn, session.token_hash)
        await audit.record(conn, "abmeldung", session.user, session.user.username)
    response = RedirectResponse("/anmelden", status_code=303)
    response.delete_cookie(SESSION_COOKIE)
    response.delete_cookie(SIGNED_IN_COOKIE)
    return _no_sso(request, response)  # sonst wäre man über den Anmeldedienst sofort wieder angemeldet


async def _account(request: Request, session: Session, recovery_codes: list[str] | None = None,
                   error: str | None = None):
    """Seite „Mein Konto“. recovery_codes: frisch erzeugte Ersatzcodes, die genau jetzt einmal gezeigt werden."""
    state = request.app.state
    async with state.engine.connect() as conn:
        row = (await conn.execute(text(
            "SELECT email, hide_mobile, totp_enabled_at, totp_secret IS NOT NULL AS totp_begun, "
            "cardinality(totp_recovery) AS recovery_left FROM users WHERE id = :id"), {"id": session.user.id})).one()
        secret = await totp.pending_secret(conn, session.user.id, state.box) if row.totp_begun else None
        keys = await passkeys.credentials(conn, session.user.id)
        topics_on = session.user.sees(topics.MODULE)
        own_email = await topics.own_email(conn, session.user.id) if topics_on else ""
        own_topics = await topics.of(conn, own_email) if own_email else []
    # nach dem ersten Schlüssel ohne App: die Ersatzcodes genau einmal, auf der Seite nach dem Speichern
    recovery_codes = recovery_codes or state.fresh_codes.pop(session.token_hash, None)
    two_factor = {"enabled_at": row.totp_enabled_at, "required": state.settings.totp_required,
                  "recovery_left": row.recovery_left, "secret": secret, "codes": recovery_codes,
                  "qr": totp.qr_svg(secret, session.user.username) if secret else "",
                  "keys": keys, "keys_usable": _party(request).usable, "max_keys": passkeys.MAX_PER_USER}
    context = {"min_length": state.settings.password_min_length, "email": row.email or "",
               "hide_mobile": row.hide_mobile, "may_hide_mobile": state.settings.phone_hide_mobile,
               "mail_enabled": state.mailer.enabled, "is_local": session.user.auth_provider == "local",
               "two_factor": two_factor, "topics": own_topics, "topics_on": topics_on and bool(own_email),
               "max_topics": topics.MAX_TOPICS,
               "max_length": topics.MAX_LENGTH}
    if error:
        context["error"] = error
    response = render(request, "account.html", context, session=session, active="account",
                      status_code=400 if error else 200)
    if recovery_codes:
        response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/konto")
async def account_page(request: Request, session: Session = Depends(current_session)):
    return await _account(request, session)


TWO_FACTOR = "/konto#zweifaktor"


TOO_MANY = "Zu viele Fehlversuche. Bitte warten Sie einige Minuten."


class _Proof:
    """Kennwort oder Code in der laufenden Sitzung nachweisen (Kennwort ändern, zweiten Faktor ab- oder umstellen).
    Fehlversuche zählen je Konto wie bei der Anmeldung: Wer an eine offene Sitzung kommt, soll das Kennwort oder den
    sechsstelligen Code nicht durchprobieren können (C-178)."""

    def __init__(self, request: Request, session: Session):
        self.throttle, self.key = request.app.state.proofs, f"konto:{session.user.id}"

    def begin(self) -> bool:
        """Einen Versuch beginnen; False: gesperrt. Er zählt sofort als Fehlversuch, noch vor dem ersten Warten:
        Viele gleichzeitige Anfragen kämen sonst alle an der Sperre vorbei. passed() nimmt ihn zurück."""
        if self.throttle.locked(self.key):
            return False
        self.throttle.failed(self.key)
        return True

    def passed(self) -> None:
        """Alles Verlangte war richtig. Frühere Fehlversuche bleiben gezählt, bis ihre Zeit um ist: Ein richtiges
        Kennwort gäbe sonst beliebig viele Versuche für den Code frei (B-55)."""
        self.throttle.forgive(self.key)

    async def password(self, conn, user_id: int, current: str) -> bool:
        stored = (await conn.execute(text("SELECT password_hash FROM users WHERE id = :id"),
                                     {"id": user_id})).scalar_one_or_none()
        return bool(stored) and verify_password(stored, current)


@router.post("/konto/zweifaktor/einrichten", dependencies=[Depends(csrf_protect)])
async def totp_begin(request: Request, session: Session = Depends(current_session)):
    if session.user.auth_provider != "local":
        return redirect("/konto", error="Ihre Anmeldung schützt der Anmeldedienst Ihres Unternehmens.")
    async with request.app.state.engine.begin() as conn:
        await totp.begin(conn, session.user.id, request.app.state.box)
    return redirect(TWO_FACTOR)


@router.post("/konto/zweifaktor/abbrechen", dependencies=[Depends(csrf_protect)])
async def totp_cancel(request: Request, session: Session = Depends(current_session)):
    async with request.app.state.engine.begin() as conn:
        await conn.execute(text("UPDATE users SET totp_secret = NULL WHERE id = :id AND totp_enabled_at IS NULL"),
                           {"id": session.user.id})
    return redirect(TWO_FACTOR)


@router.post("/konto/zweifaktor/bestaetigen", dependencies=[Depends(csrf_protect)])
async def totp_confirm(request: Request, session: Session = Depends(current_session), code: str = Form(""),
                       current: str = Form("")):
    """Einschalten verlangt das Kennwort: Wer nur an eine offene Sitzung kommt, soll dem Konto nicht seinen
    eigenen Authenticator geben können (B-55)."""
    proof = _Proof(request, session)
    if not proof.begin():
        return await _account(request, session, error=TOO_MANY)
    async with request.app.state.engine.begin() as conn:
        if not await proof.password(conn, session.user.id, current):
            return await _account(request, session, error="Das Kennwort stimmt nicht.")
        proof.passed()
        codes = await totp.confirm(conn, session.user.id, code, request.app.state.box)
        if codes is not None:
            # andere Sitzungen dieses Benutzers enden: sie sind ohne zweiten Faktor entstanden
            await delete_user_sessions(conn, session.user.id, keep=session.token_hash)
            await audit.record(conn, "zweifaktor.eingerichtet", session.user, session.user.username)
    if codes is None:
        return await _account(request, session, error="Der Code stimmt nicht. Bitte den aktuellen Code der App eingeben.")
    return await _account(request, session, recovery_codes=codes)


@router.post("/konto/zweifaktor/ersatzcodes", dependencies=[Depends(csrf_protect)])
async def totp_recovery(request: Request, session: Session = Depends(current_session), code: str = Form(""),
                        current: str = Form("")):
    """Neue Ersatzcodes: mit dem Code der App, ohne App (nur Schlüssel hinterlegt) mit dem Kennwort."""
    user, proof = session.user, _Proof(request, session)
    if not proof.begin():
        return await _account(request, session, error=TOO_MANY)
    async with request.app.state.engine.begin() as conn:
        if user.totp:
            proven = await totp.verify(conn, user.id, code, request.app.state.box) is not None
        else:
            proven = user.keys and await proof.password(conn, user.id, current)
        codes = None
        if proven:
            proof.passed()
            codes = await totp.renew_recovery(conn, user.id)
            await audit.record(conn, "zweifaktor.ersatzcodes", user, user.username)
    if codes is None:
        return await _account(request, session, error="Der Code stimmt nicht oder ist abgelaufen." if user.totp
                              else "Das Kennwort stimmt nicht.")
    return await _account(request, session, recovery_codes=codes)


@router.post("/konto/zweifaktor/abschalten", dependencies=[Depends(csrf_protect)])
async def totp_disable(request: Request, session: Session = Depends(current_session), current: str = Form(""),
                       code: str = Form("")):
    if request.app.state.settings.totp_required and not session.user.keys:
        return redirect(TWO_FACTOR, error="Die Zwei-Faktor-Anmeldung ist für lokale Konten Pflicht.")
    proof = _Proof(request, session)
    if not proof.begin():
        return redirect(TWO_FACTOR, error=TOO_MANY)
    async with request.app.state.engine.begin() as conn:
        if not await proof.password(conn, session.user.id, current):
            return redirect(TWO_FACTOR, error="Das Kennwort stimmt nicht.")
        if await totp.verify(conn, session.user.id, code, request.app.state.box) is None:
            return redirect(TWO_FACTOR, error="Der Code stimmt nicht oder ist abgelaufen.")
        proof.passed()
        await totp.disable(conn, session.user.id)
        await audit.record(conn, "zweifaktor.abgeschaltet", session.user, session.user.username)
    return redirect(TWO_FACTOR, ok="Die Authenticator-App ist abgeschaltet.")


# --- Passkeys und Sicherheitsschlüssel am eigenen Konto (app/passkeys.py) ------------------------------------

def _key_task(session: Session) -> str:
    return "konto:" + session.token_hash


@router.post("/konto/schluessel/optionen", dependencies=[Depends(csrf_protect)])
async def key_options(request: Request, session: Session = Depends(current_session)):
    """Aufgabe für einen neuen Schlüssel; die Seite reicht sie an den Browser weiter."""
    user, state = session.user, request.app.state
    if user.auth_provider != "local" or user.must_change_password:
        return _json({"detail": "Ihre Anmeldung schützt der Anmeldedienst Ihres Unternehmens."}, 403)
    where = _party(request)
    if not where.usable:
        return _json({"detail": "Unter dieser Adresse sind Passkeys nicht möglich."}, 400)
    # Die Aufgabe gibt es nur gegen das Kennwort: Wer nur an eine offene Sitzung kommt, soll keinen eigenen
    # Schlüssel hinterlegen können, mit dem er sich danach allein anmeldet (B-55)
    try:
        body = await request.json()
    except ValueError:
        body = None
    current = body.get("current") if isinstance(body, dict) else ""
    proof = _Proof(request, session)
    if not proof.begin():
        return _json({"detail": TOO_MANY, "grund": "gesperrt"}, 429)
    async with state.engine.connect() as conn:
        if not await proof.password(conn, user.id, current if isinstance(current, str) else ""):
            return _json({"detail": "Das Kennwort stimmt nicht.", "grund": "kennwort"}, 403)
        rows = await passkeys.credentials(conn, user.id)
    proof.passed()
    options, challenge = passkeys.registration_options(where, user.id, user.username, user.display_name, rows)
    state.challenges.put(_key_task(session), challenge=challenge)
    return _json(options)


@router.post("/konto/schluessel", dependencies=[Depends(csrf_protect)])
async def key_add(request: Request, session: Session = Depends(current_session), credential: str = Form(""),
                  name: str = Form("")):
    user, state = session.user, request.app.state
    task = state.challenges.pop(_key_task(session))
    if user.auth_provider != "local" or user.must_change_password:
        return redirect("/konto", error="Ihre Anmeldung schützt der Anmeldedienst Ihres Unternehmens.")
    if task is None:
        return redirect(TWO_FACTOR, error="Das hat zu lange gedauert. Bitte noch einmal versuchen.")
    try:
        async with state.engine.begin() as conn:
            key_id = await passkeys.register(conn, _party(request), user.id, task["challenge"], credential, name)
            label = next(row.name for row in await passkeys.credentials(conn, user.id) if row.id == key_id)
            codes = await totp.first_recovery(conn, user.id)
            if not user.second_factor:
                # andere Sitzungen dieses Benutzers enden: sie sind ohne zweiten Faktor entstanden
                await delete_user_sessions(conn, user.id, keep=session.token_hash)
            await audit.record(conn, "zweifaktor.schluessel", user, user.username, schluessel=label)
    except passkeys.PasskeyError as exc:
        return redirect(TWO_FACTOR, error=str(exc))
    state.passkeys_exist = True
    if codes:
        state.fresh_codes[session.token_hash] = codes
    return redirect(TWO_FACTOR, ok="Schlüssel hinterlegt.")


@router.post("/konto/schluessel/{key_id}/entfernen", dependencies=[Depends(csrf_protect)])
async def key_remove(request: Request, key_id: int, session: Session = Depends(current_session),
                     current: str = Form("")):
    user, state, proof = session.user, request.app.state, _Proof(request, session)
    if not proof.begin():
        return redirect(TWO_FACTOR, error=TOO_MANY)
    async with state.engine.begin() as conn:
        if not await proof.password(conn, user.id, current):
            return redirect(TWO_FACTOR, error="Das Kennwort stimmt nicht.")
        proof.passed()
        if state.settings.totp_required and not user.totp and len(await passkeys.credentials(conn, user.id)) <= 1:
            return redirect(TWO_FACTOR, error="Die Zwei-Faktor-Anmeldung ist Pflicht: Der letzte Schlüssel bleibt, "
                                              "bis ein anderer oder die Authenticator-App eingerichtet ist.")
        name = await passkeys.remove(conn, user.id, key_id)
        if name is None:
            return redirect(TWO_FACTOR, error="Diesen Schlüssel gibt es nicht mehr.")
        await totp.drop_unused_recovery(conn, user.id)
        await audit.record(conn, "zweifaktor.schluessel_entfernt", user, user.username, schluessel=name)
    state.passkeys_exist = None
    return redirect(TWO_FACTOR, ok="Schlüssel entfernt.")


@router.post("/konto/email", dependencies=[Depends(csrf_protect)])
async def change_email(request: Request, session: Session = Depends(current_session), email: str = Form(""),
                       current: str = Form("")):
    if session.user.auth_provider != "local":
        # Die Adresse eines Kontos aus Active Directory oder Microsoft 365 führt das Verzeichnis; die Anmeldung und
        # der Abgleich übernehmen sie von dort. Fehlt sie dort, trägt die Verwaltung sie ein (C-190)
        return redirect("/konto", error="Die E-Mail-Adresse dieses Kontos kommt aus dem Verzeichnis und wird dort geändert.")
    email = email.strip()
    if email and not single_address(email):
        return redirect("/konto", error="Das ist keine gültige E-Mail-Adresse.")
    proof = _Proof(request, session)
    if not proof.begin():
        return redirect("/konto", error=TOO_MANY)
    async with request.app.state.engine.begin() as conn:
        # An die Adresse geht der Ersatz für den zweiten Faktor (Code per E-Mail): Sie zu ändern verlangt das
        # Kennwort, sonst reichte dafür eine offene Sitzung (B-55)
        if not await proof.password(conn, session.user.id, current):
            return redirect("/konto", error="Das Kennwort stimmt nicht.")
        proof.passed()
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
        # Wem eine Berechtigungsgruppe gehört, der entscheidet über Anträge (app.permreq): Die Adresse eines
        # Eigentümers ohne Konto gäbe jedem dessen Entscheidung, auch über den eigenen Antrag
        if email and not session.user.has("admin") and await permreq.is_listed(conn, email, session.user.id):
            return redirect("/konto", error="Diese Adresse gehört zu einer Person aus dem Verzeichnis der "
                                            "Berechtigungsanträge. Einem Konto ordnet sie die Verwaltung zu "
                                            "(Benutzer und Rechte).")
        # selbst eingetragen: gilt für Mitteilungen, aber nicht als Beleg, wem das Konto gehört (B-41, B-59).
        # Administratoren ordnen Adressen ohnehin zu, auch die eigene
        await conn.execute(text(
            "UPDATE users SET email_self = NOT :admin AND :e <> '' AND (email_self OR lower(coalesce(email, '')) "
            "<> lower(:e)), email = NULLIF(:e, '') WHERE id = :id"),
            {"e": email, "id": session.user.id, "admin": session.user.has("admin")})
    return redirect("/konto", ok="E-Mail-Adresse gespeichert." if email else "E-Mail-Adresse entfernt.")


@router.post("/konto/sprache", dependencies=[Depends(csrf_protect)])
async def change_language(request: Request, session: Session = Depends(current_session), lang: str = Form("")):
    """Sprache der Oberfläche am Konto merken; leer: die des Browsers. Der Cookie gilt auch für die Anmeldeseite."""
    if lang not in ("", *i18n.LANG_KEYS):
        raise HTTPException(400, "Unbekannte Sprache.")
    async with request.app.state.engine.begin() as conn:
        await conn.execute(text("UPDATE users SET lang = :l WHERE id = :id"), {"l": lang, "id": session.user.id})
    response = redirect("/konto", ok="Sprache gespeichert.")
    if lang:
        response.set_cookie(i18n.COOKIE, lang, max_age=365 * 86400, httponly=True, samesite="lax",
                            secure=request.app.state.settings.cookie_secure)
    else:
        response.delete_cookie(i18n.COOKIE)
    return response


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
    proof = _Proof(request, session)
    if not proof.begin():
        return redirect("/konto", error=TOO_MANY)
    async with request.app.state.engine.begin() as conn:
        if not await proof.password(conn, session.user.id, current):
            return redirect("/konto", error="Das bisherige Kennwort stimmt nicht.")
        proof.passed()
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
