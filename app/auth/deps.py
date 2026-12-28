"""Abhängigkeiten für Routen: angemeldeter Benutzer, Rolle, CSRF-Schutz."""

import hmac
from dataclasses import replace

from fastapi import Depends, HTTPException, Request

from app import apikeys, licensing
from app.access import module_of, standard_labels
from app.auth.service import Session, User, delete_session, load_session
from app.logsetup import client_ip_var
from app.ratelimit import TooManyRequests

SESSION_COOKIE = "kc_session"
# Merker für das Skript der Seiten: Es ist jemand angemeldet. Der Sitzungs-Cookie selbst ist für Skripte unsichtbar.
# Fehlt der Merker auf einer Seite, die der Browser bei „Zurück“ aus seinem Speicher holt, lädt sie neu und landet
# bei der Anmeldung (B-77, theme.js). Er belegt nichts: Der Server prüft weiter nur die Sitzung.
SIGNED_IN_COOKIE = "kc_in"


class NotAuthenticated(Exception):
    """Keine gültige Sitzung."""


class Forbidden(Exception):
    """Angemeldet, aber ohne das nötige Recht (oder ohne gültiges CSRF-Token)."""

    def __init__(self, message: str = "Dafür fehlt Ihnen die Berechtigung."):
        super().__init__(message)
        self.message = message


class PasswordChangeRequired(Exception):
    """Der Benutzer muss zuerst sein Kennwort ändern."""


def is_api(request: Request) -> bool:
    """Gehört die Anfrage zur Schnittstelle für andere Programme (/api/v1)?"""
    return request.url.path == apikeys.API_PREFIX or request.url.path.startswith(apikeys.API_PREFIX + "/")


async def _api_session(request: Request) -> Session:
    """Anmeldung an der Schnittstelle: nur mit API-Schlüssel, nie mit dem Cookie einer Sitzung. So kann keine fremde
    Webseite über den Browser eines angemeldeten Benutzers schreiben, und die Schnittstelle braucht kein CSRF-Token.
    Gezählt wird hier auch (app/ratelimit.py): ungültige Schlüssel je Adresse, Anfragen je Schlüssel."""
    token = apikeys.token_from(request.headers)
    if not token:
        raise NotAuthenticated
    settings, limiter = request.app.state.settings, request.app.state.api_limiter
    address, hashed = client_ip_var.get(), apikeys.hash_token(token)
    try:
        limiter.check_address(address, hashed)
        paused = None
    except TooManyRequests as exc:
        paused = exc
    async with request.app.state.engine.begin() as conn:
        found = await apikeys.session_for(conn, token, settings.api_key_login_days)
    if found is None:
        if paused is not None:
            raise paused
        limiter.failed(address, settings.api_auth_failures, settings.api_auth_lock_minutes)
        raise NotAuthenticated
    # ein gültiger Schlüssel kommt auch von einer gesperrten Adresse durch: Hinter einem Proxy oder einem gemeinsamen
    # Internetzugang sperrte sonst ein fremdes Programm mit falschen Schlüsseln alle anderen aus (B-53)
    limiter.succeeded(hashed)
    search = request.url.path == apikeys.API_PREFIX + "/search"
    own = found.search_limit if search else found.rate_limit
    default = settings.api_limit_search_per_minute if search else settings.api_limit_per_minute
    limiter.take(found.key_id, "suche" if search else "alles", default if own is None else own)
    request.state.api_read_only = found.read_only
    request.state.api_limits = (settings.api_limit_per_minute if found.rate_limit is None else found.rate_limit,
                                settings.api_limit_search_per_minute if found.search_limit is None
                                else found.search_limit)
    if found.read_only and request.method not in ("GET", "HEAD", "OPTIONS"):
        raise Forbidden("Dieser API-Schlüssel darf nur lesen.")
    return found.session


async def current_session(request: Request) -> Session:
    if getattr(request.state, "session", None) is not None:
        return request.state.session
    if not licensing.valid(request.app):  # zweite Prüfung hinter der Sperre vor den Routen (licensing.LicenseGate)
        raise HTTPException(403, licensing.LOCKED_DETAIL)
    if is_api(request):
        session = await _api_session(request)
    else:
        token = request.cookies.get(SESSION_COOKIE)
        if not token:
            raise NotAuthenticated
        async with request.app.state.engine.begin() as conn:
            session = await load_session(conn, token)
            if session is not None and session.user.auth_provider == "oidc" and not request.app.state.settings.oidc_login:
                # Anmeldung über Microsoft 365 abgeschaltet: wer so angemeldet ist, meldet sich neu an (C-143)
                await delete_session(conn, session.token_hash)
                session = None
            if getattr(request.app.state, "group_labels", None) is None:  # Namen der Standardgruppen, bis einer sich ändert
                request.app.state.group_labels = await standard_labels(conn)
        if session is None:
            raise NotAuthenticated
        user = session.user
        if request.app.state.settings.totp_required and user.auth_provider == "local" and not user.second_factor:
            session = replace(session, user=replace(user, totp_due=True))
    request.state.session = session
    module = module_of(request.url.path)
    if module and not session.user.sees(module):
        raise HTTPException(404, "Diese Seite gibt es nicht.")
    return session


def allowed(user, need: str) -> bool:
    """Erfüllt der Benutzer `need`: eine Rolle, ein Recht (Schlüssel mit Punkt) oder eines von mehreren („a|b“)."""
    return any(user.can(one) if "." in one else user.has(one) for one in need.split("|"))


def require(need: str):
    """Abhängigkeit: Benutzer mit mindestens dieser Rolle (leser, redakteur, admin) oder mit diesem Recht
    (Schlüssel mit Punkt, siehe app.access.RIGHTS), dessen Kennwort nicht mehr geändert werden muss. Mehrere mit
    „|“ getrennt: Eines davon genügt (die Seite prüft dann selbst, welches zu ihrem Gegenstand gehört)."""

    async def dependency(session: Session = Depends(current_session)) -> User:
        if session.user.must_change_password or session.user.totp_due:
            raise PasswordChangeRequired
        if not allowed(session.user, need):
            raise Forbidden
        return session.user

    dependency.need = need  # die Schnittstelle liest daran ab, was die Seite der Oberfläche verlangt (app/api/v1)
    return dependency


async def csrf_protect(request: Request, session: Session = Depends(current_session)) -> None:
    """Schreibende Anfragen brauchen das Token der Sitzung: im Kopf X-CSRF-Token oder im Formularfeld csrf_token."""
    sent = request.headers.get("x-csrf-token")
    if sent is None and request.headers.get("content-type", "").startswith(
        ("application/x-www-form-urlencoded", "multipart/form-data")
    ):
        sent = (await request.form()).get("csrf_token")
    # als Bytes: Zeichenketten vergleicht compare_digest nur, wenn sie rein aus ASCII bestehen (B-83)
    if not isinstance(sent, str) or not hmac.compare_digest(sent.encode(), session.csrf_token.encode()):
        raise Forbidden("Die Anfrage konnte nicht geprüft werden. Bitte laden Sie die Seite neu.")
