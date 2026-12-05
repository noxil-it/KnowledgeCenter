"""Prozesse lesen und ändern: Landkarte, Steckbrief mit Schritten, Risikoregister, Freigabe.

Jede Änderung macht den Prozess wieder zum Entwurf, bis er freigegeben wird (eigenes Recht). Wer weder bearbeiten
noch freigeben darf, liest immer die letzte freigegebene Fassung; nie freigegebene Prozesse gibt es für ihn nicht.
Der Ablauf (`flow`) besteht aus Elementen, die aufeinander zeigen; gezeichnet wird das Diagramm in der Oberfläche.
"""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import text

from app import files
from app import processes as proc
from app.api.v1.common import PREFIX, Body, call_page, changed, items
from app.auth.deps import require
from app.auth.service import User
from app.web import process_pages as pages

router = APIRouter(prefix=f"{PREFIX}/processes", tags=["Prozesse"])
READER = Depends(require("leser"))
EDITOR = Depends(require("processes.edit"))
RELEASER = Depends(require("processes.release"))
STEP_LISTS = ("inputs", "outputs", "roles", "tools")


class Kpi(Body):
    name: str
    target: str = ""
    frequency: str = ""


class Risk(Body):
    text: str
    level: Literal["", "niedrig", "mittel", "hoch"] = ""
    measure: str = ""


class ProcessFields(Body):
    title: str | None = None
    placement: str | None = None  # Schlüssel einer Kategorie („kern“) oder „g:<Nummer>“ einer Gruppe, siehe /structure
    position: int | None = None
    owner_unit_id: int | None = None  # verantwortliche Abteilung aus dem Organigramm
    owner_label: str | None = None  # oder ein freier Name
    systems: list[str] | None = None  # Schlüssel der Managementsysteme
    purpose: str | None = None  # Ziel und Zweck
    requirements: list[str] | None = None  # Vorgaben
    kpis: list[Kpi] | None = None
    risks: list[str] | None = None  # Risiken des ganzen Prozesses; die der Schritte stehen am Schritt
    notes: str | None = None
    review_months: int | None = None
    next_review: date | None = None
    layout: Literal["liste", "spalten"] | None = None
    companies: list[int] | None = None  # Geltungsbereich: Gesellschaften, leer: die ganze Gruppe
    units: list[int] | None = None  # Geltungsbereich: Abteilungen


class ProcessIn(ProcessFields):
    title: str
    placement: str = "unterstuetzung"


class StepFields(Body):
    title: str | None = None
    description: str | None = None
    inputs: list[str] | None = None  # Eingang; der Name eines anderen Prozesses ist eine Schnittstelle
    outputs: list[str] | None = None
    roles: list[str] | None = None  # Stellen, wie sie im Organigramm heißen
    tools: list[str] | None = None
    risks: list[Risk] | None = None
    detail_id: int | None = None  # eigener Prozess dieses Schritts


class StepIn(StepFields):
    title: str


class Move(Body):
    direction: Literal["up", "down"]


class FlowFields(Body):
    kind: Literal["start", "schritt", "entscheidung", "ende"] | None = None
    lane: str | None = None  # Bahn: die Rolle oder Abteilung, in der das Element steht
    label: str | None = None
    sublabel: str | None = None
    description: str | None = None
    next_id: int | None = None  # das folgende Element
    yes_id: int | None = None  # bei einer Entscheidung: weiter bei Ja
    no_id: int | None = None  # bei einer Entscheidung: weiter bei Nein
    step_id: int | None = None  # der Schritt des Steckbriefs, den das Element zeigt


class FlowIn(FlowFields):
    label: str
    kind: Literal["start", "schritt", "entscheidung", "ende"] = "schritt"


class DocumentLink(Body):
    document_id: int  # ein Dokument der Ablage
    step_id: int | None = None  # am Schritt statt am ganzen Prozess


class Note(Body):
    note: str = ""


def _clean(values: list[str]) -> list[str]:
    return [" ".join(v.split())[:300] for v in values if v.strip()][:50]


async def _exact(request: Request, table: str, ident: int, lists: dict[str, list[str]]) -> None:
    """Das Formular der Oberfläche trennt eine einzelne Zeile an Kommas. Über die Schnittstelle ist jede Angabe ein
    Eintrag der Liste; steht nach dem Speichern etwas anderes da, wird es berichtigt."""
    columns = ", ".join(lists)
    async with request.app.state.engine.begin() as conn:
        stored = (await conn.execute(text(f"SELECT {columns} FROM {table} WHERE id = :id"), {"id": ident})).one()
        for column, wanted in lists.items():
            if list(getattr(stored, column)) != _clean(wanted):
                await conn.execute(text(f"UPDATE {table} SET {column} = :v WHERE id = :id"),
                                   {"v": _clean(wanted), "id": ident})


async def _own(request: Request, process_id: int) -> dict:
    """Der Stand in Arbeit mit den eigenen Angaben der Schritte (Grundlage jeder Änderung)."""
    async with request.app.state.engine.connect() as conn:
        current = await proc.content(conn, process_id)
    if current is None:
        raise HTTPException(404, "Prozess nicht gefunden")
    return current


async def _shown(request: Request, process_id: int, user: User, version: int | None = None) -> dict:
    """Der Prozess, wie dieses Konto ihn lesen darf (wie der Steckbrief der Oberfläche)."""
    drafts = proc.sees_drafts(user)
    async with request.app.state.engine.connect() as conn:
        current = await proc.content(conn, process_id)
        if current is None or not (drafts or current["version"]):
            raise HTTPException(404, "Prozess nicht gefunden")
        shown = None
        if not drafts and current["status"] == "entwurf":  # in Arbeit: gelesen wird die freigegebene Fassung
            valid = await proc.released_content(conn, process_id, current["version"]) or {}
            current = {**current, "status": "freigegeben",
                       **{k: valid[k] for k in ("companies", "units", "review_months") if k in valid}}
            if version is None or version >= current["version"]:
                version, shown = None, valid
        if version is not None:
            shown = await proc.released_content(conn, process_id, version)
            if shown is None:
                raise HTTPException(404, "Diese Fassung gibt es nicht")
        elif shown is None:
            shown = await proc.with_details(conn, current, drafts=drafts)
        if not drafts:
            shown = await proc.without_drafts(conn, shown)
        shown = await proc.without_closed(conn, user, shown)
        versions = (await conn.execute(text(
            "SELECT v.version, v.note, v.released_at, u.display_name AS released_by FROM process_versions v "
            "LEFT JOIN users u ON u.id = v.released_by WHERE v.process_id = :p ORDER BY v.version DESC"),
            {"p": process_id})).mappings().all()
    return {**shown, "id": process_id, "status": current["status"], "version": current["version"],
            "next_review": current["next_review"], "shown_version": shown.get("version"),
            "state": proc.state(current["status"], date.fromisoformat(current["next_review"])
                                if current["next_review"] else None, date.today()),
            "versions": [dict(v) for v in versions], "url": f"/prozesse/{process_id}"}


def _form(c: dict) -> dict:
    """Der Steckbrief als Formular der Seite „Bearbeiten“."""
    return {"title": c["title"], "placement": c.get("placement") or (f"g:{c['group_id']}" if c["group_id"] else c["category"]),
            "position": str(c["position"] or 0), "review_months": str(c["review_months"] or 12),
            "owner_unit_id": str(c["owner_unit_id"] or ""), "owner_label": c["owner_label"] or "",
            "layout": c["layout"], "next_review": str(c["next_review"] or ""), "systems": list(c["systems"]),
            "purpose": c["purpose"] or "", "requirements": "\n".join(c["requirements"]),
            "kpis": proc.kpis_text(c["kpis"]), "risks": "\n".join(c["risks"]), "notes": c["notes"] or "",
            "companies": [x["id"] if isinstance(x, dict) else x for x in c["companies"]],
            "units": [x["id"] if isinstance(x, dict) else x for x in c["units"]]}


def _changes(body: ProcessFields) -> dict:
    changes = changed(body)
    for key in ("requirements", "risks", "systems", "companies", "units", "kpis"):
        if changes.get(key, []) is None:
            changes[key] = []
    return changes


async def _save(request: Request, process_id: int, changes: dict, user: User) -> None:
    merged = {**await _own(request, process_id), **changes}
    await call_page(pages.save, request, user, _form(merged), process_id=process_id)
    await _exact(request, "processes", process_id, {"requirements": merged["requirements"], "risks": merged["risks"]})


# --- Lesen --------------------------------------------------------------------------------------------

@router.get("", summary="Prozesse auflisten")
async def list_processes(request: Request, q: str = "", system: str = "", company_id: int = 0, user: User = READER):
    """`q` sucht in Namen, Verantwortlichen, Schritten, Stellen und Dokumenten; `system` ist der Schlüssel eines
    Managementsystems; `company_id` zeigt, was für diese Gesellschaft gilt (mit ihren Varianten)."""
    async with request.app.state.engine.connect() as conn:
        rows = await pages._items(conn, drafts=proc.sees_drafts(user), system=system, q=q.strip(), company=company_id,
                                  closed=await files.closed_folders(conn, user))
    return items([{**r, "systems": list(r["systems"]), "scope": list(r["scope"])} for r in rows])


@router.get("/structure", summary="Kategorien, Gruppen und Managementsysteme")
async def structure(request: Request, user: User = READER):
    """Was sich bei `placement` und `systems` angeben lässt."""
    async with request.app.state.engine.connect() as conn:
        areas, groups, systems = await proc.areas(conn), await proc.groups(conn), await proc.systems(conn)
    return {"categories": [{**a, "placement": a["key"]} for a in areas],
            "groups": [{"id": g.id, "name": g.name, "category": g.category, "parent_id": g.parent_id,
                        "placement": f"g:{g.id}"} for g in groups.values()],
            "systems": systems}


@router.get("/risks", summary="Risikoregister über alle Prozesse")
async def risks(request: Request, user: User = READER):
    async with request.app.state.engine.connect() as conn:
        return items(await proc.risk_register(conn, drafts=proc.sees_drafts(user)))


@router.get("/{process_id}", summary="Einen Prozess lesen")
async def get_process(request: Request, process_id: int, version: int | None = None, user: User = READER):
    """Der Steckbrief mit Schritten, Dokumenten und Ablauf. `version` liefert eine frühere freigegebene Fassung."""
    return await _shown(request, process_id, user, version)


# --- Ändern -------------------------------------------------------------------------------------------

@router.post("", status_code=201, summary="Prozess anlegen")
async def create_process(request: Request, body: ProcessIn, user: User = EDITOR):
    """Legt einen Entwurf an. Schritte kommen über `…/steps` dazu, sichtbar für alle wird er mit `…/release`."""
    done = await call_page(pages.create, request, user, {"title": body.title, "placement": body.placement})
    process_id = done.number(r"/prozesse/(\d+)")
    changes = _changes(body)
    try:
        if set(changes) - {"title", "placement"}:
            await _save(request, process_id, changes, user)
    except HTTPException:
        await call_page(pages.delete, request, user, process_id=process_id)
        raise
    return await _shown(request, process_id, user)


@router.patch("/{process_id}", summary="Steckbrief ändern")
@router.put("/{process_id}", include_in_schema=False)
async def update_process(request: Request, process_id: int, body: ProcessFields, user: User = EDITOR):
    """Nur die angegebenen Felder ändern sich; Listen werden jeweils ganz ersetzt."""
    await _save(request, process_id, _changes(body), user)
    return await _shown(request, process_id, user)


@router.delete("/{process_id}", status_code=204, summary="Prozess löschen")
async def delete_process(request: Request, process_id: int, user: User = EDITOR):
    await _own(request, process_id)
    await call_page(pages.delete, request, user, process_id=process_id)


@router.post("/{process_id}/release", summary="Prozess freigeben")
async def release(request: Request, process_id: int, body: Note | None = None, user: User = RELEASER):
    """Der Stand in Arbeit wird die neue Fassung, die alle lesen. Verlangt Ziel und Zweck und mindestens einen
    Schritt."""
    await call_page(pages.release, request, user, {"note": body.note if body else ""}, process_id=process_id)
    return await _shown(request, process_id, user)


@router.post("/{process_id}/reviewed", summary="Überprüfung eintragen")
async def reviewed(request: Request, process_id: int, body: Note | None = None, user: User = EDITOR):
    """Setzt die nächste Überprüfung um den Turnus weiter."""
    await call_page(pages.reviewed, request, user, {"note": body.note if body else ""}, process_id=process_id)
    return await _shown(request, process_id, user)


# --- Schritte -----------------------------------------------------------------------------------------

async def _save_step(request: Request, process_id: int, step_id: int, changes: dict, user: User) -> None:
    step = next((s for s in (await _own(request, process_id))["steps"] if s["id"] == step_id), None)
    if step is None:
        raise HTTPException(404, "Schritt nicht gefunden")
    merged = {**step, **{k: ([] if v is None and k != "detail_id" else v) for k, v in changes.items()}}
    await call_page(pages.save_step, request, user, {
        "title": merged["title"] or step["title"], "description": merged["description"] or "",
        **{key: "\n".join(merged[key]) for key in STEP_LISTS},
        "risks": proc.risks_text(merged["risks"]), "detail_id": str(merged["detail_id"] or "")},
        process_id=process_id, step_id=step_id)
    await _exact(request, "process_steps", step_id, {key: merged[key] for key in STEP_LISTS})


@router.post("/{process_id}/steps", status_code=201, summary="Schritt anhängen")
async def add_step(request: Request, process_id: int, body: StepIn, user: User = EDITOR):
    done = await call_page(pages.add_step, request, user, {"title": body.title}, process_id=process_id)
    await _save_step(request, process_id, done.number(r"schritt-(\d+)"), changed(body), user)
    return await _shown(request, process_id, user)


@router.patch("/{process_id}/steps/{step_id}", summary="Schritt ändern")
@router.put("/{process_id}/steps/{step_id}", include_in_schema=False)
async def update_step(request: Request, process_id: int, step_id: int, body: StepFields, user: User = EDITOR):
    await _save_step(request, process_id, step_id, changed(body), user)
    return await _shown(request, process_id, user)


@router.post("/{process_id}/steps/{step_id}/move", summary="Schritt nach oben oder unten schieben")
async def move_step(request: Request, process_id: int, step_id: int, body: Move, user: User = EDITOR):
    await call_page(pages.move_step, request, user, {"richtung": "hoch" if body.direction == "up" else "runter"},
                    process_id=process_id, step_id=step_id)
    return await _shown(request, process_id, user)


@router.delete("/{process_id}/steps/{step_id}", status_code=204, summary="Schritt löschen")
async def delete_step(request: Request, process_id: int, step_id: int, user: User = EDITOR):
    await _own(request, process_id)
    await call_page(pages.delete_step, request, user, process_id=process_id, step_id=step_id)


# --- Ablauf -------------------------------------------------------------------------------------------

FLOW_FIELDS = ("kind", "lane", "label", "sublabel", "description", "next_id", "yes_id", "no_id", "step_id")


async def _save_flow(request: Request, process_id: int, flow_id: int, changes: dict, user: User) -> None:
    current = await _own(request, process_id)
    element = next((f for f in current["flow"] if f["id"] == flow_id), None)
    if element is None:
        raise HTTPException(404, "Element nicht gefunden")
    merged = {**element, **changes}
    elements, steps = {f["id"] for f in current["flow"]} - {flow_id}, {s["id"] for s in current["steps"]}
    for key in ("next_id", "yes_id", "no_id"):  # die Oberfläche bietet nur Vorhandenes an; hier wird es geprüft
        if merged[key] is not None and merged[key] not in elements:
            raise HTTPException(400, f"{key}: Ein anderes Element mit der Nummer {merged[key]} hat dieser Ablauf nicht.")
    if merged["step_id"] is not None and merged["step_id"] not in steps:
        raise HTTPException(400, f"step_id: Einen Schritt mit der Nummer {merged['step_id']} hat dieser Prozess nicht.")
    await call_page(pages.save_flow, request, user,
                    {key: "" if merged[key] is None else str(merged[key]) for key in FLOW_FIELDS},
                    process_id=process_id, flow_id=flow_id)


@router.post("/{process_id}/flow", status_code=201, summary="Element an den Ablauf anhängen")
async def add_flow(request: Request, process_id: int, body: FlowIn, user: User = EDITOR):
    """Start, Schritt, Entscheidung oder Ende. Verbunden wird über `next_id` (bei Entscheidungen `yes_id` und
    `no_id`); das Ziel muss es schon geben, also zuerst die Elemente anlegen und dann verbinden."""
    done = await call_page(pages.add_flow, request, user, {"kind": body.kind, "lane": body.lane or "", "label": body.label},
                           process_id=process_id)
    flow_id = done.number(r"element-(\d+)")
    try:
        await _save_flow(request, process_id, flow_id, changed(body), user)
    except HTTPException:
        await call_page(pages.delete_flow, request, user, process_id=process_id, flow_id=flow_id)
        raise
    return await _shown(request, process_id, user)


@router.patch("/{process_id}/flow/{flow_id}", summary="Element des Ablaufs ändern")
@router.put("/{process_id}/flow/{flow_id}", include_in_schema=False)
async def update_flow(request: Request, process_id: int, flow_id: int, body: FlowFields, user: User = EDITOR):
    await _save_flow(request, process_id, flow_id, changed(body), user)
    return await _shown(request, process_id, user)


@router.post("/{process_id}/flow/{flow_id}/move", summary="Element in der Reihenfolge verschieben")
async def move_flow(request: Request, process_id: int, flow_id: int, body: Move, user: User = EDITOR):
    """Die Reihenfolge bestimmt, in welcher Spalte ein Element im Diagramm steht."""
    await call_page(pages.move_flow, request, user, {"richtung": "hoch" if body.direction == "up" else "runter"},
                    process_id=process_id, flow_id=flow_id)
    return await _shown(request, process_id, user)


@router.delete("/{process_id}/flow/{flow_id}", status_code=204, summary="Element des Ablaufs löschen")
async def delete_flow(request: Request, process_id: int, flow_id: int, user: User = EDITOR):
    if flow_id not in {f["id"] for f in (await _own(request, process_id))["flow"]}:
        raise HTTPException(404, "Element nicht gefunden")
    await call_page(pages.delete_flow, request, user, process_id=process_id, flow_id=flow_id)


# --- Dokumente ----------------------------------------------------------------------------------------

@router.post("/{process_id}/documents", status_code=201, summary="Dokument der Ablage verknüpfen")
async def link_document(request: Request, process_id: int, body: DocumentLink, user: User = EDITOR):
    """Am ganzen Prozess oder mit `step_id` an einem Schritt. In der Antwort steht die Verknüpfung als `link_id`."""
    await call_page(pages.link_document, request, user, {
        "document_id": str(body.document_id), "step_id": "" if body.step_id is None else str(body.step_id)},
        process_id=process_id)
    return await _shown(request, process_id, user)


@router.delete("/{process_id}/documents/{link_id}", status_code=204, summary="Verknüpfung mit einem Dokument lösen")
async def unlink_document(request: Request, process_id: int, link_id: int, user: User = EDITOR):
    current = await _own(request, process_id)
    links = [d["link_id"] for d in current["documents"]] + [d["link_id"] for s in current["steps"] for d in s["documents"]]
    if link_id not in links:
        raise HTTPException(404, "Diese Verknüpfung gibt es nicht.")
    await call_page(pages.unlink_document, request, user, process_id=process_id, link_id=link_id)
