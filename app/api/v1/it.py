"""IT-Infrastruktur: Systeme, Störungen und Wartungen, Ausfallzeiten. Gedacht auch für die Überwachung: Sie meldet
eine Störung, sobald ein System ausfällt, und trägt das Ende ein, wenn es wieder läuft."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import text

from app import it
from app.api.v1.common import PREFIX, Body, call_page, changed, day, items, on
from app.auth.deps import require
from app.auth.service import User
from app.web import it_pages as pages

router = APIRouter(prefix=f"{PREFIX}/it", tags=["IT-Infrastruktur"])
READER = Depends(require("it.view"))
MANAGER = Depends(require("it.manage"))
Kind = Literal["ausfall", "beeintraechtigung", "wartung"]
EVER = (datetime(1970, 1, 1, tzinfo=UTC), datetime(9999, 1, 1, tzinfo=UTC))
FROM, TO = Query("", alias="from"), Query("", alias="to")


class SystemIn(Body):
    name: str
    category: str = ""
    description: str = ""
    active: bool = True


class SystemChange(Body):
    name: str | None = None
    category: str | None = None
    description: str | None = None
    active: bool | None = None


class Notify(Body):
    """Wer eine Mitteilung bekommt: alle, eine Abteilung oder ein Standort."""
    kind: Literal["alle", "abteilung", "standort"]
    value: str = ""


class IncidentIn(Body):
    system_id: int | None = None
    system: str | None = None  # statt der Nummer der Name des Systems
    kind: Kind = "ausfall"
    title: str
    description: str = ""
    started_at: datetime | None = None  # ohne Angabe: jetzt
    ended_at: datetime | None = None
    notify: Notify | None = None


class IncidentChange(Body):
    system_id: int | None = None
    kind: Kind | None = None
    title: str | None = None
    description: str | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    notify: Notify | None = None


class Resolve(Body):
    notify: bool = False  # alle benachrichtigen


def _period(start: str, end: str) -> tuple[datetime, datetime, date, date]:
    """Zeitraum aus `from` und `to` (beide Tage zählen mit); ohne Angabe die letzten 30 Tage."""
    first, last = day(start, "from"), day(end, "to")
    today = date.today()
    last = last or today
    first = first or last - timedelta(days=29)
    if last < first:
        raise HTTPException(400, "`to` liegt vor `from`.")
    return (datetime.combine(first, time.min).astimezone(),
            datetime.combine(last + timedelta(days=1), time.min).astimezone(), first, last)


def _stats(s: it.SystemStats, descriptions: dict[int, str]) -> dict:
    return {"id": s.id, "name": s.name, "category": s.category, "description": descriptions.get(s.id, ""),
            "active": s.active, "state": s.state, "incidents": s.incidents, "downtime_seconds": round(s.downtime),
            "downtime": s.downtime_text, "maintenance_seconds": round(s.maintenance), "maintenance": s.maintenance_text,
            "availability_percent": None if s.availability is None else round(s.availability, 3)}


def _incident(row: dict) -> dict:
    return {key: row[key] for key in ("id", "system_id", "system", "kind", "title", "description", "started_at",
                                      "ended_at", "open", "planned", "duration")}


async def _overview(request: Request, start: str, end: str) -> dict:
    begin, until, first, last = _period(start, end)
    async with request.app.state.engine.connect() as conn:
        stats, total = await it.overview(conn, begin, until)
        descriptions = dict((await conn.execute(text("SELECT id, description FROM it_systems"))).all())
    return {"from": first, "to": last, "systems": [_stats(s, descriptions) for s in stats],
            "total": {"incidents": total["incidents"], "downtime_seconds": round(sum(s.downtime for s in stats)),
                      "downtime": total["downtime"], "maintenance_seconds": round(sum(s.maintenance for s in stats)),
                      "maintenance": total["maintenance"], "availability": total["availability"]}}


async def _system(request: Request, system_id: int) -> dict:
    found = next((s for s in (await _overview(request, "", ""))["systems"] if s["id"] == system_id), None)
    if found is None:
        raise HTTPException(404, "Dieses System gibt es nicht.")
    return found


async def _one_incident(request: Request, incident_id: int) -> dict:
    async with request.app.state.engine.connect() as conn:
        found = await it.incidents(conn, *EVER)
    row = next((i for i in found if i["id"] == incident_id), None)
    if row is None:
        raise HTTPException(404, "Diese Störung gibt es nicht.")
    return _incident(row)


def _notify(notify: Notify | None) -> dict:
    if notify is None:
        return {}
    return {"notify": notify.kind, "department": notify.value if notify.kind == "abteilung" else "",
            "location": notify.value if notify.kind == "standort" else ""}


def _stamp(value: datetime | None) -> str:
    return value.astimezone().isoformat() if value else ""


# --- Systeme ------------------------------------------------------------------------------------------

@router.get("/systems", summary="Systeme mit Stand und Kennzahlen")
async def list_systems(request: Request, start: str = FROM, end: str = TO, user: User = READER):
    """Je System der Stand jetzt und Störungen, Ausfallzeit und Verfügbarkeit im Zeitraum `from` bis `to`
    (JJJJ-MM-TT, ohne Angabe die letzten 30 Tage)."""
    return items((await _overview(request, start, end))["systems"])


@router.get("/systems/{system_id}", summary="Ein System lesen")
async def get_system(request: Request, system_id: int, user: User = READER):
    return await _system(request, system_id)


@router.post("/systems", status_code=201, summary="System anlegen")
async def create_system(request: Request, body: SystemIn, user: User = MANAGER):
    done = await call_page(pages.save_system, request, user, {**body.model_dump(), "active": on(body.active)})
    return await _system(request, done.number())


@router.patch("/systems/{system_id}", summary="System ändern")
@router.put("/systems/{system_id}", include_in_schema=False)
async def update_system(request: Request, system_id: int, body: SystemChange, user: User = MANAGER):
    current = await _system(request, system_id)
    values = {**{k: current[k] for k in ("name", "category", "description", "active")}, **changed(body)}
    await call_page(pages.save_system, request, user, {**values, "active": on(values["active"])}, system_id=system_id)
    return await _system(request, system_id)


@router.delete("/systems/{system_id}", status_code=204, summary="System mit seinen Störungen löschen")
async def delete_system(request: Request, system_id: int, user: User = MANAGER):
    await call_page(pages.delete_system, request, user, system_id=system_id)


# --- Störungen und Wartungen --------------------------------------------------------------------------

@router.get("/incidents", summary="Störungen und Wartungen")
async def list_incidents(request: Request, start: str = FROM, end: str = TO, system_id: int | None = None,
                         open: bool = False, user: User = READER):
    """Was den Zeitraum berührt, neueste zuerst. `open=true`: nur laufende und geplante."""
    begin, until, _first, _last = _period(start, end)
    if open:
        until = EVER[1]
    async with request.app.state.engine.connect() as conn:
        found = await it.incidents(conn, begin, until, system_id)
    return items([_incident(i) for i in found if not open or i["open"] or i["planned"]])


@router.get("/incidents/{incident_id}", summary="Eine Störung oder Wartung lesen")
async def get_incident(request: Request, incident_id: int, user: User = READER):
    return await _one_incident(request, incident_id)


@router.post("/incidents", status_code=201, summary="Störung oder Wartung eintragen")
async def create_incident(request: Request, body: IncidentIn, user: User = MANAGER):
    """Das System über `system_id` oder seinen Namen in `system`. Ohne `started_at` beginnt die Störung jetzt; ohne
    `ended_at` läuft sie, bis `…/resolve` sie beendet."""
    system_id = body.system_id
    if system_id is None and body.system:
        async with request.app.state.engine.connect() as conn:
            system_id = (await conn.execute(text("SELECT id FROM it_systems WHERE lower(name) = lower(:n)"),
                                            {"n": " ".join(body.system.split())})).scalar_one_or_none()
        if system_id is None:
            raise HTTPException(404, f"Ein System „{body.system}“ gibt es nicht.")
    done = await call_page(pages.save_incident, request, user, {
        "system_id": system_id or 0, "kind": body.kind, "title": body.title, "description": body.description,
        "started_at": _stamp(body.started_at or datetime.now().astimezone()), "ended_at": _stamp(body.ended_at),
        **_notify(body.notify)})
    return await _one_incident(request, done.number())


@router.patch("/incidents/{incident_id}", summary="Störung oder Wartung ändern")
@router.put("/incidents/{incident_id}", include_in_schema=False)
async def update_incident(request: Request, incident_id: int, body: IncidentChange, user: User = MANAGER):
    current = await _one_incident(request, incident_id)
    values = {**current, **changed(body, "notify")}
    await call_page(pages.save_incident, request, user, {
        "system_id": values["system_id"], "kind": values["kind"], "title": values["title"],
        "description": values["description"], "started_at": _stamp(values["started_at"]),
        "ended_at": _stamp(values["ended_at"]), **_notify(body.notify)}, incident_id=incident_id)
    return await _one_incident(request, incident_id)


@router.post("/incidents/{incident_id}/resolve", summary="Störung als behoben vermerken")
async def resolve_incident(request: Request, incident_id: int, body: Resolve | None = None, user: User = MANAGER):
    """Setzt das Ende auf jetzt. 400, wenn die Störung nicht (mehr) läuft."""
    await _one_incident(request, incident_id)
    await call_page(pages.resolve_incident, request, user, {"notify": on(body.notify if body else False)},
                    incident_id=incident_id)
    return await _one_incident(request, incident_id)


@router.delete("/incidents/{incident_id}", status_code=204, summary="Störung oder Wartung entfernen")
async def delete_incident(request: Request, incident_id: int, user: User = MANAGER):
    await call_page(pages.delete_incident, request, user, incident_id=incident_id)


# --- Auswertung ---------------------------------------------------------------------------------------

@router.get("/downtime", summary="Ausfallzeiten je System")
async def downtime(request: Request, start: str = FROM, end: str = TO, user: User = READER):
    """Ausfallzeit, Wartungszeit und Verfügbarkeit je System und in Summe für `from` bis `to` (ohne Angabe die
    letzten 30 Tage), dazu die Störungen und Wartungen des Zeitraums."""
    begin, until, _first, _last = _period(start, end)
    result = await _overview(request, start, end)
    async with request.app.state.engine.connect() as conn:
        result["incidents"] = [_incident(i) for i in await it.incidents(conn, begin, until)]
    return result


@router.get("/status", summary="Stand jetzt")
async def status(request: Request, user: User = READER):
    """Laufende Störungen und die nächsten Wartungen, wie die Karte auf der Startseite."""
    async with request.app.state.engine.connect() as conn:
        now = await it.current(conn)
    return {"ok": now["ok"], "running": [_incident(i) for i in now["running"]],
            "maintenance": [_incident(i) for i in now["maintenance"]]}
