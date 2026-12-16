"""Organigramm lesen und ändern: Gesellschaften, Abteilungen, Positionen und die Personen auf ihren Stellen.

Geändert wird wie beim Bearbeiten in der Oberfläche. Was aus Microsoft 365 oder Active Directory kommt, behält
seinen Namen; „löschen“ blendet es aus, weil der nächste Abgleich es sonst zurückbrächte.
"""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import text

from app.api.v1.common import PREFIX, Body, call_page, changed
from app.auth.deps import require
from app.auth.service import User
from app.web import org_pages as pages

router = APIRouter(prefix=f"{PREFIX}/org", tags=["Organigramm"])
READER = Depends(require("leser"))
EDITOR = Depends(require("org.edit"))
Auto = Literal["auto"]  # wieder dem Verzeichnis folgen (nur bei Abteilungen aus dem Verzeichnis)


class UnitIn(Body):
    name: str
    parent_id: int | None = None  # Oberabteilung
    company_id: int | None = None  # Gesellschaft, wenn die Abteilung direkt unter ihr steht


class UnitChange(Body):
    name: str | None = None
    parent_id: int | Auto | None = None
    company_id: int | Auto | None = None
    lead_id: int | Auto | None = None  # Leitung: Nummer einer Person
    deputy_id: int | None = None
    location: str | None = None
    description: str | None = None
    position: int | None = None  # Reihenfolge unter den Nachbarn


class CompanyIn(Body):
    name: str
    parent_id: int | None = None  # Muttergesellschaft
    share: float | None = None  # Beteiligungsquote in Prozent
    location: str = ""
    description: str = ""
    domains: list[str] = []  # E-Mail-Domains: Der Abgleich ordnet Personen mit so einer Adresse hier ein
    is_group: bool = False  # Gruppe: fasst Gesellschaften zusammen (diese nennen sie als parent_id)


class CompanyChange(Body):
    name: str | None = None
    parent_id: int | None = None
    share: float | None = None
    location: str | None = None
    description: str | None = None
    domains: list[str] | None = None
    position: int | None = None
    is_group: bool | None = None


class Lead(Body):
    name: str  # Name der Person
    title: str = "Geschäftsführung"
    person_id: int | None = None  # bei gleichen Namen: welche Person gemeint ist (Nummer aus people)


class PersonIn(Body):
    name: str  # Name der Person
    title: str  # Bezeichnung der Stelle
    unit_id: int
    person_id: int | None = None  # bei gleichen Namen: welche Person gemeint ist (Nummer aus people)


class PositionPerson(Body):
    name: str  # Name der Person
    person_id: int | None = None  # bei gleichen Namen: welche Person gemeint ist (Nummer aus people)


class PositionIn(Body):
    name: str  # Bezeichnung der Position
    person: str = ""  # Name der Person, leer: unbesetzt
    unit_id: int | None = None
    company_id: int | None = None


class PositionChange(Body):
    name: str | None = None
    person: str | None = None
    unit_id: int | None = None
    company_id: int | None = None
    position: int | None = None


def _line(value: str, *separators: str) -> str:
    """Eine Zeile ohne die Zeichen, die in der Leiste „Hinzufügen“ Einträge trennen."""
    for separator in separators:
        value = value.replace(separator, " ")
    return " ".join(value.split())[:120]


def _place(unit_id: int | None, company_id: int | None) -> str:
    if unit_id is not None and company_id is not None:
        raise HTTPException(400, "Entweder unit_id oder company_id angeben, nicht beides.")
    return f"u:{unit_id}" if unit_id is not None else f"c:{company_id}" if company_id is not None else ""


async def _structure(request: Request) -> dict:
    async with request.app.state.engine.connect() as conn:
        _roots, units, _company_roots, companies, posts = await pages._units(conn)
        unit_more = {r.id: r for r in await conn.execute(text(
            "SELECT id, description, deputy_id, position, parent_fixed, lead_fixed, company_fixed FROM org_units"))}
        company_more = {r.id: r for r in await conn.execute(text(
            "SELECT id, description, domains, position FROM org_companies"))}
        leads: dict[int, list] = {}
        for r in (await conn.execute(text(
                "SELECT cl.id, cl.company_id, cl.title, cl.person_id, p.name FROM org_company_leads cl "
                "JOIN org_people p ON p.id = cl.person_id AND NOT p.hidden ORDER BY lower(cl.title), lower(p.name)"))).mappings():
            leads.setdefault(r["company_id"], []).append({k: r[k] for k in ("id", "title", "person_id", "name")})
        people = (await conn.execute(text(
            "SELECT id, name, honorific, title, unit_id, email, phone, location, source FROM org_people "
            "WHERE NOT hidden AND NOT vacant ORDER BY lower(name), id"))).mappings().all()
        more: dict[int, list] = {}  # an welchen Stellen eine Person zusätzlich steht
        for r in (await conn.execute(text(
                "SELECT id, person_id, unit_id, title FROM org_assignments WHERE unit_id IS NOT NULL ORDER BY id"))).mappings():
            more.setdefault(r["person_id"], []).append({k: r[k] for k in ("id", "unit_id", "title")})

    def above(node) -> dict | None:
        kinds = {"u": "unit", "c": "company"}
        return {"type": kinds[node.above[0]], "id": node.above[1]} if node.above else None

    return {
        "companies": [{
            "id": c.id, "name": c.name, "source": c.source, "parent_id": c.parent_id, "is_group": c.group,
            "share": float(c.share) if c.share is not None else None, "location": c.location,
            "description": company_more[c.id].description, "position": company_more[c.id].position,
            "domains": [d for d in company_more[c.id].domains.split(",") if d], "leads": leads.get(c.id, []),
            "staff_total": c.total} for c in companies.values()],
        "units": [{
            "id": u.id, "name": u.name, "source": u.source, "parent_id": u.parent_id, "company_id": u.company_id,
            "above": above(u), "lead_id": u.lead_id, "lead": u.lead, "deputy_id": unit_more[u.id].deputy_id,
            "location": u.location, "description": unit_more[u.id].description, "position": unit_more[u.id].position,
            "staff": u.staff, "staff_total": u.total} for u in units.values()],
        "positions": [{
            "id": p.id, "name": p.name, "above": above(p), "position": p.order,
            "person": {k: p.person[k] for k in ("id", "name", "email")} if p.person else None,
            "people": [{k: person[k] for k in ("id", "name", "email")} for person in p.people]} for p in posts.values()],
        "people": [{**p, "assignments": more.get(p["id"], [])} for p in people],
    }


async def _one(request: Request, part: str, ident: int, what: str) -> dict:
    found = next((entry for entry in (await _structure(request))[part] if entry["id"] == ident), None)
    if found is None:
        raise HTTPException(404, f"{what} nicht gefunden")
    return found


async def _quick(request: Request, user: User, kind: str, parent: str, **fields) -> None:
    """Über die Leiste „Hinzufügen“ der Oberfläche anlegen; was es dort schon gibt, ist ein Konflikt."""
    done = await call_page(pages.quick_add, request, user, {"kind": kind, "parent": parent, **fields})
    if done.message.startswith("0 angelegt"):
        raise HTTPException(409, "Das gibt es dort schon.")


async def _scalar(request: Request, statement: str, **params):
    async with request.app.state.engine.connect() as conn:
        return (await conn.execute(text(statement), params)).scalar_one_or_none()


# --- Lesen --------------------------------------------------------------------------------------------

@router.get("", summary="Organigramm lesen")
async def get_org(request: Request, user: User = READER):
    """Gesellschaften (mit Geschäftsführung), Abteilungen, Positionen und Personen. `above` nennt, worunter ein
    Knoten im Diagramm steht; `staff_total` zählt Unterabteilungen mit."""
    return await _structure(request)


# --- Abteilungen --------------------------------------------------------------------------------------

@router.post("/units", status_code=201, summary="Abteilung anlegen")
async def create_unit(request: Request, body: UnitIn, user: User = EDITOR):
    name = _line(body.name, ":", "|")
    await _quick(request, user, "abteilung", _place(body.parent_id, body.company_id), name=name)
    unit_id = await _scalar(request, "SELECT id FROM org_units WHERE lower(name) = lower(:n) AND parent_id IS NOT "
                            "DISTINCT FROM :p AND company_id IS NOT DISTINCT FROM :c ORDER BY id DESC LIMIT 1",
                            n=name, p=body.parent_id, c=body.company_id)
    return await _one(request, "units", unit_id, "Abteilung")


@router.patch("/units/{unit_id}", summary="Abteilung ändern")
@router.put("/units/{unit_id}", include_in_schema=False)
async def update_unit(request: Request, unit_id: int, body: UnitChange, user: User = EDITOR):
    """Nur die angegebenen Felder ändern sich. Bei einer Abteilung aus dem Verzeichnis lassen sich Oberabteilung,
    Gesellschaft und Leitung festlegen oder mit `"auto"` wieder dem Verzeichnis überlassen; ihr Name bleibt."""
    async with request.app.state.engine.connect() as conn:
        row = (await conn.execute(text("SELECT * FROM org_units WHERE id = :u AND NOT hidden"),
                                  {"u": unit_id})).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Abteilung nicht gefunden")
    changes = changed(body)

    def choice(key: str, fixed: str) -> str:
        if key in changes:
            return "" if changes[key] is None else str(changes[key])
        return "auto" if row["source"] == "verzeichnis" and not row[fixed] else str(row[key] or "")

    values = {"parent_id": choice("parent_id", "parent_fixed"), "lead_id": choice("lead_id", "lead_fixed"),
              "company_id": choice("company_id", "company_fixed"),
              "deputy_id": str(changes.get("deputy_id", row["deputy_id"]) or ""),
              "location": changes.get("location", row["location"]) or "",
              "description": changes.get("description", row["description"]) or "",
              "name": changes.get("name") or row["name"], "position": str(changes.get("position", row["position"]) or 0)}
    await call_page(pages.update_unit, request, user, values, unit_id=unit_id)
    return await _one(request, "units", unit_id, "Abteilung")


@router.delete("/units/{unit_id}", status_code=204, summary="Abteilung löschen oder ausblenden")
async def delete_unit(request: Request, unit_id: int, user: User = EDITOR):
    await call_page(pages.delete_unit, request, user, unit_id=unit_id)


# --- Gesellschaften -----------------------------------------------------------------------------------

def _company_form(values: dict) -> dict:
    return {"name": values["name"], "parent_id": str(values["parent_id"] or ""),
            "share": "" if values["share"] is None else str(values["share"]), "location": values["location"],
            "description": values["description"], "position": str(values.get("position") or 0),
            "domains": ",".join(values["domains"]), "is_group": "1" if values.get("is_group") else ""}


@router.post("/companies", status_code=201, summary="Gesellschaft anlegen")
async def create_company(request: Request, body: CompanyIn, user: User = EDITOR):
    values = body.model_dump()
    done = await call_page(pages.add_company, request, user, _company_form(values))
    company_id = done.number(r"gesellschaft=(\d+)")
    if body.location or body.description or body.domains:
        try:
            await call_page(pages.update_company, request, user, _company_form(values), company_id=company_id)
        except HTTPException:
            await call_page(pages.delete_company, request, user, company_id=company_id)
            raise
    return await _one(request, "companies", company_id, "Gesellschaft")


@router.patch("/companies/{company_id}", summary="Gesellschaft ändern")
@router.put("/companies/{company_id}", include_in_schema=False)
async def update_company(request: Request, company_id: int, body: CompanyChange, user: User = EDITOR):
    current = await _one(request, "companies", company_id, "Gesellschaft")
    await call_page(pages.update_company, request, user,
                    _company_form({**current, **changed(body)}), company_id=company_id)
    return await _one(request, "companies", company_id, "Gesellschaft")


@router.delete("/companies/{company_id}", status_code=204, summary="Gesellschaft löschen oder ausblenden")
async def delete_company(request: Request, company_id: int, user: User = EDITOR):
    await call_page(pages.delete_company, request, user, company_id=company_id)


@router.post("/companies/{company_id}/leads", status_code=201, summary="Geschäftsführung eintragen")
async def add_lead(request: Request, company_id: int, body: Lead, user: User = EDITOR):
    """Nimmt die vorhandene Person dieses Namens, sonst entsteht sie."""
    await _one(request, "companies", company_id, "Gesellschaft")
    await call_page(pages.quick_add, request, user, {"kind": "leitung", "parent": f"c:{company_id}",
                                                     "name": _line(body.name), "title": _line(body.title, ":"),
                                                     "person_id": str(body.person_id or "")})
    return await _one(request, "companies", company_id, "Gesellschaft")


@router.delete("/leads/{lead_id}", status_code=204, summary="Geschäftsführung entfernen")
async def delete_lead(request: Request, lead_id: int, user: User = EDITOR):
    if await _scalar(request, "SELECT 1 FROM org_company_leads WHERE id = :l", l=lead_id) is None:
        raise HTTPException(404, "Eintrag nicht gefunden")
    await call_page(pages.delete_lead, request, user, lead_id=lead_id)


# --- Personen auf Stellen -----------------------------------------------------------------------------

@router.post("/people", status_code=201, summary="Person auf eine Stelle einer Abteilung setzen")
async def add_person(request: Request, body: PersonIn, user: User = EDITOR):
    """Gibt es die Person noch nicht, entsteht sie von Hand. Eine Person aus dem Verzeichnis behält ihren Platz
    (`unit_id`, `title`) und steht zusätzlich hier (`assignments`); der Abgleich lässt das stehen. Heißen mehrere so,
    sagt `person_id`, wer gemeint ist (sonst 400)."""
    name, title = _line(body.name), _line(body.title, ":")
    if not name or not title:
        raise HTTPException(400, "Name und Bezeichnung der Stelle sind nötig.")
    await _one(request, "units", body.unit_id, "Abteilung")
    await _quick(request, user, "stelle", f"u:{body.unit_id}", title=title, person=name, person_id=str(body.person_id or ""))
    person_id = await _scalar(
        request, "SELECT p.id FROM org_people p WHERE lower(p.name) = lower(:n) AND NOT p.vacant AND NOT p.hidden "
        "AND (p.unit_id = :u OR EXISTS (SELECT 1 FROM org_assignments a WHERE a.person_id = p.id AND a.unit_id = :u)) "
        "ORDER BY (p.id = :pick) DESC, p.id DESC LIMIT 1", u=body.unit_id, n=name, pick=body.person_id or 0)
    return await _one(request, "people", person_id, "Person")


@router.delete("/assignments/{assignment_id}", status_code=204, summary="Person von einer weiteren Stelle nehmen")
async def delete_assignment(request: Request, assignment_id: int, user: User = EDITOR):
    """Die Nummer steht bei der Person unter `assignments`. Ihr Platz bleibt."""
    await call_page(pages.leave_stelle, request, user, assignment_id=assignment_id)


@router.delete("/people/{person_id}", status_code=204, summary="Person von ihrer Stelle nehmen")
async def delete_person(request: Request, person_id: int, user: User = EDITOR):
    """Von Hand angelegt: löschen. Aus dem Verzeichnis eingeordnet: wieder dem Verzeichnis überlassen. Sonst
    ausblenden."""
    await call_page(pages.delete_person, request, user, person_id=person_id)


# --- Positionen ---------------------------------------------------------------------------------------

@router.post("/positions", status_code=201, summary="Position anlegen")
async def create_position(request: Request, body: PositionIn, user: User = EDITOR):
    """Eine einzelne Rolle ohne eigene Abteilung: unter einer Abteilung, einer Gesellschaft oder ganz oben. Weitere
    Personen kommen über `/positions/{id}/people` dazu."""
    name = _line(body.name, ":", "|")
    await _quick(request, user, "position", _place(body.unit_id, body.company_id), name=name,
                 person=_line(body.person))
    post_id = await _scalar(request, "SELECT id FROM org_positions WHERE lower(name) = lower(:n) AND unit_id IS NOT "
                            "DISTINCT FROM :u AND company_id IS NOT DISTINCT FROM :c ORDER BY id DESC LIMIT 1",
                            n=name, u=body.unit_id, c=body.company_id)
    return await _one(request, "positions", post_id, "Position")


@router.patch("/positions/{post_id}", summary="Position ändern")
@router.put("/positions/{post_id}", include_in_schema=False)
async def update_position(request: Request, post_id: int, body: PositionChange, user: User = EDITOR):
    """`person`: Die Position hat danach genau diese Person (leer: unbesetzt); ohne die Angabe bleiben ihre Personen.
    `unit_id` oder `company_id` setzt den Platz; beide `null`: ganz oben."""
    current = await _one(request, "positions", post_id, "Position")
    changes = changed(body)
    if "unit_id" in changes or "company_id" in changes:
        parent = _place(changes.get("unit_id"), changes.get("company_id"))
    else:
        parent = f"{current['above']['type'][0]}:{current['above']['id']}" if current["above"] else ""
    await call_page(pages.update_post, request, user, {
        "name": changes.get("name") or current["name"], "parent": parent,
        "person": _line(changes["person"] or "") if "person" in changes else None,
        "position": str(changes.get("position", current["position"]) or 0)}, post_id=post_id)
    return await _one(request, "positions", post_id, "Position")


@router.post("/positions/{post_id}/people", status_code=201, summary="Weitere Person an eine Position setzen")
async def add_position_person(request: Request, post_id: int, body: PositionPerson, user: User = EDITOR):
    """Die Person behält, wo sie sonst steht. Steht sie schon an der Position: 409."""
    await _one(request, "positions", post_id, "Position")
    name = _line(body.name)
    if not name:
        raise HTTPException(400, "Der Name der Person ist nötig.")
    await _quick(request, user, "besetzung", f"p:{post_id}", person=name, person_id=str(body.person_id or ""))
    return await _one(request, "positions", post_id, "Position")


@router.delete("/positions/{post_id}/people/{person_id}", status_code=204, summary="Person von einer Position nehmen")
async def delete_position_person(request: Request, post_id: int, person_id: int, user: User = EDITOR):
    await call_page(pages.leave_post, request, user, post_id=post_id, person_id=person_id)


@router.delete("/positions/{post_id}", status_code=204, summary="Position löschen")
async def delete_position(request: Request, post_id: int, user: User = EDITOR):
    await call_page(pages.delete_post, request, user, post_id=post_id)
