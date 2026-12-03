"""Verwaltung › Protokoll: sicherheitsrelevante Ereignisse ansehen, filtern und als CSV exportieren (C-31)."""

from datetime import date
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from sqlalchemy import text

from app import audit
from app.admin_settings import AUDIT_AREA, SettingsError, read_form, reload_settings, save_area
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.web.common import OptInt, redirect, render, user_language

router = APIRouter(include_in_schema=False)
ADMIN = Depends(require("admin"))
PAGE = "/verwaltung/protokoll"


def _filter(von: str, bis: str, person: str, ereignis: str) -> audit.Filter:
    return audit.Filter.parse(von, bis, person, ereignis)


@router.get(PAGE)
async def audit_page(request: Request, von: str = "", bis: str = "", person: str = "", ereignis: str = "",
                     vor: OptInt = None, user: User = ADMIN, session: Session = Depends(current_session)):
    f = _filter(von, bis, person, ereignis)
    async with request.app.state.engine.connect() as conn:
        rows = await audit.entries(conn, f, before=vor, limit=audit.PAGE_SIZE + 1)
        people = (await conn.execute(text(
            "SELECT id, COALESCE(NULLIF(display_name, ''), username) AS name FROM users "
            "WHERE id IN (SELECT DISTINCT user_id FROM audit_log WHERE user_id IS NOT NULL) ORDER BY lower(display_name)"
        ))).all()
    more = len(rows) > audit.PAGE_SIZE
    rows = rows[:audit.PAGE_SIZE]
    query = f.query()
    groups: dict[str, list[tuple[str, str]]] = {}
    for key, label in audit.EVENTS.items():
        groups.setdefault(key.split(".")[0], []).append((key, label))
    return render(request, "audit.html", {
        "rows": rows, "events": audit.EVENTS, "groups": groups, "people": people, "f": f, "describe": audit.describe,
        "more": f"{PAGE}?{urlencode({**query, 'vor': rows[-1].id})}" if more else "",
        "csv": f"{PAGE}.csv" + (f"?{urlencode(query)}" if query else ""), "filtered": bool(query) or vor is not None,
        "retention": request.app.state.settings.audit_retention_days,
    }, session=session, active="admin-audit")


@router.post(PAGE, dependencies=[Depends(csrf_protect)])
async def save_retention(request: Request, user: User = ADMIN):
    """Aufbewahrung speichern; gilt sofort statt AUDIT_RETENTION_DAYS (C-33)."""
    settings = request.app.state.settings
    try:
        values = read_form(AUDIT_AREA, await request.form(), settings)
        async with request.app.state.engine.begin() as conn:
            result = await save_area(conn, AUDIT_AREA, values, settings, request.app.state.box, user.id)
    except SettingsError as exc:
        return redirect(PAGE, error=str(exc))
    if not result.changed:
        return redirect(PAGE, ok="Nichts geändert.")
    await reload_settings(request.app)
    return redirect(PAGE, ok="Gespeichert. Ältere Einträge entfernt die nächste Optimierung der Wartung.")


@router.get(PAGE + ".csv")
async def audit_csv(request: Request, von: str = "", bis: str = "", person: str = "", ereignis: str = "",
                    user: User = ADMIN):
    async with request.app.state.engine.connect() as conn:
        body = await audit.as_csv(conn, _filter(von, bis, person, ereignis), user_language(request, user))
    return Response(body, media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="protokoll-{date.today().isoformat()}.csv"'})
