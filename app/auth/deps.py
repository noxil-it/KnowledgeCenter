"""Abhängigkeiten für Routen: angemeldeter Benutzer, Rolle, CSRF-Schutz."""

import hmac

from fastapi import Depends, HTTPException, Request

from app.access import module_of, standard_labels
from app.auth.service import Session, User, load_session

SESSION_COOKIE = "kc_session"


class NotAuthenticated(Exception):
    """Keine gültige Sitzung."""


class Forbidden(Exception):
    """Angemeldet, aber ohne das nötige Recht (oder ohne gültiges CSRF-Token)."""

    def __init__(self, message: str = "Dafür fehlt Ihnen die Berechtigung."):
        super().__init__(message)
        self.message = message


class PasswordChangeRequired(Exception):
    """Der Benutzer muss zuerst sein Kennwort ändern."""


async def current_session(request: Request) -> Session:
    if getattr(request.state, "session", None) is not None:
        return request.state.session
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise NotAuthenticated
    async with request.app.state.engine.begin() as conn:
        session = await load_session(conn, token, request.app.state.settings.session_hours)
        if getattr(request.app.state, "group_labels", None) is None:  # Namen der Standardgruppen, bis einer sich ändert
            request.app.state.group_labels = await standard_labels(conn)
    if session is None:
        raise NotAuthenticated
    request.state.session = session
    module = module_of(request.url.path)
    if module and not session.user.sees(module):
        raise HTTPException(404, "Diese Seite gibt es nicht.")
    return session


def require(need: str):
    """Abhängigkeit: Benutzer mit mindestens dieser Rolle (leser, redakteur, admin) oder mit diesem Recht
    (Schlüssel mit Punkt, siehe app.access.RIGHTS), dessen Kennwort nicht mehr geändert werden muss."""

    async def dependency(session: Session = Depends(current_session)) -> User:
        if session.user.must_change_password:
            raise PasswordChangeRequired
        if not (session.user.can(need) if "." in need else session.user.has(need)):
            raise Forbidden
        return session.user

    return dependency


async def csrf_protect(request: Request, session: Session = Depends(current_session)) -> None:
    """Schreibende Anfragen brauchen das Token der Sitzung: im Kopf X-CSRF-Token oder im Formularfeld csrf_token."""
    sent = request.headers.get("x-csrf-token")
    if sent is None and request.headers.get("content-type", "").startswith(
        ("application/x-www-form-urlencoded", "multipart/form-data")
    ):
        sent = (await request.form()).get("csrf_token")
    if not isinstance(sent, str) or not hmac.compare_digest(sent, session.csrf_token):
        raise Forbidden("Die Anfrage konnte nicht geprüft werden. Bitte laden Sie die Seite neu.")
