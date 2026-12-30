"""Verwaltung › Anbindungen: Freigaben, Adresse der Anwendung, Anmeldung über das Verzeichnis, E-Mail und KI."""

import asyncio
import logging
from dataclasses import asdict
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from app import mailtemplates, org, owners, permgroups, permreq, phones, photos, syncjobs, teams, virus
from app.access import module_states
from app.admin_settings import (
    AREAS_BY_KEY,
    MODULE_AREA,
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
from app.connections import ANCHOR_TABS, CONNECTIONS, TABS, TABS_BY_KEY, connection_url
from app.m365 import M365Error, SetupFlow, cancel_setup, list_groups, secret_days_left, setup_problem, start_setup
from app.status import virus_status
from app.web.admin_pages import load_sources, new_share_dirs
from app.web.common import checks_response, redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.admin")
ADMIN = Depends(require("admin"))
PAGE = CONNECTIONS


def _area(key: str):
    area = AREAS_BY_KEY.get(key)
    if area is None:
        raise HTTPException(404, "Diesen Bereich gibt es nicht.")
    return area


async def _units(app) -> list[tuple[str, str]] | None:
    """Organisationseinheiten des Active Directory zum Ankreuzen; None: nicht angebunden oder nicht lesbar (dann
    steht auf der Seite ein Textfeld)."""
    if not app.state.ldap.enabled:
        return None
    try:
        return await asyncio.to_thread(permgroups.ldap_units, app.state.ldap) or None
    except Exception as exc:
        log.warning("Organisationseinheiten nicht lesbar", extra={"grund": str(exc)[:200]})
        return None


@router.get("/verwaltung/einstellungen")
async def old_settings_page():
    return RedirectResponse(PAGE, status_code=301)


@router.get(PAGE)
async def settings_page(request: Request, tab: str = "", user: User = ADMIN,
                        session: Session = Depends(current_session)):
    """Ein Reiter der Anbindungen; geladen wird nur, was er zeigt."""
    current = TABS_BY_KEY.get(tab) or TABS[0]
    if current.href:
        return RedirectResponse(current.href, status_code=303)
    settings = request.app.state.settings
    box = request.app.state.box
    context: dict = {}
    hidden: set[str] = set()  # Bereiche des Reiters, die gerade nicht gezeigt werden
    async with request.app.state.engine.connect() as conn:
        state = await page_state(conn, settings)
        if current.key == "quellen":
            sources = await load_sources(conn)
            context |= {"sources": sources, "new_shares": new_share_dirs(settings, sources)}
        elif current.key == "organigramm":
            org_state = await syncjobs.state(conn, org.JOB)
            counts = org_state.counts
            context["org_sync"] = {
                "state": org_state, "source": bool(settings.org_source),
                "next": org.next_due(settings, org_state, datetime.now(UTC)), "now": datetime.now(UTC),
                "changes": sum(counts.get(k, 0) for k in ("neu", "geaendert", "entfernt", "abteilungen_entfernt"))}
        elif current.key == "dateneigentuemer":
            owner_state = await syncjobs.state(conn, owners.JOB)
            context["owners_sync"] = {
                "state": owner_state, "on": settings.owners_m365, "now": datetime.now(UTC),
                "next": owners.next_due(settings, owner_state, datetime.now(UTC))}
        elif current.key == "berechtigungsgruppen":
            group_state = await syncjobs.state(conn, permgroups.JOB)
            context["permreq_sync"] = {
                "state": group_state, "on": bool(permgroups.areas(settings)), "now": datetime.now(UTC),
                "next": permgroups.next_due(settings, group_state, datetime.now(UTC))}
            if (await module_states(conn))[MODULE_AREA] == "aus":
                hidden = {MODULE_AREA}  # Angaben nur für das Modul: ohne das Modul nicht auf der Seite (C-302)
        elif current.key == "mitteilungen":
            context |= {"channels": await teams.channels(conn), "topics": teams.TOPICS,
                        "own_templates": len(await mailtemplates.stored_templates(conn))}
    if current.key == "anmeldung":
        flow = getattr(request.app.state, "m365_flow", None)
        context["m365"] = {
            "problem": setup_problem(settings, box), "configured": bool(settings.m365_app_object_id),
            "expires": settings.m365_secret_expires, "days_left": secret_days_left(settings),
            "flow": flow.as_dict() if flow is not None and (flow.active or flow.recently_failed) else None,
            "groups": await list_groups(request.app),
            "groups_problem": getattr(request.app.state, "m365_groups_problem", None)}
        context["redirect_uri"] = settings.app_base_url.rstrip("/") + CALLBACK_PATH if settings.app_base_url else ""
    if current.key == "berechtigungsgruppen":
        context["permreq_units"] = await _units(request.app)
        context["permreq_tree"] = permgroups.unit_tree(context["permreq_units"] or [])
        context["field_kinds"] = permreq.FIELD_KINDS
    if current.key == "allgemein" and settings.virus_scan:
        context["virus"] = await virus_status(settings)  # Version und Stand der Signaturen, oder warum es nicht geht
    values = state["values"]
    return render(
        request, "connections.html",
        {"tabs": TABS, "tab": current, "areas": [AREAS_BY_KEY[key] for key in current.areas if key not in hidden],
         "anchor_tabs": ANCHOR_TABS, "state": values, "box_enabled": box.enabled, "box_problem": box.problem,
         # in der Verwaltung geändert: je Bereich der letzte Zeitpunkt (dann gibt es „Werte aus .env“)
         "changed": {key: max((values[k]["updated_at"] for k in AREAS_BY_KEY[key].keys if values[k]["updated_at"]),
                              default=None) for key in current.areas},
         "status": {"oidc": request.app.state.oidc.configured, "ldap": request.app.state.ldap.enabled,
                    "kerberos": request.app.state.kerberos.enabled,
                    "email": request.app.state.mailer.enabled, "virenschutz": settings.virus_scan, "zweifaktor": settings.totp_required,
                    "konten": settings.account_import,
                    "dateneigentuemer": settings.owners_m365,
                    "berechtigungsgruppen": bool(permgroups.areas(settings))},
         **context},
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
    return redirect(connection_url("m365einrichten"))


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
    return redirect(connection_url("oidc"), ok="Einrichtung abgebrochen.")


@router.post(PAGE + "/{area_key}", dependencies=[Depends(csrf_protect)])
async def save_settings(request: Request, area_key: str, user: User = ADMIN):
    area = _area(area_key)
    settings = request.app.state.settings
    try:
        values = read_form(area, await request.form(), settings)
        if area.key == "virenschutz" and values.get("virus_scan") == "true" and not settings.virus_scan:
            # Einschalten nur, wenn ClamAV antwortet: Sonst wären ab sofort alle Uploads abgelehnt
            try:
                await virus.version(candidate(settings, values))
            except virus.ScanError as exc:
                raise SettingsError(
                    f"Nicht eingeschaltet: ClamAV ist {exc}. Läuft der Dienst clamav? In .env CLAMAV_REPLICAS=1 "
                    "setzen und „docker compose up -d“ ausführen; nach dem ersten Start lädt er einige Minuten "
                    "seine Signaturen.") from None
        async with request.app.state.engine.begin() as conn:
            result = await save_area(conn, area, values, settings, request.app.state.box, user.id)
    except SettingsError as exc:
        return redirect(connection_url(area.key), error=str(exc))
    if not result.changed:
        return redirect(connection_url(area.key), ok="Nichts geändert.")
    settings = await reload_settings(request.app)
    if area.key == "m365dateien":
        async with request.app.state.engine.begin() as conn:
            await sync_m365_sources(conn, settings)
    if area.key == "organigramm" and settings.org_source:
        syncjobs.kick(request.app, org.JOB)  # Quelle und Ausnahmen wirken gleich, nicht erst mit dem nächsten Termin
    if area.key == "dateneigentuemer" and settings.owners_m365:
        syncjobs.kick(request.app, owners.JOB)  # eingeschaltet: gleich abgleichen, nicht erst zur Uhrzeit
    if area.key == "berechtigungsgruppen" and permgroups.areas(settings):
        syncjobs.kick(request.app, permgroups.JOB)  # Bereiche und Organisationseinheiten wirken gleich
    if "directory_photos" in result.changed:
        if settings.directory_photos:  # eingeschaltet: Die Bilder kommen mit dem Abgleich, also gleich abgleichen
            if settings.org_source:
                syncjobs.kick(request.app, org.JOB)
            if settings.phone_m365 or settings.phone_ldap:
                syncjobs.kick(request.app, phones.JOB)
        else:  # ausgeschaltet: Die Bilder gehen sofort, nicht erst mit dem nächsten Abgleich
            async with request.app.state.engine.begin() as conn:
                await photos.clear(conn)
    log.info("Einstellungen geändert", extra={"by": user.id, "bereich": area.key, "keys": result.changed})
    return redirect(connection_url(area.key), ok=f"{area.title}: gespeichert. Die Änderung gilt ab sofort.")


@router.post(PAGE + "/{area_key}/zuruecksetzen", dependencies=[Depends(csrf_protect)])
async def reset_settings(request: Request, area_key: str, user: User = ADMIN):
    area = _area(area_key)
    async with request.app.state.engine.begin() as conn:
        removed = await reset_area(conn, area, user.id)
    if not removed:
        return redirect(connection_url(area.key), ok="Hier gelten schon die Werte aus .env.")
    settings = await reload_settings(request.app)
    if area.key == "m365dateien":
        async with request.app.state.engine.begin() as conn:
            await sync_m365_sources(conn, settings)
    log.info("Einstellungen auf .env zurückgesetzt", extra={"by": user.id, "bereich": area.key, "keys": removed})
    return redirect(connection_url(area.key), ok=f"{area.title}: Es gelten wieder die Werte aus .env.")


@router.post(PAGE + "/{area_key}/test", dependencies=[Depends(csrf_protect)])
async def test_settings(request: Request, area_key: str, user: User = ADMIN):
    """Verbindung mit den eingegebenen, noch nicht gespeicherten Werten prüfen. Leere Kennwortfelder: gespeicherter Wert."""
    area = _area(area_key)
    settings = request.app.state.settings
    try:
        values = read_form(area, await request.form(), settings)
    except SettingsError as exc:
        return checks_response(request, user, [{"label": area.title, "ok": False, "message": str(exc)}])
    checks = await check_area(area, candidate(settings, values), request.app.state.http, request.app.state.ldap)
    log.info("Verbindung getestet", extra={"by": user.id, "bereich": area.key, "ok": all(c.ok for c in checks)})
    return checks_response(request, user, [asdict(c) for c in checks])
