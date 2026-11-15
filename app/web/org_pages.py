"""Organigramm: Unternehmensgruppe (Gesellschaften mit Beteiligungsquote) und Abteilungen als Baum, fachliche
Zuständigkeiten (Matrix), Personen, Standorte; pflegen (Redakteure), abgleichen (Administratoren)."""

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
    company_id: int | None = None
    matrix: int = 0  # fachliche Zuständigkeiten (ausgehend)
    children: list["Unit"] = field(default_factory=list)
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
    total: int = 0


def share_text(value) -> str:
    """Beteiligungsquote ohne überflüssige Nachkommastellen: 100, 51, 25,1."""
    return f"{float(value):g}".replace(".", ",") if value is not None else ""


def initials(name: str | None) -> str:
    parts = [p for p in (name or "").replace(",", " ").split() if p[:1].isalpha()]
    return "".join(p[0] for p in (parts[:1] + parts[-1:] if len(parts) > 1 else parts)).upper() or "?"


def _unit_url(unit_id: int) -> str:
    return f"{PAGE}?einheit={unit_id}#einheit"


async def _units(conn) -> tuple[list[Unit], dict[int, Unit], list[Company], dict[int, Company]]:
    """Baum: Gesellschaften (mit Töchtern und ihren Abteilungen), dazu Abteilungen ohne Gesellschaft. Eine
    Abteilung ohne eigene Gesellschaft gehört zu der ihrer Oberabteilung; wechselt die Gesellschaft, steht die
    Abteilung unter ihrer Gesellschaft statt unter der Oberabteilung."""
    rows = await conn.execute(text(
        "SELECT u.id, u.name, u.source, u.parent_id, u.location, u.company_id, l.name AS lead, l.title AS lead_title, "
        "(SELECT count(*) FROM org_people p WHERE p.unit_id = u.id) AS staff, "
        "(SELECT count(*) FROM org_matrix m WHERE m.unit_id = u.id) AS matrix "
        "FROM org_units u LEFT JOIN org_people l ON l.id = u.lead_id ORDER BY lower(u.name)"))
    by_id = {r.id: Unit(r.id, r.name, r.source, r.parent_id, r.lead, r.lead_title, r.staff, r.location, r.company_id,
                        r.matrix) for r in rows}
    companies = {r.id: Company(r.id, r.name, r.source, r.parent_id, r.share, r.location) for r in await conn.execute(
        text("SELECT id, name, source, parent_id, share, location FROM org_companies ORDER BY position, lower(name)"))}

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
        if parent and company_of(parent) == own and not org._cycle(unit_parents, unit.id, parent.id):
            parent.children.append(unit)
        elif own is not None:
            companies[own].units.append(unit)
        else:
            roots.append(unit)
    parents = {c.id: c.parent_id for c in companies.values()}
    company_roots = []
    for company in companies.values():
        parent = companies.get(company.parent_id) if company.parent_id else None
        if parent and not org._cycle(parents, company.id, parent.id):
            parent.children.append(company)
        else:
            company_roots.append(company)

    def total(unit: Unit, seen: frozenset = frozenset()) -> int:
        if unit.id in seen:
            return 0
        unit.total = unit.staff + sum(total(c, seen | {unit.id}) for c in unit.children)
        return unit.total

    def company_total(company: Company) -> int:
        company.total = sum(total(u) for u in company.units) + sum(company_total(c) for c in company.children)
        return company.total

    for unit in roots:
        total(unit)
    for company in company_roots:
        company_total(company)
    return roots, by_id, company_roots, companies


@router.get(PAGE)
async def org_page(request: Request, ansicht: str = "abteilungen", q: str = "", einheit: int | None = None,
                   gesellschaft: int | None = None, user: User = Depends(require("leser")),
                   session: Session = Depends(current_session)):
    ansicht = ansicht if ansicht in ("abteilungen", "personen", "standorte") else "abteilungen"
    q = q.strip()[:100]
    async with request.app.state.engine.connect() as conn:
        roots, by_id, company_roots, companies = await _units(conn)
        pattern = f"%{q}%"
        people = (await conn.execute(text(
            "SELECT p.id, p.name, p.title, p.location, p.email, p.phone, p.source, u.id AS unit_id, u.name AS unit "
            "FROM org_people p LEFT JOIN org_units u ON u.id = p.unit_id "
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
                      "total": by_id[einheit].total, "processes": owned, **await _matrix(conn, unit_id=einheit)}
        elif gesellschaft in companies:
            row = (await conn.execute(text(
                "SELECT c.*, m.name AS parent_name FROM org_companies c LEFT JOIN org_companies m ON m.id = c.parent_id "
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
    matching = {u.id for u in by_id.values() if q and q.lower() in f"{u.name} {u.lead or ''}".lower()}
    matching_companies = {c.id for c in companies.values() if q and q.lower() in c.name.lower()}
    locations: dict[str, list] = defaultdict(list)
    for person in people:
        locations[person["location"] or "ohne Standort"].append(person)
    synced = datetime.fromisoformat(meta["org_synced_at"]) if meta.get("org_synced_at") else None
    return render(request, "org.html", {
        "ansicht": ansicht, "q": q, "roots": roots, "units": sorted(by_id.values(), key=lambda u: u.name.lower()),
        "company_roots": company_roots, "companies": sorted(companies.values(), key=lambda c: c.name.lower()),
        "matching": matching, "matching_companies": matching_companies, "people": people,
        "locations": sorted(locations.items(), key=lambda i: i[0].lower()), "share_text": share_text,
        "detail": detail, "company_detail": company_detail, "synced": synced,
        "synced_from": dict(org.SOURCES).get(meta.get("org_synced_from", ""), ""),
        "source": request.app.state.settings.org_source, "can_edit": user.has("redakteur"),
        "can_sync": user.has("admin"), "candidates": candidates, "initials": initials,
        "all_people": (await _all_people(request)) if user.has("redakteur") and detail else [],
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
                      company_id: str = Form("auto"), user: User = EDITOR):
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
                return redirect(_unit_url(unit_id), error="Eine Abteilung kann nicht unter sich selbst stehen.")
        automatic = unit.source == "verzeichnis"
        company = int(company_id) if company_id.isdigit() else None
        if company is not None and (await conn.execute(text("SELECT 1 FROM org_companies WHERE id = :c"),
                                                       {"c": company})).first() is None:
            company = None
        await conn.execute(text(
            "UPDATE org_units SET company_id = CASE WHEN :ca THEN company_id ELSE :c END, company_fixed = NOT :ca "
            "WHERE id = :id"), {"ca": automatic and company_id == "auto", "c": company, "id": unit_id})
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
        return redirect(PAGE, error="Die Beteiligungsquote ist eine Zahl über 0 bis 100.")
    async with request.app.state.engine.begin() as conn:
        if (await conn.execute(text("SELECT 1 FROM org_companies WHERE lower(name) = lower(:n)"), {"n": name})).first():
            return redirect(PAGE, error=f"Eine Gesellschaft „{name}“ gibt es schon.")
        company_id = (await conn.execute(text(
            "INSERT INTO org_companies (name, source, parent_id, share) VALUES (:n, 'hand', :p, :s) RETURNING id"),
            {"n": name, "p": await _company_parent(conn, None, parent_id), "s": quota})).scalar_one()
    log.info("Gesellschaft angelegt", extra={"by": user.id, "company_id": company_id})
    return redirect(_company_url(company_id), ok="Gesellschaft angelegt.")


@router.post(PAGE + "/gesellschaften/{company_id}", dependencies=[Depends(csrf_protect)])
async def update_company(request: Request, company_id: int, name: str = Form(""), parent_id: str = Form(""),
                         share: str = Form(""), location: str = Form(""), description: str = Form(""),
                         position: str = Form("0"), user: User = EDITOR):
    try:
        quota = _share(share)
        number = max(0, min(999, int(position or 0)))
    except ValueError:
        return redirect(_company_url(company_id), error="Quote (über 0 bis 100) und Position sind Zahlen.")
    async with request.app.state.engine.begin() as conn:
        company = (await conn.execute(text("SELECT id, name, source FROM org_companies WHERE id = :id"),
                                      {"id": company_id})).one_or_none()
        if company is None:
            raise HTTPException(404, "Gesellschaft nicht gefunden")
        # Namen aus dem Verzeichnis bleiben, sonst legt der nächste Abgleich sie neu an
        new_name = _name(name, "Name der Gesellschaft") if company.source == "hand" else company.name
        if (await conn.execute(text("SELECT 1 FROM org_companies WHERE lower(name) = lower(:n) AND id <> :id"),
                               {"n": new_name, "id": company_id})).first():
            return redirect(_company_url(company_id), error=f"Eine Gesellschaft „{new_name}“ gibt es schon.")
        try:
            parent = await _company_parent(conn, company_id, parent_id)
        except ValueError as exc:
            return redirect(_company_url(company_id), error=str(exc))
        await conn.execute(text(
            "UPDATE org_companies SET name = :n, parent_id = :p, share = :s, location = :l, description = :d, "
            "position = :pos WHERE id = :id"),
            {"n": new_name, "p": parent, "s": quota, "l": " ".join(location.split())[:120],
             "d": description.strip()[:2000], "pos": number, "id": company_id})
    return redirect(_company_url(company_id), ok="Gesellschaft gespeichert.")


@router.post(PAGE + "/gesellschaften/{company_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_company(request: Request, company_id: int, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        done = await conn.execute(text("DELETE FROM org_companies WHERE id = :id AND source = 'hand'"), {"id": company_id})
    if not done.rowcount:
        return redirect(_company_url(company_id), error="Nur von Hand angelegte Gesellschaften lassen sich löschen.")
    return redirect(PAGE, ok="Gesellschaft gelöscht.")


@router.post(PAGE + "/einheiten/{unit_id}/matrix", dependencies=[Depends(csrf_protect)])
async def add_matrix(request: Request, unit_id: int, target: str = Form(""), label: str = Form(""),
                     user: User = EDITOR):
    """Fachliche Zuständigkeit: Ziel 'u:12' (Abteilung) oder 'c:3' (Gesellschaft)."""
    kind, _, number = target.partition(":")
    if kind not in ("u", "c") or not number.isdigit() or (kind == "u" and int(number) == unit_id):
        return redirect(_unit_url(unit_id), error="Bitte eine andere Abteilung oder eine Gesellschaft wählen.")
    table = "org_units" if kind == "u" else "org_companies"
    async with request.app.state.engine.begin() as conn:
        if (await conn.execute(text("SELECT 1 FROM org_units WHERE id = :u"), {"u": unit_id})).first() is None or (
                await conn.execute(text(f"SELECT 1 FROM {table} WHERE id = :t"), {"t": int(number)})).first() is None:
            raise HTTPException(404, "Nicht gefunden")
        await conn.execute(text(
            "INSERT INTO org_matrix (unit_id, target_unit_id, target_company_id, label) VALUES (:u, :tu, :tc, :l)"),
            {"u": unit_id, "tu": int(number) if kind == "u" else None, "tc": int(number) if kind == "c" else None,
             "l": " ".join(label.split())[:120]})
    return redirect(_unit_url(unit_id), ok="Fachliche Zuständigkeit eingetragen.")


@router.post(PAGE + "/matrix/{matrix_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_matrix(request: Request, matrix_id: int, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        unit_id = (await conn.execute(text("DELETE FROM org_matrix WHERE id = :id RETURNING unit_id"),
                                      {"id": matrix_id})).scalar_one_or_none()
    return redirect(_unit_url(unit_id) if unit_id else PAGE, ok="Fachliche Zuständigkeit entfernt.")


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
