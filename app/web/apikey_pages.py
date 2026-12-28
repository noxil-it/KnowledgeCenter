"""Verwaltung › Benutzer und Rechte › API-Schlüssel: Zugänge anderer Programme zur Schnittstelle /api/v1."""

import logging
from datetime import date

from fastapi import APIRouter, Depends, Form, Request

from app import apikeys, audit
from app.admin_settings import API_AREA, SettingsError, page_state, read_form, reload_settings, save_area
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.digits import is_number
from app.web.common import redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.apikeys")
PAGE = "/verwaltung/api-schluessel"
ADMIN = Depends(require("admin"))


async def _page(request: Request, session: Session, *, created: dict | None = None, status_code: int = 200):
    async with request.app.state.engine.connect() as conn:
        keys = await apikeys.list_keys(conn, request.app.state.settings.api_key_login_days)
        people = await apikeys.accounts(conn)
        state = await page_state(conn, request.app.state.settings)
    base = (request.app.state.settings.app_base_url or str(request.base_url)).rstrip("/")
    response = render(request, "api_keys.html", {
        "keys": keys, "people": people, "created": created, "service_roles": apikeys.SERVICE_ROLES,
        "address": base + apikeys.API_PREFIX, "today": date.today().isoformat(),
        "limit_fields": API_AREA.fields, "state": state["values"], "settings": request.app.state.settings,
    }, session=session, active="admin-users", status_code=status_code)
    response.headers["Cache-Control"] = "no-store"  # die Seite zeigt nach dem Anlegen einmal den Schlüssel
    return response


@router.get(PAGE)
async def keys_page(request: Request, user: User = ADMIN, session: Session = Depends(current_session)):
    return await _page(request, session)


@router.post(PAGE, dependencies=[Depends(csrf_protect)])
async def add_key(request: Request, name: str = Form(""), account: str = Form(""), role: str = Form("leser"),
                  read_only: str = Form(""), expires_on: str = Form(""), rate_limit: str = Form(""),
                  search_limit: str = Form(""), user: User = ADMIN, session: Session = Depends(current_session)):
    """Schlüssel anlegen. Die Antwort ist die Seite selbst mit dem Schlüssel im Klartext: Er steht nirgends sonst,
    auch nicht in einer Meldung im Cookie, und lässt sich später nicht mehr anzeigen."""
    try:
        expires = date.fromisoformat(expires_on) if expires_on else None
    except ValueError:
        return redirect(PAGE, error="Das Ablaufdatum ist kein gültiges Datum.")
    try:
        limits = (apikeys.limit_from(rate_limit, "Anfragen je Minute"),
                  apikeys.limit_from(search_limit, "Suchanfragen je Minute"))
        async with request.app.state.engine.begin() as conn:
            key_id, token = await apikeys.create(
                conn, name=name, user_id=int(account) if is_number(account) else None, role=role,
                read_only=read_only == "on", expires_on=expires, created_by=user.id, rate_limit=limits[0],
                search_limit=limits[1])
            key = next(k for k in await apikeys.list_keys(conn) if k["id"] == key_id)
            await audit.record(conn, "apischluessel.angelegt", user, key["name"], konto=key["username"],
                               nur_lesen=key["read_only"] or None, ablauf=expires, anfragen_je_minute=limits[0],
                               suchen_je_minute=limits[1])
    except apikeys.ApiKeyError as exc:
        return redirect(PAGE, error=str(exc))
    log.info("API-Schlüssel angelegt", extra={"by": user.id, "key_id": key_id})
    return await _page(request, session, created={"name": key["name"], "token": token}, status_code=201)


@router.post(PAGE + "/grenzen", dependencies=[Depends(csrf_protect)])
async def save_limits(request: Request, user: User = ADMIN):
    """Vorgaben für alle Schlüssel speichern; gelten sofort statt der Werte aus .env (C-65)."""
    settings = request.app.state.settings
    try:
        values = read_form(API_AREA, await request.form(), settings)
        async with request.app.state.engine.begin() as conn:
            result = await save_area(conn, API_AREA, values, settings, request.app.state.box, user.id)
    except SettingsError as exc:
        return redirect(PAGE, error=str(exc))
    if not result.changed:
        return redirect(PAGE, ok="Nichts geändert.")
    await reload_settings(request.app)
    return redirect(PAGE, ok="Gespeichert.")


@router.post(PAGE + "/{key_id}/grenze", dependencies=[Depends(csrf_protect)])
async def key_limits(request: Request, key_id: int, rate_limit: str = Form(""), search_limit: str = Form(""),
                     user: User = ADMIN):
    """Eigene Grenzen eines Schlüssels: leer heißt Vorgabe, 0 unbegrenzt."""
    try:
        limits = (apikeys.limit_from(rate_limit, "Anfragen je Minute"),
                  apikeys.limit_from(search_limit, "Suchanfragen je Minute"))
    except apikeys.ApiKeyError as exc:
        return redirect(PAGE, error=str(exc))
    async with request.app.state.engine.begin() as conn:
        name = await apikeys.set_limits(conn, key_id, *limits)
        if name is None:
            return redirect(PAGE, error="Diesen Schlüssel gibt es nicht mehr.")
        await audit.record(conn, "apischluessel.grenze", user, name, anfragen_je_minute=limits[0],
                           suchen_je_minute=limits[1])
    request.app.state.api_limiter.forget(key_id)
    return redirect(PAGE, ok="Grenze gespeichert.")


@router.post(PAGE + "/{key_id}/sperren", dependencies=[Depends(csrf_protect)])
async def toggle_key(request: Request, key_id: int, active: str = Form(""), user: User = ADMIN):
    """Sperren (active leer) oder wieder freigeben (active=on)."""
    async with request.app.state.engine.begin() as conn:
        name = await apikeys.set_active(conn, key_id, active == "on")
        if name is None:
            return redirect(PAGE, error="Diesen Schlüssel gibt es nicht mehr.")
        await audit.record(conn, "apischluessel.geaendert", user, name, aktiv=active == "on")
    return redirect(PAGE, ok="Schlüssel freigegeben." if active == "on" else "Schlüssel gesperrt.")


@router.post(PAGE + "/{key_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_key(request: Request, key_id: int, user: User = ADMIN):
    async with request.app.state.engine.begin() as conn:
        name = await apikeys.delete(conn, key_id)
        if name is None:
            return redirect(PAGE, error="Diesen Schlüssel gibt es nicht mehr.")
        await audit.record(conn, "apischluessel.geloescht", user, name)
    log.info("API-Schlüssel gelöscht", extra={"by": user.id, "key_id": key_id})
    return redirect(PAGE, ok="Schlüssel gelöscht.")
