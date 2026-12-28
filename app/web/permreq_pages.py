"""Berechtigungsanträge: Antrag stellen, entscheiden (C-149); Gruppen-Übersicht und Abgleich in der Verwaltung
(C-148)."""

import csv
import io
import logging
import re
from datetime import date, datetime
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import Response

from app import permgroups, permreq, syncjobs
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.connections import connection_url
from app.csvsafe import cell
from app.digits import is_number
from app.permreq import PAGE
from app.web.common import IntOrZero, redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.permreq")
READER = Depends(require("leser"))
CREATOR = Depends(require("permreq.create"))
MANAGER = Depends(require("permreq.manage"))
VIEWS = (("meine", "Meine Anträge"), ("entscheiden", "Zu entscheiden"))
ALL = ("alle", "Alle Anträge")  # nur mit dem Recht zum Verwalten
GROUPS_PAGE = "/verwaltung/berechtigungsgruppen"
CONNECTION = connection_url("berechtigungsantraege")
ADMIN = Depends(require("admin"))
# Ansichten der Liste „Gruppen ansehen“. Die erste ist die Vorgabe: was im Antrag unter „Einzelne Rechte“ zur Wahl steht.
GROUP_VIEWS = (("", "Beantragbar"), ("alle", "Alle"), ("auswahl", "Nicht zur Auswahl"), ("begleit", "Wird mit beantragt"),
               ("nie", "Nie beantragbar"), ("offen", "Ohne Eigentümer"), ("konto", "Eigentümer ohne Konto"),
               ("ort", "Ohne Ort"))
GROUP_FILTERS = {
    "": lambda g: not (g["barred"] or g["hidden"] or g["companion"]),
    "alle": lambda g: True,
    "auswahl": lambda g: g["hidden"] and not g["barred"] and not g["companion"],
    "begleit": lambda g: g["companion"] and not g["barred"],
    "nie": lambda g: g["barred"],
    "offen": lambda g: not g["owner_email"] and not g["companion"],  # Begleitgruppen folgen ihrer Gruppe
    "konto": lambda g: bool(g["owner_email"]) and not g["has_account"],
    "ort": lambda g: g["area"] == "ad" and not g["place_id"],  # nur mit dem Schalter „Dateneigentümer“
}
ALWAYS = ("", "alle")  # stehen auch mit 0 Gruppen da


# --- Verwaltung: gelesene Gruppen und wer über sie entscheidet ------------------------------------------

@router.get(GROUPS_PAGE)
async def groups_page(request: Request, art: str = "", bereich: str = "", q: str = "", user: User = ADMIN,
                      session: Session = Depends(current_session)):
    settings = request.app.state.settings
    async with request.app.state.engine.connect() as conn:
        groups = await permgroups.catalog(conn, settings)
        state = await permgroups.sync_state(conn)
    total = len(groups)
    by_module = settings.permreq_owner_source == "modul"
    # Bereich und Suche grenzen ein, worauf die Ansichten zählen
    present = [a for a in permgroups.AREA_LABELS if any(g["area"] == a for g in groups)]
    if bereich not in present or len(present) < 2:
        bereich = ""
    words = q.lower().split()
    if bereich:
        groups = [g for g in groups if g["area"] == bereich]
    if words:
        def text_of(g: dict) -> str:
            return " ".join((g["name"], g["display"], g["description"] or "", g["place"] if by_module else g["path"] or "",
                             g["owner_name"] or "", g["owner_email"] or "")).lower()

        def hit(g: dict) -> bool:
            haystack = text_of(g)
            return all(word in haystack for word in words)

        groups = [g for g in groups if hit(g)]
    chips = [(key, label, n) for key, label in GROUP_VIEWS
             if (key != "ort" or by_module) and ((n := sum(map(GROUP_FILTERS[key], groups))) or key in ALWAYS)]
    if art not in {key for key, _label, _n in chips}:
        art = ""

    def link(view: str, area: str, query: str) -> str:
        args = {key: value for key, value in (("art", view), ("bereich", area), ("q", query)) if value}
        return GROUPS_PAGE + ("?" + urlencode(args) if args else "")

    return render(request, "permreq_groups.html", {
        "groups": [g for g in groups if GROUP_FILTERS[art](g)], "total": total, "chips": chips, "art": art,
        "q": " ".join(q.split()), "bereich": bereich, "link": link,
        "area_chips": [("", "Beide Bereiche")] + [(a, permgroups.AREA_LABELS[a]) for a in present] if len(present) > 1 else [],
        "state": state, "areas": permgroups.areas(settings), "area_labels": permgroups.AREA_LABELS,
        "by_module": by_module, "connection": CONNECTION,
        "running": syncjobs.running(request.app, permgroups.JOB),
    }, session=session, active="admin-connections")


@router.post(GROUPS_PAGE + "/abgleich", dependencies=[Depends(csrf_protect)])
async def sync_groups(request: Request, user: User = ADMIN):
    """Sofort abgleichen; läuft gerade ein Abgleich, dessen Ende abwarten statt einen zweiten zu starten."""
    back = GROUPS_PAGE if (await request.form()).get("zurueck") == "liste" else CONNECTION
    if not permgroups.areas(request.app.state.settings):
        return redirect(back, error="Für Berechtigungsanträge ist kein Bereich eingeschaltet.")
    done = await syncjobs.run(request.app, permgroups.JOB)
    if done.status != "ok":
        return redirect(back, error=f"Abgleich fehlgeschlagen: {done.error}")
    counts = done.counts
    return redirect(back, ok=f"Abgeglichen: {counts['ad'] + counts['m365']} Gruppen, {counts['personen']} Personen, "
                             f"{counts['ohne']} Gruppen ohne Eigentümer.")


# --- Anträge: Übersicht -----------------------------------------------------------------------------------

@router.get(PAGE)
async def request_page(request: Request, ansicht: str = "", stand: str = "offen", q: str = "", user: User = READER,
                       session: Session = Depends(current_session)):
    settings = request.app.state.settings
    manager = user.can("permreq.manage")
    views = (*VIEWS, ALL) if manager else VIEWS
    state = "" if stand == "alle" else stand if stand in dict(permreq.VIEWS_ALL) else "offen"
    async with request.app.state.engine.connect() as conn:
        waiting = await permreq.listing(conn, user, "entscheiden")
        view = ansicht if ansicht in dict(views) else ("entscheiden" if waiting and not ansicht else "meine")
        if view == "alle":
            rows = await permreq.everything(conn, state, q)
        else:
            rows = waiting if view == "entscheiden" else await permreq.listing(conn, user, view)
    return render(request, "permreq.html", {
        "rows": rows, "view": view, "views": views, "waiting": len(waiting), "areas": permgroups.areas(settings),
        "area_labels": permgroups.AREA_LABELS, "states": dict(permreq.REQUEST_STATES),
        "item_states": permreq.ITEM_STATES, "may_create": user.can("permreq.create"), "manager": manager,
        "state": state, "state_views": permreq.VIEWS_ALL, "q": q.strip(),
    }, session=session, active="permreq", fresh=True)


@router.get(PAGE + "/export.csv")
async def export_requests(request: Request, user: User = MANAGER):
    async with request.app.state.engine.connect() as conn:
        rows = await permreq.export_rows(conn)
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    writer.writerow(permreq.CSV_HEAD)
    for row in rows:
        writer.writerow([cell(value) for value in row])
    return Response("\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="berechtigungsantraege.csv"'})


@router.get(PAGE + "/auswertung")
async def report_page(request: Request, jahr: IntOrZero = 0, user: User = MANAGER,
                      session: Session = Depends(current_session)):
    """Auswertung eines Jahres (C-252): Kennzahlen, Diagramme und Tabellen; „Drucken / PDF“ macht daraus den
    Jahresbericht."""
    async with request.app.state.engine.connect() as conn:
        years = await permreq.report_years(conn, date.today())
        year = jahr if jahr in years else years[0]
        report = await permreq.report(conn, year)
    return render(request, "permreq_report.html", {"r": report, "years": years, "year": year,
                                                    "printed": datetime.now().astimezone()},
                  session=session, active="permreq", fresh=True)


# --- Antrag stellen ---------------------------------------------------------------------------------------

def _pick(people: list[dict], person_id: int, name: str) -> dict | None:
    """Die gewählte Person: über ihre Nummer aus der Vorschlagsliste, sonst über den Namen, wenn er eindeutig ist."""
    if person_id:
        return next((p for p in people if p["id"] == person_id), None)
    wanted = " ".join(name.split()).lower()
    hits = [p for p in people if p["name"].lower() == wanted] if wanted else []
    return hits[0] if len(hits) == 1 else None


def _sections(groups: list[dict]) -> list[tuple[str, list[dict]]]:
    found: dict[str, list[dict]] = {}
    for group in groups:
        found.setdefault(group["section"], []).append(group)
    return list(found.items())


def _natural(name: str) -> list:
    """Sortierschlüssel, der Zahlen als Zahlen nimmt: 2 vor 10."""
    return [(0, int(part), "") if is_number(part) else (1, 0, part) for part in re.split(r"(\d+)", name.lower()) if part]


def _tree(groups: list[dict], settings) -> dict:
    """Gruppen aus dem Active Directory als Baum ihrer Organisationseinheiten: name, count (alle Gruppen darunter),
    groups (unmittelbar darin) und children."""
    base_list = permgroups.bases(settings)
    root = {"name": "", "count": 0, "groups": [], "nodes": {}}
    for group in groups:
        node = root
        node["count"] += 1
        for name in permgroups.units_below(group["dn"], base_list):
            node = node["nodes"].setdefault(name.lower(), {"name": name, "count": 0, "groups": [], "nodes": {}})
            node["count"] += 1
        node["groups"].append(group)

    def done(node: dict) -> dict:
        return {"name": node["name"], "count": node["count"],
                "groups": sorted(node["groups"], key=lambda g: (_natural(g["display"]), g["id"])),
                "children": [done(child) for child in sorted(node["nodes"].values(), key=lambda n: _natural(n["name"]))]}

    return done(root)


def _new_keys(fields: list[dict]) -> tuple[str, ...]:
    """Namen der Formularfelder zu einem neuen Benutzer: Vorname, Nachname und die eingestellten Angaben."""
    return ("vorname", "nachname", *(field["key"] for field in fields))


def _new_person(values, fields: list[dict]) -> dict:
    """Die neue Person aus den Feldern des Formulars; PermReqError, wenn etwas Verlangtes fehlt."""
    return permreq.new_person(str(values.get("vorname", "")), str(values.get("nachname", "")), fields, values)


@router.get(PAGE + "/neu")
async def new_page(request: Request, bereich: str = "", person: IntOrZero = 0, name: str = "", art: str = "einzeln",
                   wie: IntOrZero = 0, wie_name: str = "", neu: str = "", user: User = CREATOR,
                   session: Session = Depends(current_session)):
    """Erst die Person (und bei „Wie eine andere Person“ die Vorlage), dann stehen die Gruppen zur Wahl, die sie
    noch nicht hat. Die Mitgliedschaften kommen frisch aus dem Verzeichnis. neu=1: Die Person hat noch kein Konto
    (Vorname, Nachname und die eingestellten Angaben); ihr fehlt jede Gruppe, die Liste steht also auch ohne Namen
    da (C-164). Verlangtes wird erst mit dem Antrag geprüft."""
    app, settings = request.app, request.app.state.settings
    areas = permgroups.areas(settings)
    area = bereich if bereich in areas else (areas[0] if areas else "")
    kind = art if art in dict(permreq.KINDS) else "einzeln"
    fields = permreq.new_fields(settings)
    context = {"areas": areas, "area": area, "area_labels": permgroups.AREA_LABELS, "kinds": permreq.KINDS,
               "kind": kind, "people": [], "recipient": None, "template": None, "sections": None, "tree": None, "held": 0,
               "problem": "", "name": name, "wie_name": wie_name, "max_groups": permreq.MAX_GROUPS,
               "new": neu == "1", "fields": fields,
               "entered": {key: request.query_params.get(key, "")[:permreq.FIELD_VALUE] for key in _new_keys(fields)}}
    if not area:
        return render(request, "permreq_new.html", context, session=session, active="permreq")
    async with app.state.engine.connect() as conn:
        people = await permgroups.people(conn, settings, area)
        mine = await permreq.addresses_of(conn, user.id)
    problem = ""
    if context["new"]:
        entered = context["entered"]
        recipient = {"id": 0, "name": " ".join(f"{entered['vorname']} {entered['nachname']}".split())}
    else:
        recipient = _pick(people, person, name)
        if recipient is None and not person and not name.strip():  # Vorgabe: für sich selbst
            recipient = next((p for p in people if {p["email"].lower(), p["login"].lower()} & mine), None)
        if recipient is None and (person or name.strip()):
            problem = "Bitte die Person aus der Liste wählen."
    template = _pick(people, wie, wie_name) if kind == "wie" else None
    context.update(people=people, recipient=recipient, template=template)
    if recipient is None:
        context["problem"] = problem
    elif kind == "wie" and template is None:
        context["problem"] = "Bitte aus der Liste wählen, wessen Rechte die Person bekommen soll." \
            if wie or wie_name.strip() else ""
    elif kind == "wie" and template["id"] == recipient["id"]:
        context["problem"] = "Das ist dieselbe Person."
    else:
        try:
            held = set() if context["new"] else await permgroups.memberships(app, area, recipient, nested=True)
            theirs = await permgroups.memberships(app, area, template, nested=False) if template else None
        except permgroups.PermGroupError as exc:
            context["problem"] = str(exc)
        else:
            async with app.state.engine.connect() as conn:
                offered = await permreq.offer(conn, settings, area, held, theirs)
            # Active Directory: Baum nach Organisationseinheiten; Microsoft 365: Abschnitte
            context.update(sections=_sections(offered["groups"]) if area != "ad" else [],
                           tree=_tree(offered["groups"], settings) if area == "ad" else None,
                           held=offered["held"], total=len(offered["groups"]))
    return render(request, "permreq_new.html", context, session=session, active="permreq", fresh=True)


@router.post(PAGE + "/neu", dependencies=[Depends(csrf_protect)])
async def create_request(request: Request, user: User = CREATOR):
    app, settings = request.app, request.app.state.settings
    form = await request.form()
    area, kind = str(form.get("bereich", "")), str(form.get("art", "einzeln"))
    person, wie = str(form.get("person", "")), str(form.get("wie", ""))
    new = str(form.get("neu", "")) == "1"
    fields = permreq.new_fields(settings)
    back = f"{PAGE}/neu?" + urlencode({"bereich": area, "art": kind, "wie": wie, **(
        {"neu": "1", **{key: str(form.get(key, ""))[:permreq.FIELD_VALUE] for key in _new_keys(fields)}} if new
        else {"person": person})})
    if area not in permgroups.areas(settings) or kind not in dict(permreq.KINDS) or not (new or is_number(person)):
        return redirect(f"{PAGE}/neu", error="Bitte die Person aus der Liste wählen.")
    async with app.state.engine.connect() as conn:
        recipient = None if new else await permgroups.person(conn, settings, area, int(person))
        template = await permgroups.person(conn, settings, area, int(wie)) if kind == "wie" and is_number(wie) else None
    if new:
        try:
            recipient = _new_person(form, fields)
        except permreq.PermReqError as exc:
            return redirect(back, error=str(exc))
    if recipient is None or (kind == "wie" and (template is None or template["id"] == recipient["id"])):
        return redirect(f"{PAGE}/neu", error="Bitte die Person aus der Liste wählen.")
    chosen = [int(v) for v in form.getlist("gruppe") if is_number(str(v))]
    try:  # noch einmal frisch: Zwischen Öffnen und Absenden kann sich die Mitgliedschaft geändert haben
        held = set() if new else await permgroups.memberships(app, area, recipient, nested=True)
        theirs = await permgroups.memberships(app, area, template, nested=False) if template else None
        async with app.state.engine.begin() as conn:
            request_id = await permreq.create(conn, settings, user, area, recipient, kind, template, chosen,
                                              str(form.get("reason", "")), held, theirs)
    except (permgroups.PermGroupError, permreq.PermReqError) as exc:
        return redirect(back, error=str(exc))
    return redirect(f"{PAGE}/{request_id}", ok="Antrag gestellt.", new_id=request_id)


# --- Antrag ansehen und entscheiden -----------------------------------------------------------------------

@router.get(PAGE + "/{request_id:int}")
async def detail_page(request: Request, request_id: int, user: User = READER,
                      session: Session = Depends(current_session)):
    settings = request.app.state.settings
    manager = user.can("permreq.manage")
    async with request.app.state.engine.connect() as conn:
        found = await permreq.get(conn, request_id)
        mine = await permreq.addresses_of(conn, user.id)
        # die IT ordnet einer neuen Person das angelegte Konto zu, solange der Antrag offen ist
        assignable = bool(found) and manager and found["new_user"] and found["state"] == "offen"
        people = await permgroups.people(conn, settings, found["area"]) if assignable else []
    if found is None or not (rights := permreq.access(found, user, mine))["view"]:
        raise HTTPException(404, "Diesen Antrag gibt es nicht.")
    return render(request, "permreq_detail.html", {
        "assignable": assignable, "people": people, "needs_account": permreq.needs_account(found),
        "r": found, "rights": rights, "area_labels": permgroups.AREA_LABELS, "kinds": dict(permreq.KINDS),
        "states": dict(permreq.REQUEST_STATES), "item_states": dict(permreq.ITEM_STATES),
        "manager": user.can("permreq.manage"), "commands": permreq.commands(found),
        "may_withdraw": found["state"] == "offen" and (rights["own"] or user.can("permreq.manage")),
    }, session=session, active="permreq", fresh=True)


@router.post(PAGE + "/{request_id:int}/entscheiden", dependencies=[Depends(csrf_protect)])
async def decide_request(request: Request, request_id: int, user: User = READER):
    """Je Gruppe „ja“ oder „nein“ (Felder e_<Zeile>, Bemerkung b_<Zeile>); „alle“ entscheidet alles, was noch offen
    und das eigene ist, auf einmal."""
    form = await request.form()
    everything = {"genehmigen": True, "ablehnen": False}.get(str(form.get("alle", "")))
    back = f"{PAGE}/{request_id}"
    async with request.app.state.engine.begin() as conn:
        found = await permreq.get(conn, request_id)
        if found is None:
            raise HTTPException(404, "Diesen Antrag gibt es nicht.")
        choices = {}
        for item in found["items"]:
            answer = everything if everything is not None else {"ja": True, "nein": False}.get(
                str(form.get(f"e_{item['id']}", "")))
            if answer is not None:
                choices[item["id"]] = (answer, str(form.get(f"b_{item['id']}", "")))
        try:
            done = await permreq.decide(conn, request_id, user, choices)
        except permreq.PermReqError as exc:
            return redirect(back, error=str(exc))
        if done is None:
            raise HTTPException(404, "Diesen Antrag gibt es nicht.")
    return redirect(back, ok=f"Entschieden: {done['genehmigt']} genehmigt, {done['abgelehnt']} abgelehnt.")


# --- Umsetzung durch die IT (C-150) -----------------------------------------------------------------------

@router.post(PAGE + "/{request_id:int}/konto", dependencies=[Depends(csrf_protect)])
async def assign_account(request: Request, request_id: int, konto: IntOrZero = Form(0), abgleich: str = Form(""),
                         user: User = MANAGER):
    """Neue Person: das angelegte Konto zuordnen (C-163). abgleich=1 liest vorher das Verzeichnis neu, damit ein
    eben angelegtes Konto in der Liste steht."""
    back = f"{PAGE}/{request_id}"
    if abgleich == "1":
        done = await syncjobs.run(request.app, permgroups.JOB)
        if done.status != "ok":
            return redirect(back, error=f"Abgleich fehlgeschlagen: {done.error}")
        return redirect(back, ok="Verzeichnis neu gelesen.")
    async with request.app.state.engine.begin() as conn:
        try:
            name = await permreq.assign(conn, request.app.state.settings, request_id, user, konto)
        except permreq.PermReqError as exc:
            return redirect(back, error=str(exc))
    if name is None:
        raise HTTPException(404, "Diesen Antrag gibt es nicht.")
    return redirect(back, ok=f"Konto „{name}“ zugeordnet.")


@router.post(PAGE + "/{request_id:int}/umgesetzt", dependencies=[Depends(csrf_protect)])
async def done_request(request: Request, request_id: int, user: User = MANAGER):
    back = f"{PAGE}/{request_id}"
    async with request.app.state.engine.begin() as conn:
        try:
            n = await permreq.mark_done(conn, request_id, user)
        except permreq.PermReqError as exc:
            return redirect(back, error=str(exc))
    if n is None:
        raise HTTPException(404, "Diesen Antrag gibt es nicht.")
    return redirect(back, ok=f"Umgesetzt gemeldet, Gruppen: {n}.")


@router.post(PAGE + "/{request_id:int}/streichen", dependencies=[Depends(csrf_protect)])
async def strike_item(request: Request, request_id: int, item: IntOrZero = Form(0), note: str = Form(""),
                      user: User = MANAGER):
    back = f"{PAGE}/{request_id}"
    async with request.app.state.engine.begin() as conn:
        try:
            name = await permreq.strike(conn, request_id, item, user, note)
        except permreq.PermReqError as exc:
            return redirect(back, error=str(exc))
    if name is None:
        raise HTTPException(404, "Diesen Antrag gibt es nicht.")
    return redirect(back, ok=f"„{name}“ gestrichen.")


@router.post(PAGE + "/{request_id:int}/zurueckziehen", dependencies=[Depends(csrf_protect)])
async def withdraw_request(request: Request, request_id: int, user: User = READER):
    back = f"{PAGE}/{request_id}"
    async with request.app.state.engine.begin() as conn:
        try:
            done = await permreq.withdraw(conn, request_id, user)
        except permreq.PermReqError as exc:
            return redirect(back, error=str(exc))
    if done is None:
        raise HTTPException(404, "Diesen Antrag gibt es nicht.")
    return redirect(back, ok="Antrag zurückgezogen.")
