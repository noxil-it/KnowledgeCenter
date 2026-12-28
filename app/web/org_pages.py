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

from app import audit, org, photos, productindex, syncjobs, titles, topics, virus
from app import processes as proc
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.connections import connection_url
from app.digits import is_number
from app.search.fulltext import FROM_DOCUMENTS, AccessScope, scope_sql
from app.storage import UploadError
from app.web import topic_pages
from app.web.common import IntOrZero, OptInt, redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.org")
EDITOR = Depends(require("org.edit"))
PAGE = "/organigramm"


@dataclass
class Stelle:
    """Stelle einer Abteilung (alle Personen mit derselben Bezeichnung) bzw. Geschäftsführung einer Gesellschaft."""
    title: str
    people: list = field(default_factory=list)
    lead: bool = False
    vacant: list = field(default_factory=list)  # Platzhalter „unbesetzt“ (zum Entfernen)
    raw: str = ""  # die Bezeichnung, wie sie gespeichert ist (leer bei „Ohne Bezeichnung“)


@dataclass
class Post:
    """Position: eine einzelne Rolle ohne eigene Abteilung, unter einer Abteilung, einer Gesellschaft oder ganz oben."""
    id: int
    name: str
    order: int
    people: list = field(default_factory=list)  # ohne Person: unbesetzt
    above: tuple[str, int] | None = None  # ("u", id) oder ("c", id)

    @property
    def person(self) -> dict | None:
        """Die erste Person (die Schnittstelle nennt sie neben der ganzen Liste)."""
        return self.people[0] if self.people else None

    @property
    def person_name(self) -> str:
        return ", ".join(p["full_name"] for p in self.people)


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
    lead_full: str | None = None  # Leitung mit Titel (Anzeige); lead ist der Name allein
    children: list["Unit"] = field(default_factory=list)
    positions: list[Stelle] = field(default_factory=list)
    posts: list[Post] = field(default_factory=list)  # Positionen direkt in der Abteilung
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
    posts: list[Post] = field(default_factory=list)  # Positionen direkt in der Gesellschaft
    above: int | None = None
    total: int = 0
    logo: int = 0  # Version des Logos, 0: keins
    group: bool = False  # Gruppe: fasst Gesellschaften zusammen (von Hand angelegt), siehe set_members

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
    kind: str  # gesellschaft, abteilung, stelle, position
    key: str  # c:3, u:12, p:7, s:…
    title: str
    url: str
    lines: list[str] = field(default_factory=list)  # Namen im Kasten (Leitung, Geschäftsführung)
    people: list[str] = field(default_factory=list)  # Personen einer Stelle, unter dem Kasten
    meta: str = ""
    share: str = ""
    matrix: int = 0
    lead: bool = False
    logo: str = ""
    group: bool = False  # Kasten einer Gruppe statt einer Gesellschaft
    leaf: bool = False  # hat nie etwas unter sich (Stelle, Position, Abteilung ohne Stellen und Unterabteilungen)
    open: bool = True  # aufgeklappt
    depth: int = 0  # Ebene im Baum, die Spitze ist 1 (für „Ebenen“ im Browser)
    units: int = 0  # Gesellschaften, Abteilungen und Positionen darunter
    count: str = ""  # was eingeklappt verborgen ist: „5 Einheiten · 23 MA“
    stack: list["Node"] = field(default_factory=list)  # Kinder ohne Unterknoten, als Liste untereinander
    hang: bool = False  # alles darunter hängt als eingerückte Liste (zu breite Diagramme)
    on: bool = False
    children: list["Node"] = field(default_factory=list)


def share_text(value) -> str:
    """Beteiligungsquote ohne überflüssige Nachkommastellen: 100, 51, 25,1."""
    return f"{float(value):g}".replace(".", ",") if value is not None else ""


def initials(name: str | None) -> str:
    parts = [p for p in titles.bare((name or "").replace(",", " ")).split() if p[:1].isalpha()]
    return "".join(p[0] for p in (parts[:1] + parts[-1:] if len(parts) > 1 else parts)).upper() or "?"


def _unit_url(unit_id: int) -> str:
    return f"{PAGE}?einheit={unit_id}#einheit"


def _stellen(people: list, lead_id: int | None) -> list[Stelle]:
    """Personen einer Abteilung nach Bezeichnung zu Stellen zusammenfassen; die Stelle der Leitung zuerst. Leitung
    ist die Stelle, an der die Person ihren Platz hat, nicht eine, an der sie zusätzlich steht."""
    groups: dict[str, Stelle] = {}
    for p in people:
        title = _title(p["title"])
        stelle = groups.setdefault(title.lower(), Stelle(title or "Ohne Bezeichnung", raw=title))
        (stelle.vacant if p["vacant"] else stelle.people).append(p)
        stelle.lead = stelle.lead or (p["id"] == lead_id and not p["assignment_id"])
    return sorted(groups.values(), key=lambda s: (not s.lead, s.title.lower()))


def _title(value: str | None) -> str:
    return " ".join((value or "").split())


async def _units(conn) -> tuple[list[Unit], dict[int, Unit], list[Company], dict[int, Company], dict[int, Post]]:
    """Baum: Gesellschaften (mit Töchtern und ihren Abteilungen), dazu Abteilungen ohne Gesellschaft. Eine
    Abteilung ohne eigene Gesellschaft gehört zu der ihrer Oberabteilung; wechselt die Gesellschaft, steht die
    Abteilung unter ihrer Gesellschaft statt unter der Oberabteilung. Dazu alle Positionen; die ohne Abteilung und
    Gesellschaft (above ist leer) stehen ganz oben."""
    rows = await conn.execute(text(
        "SELECT u.id, u.name, u.source, u.parent_id, u.location, u.company_id, u.lead_id, l.name AS lead, "
        f"{org.display_name('l')} AS lead_full, "
        "l.title AS lead_title, (SELECT count(*) FROM org_people p WHERE p.unit_id = u.id AND NOT p.vacant AND NOT p.hidden) AS staff, "
        "(SELECT count(*) FROM org_matrix m WHERE m.unit_id = u.id) AS matrix "
        "FROM org_units u LEFT JOIN org_people l ON l.id = u.lead_id AND NOT l.hidden "
        "WHERE NOT u.hidden ORDER BY u.position, lower(u.name)"))
    by_id = {r.id: Unit(r.id, r.name, r.source, r.parent_id, r.lead, r.lead_title, r.staff, r.location, r.company_id,
                        r.matrix, r.lead_id, r.lead_full) for r in rows}
    companies = {r.id: Company(r.id, r.name, r.source, r.parent_id, r.share, r.location, logo=r.logo, group=r.is_group)
                 for r in await conn.execute(text(
                     "SELECT id, name, source, parent_id, share, location, CASE WHEN logo IS NULL THEN 0 ELSE logo_version "
                     "END AS logo, is_group FROM org_companies WHERE NOT hidden ORDER BY position, lower(name)"))}
    staff: dict[int, list] = defaultdict(list)
    placed = set()  # (Abteilung, Stelle, Person): wo jemand seinen Platz hat
    for p in (await conn.execute(text(
            "SELECT p.id, p.name, p.title, p.unit_id, p.source, p.vacant, p.placed, p.email, p.phone, p.location, "
            f"NULL AS assignment_id, {org.display_name('p')} AS full_name, "
            f"ph.id AS photo_id, ph.version AS photo_v FROM org_people p {photos.JOIN.format(p='p')} "
            "WHERE p.unit_id IS NOT NULL AND NOT p.hidden ORDER BY lower(p.name)"))).mappings():
        staff[p["unit_id"]].append(p)
        placed.add((p["unit_id"], _title(p["title"]).lower(), p["id"]))
    # wer zusätzlich an einer Stelle steht (org_assignments); bringt der Abgleich jemanden genau dorthin, zählt er einmal
    for p in (await conn.execute(text(
            "SELECT p.id, p.name, a.title, a.unit_id, p.source, false AS vacant, p.placed, p.email, p.phone, p.location, "
            f"a.id AS assignment_id, {org.display_name('p')} AS full_name, "
            f"ph.id AS photo_id, ph.version AS photo_v FROM org_assignments a JOIN org_people p ON p.id = a.person_id "
            f"AND NOT p.hidden AND NOT p.vacant {photos.JOIN.format(p='p')} WHERE a.unit_id IS NOT NULL"))).mappings():
        if (p["unit_id"], _title(p["title"]).lower(), p["id"]) not in placed:
            staff[p["unit_id"]].append(p)
    for unit in by_id.values():
        members = sorted(staff.get(unit.id, []), key=lambda p: p["name"].lower())
        unit.positions = _stellen(members, unit.lead_id)
        unit.staff = len({p["id"] for p in members if not p["vacant"]})
    leads: dict[int, dict[str, Stelle]] = defaultdict(dict)
    for p in (await conn.execute(text(
            "SELECT cl.id AS lead_id, cl.company_id, cl.title AS lead_title, p.id, p.name, p.title, p.source, p.email, "
            f"p.phone, p.location, {org.display_name('p')} AS full_name, ph.id AS photo_id, ph.version AS photo_v "
            "FROM org_company_leads cl JOIN org_people p ON p.id = cl.person_id AND NOT p.hidden "
            f"{photos.JOIN.format(p='p')} ORDER BY lower(cl.title), lower(p.name)"))).mappings():
        leads[p["company_id"]].setdefault(p["lead_title"].lower(),
                                          Stelle(p["lead_title"], lead=True, raw=p["lead_title"])).people.append(p)
    for company_id, stellen in leads.items():
        if company_id in companies:
            companies[company_id].positions = list(stellen.values())

    posts = {}
    for o in (await conn.execute(text(
            "SELECT o.id, o.name, o.unit_id, o.company_id, o.position, p.id AS person_id, p.name AS person, p.email, "
            f"p.phone, p.location, {org.display_name('p')} AS full_name, ph.id AS photo_id, ph.version AS photo_v "
            "FROM org_positions o LEFT JOIN org_people p ON p.id = o.person_id AND NOT p.vacant AND NOT p.hidden "
            f"{photos.JOIN.format(p='p')} ORDER BY o.position, lower(o.name), o.id"))).mappings():
        person = {"id": o["person_id"], "name": o["person"], "full_name": o["full_name"], "email": o["email"], "phone": o["phone"],
                  "location": o["location"], "photo_id": o["photo_id"], "photo_v": o["photo_v"]} if o["person_id"] else None
        post = posts[o["id"]] = Post(o["id"], o["name"], o["position"], [person] if person else [])
        if o["unit_id"] in by_id:
            by_id[o["unit_id"]].posts.append(post)
            post.above = ("u", o["unit_id"])
        elif o["company_id"] in companies:
            companies[o["company_id"]].posts.append(post)
            post.above = ("c", o["company_id"])
    for a in (await conn.execute(text(  # weitere Personen einer Position, in der Reihenfolge, in der sie dazukamen
            f"SELECT a.position_id, p.id, p.name, {org.display_name('p')} AS full_name, p.email, p.phone, p.location, "
            "ph.id AS photo_id, ph.version AS photo_v "
            "FROM org_assignments a JOIN org_people p ON p.id = a.person_id AND NOT p.vacant AND NOT p.hidden "
            f"{photos.JOIN.format(p='p')} WHERE a.position_id IS NOT NULL ORDER BY a.id"))).mappings():
        post = posts.get(a["position_id"])
        if post and a["id"] not in {p["id"] for p in post.people}:
            post.people.append({k: a[k] for k in ("id", "name", "full_name", "email", "phone", "location", "photo_id",
                                                  "photo_v")})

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

    def unit_people(unit: Unit, seen: frozenset = frozenset()) -> set[int]:
        """Alle Personen der Abteilung mit ihren Positionen und Unterabteilungen; jede einmal."""
        if unit.id in seen:
            return set()
        own = {p["id"] for p in staff.get(unit.id, []) if not p["vacant"]} | {p["id"] for o in unit.posts for p in o.people}
        people = own.union(*(unit_people(c, seen | {unit.id}) for c in unit.children))
        unit.total = len(people)
        return people

    def company_people(company: Company) -> set[int]:
        """Alle Personen der Gesellschaft: ihre Abteilungen, Positionen, ihre Geschäftsführung und ihre Töchter; jede einmal."""
        people = {p["id"] for s in company.positions for p in s.people} | {p["id"] for o in company.posts for p in o.people}
        for unit in company.units:
            people |= unit_people(unit)
        for child in company.children:
            people |= company_people(child)
        company.total = len(people)
        return people

    for unit in roots:
        unit_people(unit)
    for company in company_roots:
        company_people(company)
    return roots, by_id, company_roots, companies, posts


HINTS = {  # Platzhalter im Feld „Schnell anlegen“
    "abteilung": "eine je Zeile, z. B.\nFinanzen\nIT",
    "gesellschaft": "eine je Zeile, Quote optional:\nBeispiel Service GmbH | 51",
    "gruppe": "eine je Zeile, z. B.\nBeispiel Gruppe",
    "stelle": "Bezeichnung: Personen, z. B.\nLeitung IT: A. Muster\nSystemadministration: B. Beispiel, C. Kurz\nAusbildung",
    "leitung": "ein Name je Zeile, oder\nGeschäftsführung: A. Muster, B. Beispiel",
    "position": "Bezeichnung: Personen, z. B.\nDatenschutz: A. Muster\nErsthelfer: B. Beispiel, C. Kurz\nStabsstelle Recht",
}
# Bezeichnungen, die eine Leitung meinen (beim schnellen Anlegen wird die Person Leitung der Abteilung)
LEAD_TITLE = re.compile(r"\b((abteilungs|bereichs|team|gruppen|werks|betriebs|standort)?leit(er|erin|ung)"
                        r"|geschäftsführ\w*|vorstand|head)\b", re.IGNORECASE)
MAX_NAMES = 12  # so viele Personen stehen höchstens unter einer Stelle und in einer Position


MAX_COLUMNS = 16  # breiter wird ein Baum nicht: erst stehen Blätter als Liste, dann hängen tiefere Ebenen eingerückt


def _chart(roots, by_id, company_roots, companies, posts, focus: tuple[str, int] | None, levels: int | None, link,
           stelle: str = "", editing: bool = False) -> tuple[list[Node], list[tuple[str, str]]]:
    """Kästen für die Anzeige. Was gewählt ist, bestimmt den Ausschnitt:
    nichts – der ganze Aufbau; eine Gesellschaft – nur sie mit dem, was unter ihr steht; eine Abteilung – nur sie mit
    allem darunter, ganz aufgeklappt; eine Stelle oder Position – der Knoten darüber und darunter nur sie mit ihren
    Personen. Aufgeklappt sind so viele Ebenen wie gewünscht (levels), gezählt ab der Spitze des Ausschnitts; ohne
    Angabe zwei, bei einer Abteilung alle. Was darunter liegt, ist eingeklappt und lässt sich im Bild aufklappen. Dazu
    der Pfad von der Spitze bis zum gewählten Knoten.

    Beim Bearbeiten bleibt der ganze Aufbau stehen und ist aufgeklappt; Stellen zeigt dann nur der gewählte Knoten, damit
    das Bild bei vielen Personen lesbar bleibt. Kinder ohne eigene Unterknoten stehen nebeneinander; erst wenn ein Baum
    breiter als MAX_COLUMNS Spalten wäre, stehen sie als Liste untereinander (Node.stack), und reicht das nicht, hängen
    seine tieferen Ebenen als eingerückte Liste (Node.hang). Das richtet sich nach dem ganzen Aufbau, nicht nach dem,
    was aufgeklappt ist (siehe _fit)."""
    path, current = [], focus
    while current is not None and current not in path:
        path.append(current)
        current = _above(by_id, companies, posts, *current)
    expand = False  # alles aufgeklappt (Ausschnitt einer Abteilung, solange keine Zahl der Ebenen gewählt ist)
    base = levels or 2

    def names_of(people: list) -> list[str]:
        names = [p["full_name"] for p in people]
        return (names[:MAX_NAMES] + ([f"+ {len(names) - MAX_NAMES} weitere"] if len(names) > MAX_NAMES else [])) or ["unbesetzt"]

    def stelle_node(s: Stelle, owner: str, **target) -> Node:
        return Node("stelle", f"s:{owner}:{s.title}", s.title, link(stelle=s.title, **target), people=names_of(s.people),
                    lead=s.lead, leaf=True,
                    on=bool(focus) and f"{focus[0]}:{focus[1]}" == owner and stelle.lower() == s.title.lower())

    def stellen(positions: list[Stelle], kind: str, ident: int, **target) -> list[Node]:
        if editing and focus != (kind, ident):
            return []
        return [stelle_node(s, f"{kind}:{ident}", **target) for s in positions]

    def post_node(o: Post) -> Node:
        return Node("position", f"p:{o.id}", o.name, link(position=o.id), lines=names_of(o.people),
                    on=focus == ("p", o.id), leaf=True)

    def finish(node: Node, children: list[Node], ident: tuple[str, int], depth: int, total: int) -> Node:
        """Kinder einhängen; ob aufgeklappt und was eingeklappt verborgen ist."""
        node.children = children
        node.units = sum(1 + c.units for c in (*children, *node.stack) if c.kind != "stelle")
        node.depth = depth
        for child in (*children, *node.stack):
            child.depth = child.depth or depth + 1  # Blätter (Stellen, Positionen) kennen ihre Ebene sonst nicht
        node.open = editing or expand or depth < base
        jobs = sum(1 for c in (*children, *node.stack) if c.kind == "stelle")
        hidden = (f"{node.units} {'Einheit' if node.units == 1 else 'Einheiten'}" if node.units
                  else f"{jobs} {'Stelle' if jobs == 1 else 'Stellen'}")
        node.count = hidden + (f" · {total} MA" if total else "")
        return node

    def unit_node(u: Unit, depth: int, only: list[Node] | None = None) -> Node:
        """only: statt allem, was unter der Abteilung steht, nur diese Kästen (Ausschnitt einer Stelle oder Position)."""
        node = Node("abteilung", f"u:{u.id}", u.name, link(einheit=u.id), lines=[u.lead_full] if u.lead_full else [],
                    meta=f"{u.total} MA" if u.total else "", matrix=u.matrix, on=focus == ("u", u.id) and not stelle,
                    leaf=not (u.children or u.positions or u.posts))
        children = only if only is not None else (
            stellen(u.positions, "u", u.id, einheit=u.id) + [post_node(o) for o in u.posts]
            + [unit_node(c, depth + 1) for c in u.children])
        return finish(node, children, ("u", u.id), depth, u.total)

    def company_node(c: Company, depth: int, only: list[Node] | None = None) -> Node:
        node = Node("gesellschaft", f"c:{c.id}", c.name, link(gesellschaft=c.id),
                    lines=[p["full_name"] for s in c.positions for p in s.people][:6],
                    meta=" · ".join(x for x in (c.location, f"{c.total} MA" if c.total else "") if x),
                    share=share_text(c.share), on=focus == ("c", c.id) and not stelle, logo=c.logo_url, group=c.group)
        children = only if only is not None else (
            stellen(c.positions, "c", c.id, gesellschaft=c.id) + [post_node(o) for o in c.posts]
            + [company_node(k, depth + 1) for k in c.children] + [unit_node(u, depth + 1) for u in c.units])
        return finish(node, children, ("c", c.id), depth, c.total)

    def above_with(parent: tuple[str, int], leaf: Node) -> Node:
        """Der Knoten darüber und darunter nur dieser eine Kasten."""
        kind, ident = parent
        return company_node(companies[ident], 1, [leaf]) if kind == "c" else unit_node(by_id[ident], 1, [leaf])

    def name_link(kind: str, ident: int) -> tuple[str, str]:
        if kind == "c":
            return companies[ident].name, link(gesellschaft=ident)
        return (by_id[ident].name, link(einheit=ident)) if kind == "u" else (posts[ident].name, link(position=ident))

    if focus is None or editing:
        forest = ([company_node(c, 1) for c in company_roots] + [post_node(o) for o in posts.values() if o.above is None]
                  + [unit_node(u, 1) for u in roots])
    else:
        kind, ident = focus
        owner = companies[ident] if kind == "c" else by_id[ident] if kind == "u" else None
        job = next((s for s in owner.positions if s.title.lower() == stelle.lower()), None) if owner and stelle else None
        if kind == "p":
            post = posts[ident]
            root = above_with(post.above, post_node(post)) if post.above else post_node(post)
        elif job:
            root = above_with(focus, stelle_node(job, f"{kind}:{ident}", **{"gesellschaft" if kind == "c" else "einheit": ident}))
        elif kind == "c":
            root = company_node(owner, 1)
        else:
            expand = levels is None
            root = unit_node(owner, 1)
        root.share = ""  # die Quote stünde auf der Verbindung nach oben, die es im Ausschnitt nicht gibt
        forest = [root]
    for root in forest:
        _fit(root)
    return forest, [name_link(k, i) for k, i in reversed(path)]


def _levels(nodes: list[Node], visible: bool) -> int:
    """Wie viele Ebenen das Diagramm hat (visible: wie viele davon aufgeklappt zu sehen sind)."""
    return max((max(node.depth or 1, 0 if visible and not node.open else _levels([*node.stack, *node.children], visible))
                for node in nodes), default=0)


def _fit(root: Node) -> None:
    """Den Baum höchstens MAX_COLUMNS Spalten breit machen. Passt er, bleibt alles nebeneinander. Sonst stehen die
    Kinder ohne Unterknoten (Stellen, Positionen, leere Abteilungen) als Liste in einer Spalte, die größten Gruppen
    zuerst, bis er passt; reicht auch das nicht, hängen die tieferen Ebenen als eingerückte Liste (nie die Kinder der
    Spitze)."""
    def columns(node: Node, depth: int = 1, limit: int = 0) -> int:
        if (limit and depth >= limit) or not (node.children or node.stack):
            return 1
        return bool(node.stack) + sum(columns(c, depth + 1, limit) for c in node.children)

    def groups(node: Node) -> list[Node]:
        own = [node] if sum(c.leaf for c in node.children) > 1 else []
        return own + [g for c in node.children for g in groups(c)]

    for node in sorted(groups(root), key=lambda n: -sum(c.leaf for c in n.children)):
        if columns(root) <= MAX_COLUMNS:
            return
        node.stack, node.children = [c for c in node.children if c.leaf], [c for c in node.children if not c.leaf]
    if columns(root) <= MAX_COLUMNS:
        return

    def deepest(node: Node) -> int:
        return 1 + max((deepest(c) for c in node.children), default=0)

    limit = next((d for d in range(deepest(root) + 1, 1, -1) if columns(root, 1, d) <= MAX_COLUMNS), 2)

    def mark(node: Node, depth: int) -> None:
        if depth >= limit and (node.children or node.stack):
            node.hang, node.children, node.stack = True, node.stack + node.children, []
        for child in node.children:
            mark(child, depth + 1)

    mark(root, 1)


def _above(by_id, companies, posts, kind: str, ident: int) -> tuple[str, int] | None:
    """Worunter ein Knoten steht: ("u", id), ("c", id) oder nichts (ganz oben)."""
    if kind == "u":
        return by_id[ident].above
    if kind == "p":
        return posts[ident].above
    return ("c", companies[ident].above) if companies[ident].above else None


@router.get(PAGE)
async def org_page(request: Request, ansicht: str = "abteilungen", q: str = "", einheit: OptInt = None,
                   gesellschaft: OptInt = None, position: OptInt = None, stelle: str = "",
                   ebenen: OptInt = None,
                   bearbeiten: IntOrZero = 0,
                   art: str = "", user: User = Depends(require("leser")), session: Session = Depends(current_session)):
    ansicht = ansicht if ansicht in ("abteilungen", "personen", "standorte") else "abteilungen"
    q = q.strip()[:100]
    ebenen = max(1, min(20, ebenen)) if ebenen else None  # ohne Angabe: Vorgabe des Ausschnitts (siehe _chart)
    stelle = " ".join(stelle.split())[:120]
    editing = bool(bearbeiten) and user.can("org.edit")
    topics_on = user.sees(topics.MODULE)  # Tätigkeitsfelder und Anlaufstellen (eigenes Modul)
    drafts = proc.sees_drafts(user)  # Prozess-Entwürfe nennt das Organigramm nur denen, die sie sehen dürfen

    def link(**target) -> str:
        # die Zahl der Ebenen wandert nicht mit: jeder Ausschnitt beginnt mit seiner Vorgabe
        values = {**{k: v for k, v in target.items() if v}, **({"bearbeiten": 1} if editing else {})}
        return PAGE + ("?" + urlencode(values) if values else "")

    async with request.app.state.engine.connect() as conn:
        roots, by_id, company_roots, companies, posts = await _units(conn)
        editing = editing or (user.can("org.edit") and not roots and not company_roots and not posts)  # leer: gleich anlegen
        pattern = f"%{q}%"
        people = (await conn.execute(text(
            "SELECT p.id, p.name, p.title, p.location, p.email, p.phone, p.source, p.vacant, u.id AS unit_id, "
            f"{org.display_name('p')} AS full_name, "
            "u.name AS unit FROM org_people p LEFT JOIN org_units u ON u.id = p.unit_id AND NOT u.hidden "
            "WHERE NOT p.hidden AND (:q = '' OR p.name ILIKE :p OR p.honorific ILIKE :p OR p.title ILIKE :p OR u.name ILIKE :p OR p.location ILIKE :p "
            "OR (:t AND EXISTS (SELECT 1 FROM person_topics t WHERE p.email <> '' AND t.email = lower(p.email) "
            "AND array_to_string(t.topics, ' ') ILIKE :p))) "
            "ORDER BY lower(p.name) LIMIT 2000"), {"q": q, "p": pattern, "t": topics_on})).mappings().all()
        meta = dict((await conn.execute(text("SELECT key, value FROM meta WHERE key LIKE 'org_%'"))).all())
        detail = company_detail = None
        if einheit in by_id:
            row = (await conn.execute(text(
                "SELECT u.*, l.name AS lead_name, l.title AS lead_title, l.email AS lead_email, d.name AS deputy_name, "
                f"{org.display_name('l')} AS lead_full, {org.display_name('d')} AS deputy_full, "
                "pu.name AS parent_name, c.name AS company_name, ph.id AS lead_photo_id, ph.version AS lead_photo_v "
                "FROM org_units u LEFT JOIN org_people l ON l.id = u.lead_id AND NOT l.hidden "
                f"{photos.JOIN.format(p='l')} "
                "LEFT JOIN org_people d ON d.id = u.deputy_id AND NOT d.hidden "
                "LEFT JOIN org_units pu ON pu.id = u.parent_id LEFT JOIN org_companies c ON c.id = u.company_id "
                "WHERE u.id = :id"), {"id": einheit})).mappings().one()
            members = (await conn.execute(text(
                f"SELECT id, name, {org.display_name('org_people')} AS full_name, title, email, source, vacant, placed, "
                "can_approve FROM org_people WHERE unit_id = :u "
                "ORDER BY lower(name)"),
                {"u": einheit})).mappings().all()
            where, params = scope_sql(AccessScope.of(user))  # nur verknüpfte Dokumente, die er auch finden darf
            links = (await conn.execute(text(
                f"SELECT l.id, d.id AS document_id, d.filename, d.ext FROM org_links l JOIN {FROM_DOCUMENTS} "
                f"ON d.id = l.document_id WHERE l.unit_id = :u AND {where} ORDER BY lower(d.filename)"),
                {**params, "u": einheit})).mappings().all()
            owned = (await conn.execute(text(
                f"SELECT p.id, {proc.reader_title()} AS title FROM processes p WHERE p.owner_unit_id = :u "
                f"AND {proc.RELEASED_SQL} ORDER BY lower({proc.reader_title()})"), {"u": einheit, "drafts": drafts})).mappings().all()
            scoped = (await conn.execute(text(
                f"SELECT p.id, {proc.reader_title()} AS title FROM process_units pu JOIN processes p ON p.id = pu.process_id "
                f"WHERE pu.unit_id = :u AND {proc.RELEASED_SQL} ORDER BY lower({proc.reader_title()})"),
                {"u": einheit, "drafts": drafts})).mappings().all()
            contact_choices = []
            if user.can("org.edit") and topics_on:  # Anlaufstelle: Funktionen und Räume zuerst, dann Personen
                contact_choices = (await conn.execute(text(
                    "SELECT id, name, department FROM phone_entries ORDER BY kind = 'person', lower(name)"))).mappings().all()
            detail = {"unit": row, "members": members, "links": links, "children": by_id[einheit].children,
                      "contact": (await topics.unit_contacts(conn)).get(einheit) if topics_on else None,
                      "contact_choices": contact_choices,
                      "total": by_id[einheit].total, "processes": owned, "scoped": scoped,
                      **await _matrix(conn, unit_id=einheit)}
        elif gesellschaft in companies:
            row = (await conn.execute(text(
                "SELECT c.id, c.name, c.source, c.parent_id, c.share, c.location, c.description, c.position, c.domains, "
                "c.is_group, m.name AS parent_name, COALESCE(m.is_group, false) AS parent_group "
                "FROM org_companies c LEFT JOIN org_companies m ON m.id = c.parent_id "
                "WHERE c.id = :id"), {"id": gesellschaft})).mappings().one()
            scoped = (await conn.execute(text(
                f"SELECT p.id, {proc.reader_title()} AS title, p.variant_of FROM process_companies pc "
                f"JOIN processes p ON p.id = pc.process_id WHERE pc.company_id = :c AND {proc.RELEASED_SQL} ORDER BY lower({proc.reader_title()})"),
                {"c": gesellschaft, "drafts": drafts})).mappings().all()
            company_detail = {"company": row, "node": companies[gesellschaft], "processes": scoped,
                              "choices": _member_choices(companies, gesellschaft) if row["is_group"] else [],
                              **await _matrix(conn, company_id=gesellschaft)}
        person_topics = await topics.all_topics(conn) if topics_on else {}
        allowed = await topics.editable(conn, user) if topics_on else frozenset()
        hidden = []
        if editing:  # was aus dem Verzeichnis kommt und ausgeblendet ist, zum Wiederanzeigen
            hidden = (await conn.execute(text(
                "SELECT 'person' AS kind, id, name, department AS extra FROM org_people WHERE hidden "
                "UNION ALL SELECT 'abteilung', id, name, '' FROM org_units WHERE hidden "
                "UNION ALL SELECT 'gesellschaft', id, name, '' FROM org_companies WHERE hidden ORDER BY 1, 3"))).mappings().all()
    post = posts.get(position) if not detail and not company_detail else None
    focus = ("u", einheit) if detail else ("c", gesellschaft) if company_detail else ("p", post.id) if post else None
    # woran Neues gehängt wird: am gewählten Knoten; eine Position hat nichts unter sich, dort ist es ihr Platz
    anchor = post.above if post else focus
    anchor_name = "" if anchor is None else companies[anchor[1]].name if anchor[0] == "c" else by_id[anchor[1]].name
    chart, crumbs = _chart(roots, by_id, company_roots, companies, posts, focus, ebenen, link, stelle, editing=editing)
    owner = by_id[einheit] if detail else companies[gesellschaft] if company_detail else None
    hits = []
    if q:  # Treffer der Suche zum Anklicken
        hits = [("Gruppe" if c.group else "Gesellschaft", c.name, "", link(gesellschaft=c.id))
                for c in companies.values() if q.lower() in c.name.lower()]
        hits += [("Abteilung", u.name, u.lead_full or "", link(einheit=u.id)) for u in by_id.values()
                 if q.lower() in f"{u.name} {u.lead_full or ''}".lower()]
        hits += [("Position", o.name, o.person_name or "unbesetzt", link(position=o.id)) for o in posts.values()
                 if q.lower() in f"{o.name} {o.person_name}".lower()]
        hits += [("Person", p["full_name"], " · ".join(x for x in (p["title"], p["unit"]) if x),
                  link(einheit=p["unit_id"], stelle=p["title"]) if p["unit_id"] else f"{PAGE}?ansicht=personen&q={q}")
                 for p in people if not p["vacant"] and q.lower() in f"{p['full_name']} {p['title']}".lower()][:40]
    locations: dict[str, list] = defaultdict(list)
    for person in people:
        if not person["vacant"]:
            locations[person["location"] or "ohne Standort"].append(person)
    synced = datetime.fromisoformat(meta["org_synced_at"]) if meta.get("org_synced_at") else None
    opened, current = set(), focus  # Knoten auf dem Weg zum gewählten: im Baum links aufgeklappt
    while current is not None and f"{current[0]}:{current[1]}" not in opened:
        opened.add(f"{current[0]}:{current[1]}")
        current = _above(by_id, companies, posts, *current)
    stelle_chosen = next((s for s in owner.positions if s.title.lower() == stelle.lower()), None) if owner and stelle else None
    role = post.name if post else stelle_chosen.title if stelle_chosen else ""
    role_processes = []
    if role:  # in welchen Prozessen diese Stelle bzw. Position vorkommt
        async with request.app.state.engine.connect() as conn:
            role_processes = await proc.role_processes(conn, role, drafts=drafts)
    target = {"einheit": einheit if detail else None, "gesellschaft": gesellschaft if company_detail else None,
              "position": post.id if post else None, "stelle": stelle if stelle_chosen else ""}

    def url(levels, edit: bool) -> str:
        values = {**{k: v for k, v in target.items() if v}, **({"ebenen": levels} if levels else {}),
                  **({"bearbeiten": 1} if edit else {})}
        return PAGE + ("?" + urlencode(values) if values else "")

    here = request.url.path + (f"?{request.url.query}" if request.url.query else "")  # zurück nach dem Pflegen
    depth = _levels(chart, visible=False)  # so viele Ebenen hat der Ausschnitt
    shown = _levels(chart, visible=True)  # so viele sind aufgeklappt: das zeigt „Ebenen“, von dort geht es − und +

    kinds = {"u": (("abteilung", "Abteilung"), ("stelle", "Stelle / Person"), ("position", "Position")),
             "c": (("abteilung", "Abteilung"), ("gesellschaft", "Tochtergesellschaft"), ("leitung", "Geschäftsführung"),
                   ("position", "Position")),
             # unter einer Gruppe: zuerst ihre Gesellschaften (eine vorhandene gleichen Namens zieht darunter)
             "g": (("gesellschaft", "Gesellschaft"), ("gruppe", "Gruppe"), ("leitung", "Geschäftsführung"),
                   ("position", "Position"), ("abteilung", "Abteilung")),
             "": (("gesellschaft", "Gesellschaft"), ("gruppe", "Gruppe"), ("abteilung", "Abteilung"),
                  ("position", "Position"))}[
        "" if not anchor else "g" if anchor[0] == "c" and companies[anchor[1]].group else anchor[0]]
    if stelle_chosen and detail:
        kinds = (("stelle", "Person"),)  # eine Stelle ist gewählt: weitere Person für sie
    elif post:
        kinds = (("besetzung", "Person"),)  # eine Position ist gewählt: weitere Person für sie
    art = art if art in dict(kinds) else kinds[0][0]
    return render(request, "org.html", {
        "fewer_url": url(max(1, shown - 1), False), "more_url": url(shown + 1, False), "chart_depth": depth,
        "toggle_url": url(ebenen, not editing), "kinds": kinds, "hints": HINTS, "art": art,
        "stellen_titles": [s.raw for s in owner.positions if s.raw] if owner else [],
        "ansicht": ansicht, "q": q, "roots": roots, "units": sorted(by_id.values(), key=lambda u: u.name.lower()),
        "company_roots": company_roots, "companies": sorted(companies.values(), key=lambda c: c.name.lower()),
        "chart": chart, "crumbs": crumbs, "hits": hits, "people": people, "ebenen": shown, "editing": editing,
        "focus_key": f"{focus[0]}:{focus[1]}" if focus else "", "opened": opened, "stelle": stelle,
        # focus: welcher Knoten gewählt ist (leer: keiner); mode: Zahl der Ebenen bzw. "edit"
        "chart_options": {"focus": f"{focus[0]}:{focus[1]}:{stelle}" if focus else "", "mode": "edit" if editing else str(shown),
                          "depth": depth, "levelUrl": url("EBENEN", False),
                          # ohne gewählte Zahl klappt der Browser so viele Ebenen auf, wie in das Fenster passen
                          "auto": ebenen is None and not editing,
                          "detail": bool(detail or company_detail or post)},
        "position": stelle_chosen, "link": link, "post": post, "top_posts": [o for o in posts.values() if o.above is None],
        "anchor_key": f"{anchor[0]}:{anchor[1]}" if anchor else "", "anchor_name": anchor_name,
        "post_parent": (anchor_name, link(**{"gesellschaft" if anchor[0] == "c" else "einheit": anchor[1]})) if post and anchor else None,
        "post_order": post.order if post else 0,
        "locations": sorted(locations.items(), key=lambda i: i[0].lower()), "share_text": share_text,
        "detail": detail, "company_detail": company_detail, "synced": synced,
        "synced_from": dict(org.SOURCES).get(meta.get("org_synced_from", ""), ""),
        "source": request.app.state.settings.org_source, "can_edit": user.can("org.edit"),
        "can_sync": user.has("admin"), "may_sync": user.can("org.edit"), "hidden": hidden, "role_processes": role_processes, "initials": initials, "connection": CONNECTION,
        "photo": lambda photo_id, version: photos.url(PAGE, photo_id, version),
        "sync_error": meta.get("org_sync_error", "") if user.has("admin") else "",
        "all_people": (await _all_people(request)) if user.can("org.edit") and (focus or editing) else [],
        # Tätigkeitsfelder der Personen (nach E-Mail, klein) und wer sie hier pflegen darf
        "topics": person_topics, "topics_on": topics_on, "topic_may": lambda email: topics.may_edit(allowed, email),
        "topic_url": lambda email: topic_pages.edit_url(email, here),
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
            "WHERE NOT p.vacant AND NOT p.hidden ORDER BY lower(p.name)"))).mappings().all()


def _redirect(request: Request, url: str, **message):
    """Nach einem Formular zurück; wer im Bearbeiten-Modus war, bleibt darin."""
    if "bearbeiten=1" in request.headers.get("referer", "") and "bearbeiten=" not in url:
        base = url.partition("#")[0]
        url = f"{base}{'&' if '?' in base else '?'}bearbeiten=1"
    return redirect(url, **message)


# --- Abgleich -----------------------------------------------------------------------------------------

CONNECTION = connection_url("organigramm")  # dort stehen Quelle, Uhrzeit, Stand und „Jetzt abgleichen“


@router.post(PAGE + "/abgleich", dependencies=[Depends(csrf_protect)])
async def sync_now(request: Request, zurueck: str = Form(""), user: User = EDITOR):
    """Sofort abgleichen (Knopf im Organigramm und unter Verwaltung › Anbindungen); läuft gerade ein Abgleich, dessen
    Ende abwarten. Darf, wer das Organigramm bearbeiten darf (C-142). `zurueck`: die Ansicht des Organigramms, aus
    der der Knopf kam; sonst die Anbindung (nur Administratoren kommen dorthin) bzw. das Organigramm."""
    fallback = CONNECTION if user.has("admin") else PAGE
    back = zurueck if zurueck == PAGE or zurueck.startswith((PAGE + "?", PAGE + "/")) else fallback
    done = await syncjobs.run(request.app, org.JOB)
    if done.status != "ok":  # den Grund (Dienst, Zugang) sehen nur Administratoren, wie auf der Seite
        return redirect(back, error=f"Abgleich fehlgeschlagen: {done.error}" if user.has("admin") else
                        "Abgleich fehlgeschlagen. Den Grund sieht die Verwaltung unter Anbindungen.")
    counts = done.counts
    return redirect(back, ok=f"Abgeglichen: {counts['personen']} Personen in {counts['abteilungen']} Abteilungen.")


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


async def _need_unit(conn, unit_id: int | None) -> None:
    """Die Abteilung aus einem Formularfeld gibt es: Eine Nummer ohne Abteilung scheiterte sonst erst am Fremdschlüssel
    der Datenbank und endete als Fehler 500 (B-84)."""
    if unit_id is not None and (await conn.execute(text("SELECT 1 FROM org_units WHERE id = :id"),
                                                   {"id": unit_id})).first() is None:
        raise HTTPException(404, "Abteilung nicht gefunden")


@router.post(PAGE + "/einheiten", dependencies=[Depends(csrf_protect)])
async def add_unit(request: Request, name: str = Form(""), parent_id: str = Form(""), user: User = EDITOR):
    name = _name(name, "Name der Abteilung")
    async with request.app.state.engine.begin() as conn:
        parent = int(parent_id) if is_number(parent_id) else None
        await _need_unit(conn, parent)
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
    parent = int(parent_id) if is_number(parent_id) else None
    async with request.app.state.engine.begin() as conn:
        unit = (await conn.execute(text("SELECT id, source FROM org_units WHERE id = :id"), {"id": unit_id})).one_or_none()
        if unit is None:
            raise HTTPException(404, "Abteilung nicht gefunden")
        if parent is not None:
            parents = dict((await conn.execute(text("SELECT id, parent_id FROM org_units"))).all())
            if parent not in parents:
                raise HTTPException(404, "Abteilung nicht gefunden")
            parents[unit_id] = parent
            if parent == unit_id or org._cycle(parents, unit_id, parent):
                return _redirect(request, _unit_url(unit_id), error="Eine Abteilung kann nicht unter sich selbst stehen.")
        chosen = [int(value) for value in (lead_id, deputy_id) if is_number(value)]
        if chosen:  # nur Personen, die das Organigramm zeigt (das Formular bietet keine anderen an)
            shown = set((await conn.execute(text(
                "SELECT id FROM org_people WHERE id = ANY(:ids) AND NOT hidden AND NOT vacant"), {"ids": chosen})).scalars())
            if shown != set(chosen):
                return _redirect(request, _unit_url(unit_id), error="Diese Person gibt es im Organigramm nicht.")
        automatic = unit.source == "verzeichnis"
        company = int(company_id) if is_number(company_id) else None
        if company is not None and (await conn.execute(text("SELECT 1 FROM org_companies WHERE id = :c"),
                                                       {"c": company})).first() is None:
            company = None
        await conn.execute(text(
            "UPDATE org_units SET company_id = CASE WHEN :ca THEN company_id ELSE :c END, company_fixed = NOT :ca "
            "WHERE id = :id"), {"ca": automatic and company_id == "auto", "c": company, "id": unit_id})
        if unit.source == "hand" and name.strip():  # Namen aus dem Verzeichnis bleiben
            await conn.execute(text("UPDATE org_units SET name = :n WHERE id = :id"),
                               {"n": _name(name, "Name der Abteilung"), "id": unit_id})
        if is_number(position):
            await conn.execute(text("UPDATE org_units SET position = :p WHERE id = :id"),
                               {"p": min(999, int(position)), "id": unit_id})
        await conn.execute(text(
            "UPDATE org_units SET parent_id = CASE WHEN :pa THEN parent_id ELSE :p END, parent_fixed = NOT :pa, "
            "lead_id = CASE WHEN :la THEN lead_id ELSE :l END, lead_fixed = NOT :la, deputy_id = :d, "
            "location = :loc, description = :desc WHERE id = :id"),
            {"pa": automatic and parent_id == "auto", "p": parent, "la": automatic and lead_id == "auto",
             "l": int(lead_id) if is_number(lead_id) else None, "d": int(deputy_id) if is_number(deputy_id) else None,
             "loc": " ".join(location.split())[:120], "desc": description.strip()[:2000], "id": unit_id})
    return _redirect(request, _unit_url(unit_id), ok="Abteilung gespeichert. Leitung und Oberabteilung „aus dem Verzeichnis“ "
                                            "stellt der nächste Abgleich ein." if automatic else "Abteilung gespeichert.")


@router.post(PAGE + "/einheiten/{unit_id}/anlaufstelle", dependencies=[Depends(csrf_protect)])
async def set_contact(request: Request, unit_id: int, entry_id: str = Form(""), user: User = EDITOR):
    """Anlaufstelle der Abteilung: ein Eintrag der Telefonliste; leer: die der Oberabteilung (app/topics.py)."""
    if not user.sees(topics.MODULE):
        raise HTTPException(404, "Diese Seite gibt es nicht.")
    entry = int(entry_id) if is_number(entry_id) else None
    async with request.app.state.engine.begin() as conn:
        if entry is not None and (await conn.execute(text("SELECT 1 FROM phone_entries WHERE id = :e"),
                                                     {"e": entry})).first() is None:
            return _redirect(request, _unit_url(unit_id), error="Diesen Eintrag gibt es in der Telefonliste nicht.")
        if not (await conn.execute(text("UPDATE org_units SET contact_entry_id = :e WHERE id = :u"),
                                   {"e": entry, "u": unit_id})).rowcount:
            raise HTTPException(404, "Abteilung nicht gefunden")
    log.info("Anlaufstelle gespeichert", extra={"by": user.id, "unit_id": unit_id, "entry_id": entry})
    productindex.kick(request.app)
    return _redirect(request, _unit_url(unit_id), ok="Anlaufstelle gespeichert.")


@router.post(PAGE + "/einheiten/{unit_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_unit(request: Request, unit_id: int, user: User = EDITOR):
    """Von Hand angelegte Abteilungen werden gelöscht. Eine aus dem Verzeichnis käme mit dem nächsten Abgleich zurück:
    sie wird ausgeblendet, mit ihren Personen, und lässt sich beim Bearbeiten wieder anzeigen."""
    async with request.app.state.engine.begin() as conn:
        done = await conn.execute(text("DELETE FROM org_units WHERE id = :id AND source = 'hand'"), {"id": unit_id})
        # wer aus dem Verzeichnis hierher eingeordnet war, folgt wieder dem Verzeichnis
        await conn.execute(text("UPDATE org_people SET placed = false, title = '' WHERE placed AND unit_id IS NULL"))
        hidden = 0 if done.rowcount else (await conn.execute(text(
            "UPDATE org_units SET hidden = true WHERE id = :id AND source = 'verzeichnis'"), {"id": unit_id})).rowcount
    if hidden:
        log.info("Abteilung ausgeblendet", extra={"by": user.id, "unit_id": unit_id})
        return _redirect(request, PAGE, ok="Abteilung ausgeblendet. Beim Bearbeiten steht sie unter „Ausgeblendet“.")
    if not done.rowcount:
        raise HTTPException(404, "Abteilung nicht gefunden")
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


DOMAIN = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+")


def _domains(value: str) -> list[str]:
    """E-Mail-Domains aus dem Formular: getrennt durch Komma, Semikolon oder Leerraum, mit oder ohne @."""
    found = list(dict.fromkeys(part.lstrip("@") for part in re.split(r"[\s,;]+", value.strip().lower()) if part.strip("@")))
    for domain in found:
        if not DOMAIN.fullmatch(domain) or len(domain) > 120:
            raise ValueError(f"„{domain}“ ist keine Domain. Erwartet wird etwas wie firma.example.")
    return found[:20]


def _member_choices(companies: dict[int, Company], group_id: int) -> list[dict]:
    """Was sich unter die Gruppe hängen lässt: jede andere Gesellschaft oder Gruppe, nur nicht, was über ihr steht.
    Je Eintrag: gehört er schon dazu, und worunter steht er sonst."""
    above, current = set(), companies[group_id]
    while current is not None and current.id not in above:
        above.add(current.id)
        current = companies.get(current.above) if current.above else None
    return [{"id": c.id, "name": c.name, "group": c.group, "member": c.parent_id == group_id,
             "elsewhere": companies[c.above].name if c.above and c.above != group_id else ""}
            for c in sorted(companies.values(), key=lambda c: c.name.lower()) if c.id not in above]


async def _company_parent(conn, company_id: int | None, parent_id: str) -> int | None:
    parent = int(parent_id) if is_number(parent_id) else None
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
                      is_group: str = Form(""), user: User = EDITOR):
    name = _name(name, "Name der Gesellschaft")
    try:
        quota = _share(share)
    except ValueError:
        return _redirect(request, PAGE, error="Die Beteiligungsquote ist eine Zahl über 0 bis 100.")
    async with request.app.state.engine.begin() as conn:
        if (await conn.execute(text("SELECT 1 FROM org_companies WHERE lower(name) = lower(:n)"), {"n": name})).first():
            return _redirect(request, PAGE, error=f"Eine Gesellschaft „{name}“ gibt es schon.")
        company_id = (await conn.execute(text(
            "INSERT INTO org_companies (name, source, parent_id, share, is_group) VALUES (:n, 'hand', :p, :s, :g) "
            "RETURNING id"), {"n": name, "p": await _company_parent(conn, None, parent_id),
                              "s": None if is_group else quota, "g": bool(is_group)})).scalar_one()
    log.info("Gesellschaft angelegt", extra={"by": user.id, "company_id": company_id, "gruppe": bool(is_group)})
    return _redirect(request, _company_url(company_id), ok="Gruppe angelegt." if is_group else "Gesellschaft angelegt.")


@router.post(PAGE + "/gesellschaften/{company_id}", dependencies=[Depends(csrf_protect)])
async def update_company(request: Request, company_id: int, name: str = Form(""), parent_id: str = Form(""),
                         share: str = Form(""), location: str = Form(""), description: str = Form(""),
                         position: str = Form("0"), domains: str = Form(""), is_group: str = Form(""),
                         user: User = EDITOR):
    """domains: E-Mail-Domains der Gesellschaft. Der Abgleich ordnet Personen mit so einer Adresse (und damit ihre
    Abteilungen) dieser Gesellschaft zu; eine Domain gehört zu höchstens einer Gesellschaft.
    is_group: Gruppe statt Gesellschaft (nur von Hand angelegte; eine Gruppe hat keine Quote und keine Domains)."""
    try:
        quota = _share(share)
        number = max(0, min(999, int(position or 0)))
    except ValueError:
        return _redirect(request, _company_url(company_id), error="Quote (über 0 bis 100) und Position sind Zahlen.")
    try:
        own = _domains(domains)
    except ValueError as exc:
        return _redirect(request, _company_url(company_id), error=str(exc))
    async with request.app.state.engine.begin() as conn:
        company = (await conn.execute(text("SELECT id, name, source, domains FROM org_companies WHERE id = :id"),
                                      {"id": company_id})).one_or_none()
        if company is None:
            raise HTTPException(404, "Gesellschaft nicht gefunden")
        # Namen aus dem Verzeichnis bleiben, sonst legt der nächste Abgleich sie neu an
        new_name = _name(name, "Name der Gesellschaft") if company.source == "hand" else company.name
        group = bool(is_group) and company.source == "hand"
        if group:
            quota, own = None, []
        if (await conn.execute(text("SELECT 1 FROM org_companies WHERE lower(name) = lower(:n) AND id <> :id"),
                               {"n": new_name, "id": company_id})).first():
            return _redirect(request, _company_url(company_id), error=f"Eine Gesellschaft „{new_name}“ gibt es schon.")
        try:
            parent = await _company_parent(conn, company_id, parent_id)
        except ValueError as exc:
            return _redirect(request, _company_url(company_id), error=str(exc))
        for other in await conn.execute(text("SELECT name, domains FROM org_companies WHERE id <> :id AND domains <> ''"),
                                        {"id": company_id}):
            taken = sorted(set(own) & set(other.domains.split(",")))
            if taken:
                return _redirect(request, _company_url(company_id),
                                 error=f"Die Domain {taken[0]} ist schon der Gesellschaft „{other.name}“ zugeordnet.")
        await conn.execute(text(
            "UPDATE org_companies SET name = :n, parent_id = :p, share = :s, location = :l, description = :d, "
            "position = :pos, domains = :dom, is_group = :g WHERE id = :id"),
            {"n": new_name, "p": parent, "s": quota, "l": " ".join(location.split())[:120],
             "d": description.strip()[:2000], "pos": number, "dom": ",".join(own), "g": group, "id": company_id})
    note = ""
    if ",".join(own) != company.domains and request.app.state.settings.org_source:
        _resync(request)  # die Zuordnung gilt mit dem nächsten Abgleich; er läuft gleich an
        note = " Der Abgleich ordnet die Abteilungen gleich neu zu."
    return _redirect(request, _company_url(company_id), ok=("Gruppe gespeichert." if group else "Gesellschaft gespeichert.") + note)


@router.post(PAGE + "/gesellschaften/{company_id}/mitglieder", dependencies=[Depends(csrf_protect)])
async def set_members(request: Request, company_id: int, member: list[int] = Form(default=[]), user: User = EDITOR):
    """Welche Gesellschaften zur Gruppe gehören: Die angekreuzten hängen danach unter ihr, die abgewählten stehen
    wieder ganz oben. An den Gesellschaften selbst ändert sich nichts – die aus dem Verzeichnis pflegt weiter der
    Abgleich (Abteilungen, Personen, Leitungen)."""
    async with request.app.state.engine.begin() as conn:
        _roots, _by_id, _company_roots, companies, _posts = await _units(conn)
        group = companies.get(company_id)
        if group is None:
            raise HTTPException(404, "Gruppe nicht gefunden")
        if not group.group:
            raise HTTPException(400, "Das ist keine Gruppe.")
        allowed = {c["id"] for c in _member_choices(companies, company_id)}
        chosen = sorted(set(member) & allowed)
        dropped = (await conn.execute(text(
            "UPDATE org_companies SET parent_id = NULL WHERE parent_id = :g AND NOT hidden AND NOT (id = ANY(:ids))"),
            {"g": company_id, "ids": chosen})).rowcount
        added = (await conn.execute(text(
            "UPDATE org_companies SET parent_id = :g WHERE id = ANY(:ids) AND parent_id IS DISTINCT FROM :g"),
            {"g": company_id, "ids": chosen})).rowcount
    log.info("Gruppe zusammengestellt", extra={"by": user.id, "company_id": company_id, "neu": added, "entfernt": dropped})
    return _redirect(request, _company_url(company_id), ok="Gruppe gespeichert.")


@router.get(PAGE + "/bild/{photo_id}")
async def photo(request: Request, photo_id: int, user: User = Depends(require("leser"))):
    """Profilbild aus dem Verzeichnis (app/photos.py)."""
    async with request.app.state.engine.connect() as conn:
        return await photos.response(conn, photo_id)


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
    try:
        await virus.guard(request.app, filename=logo.filename or "Logo", user_id=user.id, data=data)
    except UploadError as exc:
        return _redirect(request, _company_url(company_id), error=str(exc))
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
    """Von Hand angelegte Gesellschaften werden gelöscht, solche aus dem Verzeichnis ausgeblendet (siehe delete_unit)."""
    async with request.app.state.engine.begin() as conn:
        done = await conn.execute(text("DELETE FROM org_companies WHERE id = :id AND source = 'hand'"), {"id": company_id})
        hidden = 0 if done.rowcount else (await conn.execute(text(
            "UPDATE org_companies SET hidden = true WHERE id = :id AND source = 'verzeichnis'"), {"id": company_id})).rowcount
    if hidden:
        log.info("Gesellschaft ausgeblendet", extra={"by": user.id, "company_id": company_id})
        return _redirect(request, PAGE, ok="Gesellschaft ausgeblendet. Beim Bearbeiten steht sie unter „Ausgeblendet“.")
    if not done.rowcount:
        raise HTTPException(404, "Gesellschaft nicht gefunden")
    return _redirect(request, PAGE, ok="Gesellschaft gelöscht.")


@router.post(PAGE + "/einheiten/{unit_id}/matrix", dependencies=[Depends(csrf_protect)])
async def add_matrix(request: Request, unit_id: int, target: str = Form(""), label: str = Form(""),
                     user: User = EDITOR):
    """Fachliche Zuständigkeit: Ziel 'u:12' (Abteilung) oder 'c:3' (Gesellschaft)."""
    kind, _, number = target.partition(":")
    if kind not in ("u", "c") or not is_number(number) or (kind == "u" and int(number) == unit_id):
        return _redirect(request, _unit_url(unit_id), error="Bitte eine andere Abteilung oder eine Gesellschaft wählen.")
    table = "org_units" if kind == "u" else "org_companies"
    async with request.app.state.engine.begin() as conn:
        if (await conn.execute(text("SELECT 1 FROM org_units WHERE id = :u"), {"u": unit_id})).first() is None or (
                await conn.execute(text(f"SELECT 1 FROM {table} WHERE id = :t"), {"t": int(number)})).first() is None:
            raise HTTPException(404, "Diesen Eintrag gibt es nicht.")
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
                    stelle: str = Form(""), person_id: str = Form(""), back: str = Form(""), user: User = EDITOR):
    """Unter dem gewählten Knoten anlegen. Entweder ein Eintrag über die Felder der Leiste „Hinzufügen“ (name, title,
    person, share) oder mehrere auf einmal über lines, einer je Zeile:
    abteilung – Abteilungen (unter einer Gesellschaft, einer Abteilung oder ganz oben);
    gesellschaft – Gesellschaften, optional „Name | Quote“ (gibt es die Gesellschaft schon ganz oben, zieht sie
    unter den gewählten Knoten); gruppe – Gruppen, die Gesellschaften zusammenfassen; stelle – „Bezeichnung: Name, Name“ in einer Abteilung
    (ohne Namen: unbesetzt); leitung – Geschäftsführung einer Gesellschaft, „Name“ oder „Bezeichnung: Name, Name“;
    position – „Bezeichnung: Name, Name“ (ohne Namen: unbesetzt), unter einer Gesellschaft, einer Abteilung oder ganz
    oben; besetzung – weitere Personen für eine Position (parent 'p:7'), ein Name je Zeile.

    Eine Person steht, wo man sie einträgt: Wer schon einen Platz hat, behält ihn und steht zusätzlich an der neuen
    Stelle oder Position (org_assignments). In der Leiste darf ein Name ein Komma tragen („Nachname, Vorname“), bei
    mehreren auf einmal trennt das Komma die Namen.

    Gemeint ist die Person, nicht ihr Name: person_id ist die in der Vorschlagsliste gewählte (zwei Personen dürfen
    gleich heißen). Ohne Auswahl gilt die eine Person dieses Namens; gibt es keine, entsteht sie von Hand; gibt es
    mehrere, wird nichts eingetragen und die Meldung bittet um die Auswahl.
    back = "steckbrief": Der Eintrag kommt aus dem Steckbrief; danach steht wieder der Steckbrief da, nicht die Leiste."""
    scope, _, number = parent.partition(":")
    parent_id = int(number) if is_number(number) else None
    target = {"u": f"{PAGE}?einheit={parent_id}", "c": f"{PAGE}?gesellschaft={parent_id}",
              "p": f"{PAGE}?position={parent_id}"}.get(scope, PAGE) if parent_id else PAGE
    entries = _entries(lines)  # (Bezeichnung, Namen) für Stellen, Geschäftsführung und Positionen
    if not lines.strip():  # ein Eintrag aus der Leiste: danach steht die Leiste wieder bereit, mit derselben Art
        plain = {"name": _title(name.replace("|", " ").replace(":", " "))[:120], "title": _title(title.replace(":", " "))[:120],
                 "person": [_title(person)[:120]] if person.strip() else [], "leader": _title(name)[:120]}
        lines = {"abteilung": plain["name"], "gesellschaft": f"{plain['name']} | {share}" if plain["name"] else "",
                 "gruppe": plain["name"]}.get(kind, "")
        # eine Person ohne Bezeichnung kommt an die Stelle „Ohne Bezeichnung“ (die es aus dem Verzeichnis oft gibt)
        entries = {"stelle": [(plain["title"], plain["person"])] if plain["title"] or plain["person"] else [],
                   "leitung": [(plain["title"] or "Geschäftsführung", [plain["leader"]])] if plain["leader"] else [],
                   "position": [(plain["name"], plain["person"])] if plain["name"] else [],
                   "besetzung": [(name, []) for name in plain["person"]]}.get(kind, [])
        if kind == "besetzung":  # zurück zur Position; wer dabei bearbeitet, bleibt darin (_redirect)
            target = _post_url(parent_id) if parent_id else PAGE
        elif back == "steckbrief":
            chosen = _title(stelle) or (plain["title"] if kind == "leitung" else "")
            target += ("&" + urlencode({"stelle": chosen}) if chosen and parent_id else "")
        else:
            target += ("&" if "?" in target else "?") + urlencode(
                {"bearbeiten": 1, "art": kind, **({"stelle": " ".join(stelle.split())} if stelle.strip() else {})})
    valid = {"abteilung": ("", "c", "u"), "gesellschaft": ("", "c"), "gruppe": ("", "c"), "stelle": ("u",),
             "leitung": ("c",), "position": ("", "c", "u"), "besetzung": ("p",)}
    if kind not in valid or (scope if parent_id else "") not in valid[kind]:
        return _redirect(request, target, error="Das lässt sich hier nicht anlegen.")
    created = skipped = moved = 0
    unclear: list[str] = []  # Namen, die mehrere Personen tragen: nicht eingetragen
    pick = int(person_id) if is_number(person_id) and not lines.strip() else None
    async with request.app.state.engine.begin() as conn:
        async def who(name: str, title: str) -> int | None:
            """Die gemeinte Person (eine neue entsteht von Hand); nichts, wenn der Name nicht eindeutig ist."""
            found, twice = await _who(conn, name, pick)
            if twice:
                unclear.append(name)
                return None
            return found.id if found else await _new_person(conn, name, title)

        table = {"u": "org_units", "c": "org_companies", "p": "org_positions"}.get(scope)
        if parent_id and (await conn.execute(text(f"SELECT 1 FROM {table} WHERE id = :id"), {"id": parent_id})).first() is None:
            raise HTTPException(404, "Diesen Eintrag gibt es nicht.")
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
        elif kind in ("gesellschaft", "gruppe"):
            group = kind == "gruppe"
            if group and parent_id and not (await conn.execute(text(
                    "SELECT is_group FROM org_companies WHERE id = :id"), {"id": parent_id})).scalar_one():
                return _redirect(request, target, error="Eine Gruppe steht ganz oben oder unter einer Gruppe.")
            parents = dict((await conn.execute(text("SELECT id, parent_id FROM org_companies"))).all())
            for line in lines.splitlines()[:200]:
                name, _, quota = line.partition("|")
                name = " ".join(name.split())[:120]
                if not name:
                    continue
                try:
                    share = None if group else _share(quota)
                except ValueError:
                    share = None
                known = (await conn.execute(text(
                    "SELECT id, parent_id, is_group FROM org_companies WHERE lower(name) = lower(:n)"), {"n": name})).first()
                if known:
                    # die Gesellschaft gibt es schon (etwa aus dem Verzeichnis) und sie steht ganz oben: Sie zieht
                    # unter den gewählten Knoten und bleibt, was sie ist – der Abgleich pflegt sie weiter
                    if (parent_id and not group and known.parent_id is None and known.id != parent_id
                            and not org._cycle({**parents, known.id: parent_id}, known.id, parent_id)):
                        await conn.execute(text("UPDATE org_companies SET parent_id = :p, share = COALESCE(:s, share) "
                                                "WHERE id = :id"), {"p": parent_id, "s": share, "id": known.id})
                        parents[known.id] = parent_id
                        moved += 1
                    else:
                        skipped += 1
                    continue
                await conn.execute(text(
                    "INSERT INTO org_companies (name, source, parent_id, share, is_group, position) "
                    "SELECT :n, 'hand', :p, :s, :g, COALESCE(max(position), 0) + 1 FROM org_companies"),
                    {"n": name, "p": parent_id, "s": share, "g": group})
                created += 1
        elif kind == "stelle":
            for title, names in entries:
                for name in names or [""]:
                    found, twice = await _who(conn, name, pick) if name else (None, False)
                    if twice:
                        unclear.append(name)
                        continue
                    person = await _join_stelle(conn, parent_id, title, name, found)
                    if person is None:
                        skipped += 1
                        continue
                    created += 1
                    if name and LEAD_TITLE.search(title):  # hat die Abteilung noch keine Leitung: diese
                        await conn.execute(text("UPDATE org_units SET lead_id = :p, lead_fixed = true WHERE id = :u "
                                                "AND lead_id IS NULL"), {"p": person, "u": parent_id})
        elif kind == "besetzung":
            post_name = (await conn.execute(text("SELECT name FROM org_positions WHERE id = :id"), {"id": parent_id})).scalar_one()
            for head, names in entries:
                for name in names or [head]:
                    person = await who(name, post_name)
                    if person is not None and await _join_post(conn, parent_id, person):
                        created += 1
                    elif person is not None:
                        skipped += 1
        elif kind == "position":
            unit, company = (parent_id, None) if scope == "u" else (None, parent_id)
            for title, names in entries:
                if (await conn.execute(text(
                        "SELECT 1 FROM org_positions WHERE lower(name) = lower(:n) AND unit_id IS NOT DISTINCT FROM :u "
                        "AND company_id IS NOT DISTINCT FROM :c"), {"n": title, "u": unit, "c": company})).first():
                    skipped += 1
                    continue
                post_id = (await conn.execute(text(
                    "INSERT INTO org_positions (name, unit_id, company_id, position) "
                    "SELECT :n, :u, :c, COALESCE(max(position), 0) + 1 FROM org_positions "
                    "WHERE unit_id IS NOT DISTINCT FROM :u AND company_id IS NOT DISTINCT FROM :c RETURNING id"),
                    {"n": title, "u": unit, "c": company})).scalar_one()
                for name in names:
                    person = await who(name, title)
                    if person is not None:
                        await _join_post(conn, post_id, person)
                created += 1
        else:  # Geschäftsführung: vorhandene Person gleichen Namens nehmen, sonst von Hand anlegen
            for head, names in entries:
                title, names = (head, names) if names else ("Geschäftsführung", [head])
                for name in names:
                    person = await who(name, title)
                    if person is None:
                        continue
                    done = await conn.execute(text(
                        "INSERT INTO org_company_leads (company_id, person_id, title) VALUES (:c, :p, :t) "
                        "ON CONFLICT (company_id, person_id) DO UPDATE SET title = EXCLUDED.title"),
                        {"c": parent_id, "p": person, "t": title})
                    created += done.rowcount
    names = ", ".join(unclear)
    if not created and not skipped and not moved:
        if unclear:
            return _redirect(request, target, error=f"Mehrfach vorhanden, bitte in der Liste wählen: {names}.")
        return _redirect(request, target, error="Bitte mindestens eine Zeile eintragen.")
    log.info("Organigramm ergänzt", extra={"by": user.id, "art": kind, "anzahl": created, "aufgenommen": moved})
    return _redirect(request, target, ok=f"{created} angelegt." + (f" {moved} aufgenommen." if moved else "")
                     + (f" {skipped} gab es dort schon." if skipped else "") + (f" Mehrfach vorhanden, bitte in der Liste wählen: {names}." if unclear else ""))


# --- Positionen -------------------------------------------------------------------------------------------

def _post_url(post_id: int) -> str:
    return f"{PAGE}?position={post_id}#position"


async def _person(conn, name: str, title: str) -> int:
    """Person dieses Namens: die vorhandene (zuerst die aus dem Verzeichnis), sonst eine von Hand angelegte."""
    person = (await conn.execute(text(
        "SELECT id FROM org_people WHERE lower(name) = lower(:n) AND NOT vacant AND NOT hidden "
        "ORDER BY (source = 'hand'), id LIMIT 1"),
        {"n": name})).scalar_one_or_none()
    if person is None:
        person = (await conn.execute(text(
            "INSERT INTO org_people (source, name, title) VALUES ('hand', :n, :t) RETURNING id"),
            {"n": name, "t": title})).scalar_one()
    return person


ELSEWHERE = ("(EXISTS (SELECT 1 FROM org_company_leads l WHERE l.person_id = p.id) "
             "OR EXISTS (SELECT 1 FROM org_positions o WHERE o.person_id = p.id) "
             "OR EXISTS (SELECT 1 FROM org_assignments a WHERE a.person_id = p.id))")  # steht die Person noch woanders?


async def _drop_loose_person(conn, person_id: int | None) -> None:
    """Eine nur für eine Position oder Geschäftsführung von Hand angelegte Person geht mit, wenn nichts mehr an ihr hängt."""
    if person_id is not None:
        await conn.execute(text(
            f"DELETE FROM org_people p WHERE p.id = :p AND p.source = 'hand' AND p.unit_id IS NULL AND NOT {ELSEWHERE}"),
            {"p": person_id})


PERSON = "SELECT id, name, source, unit_id, title FROM org_people WHERE NOT vacant AND NOT hidden"


async def _who(conn, name: str, pick: int | None = None):
    """Wer gemeint ist: die in der Vorschlagsliste gewählte Person (pick; gilt, solange ihr Name im Feld steht), sonst
    die eine dieses Namens. Antwort: (Person oder nichts, unklar) – unklar heißt, mehrere heißen so und keine ist gewählt."""
    if pick:
        chosen = (await conn.execute(text(f"{PERSON} AND id = :id"), {"id": pick})).one_or_none()
        if chosen and _title(chosen.name).lower() == name.lower():
            return chosen, False
    found = (await conn.execute(text(f"{PERSON} AND lower(name) = lower(:n) ORDER BY id LIMIT 2"), {"n": name})).all()
    return (found[0] if len(found) == 1 else None), len(found) > 1


async def _new_person(conn, name: str, title: str) -> int:
    return (await conn.execute(text("INSERT INTO org_people (source, name, title) VALUES ('hand', :n, :t) RETURNING id"),
                               {"n": name, "t": title})).scalar_one()


async def _join_stelle(conn, unit_id: int, title: str, name: str, person=None) -> int | None:
    """Eine Person an die Stelle einer Abteilung setzen (person: wer gemeint ist, siehe _who; ohne: eine neue von Hand,
    ohne Namen: unbesetzt). Antwort: die Person, oder nichts, wenn sie dort schon steht.
    Eine Person aus dem Verzeichnis steht immer zusätzlich hier (org_assignments): Ihren Platz bestimmt das Verzeichnis
    und darf ihn jederzeit ändern, der Eintrag von Hand bleibt davon unberührt stehen. Eine von Hand angelegte Person
    ohne Platz (etwa nur Geschäftsführung) bekommt ihn hier; hat sie schon einen, steht sie zusätzlich hier."""
    if person is None:
        return (await conn.execute(text(
            "INSERT INTO org_people (source, name, title, unit_id, vacant) VALUES ('hand', :n, :t, :u, :v) RETURNING id"),
            {"n": name or "unbesetzt", "t": title, "u": unit_id, "v": not name})).scalar_one()
    if person.unit_id is None and person.source == "hand":
        await conn.execute(text("UPDATE org_people SET title = :t, unit_id = :u WHERE id = :p"),
                           {"t": title, "u": unit_id, "p": person.id})
        return person.id
    if person.unit_id == unit_id and _title(person.title).lower() == title.lower():
        return None
    done = await conn.execute(text("INSERT INTO org_assignments (person_id, unit_id, title) VALUES (:p, :u, :t) "
                                   "ON CONFLICT DO NOTHING"), {"p": person.id, "u": unit_id, "t": title})
    return person.id if done.rowcount else None


async def _join_post(conn, post_id: int, person: int) -> bool:
    """Eine Person an eine Position setzen: als erste (org_positions.person_id) oder als weitere (org_assignments).
    Antwort: ob sie dazukam (falsch: sie steht dort schon)."""
    first = (await conn.execute(text("SELECT person_id FROM org_positions WHERE id = :id FOR UPDATE"),
                                {"id": post_id})).scalar_one()
    if first is None:
        await conn.execute(text("UPDATE org_positions SET person_id = :p WHERE id = :id"), {"p": person, "id": post_id})
        await conn.execute(text("DELETE FROM org_assignments WHERE position_id = :id AND person_id = :p"),
                           {"id": post_id, "p": person})
        return True
    if first == person:
        return False
    done = await conn.execute(text("INSERT INTO org_assignments (person_id, position_id) VALUES (:p, :id) "
                                   "ON CONFLICT DO NOTHING"), {"p": person, "id": post_id})
    return bool(done.rowcount)


@router.post(PAGE + "/positionen/{post_id}", dependencies=[Depends(csrf_protect)])
async def update_post(request: Request, post_id: int, name: str = Form(""), person: str | None = Form(None),
                      parent: str = Form(""), position: str = Form("0"), user: User = EDITOR):
    """Bezeichnung, Platz (parent: 'u:12', 'c:3' oder leer für ganz oben) und Reihenfolge. person kommt nur von der
    Schnittstelle: Dann hat die Position danach genau diese Person (leer: unbesetzt); ohne die Angabe bleiben ihre
    Personen, wie sie sind (hinzufügen: quick_add mit besetzung, entfernen: leave_post)."""
    name = _name(name, "Bezeichnung der Position")
    person = _title(person)[:120] if person is not None else None
    scope, _, number = parent.partition(":")
    parent_id = int(number) if scope in ("u", "c") and is_number(number) else None
    async with request.app.state.engine.begin() as conn:
        old = (await conn.execute(text("SELECT person_id FROM org_positions WHERE id = :id"), {"id": post_id})).one_or_none()
        if old is None:
            raise HTTPException(404, "Position nicht gefunden")
        table = {"u": "org_units", "c": "org_companies"}.get(scope)
        if parent_id and (await conn.execute(text(f"SELECT 1 FROM {table} WHERE id = :id"), {"id": parent_id})).first() is None:
            return _redirect(request, _post_url(post_id), error="Diesen Platz gibt es nicht mehr.")
        await conn.execute(text(
            "UPDATE org_positions SET name = :n, unit_id = :u, company_id = :c, position = :pos WHERE id = :id"),
            {"n": name, "u": parent_id if scope == "u" else None, "c": parent_id if scope == "c" else None,
             "pos": max(0, min(999, int(position))) if is_number(position) else 0, "id": post_id})
        if person is not None:
            person_id = await _person(conn, person, name) if person else None
            gone = set((await conn.execute(text("DELETE FROM org_assignments WHERE position_id = :id RETURNING person_id"),
                                           {"id": post_id})).scalars()) | {old.person_id}
            await conn.execute(text("UPDATE org_positions SET person_id = :p WHERE id = :id"), {"p": person_id, "id": post_id})
            for former in gone - {person_id}:
                await _drop_loose_person(conn, former)
    return _redirect(request, _post_url(post_id), ok="Position gespeichert.")


@router.post(PAGE + "/positionen/{post_id}/personen/{person_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def leave_post(request: Request, post_id: int, person_id: int, user: User = EDITOR):
    """Eine Person von der Position nehmen; war sie die erste, rückt die nächste nach. Die Person bleibt, wo sie sonst
    steht; eine nur für die Position von Hand angelegte geht mit."""
    async with request.app.state.engine.begin() as conn:
        first = (await conn.execute(text("SELECT person_id FROM org_positions WHERE id = :id FOR UPDATE"),
                                    {"id": post_id})).one_or_none()
        if first is None:
            raise HTTPException(404, "Position nicht gefunden")
        if first.person_id == person_id:
            await conn.execute(text(
                "WITH next AS (DELETE FROM org_assignments WHERE id = (SELECT min(id) FROM org_assignments "
                "WHERE position_id = :id) RETURNING person_id) "
                "UPDATE org_positions SET person_id = (SELECT person_id FROM next) WHERE id = :id"), {"id": post_id})
        else:
            done = await conn.execute(text("DELETE FROM org_assignments WHERE position_id = :id AND person_id = :p"),
                                      {"id": post_id, "p": person_id})
            if not done.rowcount:
                raise HTTPException(404, "Diese Person steht nicht an der Position.")
        await _drop_loose_person(conn, person_id)
    return _redirect(request, _post_url(post_id), ok="Entfernt.")


@router.post(PAGE + "/positionen/{post_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_post(request: Request, post_id: int, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        more = (await conn.execute(text("SELECT person_id FROM org_assignments WHERE position_id = :id"),
                                   {"id": post_id})).scalars().all()
        row = (await conn.execute(text("DELETE FROM org_positions WHERE id = :id RETURNING unit_id, company_id, person_id"),
                                  {"id": post_id})).one_or_none()
        if row is None:
            raise HTTPException(404, "Position nicht gefunden")
        for person_id in (row.person_id, *more):
            await _drop_loose_person(conn, person_id)
    log.info("Position gelöscht", extra={"by": user.id, "post_id": post_id})
    target = (f"{PAGE}?einheit={row.unit_id}" if row.unit_id else f"{PAGE}?gesellschaft={row.company_id}" if row.company_id
              else PAGE)
    return _redirect(request, target, ok="Position gelöscht.")


@router.post(PAGE + "/einheiten/{unit_id}/position", dependencies=[Depends(csrf_protect)])
async def unit_to_post(request: Request, unit_id: int, user: User = EDITOR):
    """Eine von Hand angelegte Abteilung, die nur für eine einzelne Rolle steht, in eine Position umwandeln: gleicher
    Name, gleicher Platz, die Person ist ihre Leitung bzw. ihre einzige Person."""
    async with request.app.state.engine.begin() as conn:
        unit = (await conn.execute(text(
            "SELECT id, name, source, parent_id, company_id, lead_id, position FROM org_units WHERE id = :id"),
            {"id": unit_id})).one_or_none()
        if unit is None:
            raise HTTPException(404, "Abteilung nicht gefunden")
        people = (await conn.execute(text(
            "SELECT id FROM org_people WHERE unit_id = :u AND NOT vacant "
            "UNION SELECT person_id FROM org_assignments WHERE unit_id = :u"), {"u": unit_id})).scalars().all()
        below = (await conn.execute(text(
            "SELECT (SELECT count(*) FROM org_units WHERE parent_id = :u) + (SELECT count(*) FROM org_positions WHERE unit_id = :u)"),
            {"u": unit_id})).scalar_one()
        if unit.source != "hand" or below or len(set(people) | ({unit.lead_id} if unit.lead_id else set())) > 1:
            return _redirect(request, _unit_url(unit_id), error="Umwandeln geht nur bei einer von Hand angelegten Abteilung "
                             "ohne Unterabteilungen und mit höchstens einer Person.")
        post_id = (await conn.execute(text(
            "INSERT INTO org_positions (name, unit_id, company_id, person_id, position) VALUES (:n, :u, :c, :p, :pos) "
            "RETURNING id"), {"n": unit.name, "u": unit.parent_id, "c": None if unit.parent_id else unit.company_id,
                              "p": unit.lead_id or (people[0] if people else None), "pos": unit.position})).scalar_one()
        await conn.execute(text("DELETE FROM org_units WHERE id = :id"), {"id": unit_id})
        # wer aus dem Verzeichnis in die Abteilung eingeordnet war, folgt wieder dem Verzeichnis; Platzhalter gehen
        await conn.execute(text("UPDATE org_people SET placed = false, title = '' WHERE placed AND unit_id IS NULL"))
        await conn.execute(text("DELETE FROM org_people WHERE source = 'hand' AND vacant AND unit_id IS NULL"))
    log.info("Abteilung in Position umgewandelt", extra={"by": user.id, "unit_id": unit_id, "post_id": post_id})
    return _redirect(request, _post_url(post_id), ok="In eine Position umgewandelt.")


@router.post(PAGE + "/leitung/{lead_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_lead(request: Request, lead_id: int, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        row = (await conn.execute(text("DELETE FROM org_company_leads WHERE id = :id RETURNING company_id, person_id"),
                                  {"id": lead_id})).one_or_none()
        if row:  # eine nur dafür von Hand angelegte Person geht mit
            await _drop_loose_person(conn, row.person_id)
    return _redirect(request, _company_url(row.company_id) if row else PAGE, ok="Entfernt.")


@router.post(PAGE + "/personen", dependencies=[Depends(csrf_protect)])
async def add_person(request: Request, name: str = Form(""), title: str = Form(""), unit_id: str = Form(""),
                     user: User = EDITOR):
    name = _name(name, "Name")
    unit = int(unit_id) if is_number(unit_id) else None
    async with request.app.state.engine.begin() as conn:
        await _need_unit(conn, unit)
        await conn.execute(text("INSERT INTO org_people (source, name, title, unit_id) VALUES ('hand', :n, :t, :u)"),
                           {"n": name, "t": " ".join(title.split())[:120], "u": unit})
    return _redirect(request, _unit_url(unit) if unit else f"{PAGE}?ansicht=personen", ok="Position angelegt.")


@router.post(PAGE + "/personen/{person_id}/genehmigung", dependencies=[Depends(csrf_protect)])
async def toggle_approver(request: Request, person_id: int, unit_id: str = Form(""), user: User = EDITOR):
    """Genehmigungsrecht einer Person umschalten: Sie entscheidet dann die Anträge der ihr Unterstellten (C-59)."""
    async with request.app.state.engine.begin() as conn:
        row = (await conn.execute(text("UPDATE org_people SET can_approve = NOT can_approve WHERE id = :id AND NOT vacant "
                                       "RETURNING name, can_approve"), {"id": person_id})).one_or_none()
        if row is None:
            raise HTTPException(404, "Diese Person gibt es nicht.")
        await audit.record(conn, "organigramm.genehmigung", user, row.name, darf_genehmigen=row.can_approve)
    back = _unit_url(int(unit_id)) if is_number(unit_id) else PAGE
    return _redirect(request, back, ok=f"{row.name} darf Anträge {'genehmigen' if row.can_approve else 'nicht mehr genehmigen'}.")


@router.post(PAGE + "/personen/{person_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_person(request: Request, person_id: int, unit_id: str = Form(""), user: User = EDITOR):
    """Von Hand angelegt: löschen – steht die Person noch woanders (weitere Stelle, Position, Geschäftsführung), verlässt
    sie nur ihren Platz und bleibt dort. Aus dem Verzeichnis und von Hand eingeordnet: wieder dem Verzeichnis überlassen.
    Sonst aus dem Verzeichnis: ausblenden (löschen ginge nicht, der nächste Abgleich brächte die Person zurück)."""
    hidden = False
    async with request.app.state.engine.begin() as conn:
        done = await conn.execute(text(
            "WITH old AS (SELECT p.id, p.unit_id FROM org_people p WHERE p.id = :id AND p.source = 'hand' AND NOT p.vacant "
            f"AND p.unit_id IS NOT NULL AND {ELSEWHERE}), "
            "lead AS (UPDATE org_units u SET lead_id = NULL, lead_fixed = false FROM old "
            "WHERE u.id = old.unit_id AND u.lead_id = old.id) "
            "UPDATE org_people p SET unit_id = NULL, title = '' FROM old WHERE p.id = old.id"), {"id": person_id})
        if not done.rowcount:
            done = await conn.execute(text("DELETE FROM org_people WHERE id = :id AND source = 'hand'"), {"id": person_id})
        if not done.rowcount:
            done = await conn.execute(text(
                "WITH old AS (SELECT id, unit_id FROM org_people WHERE id = :id AND placed), "
                "lead AS (UPDATE org_units u SET lead_id = NULL, lead_fixed = false FROM old "
                "WHERE u.id = old.unit_id AND u.lead_id = old.id) "
                "UPDATE org_people p SET placed = false, unit_id = NULL, title = '' FROM old WHERE p.id = old.id"),
                {"id": person_id})
        if not done.rowcount:
            done = await conn.execute(text(
                "UPDATE org_people SET hidden = true, unit_id = NULL WHERE id = :id AND source <> 'hand' AND NOT hidden"),
                {"id": person_id})
            hidden = bool(done.rowcount)
            if hidden:  # nirgends mehr als Leitung, Stellvertretung, Geschäftsführung oder Besetzung einer Position
                for statement in ("UPDATE org_units SET lead_id = NULL, lead_fixed = false WHERE lead_id = :id",
                                  "UPDATE org_units SET deputy_id = NULL WHERE deputy_id = :id",
                                  "DELETE FROM org_company_leads WHERE person_id = :id",
                                  "DELETE FROM org_assignments WHERE person_id = :id",
                                  "UPDATE org_positions SET person_id = NULL WHERE person_id = :id"):
                    await conn.execute(text(statement), {"id": person_id})
    target = _unit_url(int(unit_id)) if is_number(unit_id) else f"{PAGE}?ansicht=personen"
    if not done.rowcount:
        raise HTTPException(404, "Person nicht gefunden")
    if hidden:
        log.info("Person ausgeblendet", extra={"by": user.id, "person_id": person_id})
        _resync(request)  # die Abteilung bekommt gleich eine andere Leitung aus dem Verzeichnis
        return _redirect(request, target, ok="Person ausgeblendet. Beim Bearbeiten steht sie unter „Ausgeblendet“.")
    return _redirect(request, target, ok="Position entfernt.")


@router.post(PAGE + "/zuordnungen/{assignment_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def leave_stelle(request: Request, assignment_id: int, user: User = EDITOR):
    """Eine Person von einer Stelle nehmen, an der sie zusätzlich steht; ihr Platz bleibt."""
    async with request.app.state.engine.begin() as conn:
        row = (await conn.execute(text("DELETE FROM org_assignments WHERE id = :id AND unit_id IS NOT NULL "
                                       "RETURNING unit_id, title"), {"id": assignment_id})).one_or_none()
    if row is None:
        raise HTTPException(404, "Diesen Eintrag gibt es nicht.")
    return _redirect(request, _unit_url(row.unit_id), ok="Entfernt.")


@router.post(PAGE + "/zuordnungen/{assignment_id}/platz", dependencies=[Depends(csrf_protect)])
async def move_here(request: Request, assignment_id: int, user: User = EDITOR):
    """Die Stelle, an der eine Person zusätzlich steht, zu ihrem Platz machen: Sie steht danach nur noch hier, nicht
    mehr an ihrer bisherigen Stelle. Eine Person aus dem Verzeichnis bleibt dann auch beim Abgleich hier."""
    async with request.app.state.engine.begin() as conn:
        row = (await conn.execute(text("DELETE FROM org_assignments WHERE id = :id AND unit_id IS NOT NULL "
                                       "RETURNING person_id, unit_id, title"), {"id": assignment_id})).one_or_none()
        if row is None:
            raise HTTPException(404, "Diesen Eintrag gibt es nicht.")
        await conn.execute(text("UPDATE org_units SET lead_id = NULL, lead_fixed = false WHERE lead_id = :p AND id <> :u "
                                "AND id = (SELECT unit_id FROM org_people WHERE id = :p)"), {"p": row.person_id, "u": row.unit_id})
        await conn.execute(text("UPDATE org_people SET unit_id = :u, title = :t, placed = (source <> 'hand') WHERE id = :p"),
                           {"u": row.unit_id, "t": row.title, "p": row.person_id})
    log.info("Person versetzt", extra={"by": user.id, "person_id": row.person_id, "unit_id": row.unit_id})
    return _redirect(request, f"{PAGE}?{urlencode({'einheit': row.unit_id, 'stelle': row.title})}", ok="Steht jetzt nur noch hier.")


def _resync(request: Request) -> None:
    """Nach dem Aus- oder Einblenden den Abgleich im Hintergrund anstoßen, damit Abteilungen und Leitungen stimmen."""
    if request.app.state.settings.org_source:
        syncjobs.kick(request.app, org.JOB)


HIDDEN_TABLES = {"person": "org_people", "abteilung": "org_units", "gesellschaft": "org_companies"}


@router.post(PAGE + "/ausgeblendet/{kind}/{ident}/anzeigen", dependencies=[Depends(csrf_protect)])
async def show_again(request: Request, kind: str, ident: int, user: User = EDITOR):
    """Einen ausgeblendeten Eintrag aus dem Verzeichnis wieder zeigen."""
    if kind not in HIDDEN_TABLES:
        raise HTTPException(404, "Diesen Eintrag gibt es nicht.")
    async with request.app.state.engine.begin() as conn:
        done = await conn.execute(text(f"UPDATE {HIDDEN_TABLES[kind]} SET hidden = false WHERE id = :id AND hidden"),
                                  {"id": ident})
    if not done.rowcount:
        raise HTTPException(404, "Diesen Eintrag gibt es nicht.")
    log.info("Wieder eingeblendet", extra={"by": user.id, "art": kind, "id": ident})
    _resync(request)
    note = " Sie steht nach dem nächsten Abgleich wieder in ihrer Abteilung." if kind == "person" else ""
    return redirect(f"{PAGE}?bearbeiten=1", ok="Wird wieder angezeigt." + note)


@router.post(PAGE + "/einheiten/{unit_id}/dokumente", dependencies=[Depends(csrf_protect)])
async def link_document(request: Request, unit_id: int, document: str = Form(""), document_id: str = Form(""),
                        user: User = EDITOR):
    """document_id: das in der Vorschlagsliste gewählte Dokument; sonst gilt der eingegebene Name (oder die Nummer)."""
    async with request.app.state.engine.begin() as conn:
        doc_id = await proc.find_ablage_document(conn, document_id if is_number(document_id.strip()) else document, user)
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
