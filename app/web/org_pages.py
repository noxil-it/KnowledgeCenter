"""Organigramm: Unternehmensgruppe (Gesellschaften mit Beteiligungsquote) und Abteilungen als Baum, fachliche
Zuständigkeiten (Matrix), Personen, Standorte; pflegen (Redakteure), abgleichen (Administratoren)."""

import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from sqlalchemy import text

from app import org
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.search.fulltext import FROM_DOCUMENTS, AccessScope, scope_sql
from app.web.common import redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.org")
EDITOR = Depends(require("redakteur"))
PAGE = "/organigramm"


@dataclass
class Stelle:
    """Stelle einer Abteilung (alle Personen mit derselben Bezeichnung) bzw. Geschäftsführung einer Gesellschaft."""
    title: str
    people: list = field(default_factory=list)
    lead: bool = False
    vacant: list = field(default_factory=list)  # Platzhalter „unbesetzt“ (zum Entfernen)


@dataclass
class Unit:
    id: int
    name: str
    source: str
    parent_id: int | None
    lead: str | None
    lead_title: str | None
    staff: int
    location: str
    company_id: int | None = None
    matrix: int = 0  # fachliche Zuständigkeiten (ausgehend)
    lead_id: int | None = None
    children: list["Unit"] = field(default_factory=list)
    positions: list[Stelle] = field(default_factory=list)
    above: tuple[str, int] | None = None  # worunter die Abteilung im Baum steht: ("u", id) oder ("c", id)
    label: str = ""  # für Auswahllisten: Name, bei Gesellschaften mit deren Namen
    total: int = 0  # Mitarbeitende einschließlich Unterabteilungen


@dataclass
class Company:
    id: int
    name: str
    source: str
    parent_id: int | None
    share: float | None
    location: str
    children: list["Company"] = field(default_factory=list)
    units: list[Unit] = field(default_factory=list)  # Abteilungen der obersten Ebene in dieser Gesellschaft
    positions: list[Stelle] = field(default_factory=list)  # Geschäftsführung
    above: int | None = None
    total: int = 0
    logo: int = 0  # Version des Logos, 0: keins

    @property
    def logo_url(self) -> str:
        return logo_url(self.id, self.logo)


LOGO_TYPES = ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"), (b"GIF87a", "image/gif"),
              (b"GIF89a", "image/gif"))
LOGO_MAX = 1024 * 1024


def logo_url(company_id: int, version: int) -> str:
    return f"{PAGE}/gesellschaften/{company_id}/logo?v={version}" if version else ""


def logo_type(data: bytes) -> str | None:
    """Bildart am Anfang der Datei erkennen (PNG, JPEG, GIF, WebP). SVG wird nicht angenommen: es kann Skripte tragen."""
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return next((kind for magic, kind in LOGO_TYPES if data.startswith(magic)), None)


@dataclass
class Node:
    """Kasten im Organigramm."""
    kind: str  # gesellschaft, abteilung, stelle
    key: str  # c:3, u:12, s:…
    title: str
    url: str
    lines: list[str] = field(default_factory=list)  # Namen im Kasten (Leitung, Geschäftsführung)
    people: list[str] = field(default_factory=list)  # Personen einer Stelle, unter dem Kasten
    meta: str = ""
    share: str = ""
    matrix: int = 0
    lead: bool = False
    logo: str = ""
    more: bool = False  # hat ausgeblendete Ebenen darunter
    on: bool = False
    children: list["Node"] = field(default_factory=list)


def share_text(value) -> str:
    """Beteiligungsquote ohne überflüssige Nachkommastellen: 100, 51, 25,1."""
    return f"{float(value):g}".replace(".", ",") if value is not None else ""


def initials(name: str | None) -> str:
    parts = [p for p in (name or "").replace(",", " ").split() if p[:1].isalpha()]
    return "".join(p[0] for p in (parts[:1] + parts[-1:] if len(parts) > 1 else parts)).upper() or "?"


def _unit_url(unit_id: int) -> str:
    return f"{PAGE}?einheit={unit_id}#einheit"


def _stellen(people: list, lead_id: int | None) -> list[Stelle]:
    """Personen einer Abteilung nach Bezeichnung zu Stellen zusammenfassen; die Stelle der Leitung zuerst."""
    groups: dict[str, Stelle] = {}
    for p in people:
        title = " ".join((p["title"] or "").split())
        stelle = groups.setdefault(title.lower(), Stelle(title or "Ohne Bezeichnung"))
        (stelle.vacant if p["vacant"] else stelle.people).append(p)
        stelle.lead = stelle.lead or p["id"] == lead_id
    return sorted(groups.values(), key=lambda s: (not s.lead, s.title.lower()))


async def _units(conn) -> tuple[list[Unit], dict[int, Unit], list[Company], dict[int, Company]]:
    """Baum: Gesellschaften (mit Töchtern und ihren Abteilungen), dazu Abteilungen ohne Gesellschaft. Eine
    Abteilung ohne eigene Gesellschaft gehört zu der ihrer Oberabteilung; wechselt die Gesellschaft, steht die
    Abteilung unter ihrer Gesellschaft statt unter der Oberabteilung."""
    rows = await conn.execute(text(
        "SELECT u.id, u.name, u.source, u.parent_id, u.location, u.company_id, u.lead_id, l.name AS lead, "
        "l.title AS lead_title, (SELECT count(*) FROM org_people p WHERE p.unit_id = u.id AND NOT p.vacant) AS staff, "
        "(SELECT count(*) FROM org_matrix m WHERE m.unit_id = u.id) AS matrix "
        "FROM org_units u LEFT JOIN org_people l ON l.id = u.lead_id ORDER BY u.position, lower(u.name)"))
    by_id = {r.id: Unit(r.id, r.name, r.source, r.parent_id, r.lead, r.lead_title, r.staff, r.location, r.company_id,
                        r.matrix, r.lead_id) for r in rows}
    companies = {r.id: Company(r.id, r.name, r.source, r.parent_id, r.share, r.location, logo=r.logo)
                 for r in await conn.execute(text(
                     "SELECT id, name, source, parent_id, share, location, CASE WHEN logo IS NULL THEN 0 ELSE logo_version "
                     "END AS logo FROM org_companies ORDER BY position, lower(name)"))}
    staff: dict[int, list] = defaultdict(list)
    for p in (await conn.execute(text(
            "SELECT id, name, title, unit_id, source, vacant, placed, email, phone, location FROM org_people "
            "WHERE unit_id IS NOT NULL ORDER BY lower(name)"))).mappings():
        staff[p["unit_id"]].append(p)
    for unit in by_id.values():
        unit.positions = _stellen(staff.get(unit.id, []), unit.lead_id)
    leads: dict[int, dict[str, Stelle]] = defaultdict(dict)
    for p in (await conn.execute(text(
            "SELECT cl.id AS lead_id, cl.company_id, cl.title AS lead_title, p.id, p.name, p.title, p.source, p.email, "
            "p.phone, p.location FROM org_company_leads cl JOIN org_people p ON p.id = cl.person_id "
            "ORDER BY lower(cl.title), lower(p.name)"))).mappings():
        leads[p["company_id"]].setdefault(p["lead_title"].lower(), Stelle(p["lead_title"], lead=True)).people.append(p)
    for company_id, stellen in leads.items():
        if company_id in companies:
            companies[company_id].positions = list(stellen.values())

    def company_of(unit: Unit) -> int | None:
        seen, current = set(), unit
        while current is not None and current.id not in seen:
            if current.company_id in companies:
                return current.company_id
            seen.add(current.id)
            current = by_id.get(current.parent_id) if current.parent_id else None
        return None

    roots = []
    unit_parents = {u.id: u.parent_id for u in by_id.values()}
    for unit in by_id.values():
        parent = by_id.get(unit.parent_id) if unit.parent_id else None
        own = company_of(unit)
        unit.label = f"{unit.name} · {companies[own].name}" if own is not None else unit.name
        if parent and company_of(parent) == own and not org._cycle(unit_parents, unit.id, parent.id):
            parent.children.append(unit)
            unit.above = ("u", parent.id)
        elif own is not None:
            companies[own].units.append(unit)
            unit.above = ("c", own)
        else:
            roots.append(unit)
    parents = {c.id: c.parent_id for c in companies.values()}
    company_roots = []
    for company in companies.values():
        parent = companies.get(company.parent_id) if company.parent_id else None
        if parent and not org._cycle(parents, company.id, parent.id):
            parent.children.append(company)
            company.above = parent.id
        else:
            company_roots.append(company)

    def total(unit: Unit, seen: frozenset = frozenset()) -> int:
        if unit.id in seen:
            return 0
        unit.total = unit.staff + sum(total(c, seen | {unit.id}) for c in unit.children)
        return unit.total

    def unit_people(unit: Unit, seen: frozenset = frozenset()) -> set[int]:
        if unit.id in seen:
            return set()
        own = {p["id"] for p in staff.get(unit.id, []) if not p["vacant"]}
        return own.union(*(unit_people(c, seen | {unit.id}) for c in unit.children))

    def company_people(company: Company) -> set[int]:
        """Alle Personen der Gesellschaft: ihre Abteilungen, ihre Geschäftsführung und ihre Töchter; jede einmal."""
        people = {p["id"] for s in company.positions for p in s.people}
        for unit in company.units:
            total(unit)
            people |= unit_people(unit)
        for child in company.children:
            people |= company_people(child)
        company.total = len(people)
        return people

    for unit in roots:
        total(unit)
    for company in company_roots:
        company_people(company)
    return roots, by_id, company_roots, companies


HINTS = {  # Platzhalter im Feld „Schnell anlegen“
    "abteilung": "eine je Zeile, z. B.\nFinanzen\nIT",
    "gesellschaft": "eine je Zeile, Quote optional:\nBeispiel Service GmbH | 51",
    "stelle": "Bezeichnung: Personen, z. B.\nLeitung IT: A. Muster\nSystemadministration: B. Beispiel, C. Kurz\nAusbildung",
    "leitung": "ein Name je Zeile, oder\nGeschäftsführung: A. Muster, B. Beispiel",
}
# Bezeichnungen, die eine Leitung meinen (beim schnellen Anlegen wird die Person Leitung der Abteilung)
LEAD_TITLE = re.compile(r"\b((abteilungs|bereichs|team|gruppen|werks|betriebs|standort)?leit(er|erin|ung)"
                        r"|geschäftsführ\w*|vorstand|head)\b", re.IGNORECASE)
MAX_NAMES = 12  # so viele Personen stehen höchstens unter einer Stelle


def _chart(roots, by_id, company_roots, companies, focus: tuple[str, int] | None, levels: int, link,
           stelle: str = "", whole: bool = False) -> tuple[list[Node], list[tuple[str, str]]]:
    """Kästen für die Anzeige: ab dem gewählten Knoten (sonst ab der Spitze) so viele Ebenen wie gewünscht, darüber
    der Knoten, unter dem er steht. Dazu der Pfad von der Spitze bis zum gewählten Knoten.

    whole (beim Bearbeiten): der ganze Aufbau bleibt stehen, der gewählte Knoten ist nur markiert; Stellen zeigt
    dann nur er, damit das Bild bei vielen Personen lesbar bleibt."""
    if whole:
        levels = 99

    def stelle_node(s: Stelle, owner: str, **target) -> Node:
        names = [p["name"] for p in s.people]
        shown = names[:MAX_NAMES] + ([f"+ {len(names) - MAX_NAMES} weitere"] if len(names) > MAX_NAMES else [])
        return Node("stelle", f"s:{owner}:{s.title}", s.title, link(stelle=s.title, **target), people=shown or ["unbesetzt"],
                    lead=s.lead, on=bool(focus) and f"{focus[0]}:{focus[1]}" == owner and stelle.lower() == s.title.lower())

    def stellen(positions: list[Stelle], kind: str, ident: int, **target) -> list[Node]:
        if whole and focus != (kind, ident):
            return []
        return [stelle_node(s, f"{kind}:{ident}", **target) for s in positions]

    def unit_node(u: Unit, depth: int) -> Node:
        node = Node("abteilung", f"u:{u.id}", u.name, link(einheit=u.id), lines=[u.lead] if u.lead else [],
                    meta=f"{u.total} MA" if u.total else "", matrix=u.matrix, on=focus == ("u", u.id) and not stelle)
        if depth < levels:
            node.children = stellen(u.positions, "u", u.id, einheit=u.id) + [unit_node(c, depth + 1) for c in u.children]
        else:
            node.more = bool(u.children or u.positions)
        return node

    def company_node(c: Company, depth: int) -> Node:
        node = Node("gesellschaft", f"c:{c.id}", c.name, link(gesellschaft=c.id),
                    lines=[p["name"] for s in c.positions for p in s.people][:6],
                    meta=" · ".join(x for x in (c.location, f"{c.total} MA" if c.total else "") if x),
                    share=share_text(c.share), on=focus == ("c", c.id) and not stelle, logo=c.logo_url)
        if depth < levels:
            node.children = (stellen(c.positions, "c", c.id, gesellschaft=c.id)
                             + [company_node(k, depth + 1) for k in c.children] + [unit_node(u, depth + 1) for u in c.units])
        else:
            node.more = bool(c.children or c.units or c.positions)
        return node

    def bare(kind: str, ident: int) -> Node:  # Knoten darüber, ohne seine übrigen Zweige
        if kind == "c":
            c = companies[ident]
            return Node("gesellschaft", f"c:{c.id}", c.name, link(gesellschaft=c.id),
                        lines=[p["name"] for s in c.positions for p in s.people][:6], share=share_text(c.share),
                        logo=c.logo_url)
        u = by_id[ident]
        return Node("abteilung", f"u:{u.id}", u.name, link(einheit=u.id), lines=[u.lead] if u.lead else [])

    def above(kind: str, ident: int) -> tuple[str, int] | None:
        if kind == "u":
            return by_id[ident].above
        return ("c", companies[ident].above) if companies[ident].above else None

    forest = [company_node(c, 1) for c in company_roots] + [unit_node(u, 1) for u in roots]
    if focus is None:
        return forest, []
    path, current, seen = [], focus, set()
    while current is not None and current not in seen:
        seen.add(current)
        path.append(current)
        current = above(*current)
    crumbs = [((companies[i].name, link(gesellschaft=i)) if k == "c" else (by_id[i].name, link(einheit=i)))
              for k, i in reversed(path)]
    if whole:
        return forest, crumbs
    node = company_node(companies[focus[1]], 1) if focus[0] == "c" else unit_node(by_id[focus[1]], 1)
    if len(path) > 1:
        parent = bare(*path[1])
        parent.children = [node]
        node = parent
    return [node], crumbs


@router.get(PAGE)
async def org_page(request: Request, ansicht: str = "abteilungen", q: str = "", einheit: int | None = None,
                   gesellschaft: int | None = None, stelle: str = "", ebenen: int = 2, bearbeiten: int = 0,
                   art: str = "", user: User = Depends(require("leser")), session: Session = Depends(current_session)):
    ansicht = ansicht if ansicht in ("abteilungen", "personen", "standorte") else "abteilungen"
    q = q.strip()[:100]
    ebenen = max(1, min(6, ebenen))
    stelle = " ".join(stelle.split())[:120]
    editing = bool(bearbeiten) and user.has("redakteur")

    def link(**target) -> str:
        values = {**{k: v for k, v in target.items() if v}, **({"ebenen": ebenen} if ebenen != 2 else {}),
                  **({"bearbeiten": 1} if editing else {})}
        return PAGE + ("?" + urlencode(values) if values else "")

    async with request.app.state.engine.connect() as conn:
        roots, by_id, company_roots, companies = await _units(conn)
        editing = editing or (user.has("redakteur") and not roots and not company_roots)  # leer: gleich anlegen
        pattern = f"%{q}%"
        people = (await conn.execute(text(
            "SELECT p.id, p.name, p.title, p.location, p.email, p.phone, p.source, p.vacant, u.id AS unit_id, "
            "u.name AS unit FROM org_people p LEFT JOIN org_units u ON u.id = p.unit_id "
            "WHERE :q = '' OR p.name ILIKE :p OR p.title ILIKE :p OR u.name ILIKE :p OR p.location ILIKE :p "
            "ORDER BY lower(p.name) LIMIT 2000"), {"q": q, "p": pattern})).mappings().all()
        meta = dict((await conn.execute(text("SELECT key, value FROM meta WHERE key LIKE 'org_%'"))).all())
        detail = company_detail = None
        if einheit in by_id:
            row = (await conn.execute(text(
                "SELECT u.*, l.name AS lead_name, l.title AS lead_title, d.name AS deputy_name, "
                "pu.name AS parent_name, c.name AS company_name FROM org_units u "
                "LEFT JOIN org_people l ON l.id = u.lead_id LEFT JOIN org_people d ON d.id = u.deputy_id "
                "LEFT JOIN org_units pu ON pu.id = u.parent_id LEFT JOIN org_companies c ON c.id = u.company_id "
                "WHERE u.id = :id"), {"id": einheit})).mappings().one()
            members = (await conn.execute(text(
                "SELECT id, name, title, source, vacant, placed FROM org_people WHERE unit_id = :u ORDER BY lower(name)"),
                {"u": einheit})).mappings().all()
            where, params = scope_sql(AccessScope.of(user))  # nur verknüpfte Dokumente, die er auch finden darf
            links = (await conn.execute(text(
                f"SELECT l.id, d.id AS document_id, d.filename, d.ext FROM org_links l JOIN {FROM_DOCUMENTS} "
                f"ON d.id = l.document_id WHERE l.unit_id = :u AND {where} ORDER BY lower(d.filename)"),
                {**params, "u": einheit})).mappings().all()
            owned = (await conn.execute(text(
                "SELECT id, title FROM processes WHERE owner_unit_id = :u ORDER BY lower(title)"),
                {"u": einheit})).mappings().all()
            scoped = (await conn.execute(text(
                "SELECT p.id, p.title FROM process_units pu JOIN processes p ON p.id = pu.process_id "
                "WHERE pu.unit_id = :u ORDER BY lower(p.title)"), {"u": einheit})).mappings().all()
            detail = {"unit": row, "members": members, "links": links, "children": by_id[einheit].children,
                      "total": by_id[einheit].total, "processes": owned, "scoped": scoped,
                      **await _matrix(conn, unit_id=einheit)}
        elif gesellschaft in companies:
            row = (await conn.execute(text(
                "SELECT c.id, c.name, c.source, c.parent_id, c.share, c.location, c.description, c.position, "
                "m.name AS parent_name FROM org_companies c LEFT JOIN org_companies m ON m.id = c.parent_id "
                "WHERE c.id = :id"), {"id": gesellschaft})).mappings().one()
            scoped = (await conn.execute(text(
                "SELECT p.id, p.title, p.variant_of FROM process_companies pc JOIN processes p ON p.id = pc.process_id "
                "WHERE pc.company_id = :c ORDER BY lower(p.title)"), {"c": gesellschaft})).mappings().all()
            company_detail = {"company": row, "node": companies[gesellschaft], "processes": scoped,
                              **await _matrix(conn, company_id=gesellschaft)}
        candidates = []
        if user.has("redakteur"):
            candidates = (await conn.execute(text(
                "SELECT d.id, d.filename FROM documents d JOIN sources s ON s.id = d.source_id WHERE s.kind = 'upload' "
                "ORDER BY lower(d.filename) LIMIT 2000"))).mappings().all()
    focus = ("u", einheit) if detail else ("c", gesellschaft) if company_detail else None
    chart, crumbs = _chart(roots, by_id, company_roots, companies, focus, ebenen, link, stelle, whole=editing)
    owner = by_id[einheit] if detail else companies[gesellschaft] if company_detail else None
    position = next((s for s in owner.positions if s.title.lower() == stelle.lower()), None) if owner and stelle else None
    hits = []
    if q:  # Treffer der Suche zum Anklicken
        hits = [("Gesellschaft", c.name, "", link(gesellschaft=c.id)) for c in companies.values() if q.lower() in c.name.lower()]
        hits += [("Abteilung", u.name, u.lead or "", link(einheit=u.id)) for u in by_id.values()
                 if q.lower() in f"{u.name} {u.lead or ''}".lower()]
        hits += [("Person", p["name"], " · ".join(x for x in (p["title"], p["unit"]) if x),
                  link(einheit=p["unit_id"], stelle=p["title"]) if p["unit_id"] else f"{PAGE}?ansicht=personen&q={q}")
                 for p in people if not p["vacant"] and q.lower() in f"{p['name']} {p['title']}".lower()][:40]
    locations: dict[str, list] = defaultdict(list)
    for person in people:
        if not person["vacant"]:
            locations[person["location"] or "ohne Standort"].append(person)
    synced = datetime.fromisoformat(meta["org_synced_at"]) if meta.get("org_synced_at") else None
    opened, current = set(), focus  # Knoten auf dem Weg zum gewählten: im Baum links aufgeklappt
    while current is not None and f"{current[0]}:{current[1]}" not in opened:
        opened.add(f"{current[0]}:{current[1]}")
        current = by_id[current[1]].above if current[0] == "u" else (
            ("c", companies[current[1]].above) if companies[current[1]].above else None)
    target = {"einheit": einheit if detail else None, "gesellschaft": gesellschaft if company_detail else None,
              "stelle": stelle if position else ""}

    def url(levels: int, edit: bool) -> str:
        values = {**{k: v for k, v in target.items() if v}, **({"ebenen": levels} if levels != 2 else {}),
                  **({"bearbeiten": 1} if edit else {})}
        return PAGE + ("?" + urlencode(values) if values else "")

    kinds = {"u": (("abteilung", "Abteilung"), ("stelle", "Stelle / Person")),
             "c": (("abteilung", "Abteilung"), ("gesellschaft", "Tochtergesellschaft"), ("leitung", "Geschäftsführung")),
             "": (("gesellschaft", "Gesellschaft"), ("abteilung", "Abteilung"))}[focus[0] if focus else ""]
    if position and detail:
        kinds = (("stelle", "Person"),)  # eine Stelle ist gewählt: weitere Person für sie
    art = art if art in dict(kinds) else kinds[0][0]
    return render(request, "org.html", {
        "fewer_url": url(ebenen - 1, editing) if ebenen > 1 else "", "more_url": url(ebenen + 1, editing) if ebenen < 6 else "",
        "toggle_url": url(ebenen, not editing), "kinds": kinds, "hints": HINTS, "art": art,
        "stellen_titles": [s.title for s in owner.positions] if owner else [],
        "ansicht": ansicht, "q": q, "roots": roots, "units": sorted(by_id.values(), key=lambda u: u.name.lower()),
        "company_roots": company_roots, "companies": sorted(companies.values(), key=lambda c: c.name.lower()),
        "chart": chart, "crumbs": crumbs, "hits": hits, "people": people, "ebenen": ebenen, "editing": editing,
        "focus_key": f"{focus[0]}:{focus[1]}" if focus else "", "opened": opened, "stelle": stelle,
        "position": position, "link": link,
        "locations": sorted(locations.items(), key=lambda i: i[0].lower()), "share_text": share_text,
        "detail": detail, "company_detail": company_detail, "synced": synced,
        "synced_from": dict(org.SOURCES).get(meta.get("org_synced_from", ""), ""),
        "source": request.app.state.settings.org_source, "can_edit": user.has("redakteur"),
        "can_sync": user.has("admin"), "candidates": candidates, "initials": initials,
        "all_people": (await _all_people(request)) if user.has("redakteur") and (detail or company_detail) else [],
    }, session=session, active="org")


async def _matrix(conn, *, unit_id: int | None = None, company_id: int | None = None) -> dict:
    """Fachliche Zuständigkeiten einer Abteilung (ausgehend und eingehend) bzw. für eine Gesellschaft (eingehend)."""
    target = "COALESCE(tu.name, tc.name) AS target, m.target_unit_id, m.target_company_id"
    joins = ("LEFT JOIN org_units tu ON tu.id = m.target_unit_id LEFT JOIN org_companies tc ON tc.id = m.target_company_id "
             "JOIN org_units su ON su.id = m.unit_id")
    outgoing = []
    if unit_id is not None:
        outgoing = (await conn.execute(text(
            f"SELECT m.id, m.label, {target} FROM org_matrix m {joins} WHERE m.unit_id = :u ORDER BY lower(m.label)"),
            {"u": unit_id})).mappings().all()
    incoming = (await conn.execute(text(
        f"SELECT m.id, m.label, su.id AS source_id, su.name AS source FROM org_matrix m {joins} "
        "WHERE (CAST(:u AS bigint) IS NOT NULL AND m.target_unit_id = :u) "
        "OR (CAST(:c AS bigint) IS NOT NULL AND m.target_company_id = :c) ORDER BY lower(su.name)"),
        {"u": unit_id, "c": company_id})).mappings().all()
    return {"matrix_out": outgoing, "matrix_in": incoming}


async def _all_people(request: Request):
    async with request.app.state.engine.connect() as conn:
        return (await conn.execute(text(
            "SELECT p.id, p.name, p.title, p.email, u.name AS unit FROM org_people p LEFT JOIN org_units u ON u.id = p.unit_id "
            "WHERE NOT p.vacant ORDER BY lower(p.name)"))).mappings().all()


def _redirect(request: Request, url: str, **message):
    """Nach einem Formular zurück; wer im Bearbeiten-Modus war, bleibt darin."""
    if "bearbeiten=1" in request.headers.get("referer", "") and "bearbeiten=" not in url:
        base = url.partition("#")[0]
        url = f"{base}{'&' if '?' in base else '?'}bearbeiten=1"
    return redirect(url, **message)


# --- Abgleich -----------------------------------------------------------------------------------------

@router.post(PAGE + "/abgleich", dependencies=[Depends(csrf_protect)])
async def sync_now(request: Request, user: User = Depends(require("admin"))):
    try:
        counts = await org.sync(request.app)
    except Exception as exc:
        return _redirect(request, PAGE, error=f"Abgleich fehlgeschlagen: {str(exc)[:240]}")
    return _redirect(request, PAGE, ok=f"Abgeglichen: {counts['personen']} Personen in {counts['abteilungen']} Abteilungen.")


# --- Von Hand pflegen ---------------------------------------------------------------------------------

def _name(value: str, what: str) -> str:
    value = " ".join(value.split())
    if not value or len(value) > 120:
        raise HTTPException(400, f"{what}: bitte 1 bis 120 Zeichen.")
    return value


async def _sibling(conn, name: str, parent: int | None, company: int | None, except_id: int = 0) -> bool:
    """Gibt es an derselben Stelle (gleiche Oberabteilung, gleiche Gesellschaft) schon eine Abteilung dieses Namens?"""
    return (await conn.execute(text(
        "SELECT 1 FROM org_units WHERE lower(name) = lower(:n) AND parent_id IS NOT DISTINCT FROM :p "
        "AND company_id IS NOT DISTINCT FROM :c AND id <> :x"),
        {"n": name, "p": parent, "c": company, "x": except_id})).first() is not None


@router.post(PAGE + "/einheiten", dependencies=[Depends(csrf_protect)])
async def add_unit(request: Request, name: str = Form(""), parent_id: str = Form(""), user: User = EDITOR):
    name = _name(name, "Name der Abteilung")
    async with request.app.state.engine.begin() as conn:
        parent = int(parent_id) if parent_id.isdigit() else None
        if await _sibling(conn, name, parent, None):
            return _redirect(request, PAGE, error=f"Eine Abteilung „{name}“ gibt es dort schon.")
        unit_id = (await conn.execute(text(
            "INSERT INTO org_units (name, source, parent_id, parent_fixed) VALUES (:n, 'hand', :p, true) RETURNING id"),
            {"n": name, "p": parent})).scalar_one()
    log.info("Abteilung angelegt", extra={"by": user.id, "unit_id": unit_id})
    return _redirect(request, _unit_url(unit_id), ok="Abteilung angelegt.")


@router.post(PAGE + "/einheiten/{unit_id}", dependencies=[Depends(csrf_protect)])
async def update_unit(request: Request, unit_id: int, parent_id: str = Form(""), lead_id: str = Form(""),
                      deputy_id: str = Form(""), location: str = Form(""), description: str = Form(""),
                      company_id: str = Form("auto"), name: str = Form(""), position: str = Form(""),
                      user: User = EDITOR):
    """Leitung, Oberabteilung und Gesellschaft „automatisch“ folgen wieder dem Verzeichnis; sonst sind sie fest."""
    parent = int(parent_id) if parent_id.isdigit() else None
    async with request.app.state.engine.begin() as conn:
        unit = (await conn.execute(text("SELECT id, source FROM org_units WHERE id = :id"), {"id": unit_id})).one_or_none()
        if unit is None:
            raise HTTPException(404, "Abteilung nicht gefunden")
        if parent is not None:
            parents = dict((await conn.execute(text("SELECT id, parent_id FROM org_units"))).all())
            parents[unit_id] = parent
            if parent == unit_id or org._cycle(parents, unit_id, parent):
                return _redirect(request, _unit_url(unit_id), error="Eine Abteilung kann nicht unter sich selbst stehen.")
        automatic = unit.source == "verzeichnis"
        company = int(company_id) if company_id.isdigit() else None
        if company is not None and (await conn.execute(text("SELECT 1 FROM org_companies WHERE id = :c"),
                                                       {"c": company})).first() is None:
            company = None
        await conn.execute(text(
            "UPDATE org_units SET company_id = CASE WHEN :ca THEN company_id ELSE :c END, company_fixed = NOT :ca "
            "WHERE id = :id"), {"ca": automatic and company_id == "auto", "c": company, "id": unit_id})
        if unit.source == "hand" and name.strip():  # Namen aus dem Verzeichnis bleiben
            await conn.execute(text("UPDATE org_units SET name = :n WHERE id = :id"),
                               {"n": _name(name, "Name der Abteilung"), "id": unit_id})
        if position.isdigit():
            await conn.execute(text("UPDATE org_units SET position = :p WHERE id = :id"),
                               {"p": min(999, int(position)), "id": unit_id})
        await conn.execute(text(
            "UPDATE org_units SET parent_id = CASE WHEN :pa THEN parent_id ELSE :p END, parent_fixed = NOT :pa, "
            "lead_id = CASE WHEN :la THEN lead_id ELSE :l END, lead_fixed = NOT :la, deputy_id = :d, "
            "location = :loc, description = :desc WHERE id = :id"),
            {"pa": automatic and parent_id == "auto", "p": parent, "la": automatic and lead_id == "auto",
             "l": int(lead_id) if lead_id.isdigit() else None, "d": int(deputy_id) if deputy_id.isdigit() else None,
             "loc": " ".join(location.split())[:120], "desc": description.strip()[:2000], "id": unit_id})
    return _redirect(request, _unit_url(unit_id), ok="Abteilung gespeichert. Leitung und Oberabteilung „aus dem Verzeichnis“ "
                                            "stellt der nächste Abgleich ein." if automatic else "Abteilung gespeichert.")


@router.post(PAGE + "/einheiten/{unit_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_unit(request: Request, unit_id: int, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        done = await conn.execute(text("DELETE FROM org_units WHERE id = :id AND source = 'hand'"), {"id": unit_id})
        # wer aus dem Verzeichnis hierher eingeordnet war, folgt wieder dem Verzeichnis
        await conn.execute(text("UPDATE org_people SET placed = false, title = '' WHERE placed AND unit_id IS NULL"))
    if not done.rowcount:
        return _redirect(request, _unit_url(unit_id), error="Nur von Hand angelegte Abteilungen lassen sich löschen.")
    return _redirect(request, PAGE, ok="Abteilung gelöscht.")


# --- Unternehmensgruppe ---------------------------------------------------------------------------------

def _company_url(company_id: int) -> str:
    return f"{PAGE}?gesellschaft={company_id}#gesellschaft"


def _share(value: str) -> float | None:
    """Beteiligungsquote in Prozent (leer: keine Angabe)."""
    value = value.strip().replace(",", ".").rstrip("%").strip()
    if not value:
        return None
    number = float(value)
    if not 0 < number <= 100:
        raise ValueError
    return round(number, 2)


async def _company_parent(conn, company_id: int | None, parent_id: str) -> int | None:
    parent = int(parent_id) if parent_id.isdigit() else None
    if parent is None:
        return None
    if (await conn.execute(text("SELECT 1 FROM org_companies WHERE id = :p"), {"p": parent})).first() is None:
        raise HTTPException(400, "Diese Muttergesellschaft gibt es nicht.")
    if company_id is not None:
        parents = dict((await conn.execute(text("SELECT id, parent_id FROM org_companies"))).all())
        if parent == company_id or org._cycle({**parents, company_id: parent}, company_id, parent):
            raise ValueError("Eine Gesellschaft kann nicht über sich selbst stehen.")
    return parent


@router.post(PAGE + "/gesellschaften", dependencies=[Depends(csrf_protect)])
async def add_company(request: Request, name: str = Form(""), parent_id: str = Form(""), share: str = Form(""),
                      user: User = EDITOR):
    name = _name(name, "Name der Gesellschaft")
    try:
        quota = _share(share)
    except ValueError:
        return _redirect(request, PAGE, error="Die Beteiligungsquote ist eine Zahl über 0 bis 100.")
    async with request.app.state.engine.begin() as conn:
        if (await conn.execute(text("SELECT 1 FROM org_companies WHERE lower(name) = lower(:n)"), {"n": name})).first():
            return _redirect(request, PAGE, error=f"Eine Gesellschaft „{name}“ gibt es schon.")
        company_id = (await conn.execute(text(
            "INSERT INTO org_companies (name, source, parent_id, share) VALUES (:n, 'hand', :p, :s) RETURNING id"),
            {"n": name, "p": await _company_parent(conn, None, parent_id), "s": quota})).scalar_one()
    log.info("Gesellschaft angelegt", extra={"by": user.id, "company_id": company_id})
    return _redirect(request, _company_url(company_id), ok="Gesellschaft angelegt.")


@router.post(PAGE + "/gesellschaften/{company_id}", dependencies=[Depends(csrf_protect)])
async def update_company(request: Request, company_id: int, name: str = Form(""), parent_id: str = Form(""),
                         share: str = Form(""), location: str = Form(""), description: str = Form(""),
                         position: str = Form("0"), user: User = EDITOR):
    try:
        quota = _share(share)
        number = max(0, min(999, int(position or 0)))
    except ValueError:
        return _redirect(request, _company_url(company_id), error="Quote (über 0 bis 100) und Position sind Zahlen.")
    async with request.app.state.engine.begin() as conn:
        company = (await conn.execute(text("SELECT id, name, source FROM org_companies WHERE id = :id"),
                                      {"id": company_id})).one_or_none()
        if company is None:
            raise HTTPException(404, "Gesellschaft nicht gefunden")
        # Namen aus dem Verzeichnis bleiben, sonst legt der nächste Abgleich sie neu an
        new_name = _name(name, "Name der Gesellschaft") if company.source == "hand" else company.name
        if (await conn.execute(text("SELECT 1 FROM org_companies WHERE lower(name) = lower(:n) AND id <> :id"),
                               {"n": new_name, "id": company_id})).first():
            return _redirect(request, _company_url(company_id), error=f"Eine Gesellschaft „{new_name}“ gibt es schon.")
        try:
            parent = await _company_parent(conn, company_id, parent_id)
        except ValueError as exc:
            return _redirect(request, _company_url(company_id), error=str(exc))
        await conn.execute(text(
            "UPDATE org_companies SET name = :n, parent_id = :p, share = :s, location = :l, description = :d, "
            "position = :pos WHERE id = :id"),
            {"n": new_name, "p": parent, "s": quota, "l": " ".join(location.split())[:120],
             "d": description.strip()[:2000], "pos": number, "id": company_id})
    return _redirect(request, _company_url(company_id), ok="Gesellschaft gespeichert.")


@router.get(PAGE + "/gesellschaften/{company_id}/logo")
async def company_logo(request: Request, company_id: int, user: User = Depends(require("leser"))):
    async with request.app.state.engine.connect() as conn:
        row = (await conn.execute(text("SELECT logo, logo_type FROM org_companies WHERE id = :id AND logo IS NOT NULL"),
                                  {"id": company_id})).one_or_none()
    if row is None:
        raise HTTPException(404, "Kein Logo")
    # die Adresse trägt die Version: ein neues Logo hat eine neue Adresse
    return Response(bytes(row.logo), media_type=row.logo_type,
                    headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})


@router.post(PAGE + "/gesellschaften/{company_id}/logo", dependencies=[Depends(csrf_protect)])
async def upload_logo(request: Request, company_id: int, logo: UploadFile | None = File(None), user: User = EDITOR):
    data = await logo.read(LOGO_MAX + 1) if logo is not None else b""
    kind = logo_type(data)
    if not data or len(data) > LOGO_MAX or kind is None:
        return _redirect(request, _company_url(company_id), error="Bitte ein Bild wählen: PNG, JPEG, GIF oder WebP, höchstens 1 MB.")
    async with request.app.state.engine.begin() as conn:
        done = await conn.execute(text(
            "UPDATE org_companies SET logo = :d, logo_type = :t, logo_version = logo_version + 1 WHERE id = :id"),
            {"d": data, "t": kind, "id": company_id})
    if not done.rowcount:
        raise HTTPException(404, "Gesellschaft nicht gefunden")
    log.info("Logo hochgeladen", extra={"by": user.id, "company_id": company_id, "bytes": len(data)})
    return _redirect(request, _company_url(company_id), ok="Logo gespeichert.")


@router.post(PAGE + "/gesellschaften/{company_id}/logo/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_logo(request: Request, company_id: int, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        await conn.execute(text("UPDATE org_companies SET logo = NULL, logo_type = '' WHERE id = :id"), {"id": company_id})
    return _redirect(request, _company_url(company_id), ok="Logo entfernt.")


@router.post(PAGE + "/gesellschaften/{company_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_company(request: Request, company_id: int, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        done = await conn.execute(text("DELETE FROM org_companies WHERE id = :id AND source = 'hand'"), {"id": company_id})
    if not done.rowcount:
        return _redirect(request, _company_url(company_id), error="Nur von Hand angelegte Gesellschaften lassen sich löschen.")
    return _redirect(request, PAGE, ok="Gesellschaft gelöscht.")


@router.post(PAGE + "/einheiten/{unit_id}/matrix", dependencies=[Depends(csrf_protect)])
async def add_matrix(request: Request, unit_id: int, target: str = Form(""), label: str = Form(""),
                     user: User = EDITOR):
    """Fachliche Zuständigkeit: Ziel 'u:12' (Abteilung) oder 'c:3' (Gesellschaft)."""
    kind, _, number = target.partition(":")
    if kind not in ("u", "c") or not number.isdigit() or (kind == "u" and int(number) == unit_id):
        return _redirect(request, _unit_url(unit_id), error="Bitte eine andere Abteilung oder eine Gesellschaft wählen.")
    table = "org_units" if kind == "u" else "org_companies"
    async with request.app.state.engine.begin() as conn:
        if (await conn.execute(text("SELECT 1 FROM org_units WHERE id = :u"), {"u": unit_id})).first() is None or (
                await conn.execute(text(f"SELECT 1 FROM {table} WHERE id = :t"), {"t": int(number)})).first() is None:
            raise HTTPException(404, "Nicht gefunden")
        await conn.execute(text(
            "INSERT INTO org_matrix (unit_id, target_unit_id, target_company_id, label) VALUES (:u, :tu, :tc, :l)"),
            {"u": unit_id, "tu": int(number) if kind == "u" else None, "tc": int(number) if kind == "c" else None,
             "l": " ".join(label.split())[:120]})
    return _redirect(request, _unit_url(unit_id), ok="Fachliche Zuständigkeit eingetragen.")


@router.post(PAGE + "/matrix/{matrix_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_matrix(request: Request, matrix_id: int, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        unit_id = (await conn.execute(text("DELETE FROM org_matrix WHERE id = :id RETURNING unit_id"),
                                      {"id": matrix_id})).scalar_one_or_none()
    return _redirect(request, _unit_url(unit_id) if unit_id else PAGE, ok="Fachliche Zuständigkeit entfernt.")


# --- Schnell anlegen ------------------------------------------------------------------------------------

def _entries(lines: str) -> list[tuple[str, list[str]]]:
    """Je Zeile „Bezeichnung: Name, Name“ bzw. nur „Bezeichnung“ -> (Bezeichnung, Namen)."""
    entries = []
    for line in lines.splitlines()[:200]:
        head, _, rest = line.partition(":")
        head = " ".join(head.split())[:120]
        if head:
            entries.append((head, [n for n in (" ".join(x.split())[:120] for x in rest.split(",")) if n]))
    return entries


@router.post(PAGE + "/anlegen", dependencies=[Depends(csrf_protect)])
async def quick_add(request: Request, parent: str = Form(""), kind: str = Form("abteilung"), lines: str = Form(""),
                    name: str = Form(""), title: str = Form(""), person: str = Form(""), share: str = Form(""),
                    stelle: str = Form(""), user: User = EDITOR):
    """Unter dem gewählten Knoten anlegen. Entweder ein Eintrag über die Felder der Leiste „Hinzufügen“ (name, title,
    person, share) oder mehrere auf einmal über lines, einer je Zeile:
    abteilung – Abteilungen (unter einer Gesellschaft, einer Abteilung oder ganz oben);
    gesellschaft – Gesellschaften, optional „Name | Quote“; stelle – „Bezeichnung: Name, Name“ in einer Abteilung
    (ohne Namen: unbesetzt); leitung – Geschäftsführung einer Gesellschaft, „Name“ oder „Bezeichnung: Name, Name“."""
    scope, _, number = parent.partition(":")
    parent_id = int(number) if number.isdigit() else None
    target = (f"{PAGE}?einheit={parent_id}" if scope == "u" else f"{PAGE}?gesellschaft={parent_id}") if parent_id else PAGE
    if not lines.strip():  # ein Eintrag aus der Leiste: danach steht die Leiste wieder bereit, mit derselben Art
        plain = {"name": name.replace("|", " ").replace(":", " "), "title": title.replace(":", " "),
                 "person": person.replace(",", " "), "leader": name.replace(",", " ")}
        lines = {"abteilung": plain["name"], "gesellschaft": f"{plain['name']} | {share}" if plain["name"].strip() else "",
                 "stelle": f"{plain['title']}: {plain['person']}" if plain["title"].strip() else "",
                 "leitung": f"{plain['title'].strip() or 'Geschäftsführung'}: {plain['leader']}" if name.strip() else "",
                 }.get(kind, "")
        target += ("&" if "?" in target else "?") + urlencode(
            {"bearbeiten": 1, "art": kind, **({"stelle": " ".join(stelle.split())} if stelle.strip() else {})})
    valid = {"abteilung": ("", "c", "u"), "gesellschaft": ("", "c"), "stelle": ("u",), "leitung": ("c",)}
    if kind not in valid or (scope if parent_id else "") not in valid[kind]:
        return _redirect(request, target, error="Das lässt sich hier nicht anlegen.")
    created = skipped = 0
    async with request.app.state.engine.begin() as conn:
        table = {"u": "org_units", "c": "org_companies"}.get(scope)
        if parent_id and (await conn.execute(text(f"SELECT 1 FROM {table} WHERE id = :id"), {"id": parent_id})).first() is None:
            raise HTTPException(404, "Nicht gefunden")
        if kind == "abteilung":
            unit_parent, company = (parent_id, None) if scope == "u" else (None, parent_id)
            for name, _ in _entries(lines.replace(":", " ")):
                if await _sibling(conn, name, unit_parent, company):
                    skipped += 1
                    continue
                await conn.execute(text(
                    "INSERT INTO org_units (name, source, parent_id, parent_fixed, company_id, company_fixed, position) "
                    "SELECT :n, 'hand', :p, true, :c, true, COALESCE(max(position), 0) + 1 FROM org_units "
                    "WHERE parent_id IS NOT DISTINCT FROM :p AND company_id IS NOT DISTINCT FROM :c"),
                    {"n": name, "p": unit_parent, "c": company})
                created += 1
        elif kind == "gesellschaft":
            for line in lines.splitlines()[:200]:
                name, _, quota = line.partition("|")
                name = " ".join(name.split())[:120]
                if not name:
                    continue
                try:
                    share = _share(quota)
                except ValueError:
                    share = None
                if (await conn.execute(text("SELECT 1 FROM org_companies WHERE lower(name) = lower(:n)"), {"n": name})).first():
                    skipped += 1
                    continue
                await conn.execute(text(
                    "INSERT INTO org_companies (name, source, parent_id, share, position) SELECT :n, 'hand', :p, :s, "
                    "COALESCE(max(position), 0) + 1 FROM org_companies"), {"n": name, "p": parent_id, "s": share})
                created += 1
        elif kind == "stelle":
            for title, names in _entries(lines):
                for name in names or [""]:
                    # eine Person aus dem Verzeichnis wird hierher eingeordnet (und bleibt beim Abgleich hier);
                    # wer schon von Hand angelegt ist und noch in keiner Abteilung steht (z. B. als Geschäftsführung),
                    # zieht ein, statt doppelt zu entstehen
                    person = None
                    for pick, fixed in (("source <> 'hand'", "true"), ("source = 'hand' AND unit_id IS NULL", "false")):
                        if name and person is None:
                            person = (await conn.execute(text(
                                f"UPDATE org_people SET title = :t, unit_id = :u, placed = {fixed} WHERE id = ("
                                f"SELECT id FROM org_people WHERE {pick} AND NOT vacant AND lower(name) = lower(:n) "
                                "ORDER BY placed, id LIMIT 1) RETURNING id"),
                                {"n": name, "t": title, "u": parent_id})).scalar_one_or_none()
                    if person is None:
                        person = (await conn.execute(text(
                            "INSERT INTO org_people (source, name, title, unit_id, vacant) VALUES ('hand', :n, :t, :u, :v) "
                            "RETURNING id"), {"n": name or "unbesetzt", "t": title, "u": parent_id, "v": not name})).scalar_one()
                    created += 1
                    if name and LEAD_TITLE.search(title):  # hat die Abteilung noch keine Leitung: diese
                        await conn.execute(text("UPDATE org_units SET lead_id = :p, lead_fixed = true WHERE id = :u "
                                                "AND lead_id IS NULL"), {"p": person, "u": parent_id})
        else:  # Geschäftsführung: vorhandene Person gleichen Namens nehmen, sonst von Hand anlegen
            for head, names in _entries(lines):
                title, names = (head, names) if names else ("Geschäftsführung", [head])
                for name in names:
                    person = (await conn.execute(text(
                        "SELECT id FROM org_people WHERE lower(name) = lower(:n) AND NOT vacant "
                        "ORDER BY (source = 'hand'), id LIMIT 1"), {"n": name})).scalar_one_or_none()
                    if person is None:
                        person = (await conn.execute(text(
                            "INSERT INTO org_people (source, name, title) VALUES ('hand', :n, :t) RETURNING id"),
                            {"n": name, "t": title})).scalar_one()
                    done = await conn.execute(text(
                        "INSERT INTO org_company_leads (company_id, person_id, title) VALUES (:c, :p, :t) "
                        "ON CONFLICT (company_id, person_id) DO UPDATE SET title = EXCLUDED.title"),
                        {"c": parent_id, "p": person, "t": title})
                    created += done.rowcount
    if not created and not skipped:
        return _redirect(request, target, error="Bitte mindestens eine Zeile eintragen.")
    log.info("Organigramm ergänzt", extra={"by": user.id, "art": kind, "anzahl": created})
    return _redirect(request, target, ok=f"{created} angelegt." + (f" {skipped} gab es dort schon." if skipped else ""))


@router.post(PAGE + "/leitung/{lead_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_lead(request: Request, lead_id: int, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        row = (await conn.execute(text("DELETE FROM org_company_leads WHERE id = :id RETURNING company_id, person_id"),
                                  {"id": lead_id})).one_or_none()
        if row:  # eine nur dafür von Hand angelegte Person geht mit
            await conn.execute(text(
                "DELETE FROM org_people p WHERE p.id = :p AND p.source = 'hand' AND p.unit_id IS NULL "
                "AND NOT EXISTS (SELECT 1 FROM org_company_leads l WHERE l.person_id = p.id)"), {"p": row.person_id})
    return _redirect(request, _company_url(row.company_id) if row else PAGE, ok="Entfernt.")


@router.post(PAGE + "/personen", dependencies=[Depends(csrf_protect)])
async def add_person(request: Request, name: str = Form(""), title: str = Form(""), unit_id: str = Form(""),
                     user: User = EDITOR):
    name = _name(name, "Name")
    unit = int(unit_id) if unit_id.isdigit() else None
    async with request.app.state.engine.begin() as conn:
        await conn.execute(text("INSERT INTO org_people (source, name, title, unit_id) VALUES ('hand', :n, :t, :u)"),
                           {"n": name, "t": " ".join(title.split())[:120], "u": unit})
    return _redirect(request, _unit_url(unit) if unit else f"{PAGE}?ansicht=personen", ok="Position angelegt.")


@router.post(PAGE + "/personen/{person_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_person(request: Request, person_id: int, unit_id: str = Form(""), user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        done = await conn.execute(text("DELETE FROM org_people WHERE id = :id AND source = 'hand'"), {"id": person_id})
        if not done.rowcount:  # aus dem Verzeichnis und von Hand eingeordnet: wieder dem Verzeichnis überlassen
            done = await conn.execute(text(
                "WITH old AS (SELECT id, unit_id FROM org_people WHERE id = :id AND placed), "
                "lead AS (UPDATE org_units u SET lead_id = NULL, lead_fixed = false FROM old "
                "WHERE u.id = old.unit_id AND u.lead_id = old.id) "
                "UPDATE org_people p SET placed = false, unit_id = NULL, title = '' FROM old WHERE p.id = old.id"),
                {"id": person_id})
    target = _unit_url(int(unit_id)) if unit_id.isdigit() else f"{PAGE}?ansicht=personen"
    if not done.rowcount:
        return _redirect(request, target, error="Personen aus dem Verzeichnis lassen sich nur dort entfernen.")
    return _redirect(request, target, ok="Position entfernt.")


@router.post(PAGE + "/einheiten/{unit_id}/dokumente", dependencies=[Depends(csrf_protect)])
async def link_document(request: Request, unit_id: int, document: str = Form(""), user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        doc_id = (await conn.execute(text(
            "SELECT d.id FROM documents d JOIN sources s ON s.id = d.source_id WHERE s.kind = 'upload' "
            "AND (CAST(d.id AS text) = :v OR lower(d.filename) = lower(:v)) ORDER BY d.id LIMIT 1"),
            {"v": document.strip()})).scalar_one_or_none()
        if doc_id is None:
            return _redirect(request, _unit_url(unit_id), error="Dieses Dokument gibt es in der Ablage nicht.")
        await conn.execute(text("INSERT INTO org_links (unit_id, document_id) VALUES (:u, :d) ON CONFLICT DO NOTHING"),
                           {"u": unit_id, "d": doc_id})
    return _redirect(request, _unit_url(unit_id), ok="Dokument verknüpft.")


@router.post(PAGE + "/verknuepfungen/{link_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def unlink(request: Request, link_id: int, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        unit_id = (await conn.execute(text("DELETE FROM org_links WHERE id = :id RETURNING unit_id"),
                                      {"id": link_id})).scalar_one_or_none()
    return _redirect(request, _unit_url(unit_id) if unit_id else PAGE, ok="Verknüpfung entfernt.")
