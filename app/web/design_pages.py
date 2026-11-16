"""Verwaltung › Design: Farben, Schriften und die Felder der Startseite."""

import json
import logging

from fastapi import APIRouter, Depends, Request
from sqlalchemy import text

from app import design, intranet
from app.admin_settings import DESIGN_AREA, SettingsError, page_state, read_form, reload_settings, save_area
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.web.common import redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.design")
PAGE = "/verwaltung/design"
ADMIN = Depends(require("admin"))


@router.get(PAGE)
async def design_page(request: Request, user: User = ADMIN, session: Session = Depends(current_session)):
    settings = request.app.state.settings
    async with request.app.state.engine.connect() as conn:
        state = await page_state(conn, settings)
    return render(request, "design.html", {
        "state": state["values"], "fields": {f.key: f for f in DESIGN_AREA.fields},
        "accent": settings.design_accent or design.DEFAULT_ACCENT,
        "sidebar": settings.design_sidebar or design.DEFAULT_SIDEBAR,
        "layout": intranet.clean_layout(settings.start_layout), "zones": intranet.ZONES,
        "widgets": {key: {"label": label, "kind": kind} for key, (label, kind) in intranet.WIDGETS.items()},
    }, session=session, active="admin-design")


@router.post(PAGE, dependencies=[Depends(csrf_protect)])
async def save_design(request: Request, user: User = ADMIN):
    settings = request.app.state.settings
    form = await request.form()
    try:
        values = read_form(DESIGN_AREA, form, settings)
        for key, default in (("design_accent", design.DEFAULT_ACCENT), ("design_sidebar", design.DEFAULT_SIDEBAR)):
            values[key] = "" if values[key].lower() == default else values[key].lower()
        problem = design.problem(values["design_accent"], values["design_sidebar"])
        if problem:
            raise SettingsError(problem)
        layout = intranet.clean_layout(values["start_layout"])
        values["start_layout"] = "" if layout == intranet.DEFAULT_LAYOUT else json.dumps(layout)
        async with request.app.state.engine.begin() as conn:
            result = await save_area(conn, DESIGN_AREA, values, settings, request.app.state.box, user.id)
    except SettingsError as exc:
        return redirect(PAGE, error=str(exc))
    if not result.changed:
        return redirect(PAGE, ok="Nichts geändert.")
    await reload_settings(request.app)
    log.info("Design geändert", extra={"by": user.id, "keys": result.changed})
    return redirect(PAGE, ok="Gespeichert. Das Design gilt ab sofort für alle.")


@router.post(PAGE + "/zuruecksetzen", dependencies=[Depends(csrf_protect)])
async def reset_design(request: Request, user: User = ADMIN):
    async with request.app.state.engine.begin() as conn:
        removed = list((await conn.execute(text("DELETE FROM settings WHERE key = ANY(:k) RETURNING key"),
                                           {"k": DESIGN_AREA.keys})).scalars())
        if removed:
            await conn.execute(text("INSERT INTO settings_log (changed_by, area, keys) VALUES (:u, 'design', :k)"),
                               {"u": user.id, "k": removed})
    await reload_settings(request.app)
    log.info("Design zurückgesetzt", extra={"by": user.id})
    return redirect(PAGE, ok="Das Design entspricht wieder der Vorgabe.")
