"""Prozesse: Prozesslandkarte mit Baum, Steckbrief, Bearbeiten und Freigeben (Administratoren), Verwaltung der
Managementsysteme und Prozessgruppen, Varianten je Gesellschaft."""

import json
import logging
from datetime import date
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import text

from app import acks, files
from app import processes as proc
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.digits import is_number
from app.web.common import IntOrZero, OptInt, redirect, render
from app.web.org_pages import initials, logo_url

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.processes")
ADMIN = Depends(require("processes.edit"))  # anlegen, bearbeiten, Kategorien und Systeme
RELEASE = Depends(require("processes.release"))
PAGE = "/prozesse"
SETUP = PAGE + "/verwaltung"
TABS = (("sicht", "Sicht"), ("ablauf", "Ablauf"), ("dokumente", "Dokumente"), ("historie", "Historie"),
        ("ueberpruefung", "Überprüfung"))


def _url(process_id: int, suffix: str = "") -> str:
    return f"{PAGE}/{process_id}{suffix}"


async def _items(conn, *, drafts: bool, system: str = "", q: str = "", company: int = 0,
                 units: list[int] | None = None, closed: frozenset[int] = frozenset()) -> list[dict]:
    """Prozesse der Landkarte (gefiltert) mit Stand, Geltungsbereich und Zahl der Varianten. Ohne drafts nur
    Prozesse mit freigegebener Fassung; ein Prozess in Arbeit zählt dann als freigegeben (gelesen wird die Fassung)."""
    # rv: die freigegebene Fassung eines Prozesses in Arbeit, für alle ohne Entwürfe (proc.READER_JOIN). Für sie
    # gelten Titel, Verantwortlicher und die Suche aus dieser Fassung, nicht aus dem Arbeitsstand (B-49)
    rows = (await conn.execute(text(
        "SELECT p.id, COALESCE(rv.content->>'title', p.title) AS title, p.category, p.group_id, p.position, p.status, "
        "p.version, p.next_review, p.systems, p.variant_of, CASE WHEN rv.content IS NOT NULL THEN "
        "COALESCE(NULLIF(rv.content->>'owner_label', ''), rv.content->>'owner_unit', '') "
        "ELSE COALESCE(NULLIF(p.owner_label, ''), u.name, '') END AS owner, "
        "ARRAY(SELECT c.name FROM process_companies pc JOIN org_companies c ON c.id = pc.company_id "
        "WHERE pc.process_id = p.id ORDER BY lower(c.name)) || ARRAY(SELECT 'Abt. ' || ou.name FROM process_units pu "
        "JOIN org_units ou ON ou.id = pu.unit_id WHERE pu.process_id = p.id ORDER BY lower(ou.name)) AS scope, "
        "(SELECT count(*) FROM processes v WHERE v.variant_of = p.id AND (:drafts OR v.version > 0)) AS variants "
        f"FROM processes p LEFT JOIN org_units u ON u.id = p.owner_unit_id {proc.READER_JOIN} "
        f"WHERE {proc.APPLIES_SQL} AND {proc.RELEASED_SQL} AND (:sys = '' OR :sys = ANY(p.systems)) AND (:q = '' OR "
        "CASE WHEN rv.content IS NOT NULL THEN (rv.content->>'title' ILIKE :p OR rv.content->>'owner_label' ILIKE :p "
        "OR rv.content->>'owner_unit' ILIKE :p OR EXISTS (SELECT 1 FROM jsonb_array_elements(rv.content->'steps') st "
        "WHERE st->>'title' ILIKE :p OR EXISTS (SELECT 1 FROM jsonb_array_elements_text(st->'roles') r WHERE r ILIKE :p)) "
        "OR EXISTS (SELECT 1 FROM jsonb_path_query(rv.content, '$.**.documents[*].id') di JOIN documents d "
        "ON d.id = CAST(di #>> '{}' AS bigint) WHERE d.filename ILIKE :p AND NOT (d.folder_id = ANY(:closed)))) "
        "ELSE (p.title ILIKE :p "
        "OR p.owner_label ILIKE :p OR u.name ILIKE :p OR EXISTS (SELECT 1 FROM process_steps s WHERE s.process_id = p.id "
        "AND (s.title ILIKE :p OR array_to_string(s.roles, ' ') ILIKE :p)) OR EXISTS (SELECT 1 FROM process_documents pd "
        "JOIN documents d ON d.id = pd.document_id WHERE pd.process_id = p.id AND d.filename ILIKE :p "
        "AND NOT (d.folder_id = ANY(:closed)))) END) "  # closed: Ordner der Ablage, die die Person nicht sehen darf
        "ORDER BY p.position, lower(COALESCE(rv.content->>'title', p.title))"),
        {"sys": system, "q": q, "p": f"%{q}%", "co": company, "units": units or [], "drafts": drafts,
         "closed": list(closed)})).mappings().all()
    today = date.today()
    return [{**r, "state": proc.state(r["status"] if drafts else "freigegeben", r["next_review"], today)} for r in rows]


def _tree_open(areas: list[dict], current: int | None = None, hits: bool = False) -> set[str]:
    """Was im Baum der Landkarte von selbst aufgeklappt ist (Schlüssel a:<Bereich>, g:<Gruppe>, p:<Prozess mit
    Teilprozessen>): der Weg zum gewählten Prozess und er selbst; bei einer Suche oder einem Filter (hits) alles,
    worin es Treffer gibt. Der Rest ist zu, bis man ihn öffnet."""
    opened: set[str] = set()

    def items(found: list[dict], path: list[str]) -> None:
        for item in found:
            here = [*path, f"p:{item['id']}"]
            if item["id"] == current:
                opened.update(here)
            items(item.get("children") or [], here)

    def walk(groups: list, path: list[str]) -> None:
        for g in groups:
            here = [*path, f"g:{g.id}"]
            if hits and g.count():
                opened.update(here)
            items(g.items, here)
            walk(g.children, here)

    for area in areas:
        key = f"a:{area['key']}"
        if hits and area["count"]:
            opened.add(key)
        items(area["loose"], [key])
        walk(area["groups"], [key])
    return opened


def _group_path(areas: list[dict], group_id: int) -> list:
    """Weg zu einer Gruppe im Baum der Landkarte: die Gruppen von der obersten bis zu ihr selbst."""
    def walk(groups: list, path: list) -> list:
        for g in groups:
            found = [*path, g] if g.id == group_id else walk(g.children, [*path, g])
            if found:
                return found
        return []

    for area in areas:
        if found := walk(area["groups"], []):
            return found
    return []


def _areas(area_list: list[dict], tree: dict) -> list[dict]:
    """Je Bereich der Landkarte: Stammdaten, Gruppen, Prozesse ohne Gruppe, Zahl aller Prozesse darin."""
    return [{**area, "groups": tree[area["key"]][0], "loose": tree[area["key"]][1],
             "count": len(tree[area["key"]][1]) + sum(g.count() for g in tree[area["key"]][0])} for area in area_list]


async def _nav_tree(conn, current: int | None = None, *, drafts: bool) -> dict:
    """Baum der Landkarte für die Seitenleiste (base.html zeigt ihn unter dem Reiter „Prozesse“), ungefiltert;
    current: der gewählte Prozess, der Weg dorthin ist offen. drafts: mit Entwürfen (wer sie sehen darf)."""
    area_list = await proc.areas(conn)
    shown = _areas(area_list, proc.group_tree(area_list, await proc.groups(conn), await _items(conn, drafts=drafts)))
    proc.nest_items(shown, await proc.step_parents(conn))  # Teilprozesse stehen unter ihrem Hauptprozess
    return {"nav_tree": shown, "tree_current": current, "tree_open": _tree_open(shown, current),
            "tree_url": lambda **choice: PAGE + "?" + urlencode({"karte": "gruppe", **choice})}


@router.get(PAGE)
async def landscape(request: Request, system: str = "", q: str = "", gesellschaft: IntOrZero = 0, abteilung: IntOrZero = 0,
                    karte: str = "", kategorie: str = "", gruppe: IntOrZero = 0, user: User = Depends(require("leser")),
                    session: Session = Depends(current_session)):
    """Ohne Auswahl und mit Gesellschaften: die Prozessübersicht (je Gesellschaft eine Landkarte); sonst die
    Landkarte der ganzen Gruppe (karte=gruppe), einer Gesellschaft oder einer Abteilung. Eine im Baum gewählte
    Kategorie (kategorie) oder Prozessgruppe (gruppe) zeigt nur diesen Ausschnitt mit allem darin."""
    q = q.strip()[:100]
    drafts = proc.sees_drafts(user)
    async with request.app.state.engine.connect() as conn:
        systems = await proc.systems(conn)
        system = system if system in {s["key"] for s in systems} else ""
        companies = await proc.companies(conn)
        parents, unit_company = await proc.unit_scope(conn)
        units = await proc.unit_options(conn)
        abteilung = abteilung if abteilung in parents else 0
        gesellschaft = 0 if abteilung else (gesellschaft if gesellschaft in {c["id"] for c in companies} else 0)
        if companies and not (system or q or gesellschaft or abteilung or karte or kategorie or gruppe):
            counts = {0: (await conn.execute(text(
                f"SELECT count(*) FROM processes p WHERE p.variant_of IS NULL AND {proc.RELEASED_SQL}"),
                {"drafts": drafts})).scalar_one()}
            for c in companies:
                co, co_units = proc.scope_for(parents, unit_company, company_id=c["id"])
                counts[c["id"]] = (await conn.execute(text(
                    f"SELECT count(*) FROM processes p WHERE {proc.APPLIES_SQL} AND {proc.RELEASED_SQL}"),
                    {"co": co, "units": co_units, "drafts": drafts})).scalar_one()
            return render(request, "process_overview.html", {
                "companies": [{**c, "logo_url": logo_url(c["id"], c["logo"]), "count": counts[c["id"]]} for c in companies],
                "total": counts[0], "initials": initials, "can_edit": user.can("processes.edit"), "drafts": drafts,
                **await _nav_tree(conn, drafts=drafts),
            }, session=session, active="processes")
        company, scope_units = proc.scope_for(parents, unit_company, company_id=gesellschaft, unit_id=abteilung)
        items = await _items(conn, drafts=drafts, system=system, q=q, company=company, units=scope_units,
                             closed=await files.closed_folders(conn, user))
        by_id = await proc.groups(conn)
        area_list = await proc.areas(conn)
        total = (await conn.execute(text(
            "SELECT count(*) AS all, count(*) FILTER (WHERE p.status = 'freigegeben' OR NOT :drafts) AS released "
            f"FROM processes p WHERE {proc.RELEASED_SQL}"), {"drafts": drafts})).one()
        step_parents = await proc.step_parents(conn)
    tree = proc.group_tree(area_list, by_id, items)
    # der Baum der Seitenleiste: dieselben Prozesse, Teilprozesse aber unter ihrem Hauptprozess
    nav_areas = _areas(area_list, proc.group_tree(area_list, by_id, [dict(i) for i in items]))
    proc.nest_items(nav_areas, step_parents)
    shown_areas = _areas(area_list, tree)
    gruppe = gruppe if _group_path(shown_areas, gruppe) else 0
    kategorie = "" if gruppe else (kategorie if kategorie in {a["key"] for a in area_list} else "")
    current = {"system": system, "q": q, "gesellschaft": gesellschaft or "", "abteilung": abteilung or "",
               "karte": "gruppe" if companies and not gesellschaft and not abteilung else "",
               "kategorie": kategorie, "gruppe": gruppe or ""}
    chosen = next((c for c in companies if c["id"] == gesellschaft), None)

    def link(**changes) -> str:
        values = {k: v for k, v in {**current, **changes}.items() if v}
        return PAGE + ("?" + urlencode(values) if values else "")

    # Ausschnitt: die gewählte Kategorie oder Gruppe mit allem darin; path ist der Weg dorthin (Name, Adresse)
    map_areas, opened = shown_areas, _tree_open(nav_areas, hits=bool(q or system))
    path: list[tuple[str, str]] = []
    if gruppe:
        chain = _group_path(shown_areas, gruppe)  # von der obersten Gruppe bis zur gewählten, samt Inhalt
        map_areas = [{**a, "groups": [chain[-1]], "loose": [], "count": chain[-1].count()}
                     for a in shown_areas if a["key"] == chain[-1].category]
        opened |= {f"a:{chain[-1].category}", *(f"g:{g.id}" for g in chain)}
        path = [(a["name"], link(kategorie=a["key"], gruppe="")) for a in map_areas]
        path += [(g.name, link(kategorie="", gruppe=g.id)) for g in chain]
    elif kategorie:
        map_areas = [a for a in shown_areas if a["key"] == kategorie]
        opened.add(f"a:{kategorie}")
        path = [(a["name"], link()) for a in map_areas]
    return render(request, "processes.html", {
        "areas": map_areas, "nav_tree": nav_areas, "tree_open": opened,
        "tree_selected": f"g:{gruppe}" if gruppe else f"a:{kategorie}" if kategorie else "",
        "tree_url": lambda **choice: link(**{"kategorie": "", "gruppe": "", **choice}),
        "path": path, "all_url": link(kategorie="", gruppe=""), "kategorie": kategorie, "gruppe": gruppe,
        "depth_base": map_areas[0]["groups"][0].depth if gruppe else 0,  # eine gewählte Untergruppe beginnt am Rand
        "systems": systems, "system_colors": {s["key"]: s["color"] for s in systems},
        "system_names": {s["key"]: s["name"] for s in systems}, "system": system, "q": q,
        "companies": companies, "company": gesellschaft, "units": units, "unit": abteilung,
        "company_name": chosen["name"] if chosen else "", "company_logo": logo_url(chosen["id"], chosen["logo"]) if chosen else "",
        "filtering": bool(q or system or gesellschaft or abteilung),
        "total": total, "due": [i for i in items if i["state"] == "faellig"], "today": date.today(),
        "can_edit": user.can("processes.edit"), "drafts": drafts, "placements": proc.placements(area_list, by_id), "link": link,
    }, session=session, active="processes")


@router.post(PAGE, dependencies=[Depends(csrf_protect)])
async def create(request: Request, title: str = Form(""), placement: str = Form("unterstuetzung"), user: User = ADMIN):
    title = " ".join(title.split())[:200]
    async with request.app.state.engine.begin() as conn:
        place = await proc.resolve_placement(conn, placement)
        if not title or place is None:
            return redirect(PAGE, error="Bitte einen Namen und die Einordnung angeben.")
        category, group_id = place
        position = (await conn.execute(text("SELECT COALESCE(max(position), 0) + 1 FROM processes WHERE category = :c"),
                                       {"c": category})).scalar_one()
        process_id = (await conn.execute(text(
            "INSERT INTO processes (title, category, group_id, position, updated_by) VALUES (:t, :c, :g, :p, :u) "
            "RETURNING id"), {"t": title, "c": category, "g": group_id, "p": position, "u": user.id})).scalar_one()
    log.info("Prozess angelegt", extra={"by": user.id, "process_id": process_id})
    return redirect(_url(process_id, "/bearbeiten"), ok="Prozess angelegt. Jetzt Steckbrief und Schritte ausfüllen.")


# --- Verwaltung: Managementsysteme und Prozessgruppen -------------------------------------------------------

@router.get(SETUP)
async def setup_page(request: Request, user: User = ADMIN, session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        systems = await proc.systems(conn)
        usage = dict((await conn.execute(text(
            "SELECT s.key, count(p.id) FROM process_systems s LEFT JOIN processes p ON s.key = ANY(p.systems) "
            "GROUP BY s.key"))).all())
        by_id = await proc.groups(conn)
        counts = dict((await conn.execute(text(
            "SELECT group_id, count(*) FROM processes WHERE group_id IS NOT NULL GROUP BY group_id"))).all())
        area_list = await proc.areas(conn)
        area_usage = dict((await conn.execute(text("SELECT category, count(*) FROM processes GROUP BY category"))).all())
        nav = await _nav_tree(conn, drafts=True)
    tree = proc.group_tree(area_list, by_id)
    flat = []

    def walk(groups):
        for g in groups:
            flat.append(g)
            walk(g.children)

    for area in area_list:
        walk(tree[area["key"]][0])
    return render(request, "process_setup.html", {
        "systems": systems, "usage": usage, "groups": flat, "counts": counts, "by_id": by_id,
        "areas": area_list, "area_usage": area_usage, "placements": proc.placements(area_list, by_id), **nav,
    }, session=session, active="processes")


def _area_form(name: str, subtitle: str, color: str, position: str) -> tuple[str, str, str, int]:
    name = " ".join(name.split())[:60]
    if not name or not proc.COLOR_RE.match(color):
        raise ValueError("Bitte einen Namen und eine Farbe angeben.")
    try:
        return name, " ".join(subtitle.split())[:60], color.lower(), max(0, min(999, int(position or 0)))
    except ValueError as exc:
        raise ValueError("Die Position ist eine Zahl.") from exc


@router.post(SETUP + "/bereiche", dependencies=[Depends(csrf_protect)])
async def add_area(request: Request, name: str = Form(""), subtitle: str = Form(""), color: str = Form("#a3e635"),
                   zurueck: str = Form(""), user: User = ADMIN):
    back = PAGE + "?karte=gruppe#landkarte" if zurueck == "karte" else SETUP + "#bereiche"  # von der Landkarte aus angelegt
    try:
        name, subtitle, color, _ = _area_form(name, subtitle, color, "0")
    except ValueError as exc:
        return redirect(back, error=str(exc))
    async with request.app.state.engine.begin() as conn:
        rows = (await conn.execute(text("SELECT key, lower(name) FROM process_areas"))).all()
        if name.lower() in {r[1] for r in rows}:
            return redirect(back, error=f"„{name}“ gibt es schon.")
        await conn.execute(text(
            "INSERT INTO process_areas (key, name, subtitle, color, position) SELECT :k, :n, :s, :c, "
            "COALESCE(max(position), 0) + 1 FROM process_areas"),
            {"k": proc.system_key(name, {r[0] for r in rows}), "n": name, "s": subtitle, "c": color})
    return redirect(back, ok=f"Kategorie „{name}“ angelegt.")


@router.post(SETUP + "/bereiche/{area_id}", dependencies=[Depends(csrf_protect)])
async def save_area(request: Request, area_id: int, name: str = Form(""), subtitle: str = Form(""),
                    color: str = Form(""), position: str = Form("0"), user: User = ADMIN):
    try:
        name, subtitle, color, number = _area_form(name, subtitle, color, position)
    except ValueError as exc:
        return redirect(SETUP + "#bereiche", error=str(exc))
    async with request.app.state.engine.begin() as conn:
        if (await conn.execute(text("SELECT 1 FROM process_areas WHERE lower(name) = lower(:n) AND id <> :id"),
                               {"n": name, "id": area_id})).first():
            return redirect(SETUP + "#bereiche", error=f"„{name}“ gibt es schon.")
        done = await conn.execute(text(
            "UPDATE process_areas SET name = :n, subtitle = :s, color = :c, position = :p WHERE id = :id"),
            {"n": name, "s": subtitle, "c": color, "p": number, "id": area_id})
    if not done.rowcount:
        raise HTTPException(404, "Kategorie nicht gefunden")
    return redirect(SETUP + "#bereiche", ok="Gespeichert.")


@router.post(SETUP + "/bereiche/{area_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_area(request: Request, area_id: int, user: User = ADMIN):
    async with request.app.state.engine.begin() as conn:
        key = (await conn.execute(text("SELECT key FROM process_areas WHERE id = :id"), {"id": area_id})).scalar_one_or_none()
        if key is None:
            raise HTTPException(404, "Kategorie nicht gefunden")
        used = (await conn.execute(text(
            "SELECT (SELECT count(*) FROM processes WHERE category = :k) + (SELECT count(*) FROM process_groups "
            "WHERE category = :k)"), {"k": key})).scalar_one()
        if used:
            return redirect(SETUP + "#bereiche", error="Die Kategorie enthält noch Prozesse oder Gruppen.")
        if (await conn.execute(text("SELECT count(*) FROM process_areas"))).scalar_one() <= 1:
            return redirect(SETUP + "#bereiche", error="Eine Kategorie muss bleiben.")
        await conn.execute(text("DELETE FROM process_areas WHERE id = :id"), {"id": area_id})
    return redirect(SETUP + "#bereiche", ok="Kategorie gelöscht.")


def _system_form(name: str, color: str, position: str) -> tuple[str, str, int]:
    name = " ".join(name.split())[:60]
    if not name or not proc.COLOR_RE.match(color):
        raise ValueError("Bitte einen Namen und eine Farbe angeben.")
    try:
        return name, color.lower(), max(0, min(999, int(position or 0)))
    except ValueError as exc:
        raise ValueError("Die Position ist eine Zahl.") from exc


@router.post(SETUP + "/systeme", dependencies=[Depends(csrf_protect)])
async def add_system(request: Request, name: str = Form(""), color: str = Form("#60a5fa"), position: str = Form(""),
                     user: User = ADMIN):
    try:
        name, color, number = _system_form(name, color, position)
    except ValueError as exc:
        return redirect(SETUP + "#systeme", error=str(exc))
    async with request.app.state.engine.begin() as conn:
        rows = (await conn.execute(text("SELECT key, lower(name) FROM process_systems"))).all()
        if name.lower() in {r[1] for r in rows}:
            return redirect(SETUP + "#systeme", error=f"„{name}“ gibt es schon.")
        if not position:
            number = (await conn.execute(text("SELECT COALESCE(max(position), 0) + 1 FROM process_systems"))).scalar_one()
        await conn.execute(text("INSERT INTO process_systems (key, name, color, position) VALUES (:k, :n, :c, :p)"),
                           {"k": proc.system_key(name, {r[0] for r in rows}), "n": name, "c": color, "p": number})
    return redirect(SETUP + "#systeme", ok=f"Managementsystem „{name}“ angelegt.")


@router.post(SETUP + "/systeme/{system_id}", dependencies=[Depends(csrf_protect)])
async def save_system(request: Request, system_id: int, name: str = Form(""), color: str = Form(""),
                      position: str = Form("0"), user: User = ADMIN):
    try:
        name, color, number = _system_form(name, color, position)
    except ValueError as exc:
        return redirect(SETUP + "#systeme", error=str(exc))
    async with request.app.state.engine.begin() as conn:
        if (await conn.execute(text("SELECT 1 FROM process_systems WHERE lower(name) = lower(:n) AND id <> :id"),
                               {"n": name, "id": system_id})).first():
            return redirect(SETUP + "#systeme", error=f"„{name}“ gibt es schon.")
        done = await conn.execute(text("UPDATE process_systems SET name = :n, color = :c, position = :p WHERE id = :id"),
                                  {"n": name, "c": color, "p": number, "id": system_id})
    if not done.rowcount:
        raise HTTPException(404, "Managementsystem nicht gefunden")
    return redirect(SETUP + "#systeme", ok="Gespeichert.")


@router.post(SETUP + "/systeme/{system_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_system(request: Request, system_id: int, user: User = ADMIN):
    async with request.app.state.engine.begin() as conn:
        key = (await conn.execute(text("DELETE FROM process_systems WHERE id = :id RETURNING key"),
                                  {"id": system_id})).scalar_one_or_none()
        if key:  # die Zuordnung verschwindet; freigegebene Fassungen bleiben, wie sie sind
            await conn.execute(text("UPDATE processes SET systems = array_remove(systems, :k) WHERE :k = ANY(systems)"),
                               {"k": key})
    return redirect(SETUP + "#systeme", ok="Managementsystem gelöscht.")


@router.post(SETUP + "/gruppen", dependencies=[Depends(csrf_protect)])
async def add_group(request: Request, name: str = Form(""), placement: str = Form(""), user: User = ADMIN):
    name = " ".join(name.split())[:80]
    async with request.app.state.engine.begin() as conn:
        place = await proc.resolve_placement(conn, placement)
        if not name or place is None:
            return redirect(SETUP + "#gruppen", error="Bitte einen Namen und die Einordnung angeben.")
        await conn.execute(text(
            "INSERT INTO process_groups (category, parent_id, name, position) SELECT :c, :p, :n, "
            "COALESCE(max(position), 0) + 1 FROM process_groups WHERE category = :c"),
            {"c": place[0], "p": place[1], "n": name})
    return redirect(SETUP + "#gruppen", ok=f"Gruppe „{name}“ angelegt.")


@router.post(SETUP + "/gruppen/{group_id}", dependencies=[Depends(csrf_protect)])
async def save_group(request: Request, group_id: int, name: str = Form(""), placement: str = Form(""),
                     position: str = Form("0"), user: User = ADMIN):
    name = " ".join(name.split())[:80]
    async with request.app.state.engine.begin() as conn:
        by_id = await proc.groups(conn)
        group = by_id.get(group_id)
        if group is None:
            raise HTTPException(404, "Gruppe nicht gefunden")
        place = await proc.resolve_placement(conn, placement)
        if not name or place is None or not is_number(position):
            return redirect(SETUP + "#gruppen", error="Name, Einordnung und Position sind nötig.")
        category, parent = place
        if parent is not None:
            by_id[group_id].parent_id = parent
            if parent == group_id or proc._group_cycle(by_id, group_id):
                return redirect(SETUP + "#gruppen", error="Eine Gruppe kann nicht unter sich selbst stehen.")
        await conn.execute(text("UPDATE process_groups SET name = :n, category = :c, parent_id = :p, position = :pos "
                                "WHERE id = :id"),
                           {"n": name, "c": category, "p": parent, "pos": min(999, int(position)), "id": group_id})
        if category != group.category:  # Untergruppen und Prozesse wandern mit
            await conn.execute(text(
                "WITH RECURSIVE sub AS (SELECT id FROM process_groups WHERE id = :id UNION "
                "SELECT g.id FROM process_groups g JOIN sub ON g.parent_id = sub.id) "
                "UPDATE process_groups SET category = :c WHERE id IN (SELECT id FROM sub)"), {"id": group_id, "c": category})
            await conn.execute(text(
                "UPDATE processes p SET category = g.category FROM process_groups g WHERE g.id = p.group_id "
                "AND p.category <> g.category"))
    return redirect(SETUP + "#gruppen", ok="Gruppe gespeichert.")


@router.post(SETUP + "/gruppen/{group_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_group(request: Request, group_id: int, user: User = ADMIN):
    """Untergruppen und Prozesse rücken eine Ebene nach oben."""
    async with request.app.state.engine.begin() as conn:
        parent = (await conn.execute(text("SELECT parent_id FROM process_groups WHERE id = :id"),
                                     {"id": group_id})).one_or_none()
        if parent is None:
            raise HTTPException(404, "Gruppe nicht gefunden")
        await conn.execute(text("UPDATE process_groups SET parent_id = :p WHERE parent_id = :id"),
                           {"p": parent.parent_id, "id": group_id})
        await conn.execute(text("UPDATE processes SET group_id = :p WHERE group_id = :id"),
                           {"p": parent.parent_id, "id": group_id})
        await conn.execute(text("DELETE FROM process_groups WHERE id = :id"), {"id": group_id})
    return redirect(SETUP + "#gruppen", ok="Gruppe gelöscht.")


# --- Steckbrief ------------------------------------------------------------------------------------------

@router.get(PAGE + "/risiken")
async def risk_page(request: Request, stufe: str = "", offen: IntOrZero = 0, user: User = Depends(require("leser")),
                    session: Session = Depends(current_session)):
    """Risikoregister: die Risiken aller Prozesse an einer Stelle, wahlweise nur eine Stufe oder nur die ohne Maßnahme."""
    stufe = stufe if stufe in proc.RISK_LEVELS else ""
    async with request.app.state.engine.connect() as conn:
        register = await proc.risk_register(conn, drafts=proc.sees_drafts(user))
        nav = await _nav_tree(conn, drafts=proc.sees_drafts(user))
    counts = {level: sum(r["level"] == level for r in register) for level in proc.RISK_LEVELS}
    return render(request, "process_risks.html", {
        "risks": [r for r in register if (not stufe or r["level"] == stufe) and (not offen or not r["measure"])],
        "total": len(register), "counts": counts, "open": sum(not r["measure"] for r in register),
        "stufe": stufe, "offen": bool(offen), "levels": proc.RISK_LEVELS, **nav,
    }, session=session, active="processes")


@router.get(PAGE + "/{process_id}")
async def profile(request: Request, process_id: int, tab: str = "sicht", version: OptInt = None,
                  knoten: OptInt = None, user: User = Depends(require("leser")),
                  session: Session = Depends(current_session)):
    tab = tab if tab in dict(TABS) else "sicht"
    drafts = proc.sees_drafts(user)
    async with request.app.state.engine.connect() as conn:
        current = await proc.content(conn, process_id)
        if current is None or not (drafts or current["version"]):  # Entwürfe gibt es nur für die, die sie sehen dürfen
            raise HTTPException(404, "Prozess nicht gefunden")
        shown = None
        if not drafts and current["status"] == "entwurf":
            # in Arbeit: gelesen wird die freigegebene Fassung, auch Geltungsbereich und Turnus kommen aus ihr
            valid = await proc.released_content(conn, process_id, current["version"]) or {}
            current = {**current, "status": "freigegeben",
                       **{k: valid[k] for k in ("companies", "units", "review_months") if k in valid}}
            if version is None or version >= current["version"]:
                version, shown = None, valid
        if version is not None:  # eine frühere Fassung ansehen
            shown = await proc.released_content(conn, process_id, version)
            if shown is None:
                raise HTTPException(404, "Diese Fassung gibt es nicht")
        elif shown is None:  # der aktuelle Stand: Schritte mit eigenem Prozess zeigen dessen Angaben
            shown = await proc.with_details(conn, current, drafts=drafts)
        if not drafts:
            shown = await proc.without_drafts(conn, shown)
        shown = await proc.without_closed(conn, user, shown)
        versions = (await conn.execute(text(
            "SELECT v.version, v.note, v.released_at, u.display_name AS by FROM process_versions v "
            "LEFT JOIN users u ON u.id = v.released_by WHERE v.process_id = :p ORDER BY v.version DESC"),
            {"p": process_id})).mappings().all()
        reviews = (await conn.execute(text(
            "SELECT r.reviewed_at, r.note, u.display_name AS by FROM process_reviews r "
            "LEFT JOIN users u ON u.id = r.reviewed_by WHERE r.process_id = :p ORDER BY r.reviewed_at DESC LIMIT 50"),
            {"p": process_id})).mappings().all()
        variants = (await conn.execute(text(
            "SELECT v.id, v.status, v.version, c.id AS company_id, c.name AS company FROM processes v "
            "JOIN process_companies pc ON pc.process_id = v.id JOIN org_companies c ON c.id = pc.company_id "
            "WHERE v.variant_of = :p AND (:drafts OR v.version > 0) ORDER BY lower(c.name)"),
            {"p": process_id, "drafts": drafts})).mappings().all()
        if not drafts:
            variants = [{**v, "status": "freigegeben"} for v in variants]
        companies = await proc.companies(conn)
        systems = await proc.systems(conn)
        area_list = await proc.areas(conn)
        nav = await _nav_tree(conn, current["variant_of"] or current["id"], drafts=drafts)
        # Pfad über dem Titel: bei einem Teilprozess der Weg des obersten Hauptprozesses, dann die Hauptprozesse
        chain = proc.ancestors(await proc.step_parents(conn), current["id"])
        trail = (await conn.execute(text(
            f"SELECT p.id, {proc.reader_title()} AS title, p.category, p.group_id, g.name AS group_name FROM processes p "
            f"LEFT JOIN process_groups g ON g.id = p.group_id WHERE p.id = ANY(:ids) AND {proc.RELEASED_SQL}"),
            {"ids": chain, "drafts": drafts})).mappings().all()
        trail = sorted(trail, key=lambda r: chain.index(r["id"]))
        org_roles = await proc.org_roles(conn)
        interfaces = await proc.interfaces(conn, shown, drafts=drafts)
    layout = proc.flow_layout(proc.linked_flow(shown))
    node = None
    if layout:
        node = next((n for n in layout["nodes"] if n["id"] == knoten), None) or next(
            (n for n in layout["nodes"] if n["kind"] in ("schritt", "entscheidung")), layout["nodes"][0])
        node = {**node, "step": next((s for s in shown["steps"] if s["id"] == node.get("step_id")), None)}
    next_review = date.fromisoformat(current["next_review"]) if current["next_review"] else None
    taken = {v["company_id"] for v in variants}
    acks_open = []
    if user.sees(acks.MODULE) and current["version"]:
        async with request.app.state.engine.connect() as conn:
            acks_open = await acks.open_for_target(conn, user, "prozess", process_id)
    return render(request, "process.html", {
        "p": shown, "current": current, "old_version": version, "tab": tab, "tabs": TABS,
        "versions": versions, "reviews": reviews, "next_review": next_review, "layout": layout, "node": node,
        "kind_labels": proc.FLOW_KIND_LABELS, "variants": variants, "flow_layout": proc.flow_layout,
        "free_companies": [c for c in companies if c["id"] not in taken] if current["variant_of"] is None else [],
        "state": proc.state(current["status"], next_review, date.today()),
        "systems": {s["key"]: (s["name"], s["color"]) for s in systems},
        "category_label": shown.get("category_label") or next(
            (a["name"] for a in area_list if a["key"] == shown["category"]), ""),
        "trail": trail, "trail_category": next((a["name"] for a in area_list if trail and a["key"] == trail[0]["category"]), ""),
        **nav,
        "acks_open": acks_open, "can_ack": user.sees(acks.MODULE) and user.can("ack.manage") and current["version"],
        "initials": initials, "can_edit": user.can("processes.edit"), "can_release": user.can("processes.release"),
        # Stelle eines Schritts -> Adresse im Organigramm, wenn es dort eine gleichen Namens gibt
        "role_url": lambda name: org_roles.get(" ".join(name.split()).lower(), ("", ""))[1],
        # Eingang oder Ausgang mit dem Namen eines anderen Prozesses -> dessen Adresse (Schnittstelle)
        "process_url": lambda name: interfaces["urls"].get(" ".join(name.split()).lower(), ""), "interfaces": interfaces,
    }, session=session, active="processes")


@router.post(PAGE + "/{process_id}/variante", dependencies=[Depends(csrf_protect)])
async def derive(request: Request, process_id: int, company_id: int = Form(0), user: User = ADMIN):
    try:
        async with request.app.state.engine.begin() as conn:
            variant = await proc.derive_variant(conn, process_id, company_id, user.id)
    except proc.ProcessError as exc:
        return redirect(_url(process_id), error=str(exc))
    log.info("Variante abgeleitet", extra={"by": user.id, "process_id": process_id, "variant": variant})
    return redirect(_url(variant, "/bearbeiten"), ok="Variante angelegt. Sie ist ein Entwurf bis zur Freigabe.")


# --- Bearbeiten --------------------------------------------------------------------------------------

@router.get(PAGE + "/{process_id}/bearbeiten")
async def edit_page(request: Request, process_id: int, user: User = ADMIN, session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        current = await proc.content(conn, process_id)
        if current is None:
            raise HTTPException(404, "Prozess nicht gefunden")
        units = await proc.unit_options(conn)
        systems = await proc.systems(conn)
        companies = await proc.companies(conn)
        placements = proc.placements(await proc.areas(conn), await proc.groups(conn))
        org_roles = sorted({name for name, _ in (await proc.org_roles(conn)).values()}, key=str.lower)
        detail_options = await proc.detail_options(conn, current)
        nav = await _nav_tree(conn, current["variant_of"] or current["id"], drafts=True)
        # Pfad über dem Titel: bei einem Teilprozess der Weg des obersten Hauptprozesses, dann die Hauptprozesse
        chain = proc.ancestors(await proc.step_parents(conn), current["id"])
        trail = (await conn.execute(text(
            "SELECT p.id, p.title, p.category, p.group_id, g.name AS group_name FROM processes p "
            "LEFT JOIN process_groups g ON g.id = p.group_id WHERE p.id = ANY(:ids)"), {"ids": chain})).mappings().all()
        trail = sorted(trail, key=lambda r: chain.index(r["id"]))
    lanes = sorted({f["lane"] for f in current["flow"] if f["lane"]} | {r for s in current["steps"] for r in s["roles"]})
    return render(request, "process_edit.html", {
        "flow_kinds": proc.FLOW_KINDS, "lanes": lanes, "placements": placements,
        "placement": f"g:{current['group_id']}" if current["group_id"] else current["category"],
        "p": current, "units": units, "systems": systems, "companies": companies,
        "scope": {c["id"] for c in current["companies"]}, "scope_units": {u["id"] for u in current["units"]},
        "kpis_text": proc.kpis_text(current["kpis"]), "risks_text": proc.risks_text, "org_roles": org_roles,
        "can_release": user.can("processes.release"), "detail_options": detail_options, **nav,
    }, session=session, active="processes")


async def _exists(conn, process_id: int) -> None:
    if (await conn.execute(text("SELECT 1 FROM processes WHERE id = :id"), {"id": process_id})).first() is None:
        raise HTTPException(404, "Prozess nicht gefunden")


@router.post(PAGE + "/{process_id}", dependencies=[Depends(csrf_protect)])
async def save(request: Request, process_id: int, user: User = ADMIN):
    form = await request.form()
    title = " ".join(str(form.get("title", "")).split())[:200]
    async with request.app.state.engine.connect() as conn:
        place = await proc.resolve_placement(conn, str(form.get("placement", "")))
        system_keys = {s["key"] for s in await proc.systems(conn)}
        company_ids = {c["id"] for c in await proc.companies(conn)}
        unit_ids = set((await conn.execute(text("SELECT id FROM org_units"))).scalars().all())
    if not title or place is None:
        return redirect(_url(process_id, "/bearbeiten"), error="Name und Einordnung sind nötig.")
    try:
        position = max(0, min(999, int(str(form.get("position", "0")) or 0)))
        review_months = max(1, min(60, int(str(form.get("review_months", "12")) or 12)))
    except ValueError:
        return redirect(_url(process_id, "/bearbeiten"), error="Position und Turnus sind Zahlen.")
    owner = str(form.get("owner_unit_id", ""))
    step_layout = str(form.get("layout", ""))
    next_review = str(form.get("next_review", "")).strip()
    try:
        next_review_date = date.fromisoformat(next_review) if next_review else None
    except ValueError:
        return redirect(_url(process_id, "/bearbeiten"), error="Das Datum der nächsten Überprüfung ist ungültig.")
    values = {
        "id": process_id, "t": title, "c": place[0], "g": place[1], "pos": position,
        "o": int(owner) if is_number(owner) else None, "ol": " ".join(str(form.get("owner_label", "")).split())[:120],
        "sys": [s for s in form.getlist("systems") if s in system_keys],
        "pu": str(form.get("purpose", "")).strip()[:3000], "req": proc.lines(str(form.get("requirements", ""))),
        "k": json.dumps(proc.parse_kpis(str(form.get("kpis", "")))),
        "r": proc.lines(str(form.get("risks", ""))), "n": str(form.get("notes", "")).strip()[:3000],
        "rm": review_months, "nr": next_review_date,
        "lay": step_layout if step_layout in proc.LAYOUTS else proc.LAYOUTS[0],
    }
    async with request.app.state.engine.begin() as conn:
        variant_of = (await conn.execute(text("SELECT variant_of FROM processes WHERE id = :id"),
                                         {"id": process_id})).one_or_none()
        if variant_of is None:
            raise HTTPException(404, "Prozess nicht gefunden")
        await conn.execute(text(
            "UPDATE processes SET title = :t, category = :c, group_id = :g, position = :pos, owner_unit_id = :o, "
            "owner_label = :ol, systems = :sys, purpose = :pu, requirements = :req, kpis = CAST(:k AS jsonb), risks = :r, "
            "notes = :n, review_months = :rm, next_review = :nr, layout = :lay WHERE id = :id"), values)
        if variant_of[0] is None:  # Geltungsbereich; eine Variante bleibt bei ihrer Gesellschaft
            chosen = {int(c) for c in form.getlist("companies") if is_number(str(c)) and int(c) in company_ids}
            await conn.execute(text("DELETE FROM process_companies WHERE process_id = :id"), {"id": process_id})
            for company in chosen:
                await conn.execute(text("INSERT INTO process_companies (process_id, company_id) VALUES (:p, :c)"),
                                   {"p": process_id, "c": company})
            chosen_units = {int(u) for u in form.getlist("units") if is_number(str(u)) and int(u) in unit_ids}
            await conn.execute(text("DELETE FROM process_units WHERE process_id = :id"), {"id": process_id})
            for unit in chosen_units:
                await conn.execute(text("INSERT INTO process_units (process_id, unit_id) VALUES (:p, :u)"),
                                   {"p": process_id, "u": unit})
        await proc.touch(conn, process_id, user.id)
    return redirect(_url(process_id, "/bearbeiten"), ok="Gespeichert. Der Prozess ist bis zur Freigabe ein Entwurf.")


@router.post(PAGE + "/{process_id}/schritte", dependencies=[Depends(csrf_protect)])
async def add_step(request: Request, process_id: int, title: str = Form(""), user: User = ADMIN):
    title = " ".join(title.split())[:200]
    if not title:
        return redirect(_url(process_id, "/bearbeiten#schritte"), error="Bitte einen Namen für den Schritt angeben.")
    async with request.app.state.engine.begin() as conn:
        await _exists(conn, process_id)
        step_id = (await conn.execute(text(
            "INSERT INTO process_steps (process_id, position, title) SELECT :p, COALESCE(max(position), 0) + 1, :t "
            "FROM process_steps WHERE process_id = :p RETURNING id"), {"p": process_id, "t": title})).scalar_one()
        await proc.touch(conn, process_id, user.id)
    return redirect(_url(process_id, f"/bearbeiten#schritt-{step_id}"), ok="Schritt angelegt.")


@router.post(PAGE + "/{process_id}/schritte/{step_id}", dependencies=[Depends(csrf_protect)])
async def save_step(request: Request, process_id: int, step_id: int, title: str = Form(""), description: str = Form(""),
                    inputs: str = Form(""), outputs: str = Form(""), roles: str = Form(""), tools: str = Form(""),
                    risks: str = Form(""), detail_id: str = Form(""), user: User = ADMIN):
    title = " ".join(title.split())[:200]
    if not title:
        return redirect(_url(process_id, f"/bearbeiten#schritt-{step_id}"), error="Der Schritt braucht einen Namen.")
    async with request.app.state.engine.begin() as conn:
        current = await proc.content(conn, process_id)
        if current is None:
            raise HTTPException(404, "Prozess nicht gefunden")
        allowed = {o["id"] for o in await proc.detail_options(conn, current)}
        done = await conn.execute(text(
            "UPDATE process_steps SET title = :t, description = :d, inputs = :i, outputs = :o, roles = :r, tools = :tl, "
            "risks = CAST(:rk AS jsonb), detail_id = :det WHERE id = :s AND process_id = :p"),
            {"t": title, "d": description.strip()[:3000], "i": proc.lines(inputs), "o": proc.lines(outputs),
             "r": proc.lines(roles), "tl": proc.lines(tools), "rk": json.dumps(proc.parse_risks(risks)),
             "det": int(detail_id) if is_number(detail_id) and int(detail_id) in allowed else None,
             "s": step_id, "p": process_id})
        if not done.rowcount:
            raise HTTPException(404, "Schritt nicht gefunden")
        await proc.touch(conn, process_id, user.id)
    return redirect(_url(process_id, f"/bearbeiten#schritt-{step_id}"), ok="Schritt gespeichert.")


@router.post(PAGE + "/{process_id}/schritte/{step_id}/verschieben", dependencies=[Depends(csrf_protect)])
async def move_step(request: Request, process_id: int, step_id: int, richtung: str = Form("hoch"), user: User = ADMIN):
    async with request.app.state.engine.begin() as conn:
        order = (await conn.execute(text("SELECT id FROM process_steps WHERE process_id = :p ORDER BY position, id"),
                                    {"p": process_id})).scalars().all()
        if step_id not in order:
            raise HTTPException(404, "Schritt nicht gefunden")
        i = order.index(step_id)
        j = i - 1 if richtung == "hoch" else i + 1
        if 0 <= j < len(order):
            order[i], order[j] = order[j], order[i]
            for number, sid in enumerate(order, start=1):
                await conn.execute(text("UPDATE process_steps SET position = :n WHERE id = :s"), {"n": number, "s": sid})
            await proc.touch(conn, process_id, user.id)
    return redirect(_url(process_id, f"/bearbeiten#schritt-{step_id}"))


@router.post(PAGE + "/{process_id}/schritte/{step_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_step(request: Request, process_id: int, step_id: int, user: User = ADMIN):
    async with request.app.state.engine.begin() as conn:
        await conn.execute(text("DELETE FROM process_steps WHERE id = :s AND process_id = :p"),
                           {"s": step_id, "p": process_id})
        await proc.touch(conn, process_id, user.id)
    return redirect(_url(process_id, "/bearbeiten#schritte"), ok="Schritt gelöscht.")


@router.post(PAGE + "/{process_id}/dokumente", dependencies=[Depends(csrf_protect)])
async def link_document(request: Request, process_id: int, document: str = Form(""), document_id: str = Form(""),
                        step_id: str = Form(""), user: User = ADMIN):
    """document_id: das in der Vorschlagsliste gewählte Dokument; sonst gilt der eingegebene Name (oder die Nummer)."""
    anchor = f"#schritt-{step_id}" if is_number(step_id) else "#dokumente"
    async with request.app.state.engine.begin() as conn:
        await _exists(conn, process_id)
        doc_id = await proc.find_ablage_document(conn, document_id if is_number(document_id.strip()) else document, user)
        if doc_id is None:
            return redirect(_url(process_id, "/bearbeiten" + anchor), error="Dieses Dokument gibt es in der Ablage nicht.")
        step = int(step_id) if is_number(step_id) else None
        if step is not None and (await conn.execute(text(
                "SELECT 1 FROM process_steps WHERE id = :s AND process_id = :p"), {"s": step, "p": process_id})).first() is None:
            raise HTTPException(404, "Schritt nicht gefunden")
        await conn.execute(text("INSERT INTO process_documents (process_id, step_id, document_id) VALUES (:p, :s, :d) "
                                "ON CONFLICT DO NOTHING"), {"p": process_id, "s": step, "d": doc_id})
        await proc.touch(conn, process_id, user.id)
    return redirect(_url(process_id, "/bearbeiten" + anchor), ok="Dokument verknüpft.")


@router.post(PAGE + "/{process_id}/dokumente/{link_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def unlink_document(request: Request, process_id: int, link_id: int, user: User = ADMIN):
    async with request.app.state.engine.begin() as conn:
        await conn.execute(text("DELETE FROM process_documents WHERE id = :l AND process_id = :p"),
                           {"l": link_id, "p": process_id})
        await proc.touch(conn, process_id, user.id)
    return redirect(_url(process_id, "/bearbeiten#dokumente"), ok="Verknüpfung entfernt.")


# --- Ablauf ------------------------------------------------------------------------------------------

def _flow_id(value: str) -> int | None:
    return int(value) if is_number(value) else None


@router.post(PAGE + "/{process_id}/ablauf", dependencies=[Depends(csrf_protect)])
async def add_flow(request: Request, process_id: int, kind: str = Form("schritt"), lane: str = Form(""),
                   label: str = Form(""), user: User = ADMIN):
    label = " ".join(label.split())[:120]
    if kind not in proc.FLOW_KIND_LABELS or not label:
        return redirect(_url(process_id, "/bearbeiten#ablauf"), error="Bitte Art und Text des Elements angeben.")
    async with request.app.state.engine.begin() as conn:
        await _exists(conn, process_id)
        flow_id = (await conn.execute(text(
            "INSERT INTO process_flow (process_id, position, kind, lane, label) SELECT :p, COALESCE(max(position), 0) + 1, "
            ":k, :l, :t FROM process_flow WHERE process_id = :p RETURNING id"),
            {"p": process_id, "k": kind, "l": " ".join(lane.split())[:80], "t": label})).scalar_one()
        await proc.touch(conn, process_id, user.id)
    return redirect(_url(process_id, f"/bearbeiten#element-{flow_id}"), ok="Element angelegt.")


@router.post(PAGE + "/{process_id}/ablauf/{flow_id}", dependencies=[Depends(csrf_protect)])
async def save_flow(request: Request, process_id: int, flow_id: int, kind: str = Form("schritt"), lane: str = Form(""),
                    label: str = Form(""), sublabel: str = Form(""), description: str = Form(""),
                    next_id: str = Form(""), yes_id: str = Form(""), no_id: str = Form(""), step_id: str = Form(""),
                    user: User = ADMIN):
    label = " ".join(label.split())[:120]
    if kind not in proc.FLOW_KIND_LABELS or not label:
        return redirect(_url(process_id, f"/bearbeiten#element-{flow_id}"), error="Art und Text sind nötig.")
    async with request.app.state.engine.begin() as conn:
        own = set((await conn.execute(text("SELECT id FROM process_flow WHERE process_id = :p"),
                                      {"p": process_id})).scalars().all())
        steps = set((await conn.execute(text("SELECT id FROM process_steps WHERE process_id = :p"),
                                        {"p": process_id})).scalars().all())
        if flow_id not in own:
            raise HTTPException(404, "Element nicht gefunden")

        def target(value: str) -> int | None:  # nur Elemente desselben Prozesses, nicht auf sich selbst
            number = _flow_id(value)
            return number if number in own and number != flow_id else None

        await conn.execute(text(
            "UPDATE process_flow SET kind = :k, lane = :l, label = :t, sublabel = :st, description = :d, next_id = :n, "
            "yes_id = :y, no_id = :no, step_id = :s WHERE id = :id"),
            {"k": kind, "l": " ".join(lane.split())[:80], "t": label, "st": " ".join(sublabel.split())[:120],
             "d": description.strip()[:2000], "n": target(next_id), "y": target(yes_id) if kind == "entscheidung" else None,
             "no": target(no_id) if kind == "entscheidung" else None,
             "s": _flow_id(step_id) if _flow_id(step_id) in steps else None, "id": flow_id})
        await proc.touch(conn, process_id, user.id)
    return redirect(_url(process_id, f"/bearbeiten#element-{flow_id}"), ok="Element gespeichert.")


@router.post(PAGE + "/{process_id}/ablauf/{flow_id}/verschieben", dependencies=[Depends(csrf_protect)])
async def move_flow(request: Request, process_id: int, flow_id: int, richtung: str = Form("hoch"), user: User = ADMIN):
    async with request.app.state.engine.begin() as conn:
        order = (await conn.execute(text("SELECT id FROM process_flow WHERE process_id = :p ORDER BY position, id"),
                                    {"p": process_id})).scalars().all()
        if flow_id not in order:
            raise HTTPException(404, "Element nicht gefunden")
        i = order.index(flow_id)
        j = i - 1 if richtung == "hoch" else i + 1
        if 0 <= j < len(order):
            order[i], order[j] = order[j], order[i]
            for number, fid in enumerate(order, start=1):
                await conn.execute(text("UPDATE process_flow SET position = :n WHERE id = :f"), {"n": number, "f": fid})
            await proc.touch(conn, process_id, user.id)
    return redirect(_url(process_id, f"/bearbeiten#element-{flow_id}"))


@router.post(PAGE + "/{process_id}/ablauf/{flow_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_flow(request: Request, process_id: int, flow_id: int, user: User = ADMIN):
    async with request.app.state.engine.begin() as conn:
        await conn.execute(text("DELETE FROM process_flow WHERE id = :f AND process_id = :p"), {"f": flow_id, "p": process_id})
        await proc.touch(conn, process_id, user.id)
    return redirect(_url(process_id, "/bearbeiten#ablauf"), ok="Element gelöscht.")


# --- Freigeben, überprüfen, löschen ---------------------------------------------------------------------

@router.post(PAGE + "/{process_id}/freigeben", dependencies=[Depends(csrf_protect)])
async def release(request: Request, process_id: int, note: str = Form(""), user: User = RELEASE):
    try:
        async with request.app.state.engine.begin() as conn:
            version = await proc.release(conn, process_id, user.id, note, date.today())
    except proc.ProcessError as exc:
        return redirect(_url(process_id), error=str(exc))
    log.info("Prozess freigegeben", extra={"by": user.id, "process_id": process_id, "version": version})
    return redirect(_url(process_id), ok=f"Version {version} freigegeben.")


@router.post(PAGE + "/{process_id}/ueberprueft", dependencies=[Depends(csrf_protect)])
async def reviewed(request: Request, process_id: int, note: str = Form(""), user: User = ADMIN):
    try:
        async with request.app.state.engine.begin() as conn:
            next_review = await proc.mark_reviewed(conn, process_id, user.id, note, date.today())
    except proc.ProcessError as exc:
        return redirect(_url(process_id, "?tab=ueberpruefung"), error=str(exc))
    return redirect(_url(process_id, "?tab=ueberpruefung"),
                    ok=f"Als überprüft eingetragen. Nächste Überprüfung: {next_review:%m/%Y}.")


@router.post(PAGE + "/{process_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete(request: Request, process_id: int, user: User = ADMIN):
    async with request.app.state.engine.begin() as conn:
        await proc.unindex_process(conn, process_id)
        await conn.execute(text("DELETE FROM processes WHERE id = :id"), {"id": process_id})
    log.info("Prozess gelöscht", extra={"by": user.id, "process_id": process_id})
    return redirect(PAGE, ok="Prozess gelöscht.")
