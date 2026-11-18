"""Verwaltung › Anbindungen: Freigaben, Adresse der Anwendung, Anmeldung über das Verzeichnis, E-Mail und KI."""

import logging
from dataclasses import asdict
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from app import org, syncjobs
from app.admin_settings import (
    AREAS,
    AREAS_BY_KEY,
    SettingsError,
    candidate,
    check_area,
    page_state,
    read_form,
    reload_settings,
    reset_area,
    save_area,
    sync_m365_sources,
)
from app.auth.deps import csrf_protect, current_session, require
from app.auth.oidc import CALLBACK_PATH
from app.auth.service import Session, User
from app.m365 import M365Error, SetupFlow, cancel_setup, list_groups, secret_days_left, setup_problem, start_setup
from app.web.admin_pages import load_sources, new_share_dirs
from app.web.common import redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.admin")
ADMIN = Depends(require("admin"))
PAGE = "/verwaltung/anbindungen"


def _area(key: str):
    area = AREAS_BY_KEY.get(key)
    if area is None:
        raise HTTPException(404, "Diesen Bereich gibt es nicht.")
    return area


@router.get("/verwaltung/einstellungen")
async def old_settings_page():
    return RedirectResponse(PAGE, status_code=301)


@router.get(PAGE)
async def settings_page(request: Request, user: User = ADMIN, session: Session = Depends(current_session)):
    settings = request.app.state.settings
    async with request.app.state.engine.connect() as conn:
        state = await page_state(conn, settings)
        sources = await load_sources(conn)
        org_state = await syncjobs.state(conn, org.JOB)
    counts = org_state.counts
    org_sync = {"state": org_state, "source": bool(settings.org_source),
                "next": org.next_due(settings, org_state, datetime.now(UTC)), "now": datetime.now(UTC),
                "changes": sum(counts.get(k, 0) for k in ("neu", "geaendert", "entfernt", "abteilungen_entfernt"))}
    box = request.app.state.box
    flow = getattr(request.app.state, "m365_flow", None)
    m365 = {"problem": setup_problem(settings, box), "configured": bool(settings.m365_app_object_id),
            "expires": settings.m365_secret_expires, "days_left": secret_days_left(settings),
            "flow": flow.as_dict() if flow is not None and (flow.active or flow.recently_failed) else None,
            "groups": await list_groups(request.app)}
    m365["groups_problem"] = getattr(request.app.state, "m365_groups_problem", None)
    return render(
        request, "connections.html",
        {"areas": AREAS, "state": state["values"], "log": state["log"], "box_enabled": box.enabled,
         "sources": sources, "org_sync": org_sync, "new_shares": new_share_dirs(settings, sources),
         "box_problem": box.problem, "m365": m365,
         "redirect_uri": settings.app_base_url.rstrip("/") + CALLBACK_PATH if settings.app_base_url else "",
         "status": {"oidc": request.app.state.oidc.enabled, "ldap": request.app.state.ldap.enabled,
                    "email": request.app.state.mailer.enabled}},
        session=session, active="admin-connections",
    )


# --- Microsoft 365 per Anmeldung einrichten ----------------------------------------------------------

@router.post(PAGE + "/m365/start", dependencies=[Depends(csrf_protect)])
async def m365_start(request: Request, user: User = ADMIN):
    # Fehler stehen in der Karte „Mit Microsoft einrichten“; die Seite springt dorthin, nicht nach oben
    try:
        await start_setup(request.app, user.id)
    except M365Error as exc:
        _failed(request.app, user.id, str(exc))
    except Exception as exc:
        log.warning("Gerätecode nicht erhalten", extra={"error_type": type(exc).__name__})
        _failed(request.app, user.id, "Microsoft ist nicht erreichbar.")
    return redirect(f"{PAGE}#m365einrichten")


def _failed(app, user_id: int, message: str) -> None:
    flow = SetupFlow(id="", user_id=user_id, renew=False)
    flow.fail(message)
    app.state.m365_flow = flow


@router.get(PAGE + "/m365/stand")
async def m365_state(request: Request, user: User = ADMIN):
    flow = getattr(request.app.state, "m365_flow", None)
    return JSONResponse(flow.as_dict() if flow is not None else {"state": "keiner"})


@router.post(PAGE + "/m365/abbrechen", dependencies=[Depends(csrf_protect)])
async def m365_cancel(request: Request, user: User = ADMIN):
    await cancel_setup(request.app)
    return redirect(f"{PAGE}#oidc", ok="Einrichtung abgebrochen.")


@router.post(PAGE + "/{area_key}", dependencies=[Depends(csrf_protect)])
async def save_settings(request: Request, area_key: str, user: User = ADMIN):
    area = _area(area_key)
    settings = request.app.state.settings
    try:
        values = read_form(area, await request.form(), settings)
        async with request.app.state.engine.begin() as conn:
            result = await save_area(conn, area, values, settings, request.app.state.box, user.id)
    except SettingsError as exc:
        return redirect(f"{PAGE}#{area.key}", error=str(exc))
    if not result.changed:
        return redirect(f"{PAGE}#{area.key}", ok="Nichts geändert.")
    settings = await reload_settings(request.app)
    if area.key == "m365dateien":
        async with request.app.state.engine.begin() as conn:
            await sync_m365_sources(conn, settings)
    if area.key == "organigramm" and settings.org_source:
        syncjobs.kick(request.app, org.JOB)  # Quelle und Ausnahmen wirken gleich, nicht erst mit dem nächsten Termin
    log.info("Einstellungen geändert", extra={"by": user.id, "bereich": area.key, "keys": result.changed})
    return redirect(f"{PAGE}#{area.key}", ok=f"{area.title}: gespeichert. Die Änderung gilt ab sofort.")


@router.post(PAGE + "/{area_key}/zuruecksetzen", dependencies=[Depends(csrf_protect)])
async def reset_settings(request: Request, area_key: str, user: User = ADMIN):
    area = _area(area_key)
    async with request.app.state.engine.begin() as conn:
        removed = await reset_area(conn, area, user.id)
    if not removed:
        return redirect(f"{PAGE}#{area.key}", ok="Hier gelten schon die Werte aus .env.")
    settings = await reload_settings(request.app)
    if area.key == "m365dateien":
        async with request.app.state.engine.begin() as conn:
            await sync_m365_sources(conn, settings)
    log.info("Einstellungen auf .env zurückgesetzt", extra={"by": user.id, "bereich": area.key, "keys": removed})
    return redirect(f"{PAGE}#{area.key}", ok=f"{area.title}: Es gelten wieder die Werte aus .env.")


@router.post(PAGE + "/{area_key}/test", dependencies=[Depends(csrf_protect)])
async def test_settings(request: Request, area_key: str, user: User = ADMIN):
    """Verbindung mit den eingegebenen, noch nicht gespeicherten Werten prüfen. Leere Kennwortfelder: gespeicherter Wert."""
    area = _area(area_key)
    settings = request.app.state.settings
    try:
        values = read_form(area, await request.form(), settings)
    except SettingsError as exc:
        return JSONResponse({"checks": [{"label": area.title, "ok": False, "message": str(exc)}]})
    checks = await check_area(area, candidate(settings, values), request.app.state.http)
    log.info("Verbindung getestet", extra={"by": user.id, "bereich": area.key, "ok": all(c.ok for c in checks)})
    return JSONResponse({"checks": [asdict(c) for c in checks]})
