"""IT-Infrastruktur: Übersicht mit Ausfallzeiten, Systeme und Störungen pflegen, Benutzer benachrichtigen."""

import logging
from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import audience, it, itcheck, productindex, teams
from app.auth.deps import Forbidden, csrf_protect, current_session, require
from app.auth.service import Session, User
from app.digits import is_number
from app.web.common import OptInt, redirect, render, user_language

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.it")
PAGE = "/it-infrastruktur"
READER = Depends(require("it.view"))
ADMIN = Depends(require("it.manage"))
PRESETS = (("30", "30 Tage", 30), ("90", "90 Tage", 90), ("365", "12 Monate", 365))
NOTICE = "it_incident"  # Art der Mitteilung an die Benutzer
NOTIFY_KINDS = (("", "niemanden"), ("alle", "alle"), ("abteilung", "eine Abteilung"), ("standort", "einen Standort"))


def _day(value: str) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _moment(value: str, what: str) -> datetime | None:
    """Zeitpunkt aus dem Formular (Ortszeit des Servers)."""
    try:
        return datetime.fromisoformat(value).astimezone() if value else None
    except ValueError:
        raise ValueError(f"{what} ist kein gültiger Zeitpunkt.") from None


def _local(value: datetime | None) -> str:
    return value.astimezone().strftime("%Y-%m-%dT%H:%M") if value else ""


def _period(von: str, bis: str) -> tuple[date, date, datetime, datetime]:
    """Zeitraum aus dem Filter (Vorgabe: die letzten 30 Tage): erster und letzter Tag, Beginn und Ende."""
    today = date.today()
    first, last = _day(von), _day(bis)
    if first is None or last is None or last < first:
        first, last = today - timedelta(days=29), today
    return (first, last, datetime.combine(first, time.min).astimezone(),
            datetime.combine(last + timedelta(days=1), time.min).astimezone())


@router.get(PAGE)
async def it_page(request: Request, von: str = "", bis: str = "", system: OptInt = None, user: User = READER,
                  session: Session = Depends(current_session)):
    today = date.today()
    first, last, start, end = _period(von, bis)
    async with request.app.state.engine.connect() as conn:
        stats, total = await it.overview(conn, start, end)
        chosen = next((s for s in stats if s.id == system), None)
        history = await it.incidents(conn, start, end, chosen.id if chosen else None)
        now_state = await it.current(conn)
        reports = await itcheck.open_reports(conn) if user.can("it.manage") else []
    now = datetime.now().astimezone()
    line = it.timeline([chosen] if chosen else stats, history, start, end, now)
    curve = it.uptime([chosen] if chosen else stats, history, start, end, now)
    presets = [(label, (today - timedelta(days=days - 1)).isoformat(), today.isoformat()) for _key, label, days in PRESETS]
    presets.append((str(today.year), date(today.year, 1, 1).isoformat(), today.isoformat()))
    return render(request, "it.html", {
        "stats": stats, "total": total, "history": history, "chosen": chosen, "current": now_state, "timeline": line, "uptime": curve,
        "printed": now,
        "von": first.isoformat(), "bis": last.isoformat(), "presets": presets, "is_admin": user.can("it.manage"), "reports": reports,
        "can_report": request.app.state.settings.it_reports,
    }, session=session, active="it")


@router.get(PAGE + "/bericht.xlsx")
async def report(request: Request, von: str = "", bis: str = "", system: OptInt = None, user: User = READER):
    """Bericht mit den Filtern der Seite (Zeitraum, System) als Excel-Datei."""
    first, last, start, end = _period(von, bis)
    async with request.app.state.engine.connect() as conn:
        stats, total = await it.overview(conn, start, end)
        chosen = next((s for s in stats if s.id == system), None)
        if chosen:
            stats, total = [chosen], it.summary([chosen])
        history = await it.incidents(conn, start, end, chosen.id if chosen else None)
    body = it.report_xlsx(stats, total, history, first, last, chosen.name if chosen else None,
                          user_language(request, user))
    return Response(body, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={
        "Content-Disposition": f'attachment; filename="it-bericht-{first.isoformat()}-bis-{last.isoformat()}.xlsx"'})


# --- Systeme ------------------------------------------------------------------------------------------

@router.get(PAGE + "/system")
@router.get(PAGE + "/system/{system_id:int}")
async def system_form(request: Request, system_id: int | None = None, user: User = ADMIN,
                      session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        system = None
        if system_id is not None:
            system = (await conn.execute(text("SELECT * FROM it_systems WHERE id = :s"),
                                         {"s": system_id})).mappings().one_or_none()
            if system is None:
                raise HTTPException(404, "Dieses System gibt es nicht.")
        categories = (await conn.execute(text(
            "SELECT DISTINCT category FROM it_systems WHERE category <> '' ORDER BY 1"))).scalars().all()
    return render(request, "it_system.html", {"system": system, "categories": categories,
                                              "check_kinds": itcheck.KINDS}, session=session, active="it")


@router.post(PAGE + "/system/{system_id:int}/pruefen", dependencies=[Depends(csrf_protect)])
async def check_now(request: Request, system_id: int, user: User = ADMIN):
    """Die Prüfung dieses Systems sofort einmal ausführen und das Ergebnis zeigen (ändert den Stand nicht)."""
    async with request.app.state.engine.connect() as conn:
        system = (await conn.execute(text("SELECT check_kind, check_target FROM it_systems WHERE id = :s"),
                                     {"s": system_id})).one_or_none()
    if system is None or not system.check_kind:
        return redirect(f"{PAGE}/system/{system_id}", error="Für dieses System ist keine Prüfung eingerichtet.")
    error = await itcheck.probe(system.check_kind, system.check_target)
    if error:
        return redirect(f"{PAGE}/system/{system_id}", error=f"{system.check_target}: {error}.")
    return redirect(f"{PAGE}/system/{system_id}", ok=f"{system.check_target} antwortet.")


# --- Störung melden (alle Angemeldeten) ---------------------------------------------------------------

def reports_open(request: Request, session: Session = Depends(current_session)) -> None:
    """„Störung melden“ lässt sich abschalten (C-211): Dann gibt die IT Störungen nur bekannt. Meldungen, die schon
    da sind, bearbeitet sie weiter. Die Sitzung steht davor: Ohne Anmeldung geht es wie überall zur Anmeldung."""
    if not request.app.state.settings.it_reports:
        raise HTTPException(404, "Das Melden von Störungen ist ausgeschaltet.")


@router.get(PAGE + "/melden", dependencies=[Depends(reports_open)])
async def report_form(request: Request, user: User = Depends(require("leser")),
                      session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        systems = (await conn.execute(text("SELECT id, name FROM it_systems WHERE active ORDER BY lower(name)"))).mappings().all()
        own = (await conn.execute(text(
            "SELECT r.title, r.created_at, r.status, s.name AS system FROM it_reports r LEFT JOIN it_systems s "
            "ON s.id = r.system_id WHERE r.reporter_id = :u ORDER BY r.id DESC LIMIT 10"), {"u": user.id})).mappings().all()
    return render(request, "it_report.html", {"systems": systems, "own": own, "states": itcheck.REPORT_STATES},
                  session=session, active="it" if user.can("it.view") else "start")


@router.post(PAGE + "/melden", dependencies=[Depends(csrf_protect), Depends(reports_open)])
async def send_report(request: Request, system_id: str = Form(""), title: str = Form(""), description: str = Form(""),
                      user: User = Depends(require("leser"))):
    async with request.app.state.engine.begin() as conn:
        try:
            report_id = await itcheck.report(conn, user, int(system_id) if is_number(system_id) else None, title,
                                             description)
        except itcheck.CheckError as exc:
            return redirect(f"{PAGE}/melden", error=str(exc))
    log.info("Störung gemeldet", extra={"by": user.id, "report_id": report_id})
    return redirect(f"{PAGE}/melden", ok="Danke, die Meldung ist bei der IT.", new_id=report_id)


@router.post(PAGE + "/meldung/{report_id:int}", dependencies=[Depends(csrf_protect)])
async def handle_report(request: Request, report_id: int, aktion: str = Form(""), user: User = ADMIN):
    """Meldung als Störung übernehmen (legt einen Ausfall ab dem Zeitpunkt der Meldung an) oder ohne Störung
    schließen."""
    async with request.app.state.engine.begin() as conn:
        row = (await conn.execute(text("SELECT system_id, title, description, created_at FROM it_reports "
                                       "WHERE id = :r AND status = 'neu'"), {"r": report_id})).one_or_none()
        if row is None:
            return redirect(PAGE, error="Diese Meldung ist schon bearbeitet.")
        incident = None
        if aktion == "uebernehmen":
            if row.system_id is None:
                return redirect(PAGE + "#meldungen", error="Die Meldung nennt kein System. Bitte die Störung von Hand "
                                                           "eintragen und die Meldung danach schließen.")
            incident = (await conn.execute(text(
                "INSERT INTO it_incidents (system_id, kind, title, description, started_at, created_by) VALUES "
                "(:s, 'ausfall', :t, :d, :at, :u) RETURNING id"),
                {"s": row.system_id, "t": row.title, "d": row.description, "at": row.created_at, "u": user.id})).scalar_one()
        await itcheck.close_report(conn, report_id, user, incident)
    if incident:
        productindex.kick(request.app)  # Suche und KI kennen die Änderung gleich
        return redirect(f"{PAGE}/stoerung/{incident}", ok="Als Störung übernommen. Art, Beginn und Text lassen sich hier anpassen.")
    return redirect(PAGE, ok="Meldung geschlossen.")


@router.post(PAGE + "/system", dependencies=[Depends(csrf_protect)])
@router.post(PAGE + "/system/{system_id:int}", dependencies=[Depends(csrf_protect)])
async def save_system(request: Request, system_id: int | None = None, name: str = Form(""), category: str = Form(""),
                      description: str = Form(""), active: str = Form(""), check_kind: str = Form(""),
                      check_target: str = Form(""), user: User = ADMIN):
    back = f"{PAGE}/system" + (f"/{system_id}" if system_id is not None else "")
    values = {"n": " ".join(name.split())[:80], "c": " ".join(category.split())[:60], "d": description.strip()[:500],
              "a": active == "on" or system_id is None}
    if not values["n"]:
        return redirect(back, error="Bitte einen Namen angeben.")
    try:
        values["ck"], values["ct"] = itcheck.clean_target(check_kind, check_target)
    except itcheck.CheckError as exc:
        return redirect(back, error=str(exc))
    try:
        async with request.app.state.engine.begin() as conn:
            if system_id is None:
                system_id = (await conn.execute(text(
                    "INSERT INTO it_systems (name, category, description, active, check_kind, check_target) "
                    "VALUES (:n, :c, :d, :a, :ck, :ct) RETURNING id"),
                    values)).scalar_one()
            elif not (await conn.execute(text(
                    "UPDATE it_systems SET name = :n, category = :c, description = :d, active = :a, check_kind = :ck, "
                    "check_failures = CASE WHEN check_target = :ct THEN check_failures ELSE 0 END, check_target = :ct "
                    "WHERE id = :s"),
                    {**values, "s": system_id})).rowcount:
                raise HTTPException(404, "Dieses System gibt es nicht.")
    except IntegrityError:
        return redirect(back, error="Ein System mit diesem Namen gibt es schon.")
    log.info("IT-System gespeichert", extra={"by": user.id, "system_id": system_id})
    productindex.kick(request.app)  # Suche und KI kennen die Änderung gleich
    return redirect(PAGE, ok="System gespeichert.", new_id=system_id)


@router.post(PAGE + "/system/{system_id:int}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_system(request: Request, system_id: int, user: User = ADMIN):
    async with request.app.state.engine.begin() as conn:
        gone = (await conn.execute(text("DELETE FROM it_systems WHERE id = :s"), {"s": system_id})).rowcount
    if not gone:
        raise HTTPException(404, "Dieses System gibt es nicht.")
    log.info("IT-System gelöscht", extra={"by": user.id, "system_id": system_id})
    productindex.kick(request.app)  # Suche und KI kennen die Änderung gleich
    return redirect(PAGE, ok="System mit seinen Störungen gelöscht.")


# --- Störungen und Wartungen --------------------------------------------------------------------------

def view_link(incident_id: int) -> str:
    """Wohin eine Mitteilung zu einer Störung führt: zur Ansicht, die auch ohne das Recht „it.view“ offen ist."""
    return f"{PAGE}/stoerung/{incident_id}/ansehen"


async def _message(conn, incident_id: int, resolved: bool) -> tuple[str, str, str, dict[str, str]]:
    """Titel und Text einer Meldung zu einer Störung oder ihrem Ende; dazu für die E-Mail-Vorlage (C-100) das
    Ereignis und die Werte seiner Platzhalter."""
    row = (await conn.execute(text(
        "SELECT i.kind, i.title, i.description, i.started_at, i.ended_at, s.name, s.category FROM it_incidents i "
        "JOIN it_systems s ON s.id = i.system_id WHERE i.id = :i"), {"i": incident_id})).one()
    head = "Behoben" if resolved else it.KIND_LABELS[row.kind]
    start = f"{row.started_at.astimezone():%d.%m.%Y %H:%M}"
    end = f"{row.ended_at.astimezone():%d.%m.%Y %H:%M}" if row.ended_at else ""
    when = f"Beginn {start}" + (f", Ende {end}" if end else "")
    if resolved:
        template = "it_wartung_beendet" if row.kind == "wartung" else "it_behoben"
    else:
        template = f"it_{row.kind}"
    data = {"system": row.name, "kategorie": row.category, "art": it.KIND_LABELS[row.kind], "titel": row.title,
            "beschreibung": row.description, "beginn": start, "ende": end,
            "dauer": it.duration_text((row.ended_at - row.started_at).total_seconds()) if row.ended_at else ""}
    return f"{head}: {row.name} – {row.title}", f"{when}. {row.description}".strip(), template, data


async def _announce(conn, incident_id: int, notify: str, department: str, location: str, user: User, *,
                    resolved: bool = False) -> int:
    """Benutzer über eine Störung oder ihr Ende benachrichtigen (Mitteilung; mit Versand auch E-Mail)."""
    value = {"abteilung": department, "standort": location}.get(notify, "").strip()
    if notify not in ("alle", "abteilung", "standort") or (notify != "alle" and not value):
        return 0
    title, body, template, data = await _message(conn, incident_id, resolved)
    return await audience.notify(conn, [(notify, value)], NOTICE, title, body, view_link(incident_id), skip=user.id,
                                 template=template, data=data)


async def _to_teams(conn, incident_id: int, resolved: bool = False) -> int:
    """Neue Störung oder Wartung und ihr Ende in die Teams-Kanäle mit Thema „it“ (C-32)."""
    title, body, _template, _data = await _message(conn, incident_id, resolved)
    return await teams.post(conn, "it", title, body, view_link(incident_id))


@router.get(PAGE + "/stoerung/{incident_id:int}/ansehen")
async def incident_view(request: Request, incident_id: int, user: User = Depends(require("leser")),
                        session: Session = Depends(current_session)):
    """Eine Störung oder Wartung zum Lesen. Offen für alle mit dem Recht „it.view“ und für jede Person, die dazu
    eine Mitteilung bekommen hat: Sie kennt den Inhalt schon und sieht hier, ob die Störung noch läuft."""
    async with request.app.state.engine.connect() as conn:
        if not user.can("it.view") and not (await conn.execute(text(
                "SELECT 1 FROM notifications WHERE user_id = :u AND kind = :k AND link = :l LIMIT 1"),
                {"u": user.id, "k": NOTICE, "l": view_link(incident_id)})).first():
            raise Forbidden
        incident = (await conn.execute(text(
            "SELECT i.id, i.kind, i.title, i.description, i.started_at, i.ended_at, s.name AS system "
            "FROM it_incidents i JOIN it_systems s ON s.id = i.system_id WHERE i.id = :i"),
            {"i": incident_id})).mappings().one_or_none()
    if incident is None:
        raise HTTPException(404, "Diese Störung gibt es nicht mehr.")
    now = datetime.now().astimezone()
    return render(request, "it_notice.html", {
        "incident": incident, "kind_label": it.KIND_LABELS[incident["kind"]],
        "planned": incident["started_at"] > now, "can_view": user.can("it.view"), "can_edit": user.can("it.manage"),
    }, session=session, active="it" if user.can("it.view") else "notifications")


@router.get(PAGE + "/stoerung")
@router.get(PAGE + "/stoerung/{incident_id:int}")
async def incident_form(request: Request, incident_id: int | None = None, system: OptInt = None,
                        user: User = ADMIN, session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        incident = None
        if incident_id is not None:
            incident = (await conn.execute(text("SELECT * FROM it_incidents WHERE id = :i"),
                                           {"i": incident_id})).mappings().one_or_none()
            if incident is None:
                raise HTTPException(404, "Diese Störung gibt es nicht.")
        systems = (await conn.execute(text(
            "SELECT id, name FROM it_systems WHERE active OR id = :s ORDER BY lower(name)"),
            {"s": incident["system_id"] if incident else 0})).mappings().all()
        choices = await audience.choices(conn)
    return render(request, "it_incident.html", {
        "incident": incident, "systems": systems, "kinds": it.KINDS, "notify_kinds": NOTIFY_KINDS,
        "system_id": incident["system_id"] if incident else system,
        "started": _local(incident["started_at"] if incident else datetime.now()),
        "ended": _local(incident["ended_at"]) if incident else "",
        "departments": choices["abteilung"], "locations": choices["standort"],
    }, session=session, active="it")


@router.post(PAGE + "/stoerung", dependencies=[Depends(csrf_protect)])
@router.post(PAGE + "/stoerung/{incident_id:int}", dependencies=[Depends(csrf_protect)])
async def save_incident(request: Request, incident_id: int | None = None, system_id: int = Form(0),
                        kind: str = Form("ausfall"), title: str = Form(""), description: str = Form(""),
                        started_at: str = Form(""), ended_at: str = Form(""), notify: str = Form(""),
                        department: str = Form(""), location: str = Form(""), user: User = ADMIN):
    back = f"{PAGE}/stoerung" + (f"/{incident_id}" if incident_id is not None else "")
    try:
        start, end = _moment(started_at, "Der Beginn"), _moment(ended_at, "Das Ende")
        if kind not in it.KIND_LABELS or not title.strip() or start is None:
            raise ValueError("Bitte Art, Titel und Beginn angeben.")
        if end is not None and end < start:
            raise ValueError("Das Ende liegt vor dem Beginn.")
        if kind != "wartung" and start > datetime.now().astimezone() + timedelta(minutes=5):
            raise ValueError("Eine Störung kann nicht in der Zukunft beginnen; geplante Arbeiten sind eine Wartung.")
    except ValueError as exc:
        return redirect(back, error=str(exc))
    values = {"s": system_id, "k": kind, "t": " ".join(title.split())[:200], "d": description.strip()[:2000],
              "a": start, "e": end}
    async with request.app.state.engine.begin() as conn:
        if not (await conn.execute(text("SELECT 1 FROM it_systems WHERE id = :s"), {"s": system_id})).first():
            return redirect(back, error="Bitte ein System wählen.")
        posted = 0
        if incident_id is None:
            incident_id = (await conn.execute(text(
                "INSERT INTO it_incidents (system_id, kind, title, description, started_at, ended_at, created_by) "
                "VALUES (:s, :k, :t, :d, :a, :e, :u) RETURNING id"), {**values, "u": user.id})).scalar_one()
            posted = await _to_teams(conn, incident_id)
        elif not (await conn.execute(text(
                "UPDATE it_incidents SET system_id = :s, kind = :k, title = :t, description = :d, started_at = :a, "
                "ended_at = :e WHERE id = :i"), {**values, "i": incident_id})).rowcount:
            raise HTTPException(404, "Diese Störung gibt es nicht.")
        sent = await _announce(conn, incident_id, notify, department, location, user)
    if posted:
        teams.kick(request.app)
    log.info("Störung gespeichert", extra={"by": user.id, "incident_id": incident_id, "benachrichtigt": sent})
    productindex.kick(request.app)  # Suche und KI kennen die Änderung gleich
    return redirect(PAGE, ok="Gespeichert." + (f" {sent} {'Person' if sent == 1 else 'Personen'} benachrichtigt." if sent else ""),
                    new_id=incident_id)


@router.post(PAGE + "/stoerung/{incident_id:int}/behoben", dependencies=[Depends(csrf_protect)])
async def resolve_incident(request: Request, incident_id: int, notify: str = Form(""), user: User = ADMIN):
    async with request.app.state.engine.begin() as conn:
        done = (await conn.execute(text(
            "UPDATE it_incidents SET ended_at = now() WHERE id = :i AND ended_at IS NULL AND started_at <= now()"),
            {"i": incident_id})).rowcount
        if not done:
            return redirect(PAGE, error="Diese Störung läuft nicht mehr.")
        sent = await _announce(conn, incident_id, "alle" if notify == "on" else "", "", "", user, resolved=True)
        posted = await _to_teams(conn, incident_id, resolved=True)
    if posted:
        teams.kick(request.app)
    log.info("Störung behoben", extra={"by": user.id, "incident_id": incident_id, "benachrichtigt": sent})
    productindex.kick(request.app)  # Suche und KI kennen die Änderung gleich
    return redirect(PAGE, ok="Als behoben vermerkt." + (f" {sent} {'Person' if sent == 1 else 'Personen'} benachrichtigt." if sent else ""))


@router.post(PAGE + "/stoerung/{incident_id:int}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_incident(request: Request, incident_id: int, user: User = ADMIN):
    async with request.app.state.engine.begin() as conn:
        gone = (await conn.execute(text("DELETE FROM it_incidents WHERE id = :i"), {"i": incident_id})).rowcount
    if not gone:
        raise HTTPException(404, "Diese Störung gibt es nicht.")
    log.info("Störung gelöscht", extra={"by": user.id, "incident_id": incident_id})
    productindex.kick(request.app)  # Suche und KI kennen die Änderung gleich
    return redirect(PAGE, ok="Eintrag gelöscht.")
