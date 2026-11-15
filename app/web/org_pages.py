"""Organigramm: Abteilungen als Baum, Personen, Standorte; pflegen (Redakteure), abgleichen (Administratoren)."""

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Request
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
class Unit:
    id: int
    name: str
    source: str
    parent_id: int | None
    lead: str | None
    lead_title: str | None
    staff: int
    location: str
    children: list["Unit"] = field(default_factory=list)
    total: int = 0  # Mitarbeitende einschließlich Unterabteilungen


def initials(name: str | None) -> str:
    parts = [p for p in (name or "").replace(",", " ").split() if p[:1].isalpha()]
    return "".join(p[0] for p in (parts[:1] + parts[-1:] if len(parts) > 1 else parts)).upper() or "?"


def _unit_url(unit_id: int) -> str:
    return f"{PAGE}?einheit={unit_id}#einheit"


async def _units(conn) -> tuple[list[Unit], dict[int, Unit]]:
    rows = await conn.execute(text(
        "SELECT u.id, u.name, u.source, u.parent_id, u.location, l.name AS lead, l.title AS lead_title, "
        "(SELECT count(*) FROM org_people p WHERE p.unit_id = u.id) AS staff "
        "FROM org_units u LEFT JOIN org_people l ON l.id = u.lead_id ORDER BY lower(u.name)"))
    by_id = {r.id: Unit(r.id, r.name, r.source, r.parent_id, r.lead, r.lead_title, r.staff, r.location) for r in rows}
    roots = []
    for unit in by_id.values():
        parent = by_id.get(unit.parent_id) if unit.parent_id else None
        (parent.children if parent else roots).append(unit)

    def total(unit: Unit, seen: frozenset = frozenset()) -> int:
        if unit.id in seen:
            return 0
        unit.total = unit.staff + sum(total(c, seen | {unit.id}) for c in unit.children)
        return unit.total

    for unit in roots:
        total(unit)
    return roots, by_id


@router.get(PAGE)
async def org_page(request: Request, ansicht: str = "abteilungen", q: str = "", einheit: int | None = None,
                   user: User = Depends(require("leser")), session: Session = Depends(current_session)):
    ansicht = ansicht if ansicht in ("abteilungen", "personen", "standorte") else "abteilungen"
    q = q.strip()[:100]
    async with request.app.state.engine.connect() as conn:
        roots, by_id = await _units(conn)
        pattern = f"%{q}%"
        people = (await conn.execute(text(
            "SELECT p.id, p.name, p.title, p.location, p.email, p.phone, p.source, u.id AS unit_id, u.name AS unit "
            "FROM org_people p LEFT JOIN org_units u ON u.id = p.unit_id "
            "WHERE :q = '' OR p.name ILIKE :p OR p.title ILIKE :p OR u.name ILIKE :p OR p.location ILIKE :p "
            "ORDER BY lower(p.name) LIMIT 2000"), {"q": q, "p": pattern})).mappings().all()
        meta = dict((await conn.execute(text("SELECT key, value FROM meta WHERE key LIKE 'org_%'"))).all())
        detail = None
        if einheit in by_id:
            row = (await conn.execute(text(
                "SELECT u.*, l.name AS lead_name, l.title AS lead_title, d.name AS deputy_name, "
                "pu.name AS parent_name FROM org_units u LEFT JOIN org_people l ON l.id = u.lead_id "
                "LEFT JOIN org_people d ON d.id = u.deputy_id LEFT JOIN org_units pu ON pu.id = u.parent_id "
                "WHERE u.id = :id"), {"id": einheit})).mappings().one()
            members = (await conn.execute(text(
                "SELECT id, name, title, source FROM org_people WHERE unit_id = :u ORDER BY lower(name)"),
                {"u": einheit})).mappings().all()
            where, params = scope_sql(AccessScope.of(user))  # nur verknüpfte Dokumente, die er auch finden darf
            links = (await conn.execute(text(
                f"SELECT l.id, d.id AS document_id, d.filename, d.ext FROM org_links l JOIN {FROM_DOCUMENTS} "
                f"ON d.id = l.document_id WHERE l.unit_id = :u AND {where} ORDER BY lower(d.filename)"),
                {**params, "u": einheit})).mappings().all()
            owned = (await conn.execute(text(
                "SELECT id, title FROM processes WHERE owner_unit_id = :u ORDER BY lower(title)"),
                {"u": einheit})).mappings().all()
            detail = {"unit": row, "members": members, "links": links, "children": by_id[einheit].children,
                      "total": by_id[einheit].total, "processes": owned}
        candidates = []
        if user.has("redakteur"):
            candidates = (await conn.execute(text(
                "SELECT d.id, d.filename FROM documents d JOIN sources s ON s.id = d.source_id WHERE s.kind = 'upload' "
                "ORDER BY lower(d.filename) LIMIT 2000"))).mappings().all()
    matching = {u.id for u in by_id.values() if q and q.lower() in f"{u.name} {u.lead or ''}".lower()}
    locations: dict[str, list] = defaultdict(list)
    for person in people:
        locations[person["location"] or "ohne Standort"].append(person)
    synced = datetime.fromisoformat(meta["org_synced_at"]) if meta.get("org_synced_at") else None
    return render(request, "org.html", {
        "ansicht": ansicht, "q": q, "roots": roots, "units": sorted(by_id.values(), key=lambda u: u.name.lower()),
        "matching": matching, "people": people, "locations": sorted(locations.items(), key=lambda i: i[0].lower()),
        "detail": detail, "synced": synced, "synced_from": dict(org.SOURCES).get(meta.get("org_synced_from", ""), ""),
        "source": request.app.state.settings.org_source, "can_edit": user.has("redakteur"),
        "can_sync": user.has("admin"), "candidates": candidates, "initials": initials,
        "all_people": (await _all_people(request)) if user.has("redakteur") and detail else [],
    }, session=session, active="org")


async def _all_people(request: Request):
    async with request.app.state.engine.connect() as conn:
        return (await conn.execute(text("SELECT id, name FROM org_people ORDER BY lower(name)"))).mappings().all()


# --- Abgleich -----------------------------------------------------------------------------------------

@router.post(PAGE + "/abgleich", dependencies=[Depends(csrf_protect)])
async def sync_now(request: Request, user: User = Depends(require("admin"))):
    try:
        counts = await org.sync(request.app)
    except Exception as exc:
        return redirect(PAGE, error=f"Abgleich fehlgeschlagen: {str(exc)[:240]}")
    return redirect(PAGE, ok=f"Abgeglichen: {counts['personen']} Personen in {counts['abteilungen']} Abteilungen.")


# --- Von Hand pflegen ---------------------------------------------------------------------------------

def _name(value: str, what: str) -> str:
    value = " ".join(value.split())
    if not value or len(value) > 120:
        raise HTTPException(400, f"{what}: bitte 1 bis 120 Zeichen.")
    return value


@router.post(PAGE + "/einheiten", dependencies=[Depends(csrf_protect)])
async def add_unit(request: Request, name: str = Form(""), parent_id: str = Form(""), user: User = EDITOR):
    name = _name(name, "Name der Abteilung")
    async with request.app.state.engine.begin() as conn:
        exists = (await conn.execute(text("SELECT 1 FROM org_units WHERE lower(name) = lower(:n)"), {"n": name})).first()
        if exists:
            return redirect(PAGE, error=f"Eine Abteilung „{name}“ gibt es schon.")
        unit_id = (await conn.execute(text(
            "INSERT INTO org_units (name, source, parent_id, parent_fixed) VALUES (:n, 'hand', :p, true) RETURNING id"),
            {"n": name, "p": int(parent_id) if parent_id.isdigit() else None})).scalar_one()
    log.info("Abteilung angelegt", extra={"by": user.id, "unit_id": unit_id})
    return redirect(_unit_url(unit_id), ok="Abteilung angelegt.")


@router.post(PAGE + "/einheiten/{unit_id}", dependencies=[Depends(csrf_protect)])
async def update_unit(request: Request, unit_id: int, parent_id: str = Form(""), lead_id: str = Form(""),
                      deputy_id: str = Form(""), location: str = Form(""), description: str = Form(""),
                      user: User = EDITOR):
    """Leitung und Oberabteilung „automatisch“ (leer) folgen wieder dem Verzeichnis; sonst sind sie fest."""
    parent = int(parent_id) if parent_id.isdigit() else None
    async with request.app.state.engine.begin() as conn:
        unit = (await conn.execute(text("SELECT id, source FROM org_units WHERE id = :id"), {"id": unit_id})).one_or_none()
        if unit is None:
            raise HTTPException(404, "Abteilung nicht gefunden")
        if parent is not None:
            parents = dict((await conn.execute(text("SELECT id, parent_id FROM org_units"))).all())
            parents[unit_id] = parent
            if parent == unit_id or org._cycle(parents, unit_id, parent):
                return redirect(_unit_url(unit_id), error="Eine Abteilung kann nicht unter sich selbst stehen.")
        automatic = unit.source == "verzeichnis"
        await conn.execute(text(
            "UPDATE org_units SET parent_id = CASE WHEN :pa THEN parent_id ELSE :p END, parent_fixed = NOT :pa, "
            "lead_id = CASE WHEN :la THEN lead_id ELSE :l END, lead_fixed = NOT :la, deputy_id = :d, "
            "location = :loc, description = :desc WHERE id = :id"),
            {"pa": automatic and parent_id == "auto", "p": parent, "la": automatic and lead_id == "auto",
             "l": int(lead_id) if lead_id.isdigit() else None, "d": int(deputy_id) if deputy_id.isdigit() else None,
             "loc": " ".join(location.split())[:120], "desc": description.strip()[:2000], "id": unit_id})
    return redirect(_unit_url(unit_id), ok="Abteilung gespeichert. Leitung und Oberabteilung „aus dem Verzeichnis“ "
                                            "stellt der nächste Abgleich ein." if automatic else "Abteilung gespeichert.")


@router.post(PAGE + "/einheiten/{unit_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_unit(request: Request, unit_id: int, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        done = await conn.execute(text("DELETE FROM org_units WHERE id = :id AND source = 'hand'"), {"id": unit_id})
    if not done.rowcount:
        return redirect(_unit_url(unit_id), error="Nur von Hand angelegte Abteilungen lassen sich löschen.")
    return redirect(PAGE, ok="Abteilung gelöscht.")


@router.post(PAGE + "/personen", dependencies=[Depends(csrf_protect)])
async def add_person(request: Request, name: str = Form(""), title: str = Form(""), unit_id: str = Form(""),
                     user: User = EDITOR):
    name = _name(name, "Name")
    unit = int(unit_id) if unit_id.isdigit() else None
    async with request.app.state.engine.begin() as conn:
        await conn.execute(text("INSERT INTO org_people (source, name, title, unit_id) VALUES ('hand', :n, :t, :u)"),
                           {"n": name, "t": " ".join(title.split())[:120], "u": unit})
    return redirect(_unit_url(unit) if unit else f"{PAGE}?ansicht=personen", ok="Position angelegt.")


@router.post(PAGE + "/personen/{person_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_person(request: Request, person_id: int, unit_id: str = Form(""), user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        done = await conn.execute(text("DELETE FROM org_people WHERE id = :id AND source = 'hand'"), {"id": person_id})
    target = _unit_url(int(unit_id)) if unit_id.isdigit() else f"{PAGE}?ansicht=personen"
    if not done.rowcount:
        return redirect(target, error="Personen aus dem Verzeichnis lassen sich nur dort entfernen.")
    return redirect(target, ok="Position entfernt.")


@router.post(PAGE + "/einheiten/{unit_id}/dokumente", dependencies=[Depends(csrf_protect)])
async def link_document(request: Request, unit_id: int, document: str = Form(""), user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        doc_id = (await conn.execute(text(
            "SELECT d.id FROM documents d JOIN sources s ON s.id = d.source_id WHERE s.kind = 'upload' "
            "AND (CAST(d.id AS text) = :v OR lower(d.filename) = lower(:v)) ORDER BY d.id LIMIT 1"),
            {"v": document.strip()})).scalar_one_or_none()
        if doc_id is None:
            return redirect(_unit_url(unit_id), error="Dieses Dokument gibt es in der Ablage nicht.")
        await conn.execute(text("INSERT INTO org_links (unit_id, document_id) VALUES (:u, :d) ON CONFLICT DO NOTHING"),
                           {"u": unit_id, "d": doc_id})
    return redirect(_unit_url(unit_id), ok="Dokument verknüpft.")


@router.post(PAGE + "/verknuepfungen/{link_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def unlink(request: Request, link_id: int, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        unit_id = (await conn.execute(text("DELETE FROM org_links WHERE id = :id RETURNING unit_id"),
                                      {"id": link_id})).scalar_one_or_none()
    return redirect(_unit_url(unit_id) if unit_id else PAGE, ok="Verknüpfung entfernt.")
