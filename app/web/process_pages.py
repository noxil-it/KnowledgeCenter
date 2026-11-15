"""Prozesse: Prozesslandkarte, Steckbrief, Bearbeiten (Redakteure), Freigeben (Administratoren)."""

import json
import logging
from datetime import date

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import text

from app import processes as proc
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.web.common import redirect, render
from app.web.org_pages import initials

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.processes")
EDITOR = Depends(require("redakteur"))
ADMIN = Depends(require("admin"))
PAGE = "/prozesse"
TABS = (("ueberblick", "Überblick"), ("ablauf", "Ablauf"), ("dokumente", "Dokumente"), ("historie", "Historie"), ("ueberpruefung", "Überprüfung"))


def _url(process_id: int, suffix: str = "") -> str:
    return f"{PAGE}/{process_id}{suffix}"


@router.get(PAGE)
async def landscape(request: Request, system: str = "", q: str = "", user: User = Depends(require("leser")),
                    session: Session = Depends(current_session)):
    system = system if system in proc.SYSTEM_KEYS else ""
    q = q.strip()[:100]
    async with request.app.state.engine.connect() as conn:
        rows = (await conn.execute(text(
            "SELECT p.id, p.title, p.category, p.position, p.status, p.version, p.next_review, p.systems, "
            "COALESCE(NULLIF(p.owner_label, ''), u.name, '') AS owner FROM processes p "
            "LEFT JOIN org_units u ON u.id = p.owner_unit_id "
            "WHERE (:sys = '' OR :sys = ANY(p.systems)) AND (:q = '' OR p.title ILIKE :p OR p.owner_label ILIKE :p "
            "OR u.name ILIKE :p OR EXISTS (SELECT 1 FROM process_steps s WHERE s.process_id = p.id AND "
            "(s.title ILIKE :p OR array_to_string(s.roles, ' ') ILIKE :p)) OR EXISTS (SELECT 1 FROM process_documents pd "
            "JOIN documents d ON d.id = pd.document_id WHERE pd.process_id = p.id AND d.filename ILIKE :p)) "
            "ORDER BY p.position, lower(p.title)"), {"sys": system, "q": q, "p": f"%{q}%"})).mappings().all()
        total = (await conn.execute(text(
            "SELECT count(*) AS all, count(*) FILTER (WHERE status = 'freigegeben') AS released FROM processes"))).one()
    today = date.today()
    items = [{**r, "state": proc.state(r["status"], r["next_review"], today)} for r in rows]
    due = [i for i in items if i["state"] == "faellig"]
    return render(request, "processes.html", {
        "groups": [(key, label, sub, [i for i in items if i["category"] == key]) for key, label, sub in proc.CATEGORIES],
        "systems": proc.SYSTEMS, "system_colors": {k: c for k, _, c in proc.SYSTEMS}, "system": system, "q": q,
        "total": total, "due": due, "today": today, "can_edit": user.has("redakteur"),
    }, session=session, active="processes")


@router.post(PAGE, dependencies=[Depends(csrf_protect)])
async def create(request: Request, title: str = Form(""), category: str = Form("unterstuetzung"), user: User = EDITOR):
    title = " ".join(title.split())[:200]
    if not title or category not in proc.CATEGORY_LABELS:
        return redirect(PAGE, error="Bitte einen Namen und eine Gruppe angeben.")
    async with request.app.state.engine.begin() as conn:
        position = (await conn.execute(text("SELECT COALESCE(max(position), 0) + 1 FROM processes WHERE category = :c"),
                                       {"c": category})).scalar_one()
        process_id = (await conn.execute(text(
            "INSERT INTO processes (title, category, position, updated_by) VALUES (:t, :c, :p, :u) RETURNING id"),
            {"t": title, "c": category, "p": position, "u": user.id})).scalar_one()
    log.info("Prozess angelegt", extra={"by": user.id, "process_id": process_id})
    return redirect(_url(process_id, "/bearbeiten"), ok="Prozess angelegt. Jetzt Steckbrief und Schritte ausfüllen.")


@router.get(PAGE + "/{process_id}")
async def profile(request: Request, process_id: int, tab: str = "ueberblick", schritt: int | None = None,
                  version: int | None = None, knoten: int | None = None, user: User = Depends(require("leser")),
                  session: Session = Depends(current_session)):
    tab = tab if tab in dict(TABS) else "ueberblick"
    async with request.app.state.engine.connect() as conn:
        current = await proc.content(conn, process_id)
        if current is None:
            raise HTTPException(404, "Prozess nicht gefunden")
        shown = current
        if version is not None:  # eine frühere Fassung ansehen
            stored = (await conn.execute(text(
                "SELECT content FROM process_versions WHERE process_id = :p AND version = :v"),
                {"p": process_id, "v": version})).scalar_one_or_none()
            if stored is None:
                raise HTTPException(404, "Diese Fassung gibt es nicht")
            shown = stored
        versions = (await conn.execute(text(
            "SELECT v.version, v.note, v.released_at, u.display_name AS by FROM process_versions v "
            "LEFT JOIN users u ON u.id = v.released_by WHERE v.process_id = :p ORDER BY v.version DESC"),
            {"p": process_id})).mappings().all()
        reviews = (await conn.execute(text(
            "SELECT r.reviewed_at, r.note, u.display_name AS by FROM process_reviews r "
            "LEFT JOIN users u ON u.id = r.reviewed_by WHERE r.process_id = :p ORDER BY r.reviewed_at DESC LIMIT 50"),
            {"p": process_id})).mappings().all()
    steps = shown["steps"]
    selected = next((s for s in steps if s["id"] == schritt), steps[0] if steps else None)
    flow = shown.get("flow") or []
    layout = proc.flow_layout(flow)
    node = None
    if layout:
        node = next((n for n in layout["nodes"] if n["id"] == knoten), None) or next(
            (n for n in layout["nodes"] if n["kind"] in ("schritt", "entscheidung")), layout["nodes"][0])
        node = {**node, "step": next((s for s in steps if s["id"] == node.get("step_id")), None)}
    next_review = date.fromisoformat(current["next_review"]) if current["next_review"] else None
    return render(request, "process.html", {
        "p": shown, "current": current, "old_version": version, "tab": tab, "tabs": TABS, "selected": selected,
        "versions": versions, "reviews": reviews, "next_review": next_review, "layout": layout, "node": node,
        "kind_labels": proc.FLOW_KIND_LABELS,
        "state": proc.state(current["status"], next_review, date.today()),
        "systems": {k: (n, c) for k, n, c in proc.SYSTEMS}, "category_label": proc.CATEGORY_LABELS[shown["category"]],
        "initials": initials, "can_edit": user.has("redakteur"), "can_release": user.has("admin"),
    }, session=session, active="processes")


# --- Bearbeiten --------------------------------------------------------------------------------------

@router.get(PAGE + "/{process_id}/bearbeiten")
async def edit_page(request: Request, process_id: int, user: User = EDITOR, session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        current = await proc.content(conn, process_id)
        if current is None:
            raise HTTPException(404, "Prozess nicht gefunden")
        units = (await conn.execute(text("SELECT id, name FROM org_units ORDER BY lower(name)"))).mappings().all()
        candidates = (await conn.execute(text(
            "SELECT d.filename FROM documents d JOIN sources s ON s.id = d.source_id WHERE s.kind = 'upload' "
            "ORDER BY lower(d.filename) LIMIT 2000"))).scalars().all()
    lanes = sorted({f["lane"] for f in current["flow"] if f["lane"]} | {r for s in current["steps"] for r in s["roles"]})
    return render(request, "process_edit.html", {
        "flow_kinds": proc.FLOW_KINDS, "lanes": lanes,
        "p": current, "units": units, "candidates": candidates, "categories": proc.CATEGORIES, "systems": proc.SYSTEMS,
        "kpis_text": proc.kpis_text(current["kpis"]), "risks_text": proc.risks_text,
        "can_release": user.has("admin"),
    }, session=session, active="processes")


async def _exists(conn, process_id: int) -> None:
    if (await conn.execute(text("SELECT 1 FROM processes WHERE id = :id"), {"id": process_id})).first() is None:
        raise HTTPException(404, "Prozess nicht gefunden")


@router.post(PAGE + "/{process_id}", dependencies=[Depends(csrf_protect)])
async def save(request: Request, process_id: int, user: User = EDITOR):
    form = await request.form()
    title = " ".join(str(form.get("title", "")).split())[:200]
    category = str(form.get("category", ""))
    if not title or category not in proc.CATEGORY_LABELS:
        return redirect(_url(process_id, "/bearbeiten"), error="Name und Gruppe sind nötig.")
    try:
        position = max(0, min(999, int(str(form.get("position", "0")) or 0)))
        review_months = max(1, min(60, int(str(form.get("review_months", "12")) or 12)))
    except ValueError:
        return redirect(_url(process_id, "/bearbeiten"), error="Position und Turnus sind Zahlen.")
    owner = str(form.get("owner_unit_id", ""))
    next_review = str(form.get("next_review", "")).strip()
    try:
        next_review_date = date.fromisoformat(next_review) if next_review else None
    except ValueError:
        return redirect(_url(process_id, "/bearbeiten"), error="Das Datum der nächsten Überprüfung ist ungültig.")
    values = {
        "id": process_id, "t": title, "c": category, "pos": position,
        "o": int(owner) if owner.isdigit() else None, "ol": " ".join(str(form.get("owner_label", "")).split())[:120],
        "sys": [s for s in form.getlist("systems") if s in proc.SYSTEM_KEYS],
        "pu": str(form.get("purpose", "")).strip()[:3000], "req": proc.lines(str(form.get("requirements", ""))),
        "k": json.dumps(proc.parse_kpis(str(form.get("kpis", "")))),
        "r": proc.lines(str(form.get("risks", ""))), "n": str(form.get("notes", "")).strip()[:3000],
        "rm": review_months, "nr": next_review_date,
    }
    async with request.app.state.engine.begin() as conn:
        await _exists(conn, process_id)
        await conn.execute(text(
            "UPDATE processes SET title = :t, category = :c, position = :pos, owner_unit_id = :o, owner_label = :ol, "
            "systems = :sys, purpose = :pu, requirements = :req, kpis = CAST(:k AS jsonb), risks = :r, notes = :n, "
            "review_months = :rm, next_review = :nr WHERE id = :id"), values)
        await proc.touch(conn, process_id, user.id)
    return redirect(_url(process_id, "/bearbeiten"), ok="Gespeichert. Der Prozess ist bis zur Freigabe ein Entwurf.")


@router.post(PAGE + "/{process_id}/schritte", dependencies=[Depends(csrf_protect)])
async def add_step(request: Request, process_id: int, title: str = Form(""), user: User = EDITOR):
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
                    risks: str = Form(""), user: User = EDITOR):
    title = " ".join(title.split())[:200]
    if not title:
        return redirect(_url(process_id, f"/bearbeiten#schritt-{step_id}"), error="Der Schritt braucht einen Namen.")
    async with request.app.state.engine.begin() as conn:
        done = await conn.execute(text(
            "UPDATE process_steps SET title = :t, description = :d, inputs = :i, outputs = :o, roles = :r, tools = :tl, "
            "risks = CAST(:rk AS jsonb) WHERE id = :s AND process_id = :p"),
            {"t": title, "d": description.strip()[:3000], "i": proc.lines(inputs), "o": proc.lines(outputs),
             "r": proc.lines(roles), "tl": proc.lines(tools), "rk": json.dumps(proc.parse_risks(risks)),
             "s": step_id, "p": process_id})
        if not done.rowcount:
            raise HTTPException(404, "Schritt nicht gefunden")
        await proc.touch(conn, process_id, user.id)
    return redirect(_url(process_id, f"/bearbeiten#schritt-{step_id}"), ok="Schritt gespeichert.")


@router.post(PAGE + "/{process_id}/schritte/{step_id}/verschieben", dependencies=[Depends(csrf_protect)])
async def move_step(request: Request, process_id: int, step_id: int, richtung: str = Form("hoch"), user: User = EDITOR):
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
async def delete_step(request: Request, process_id: int, step_id: int, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        await conn.execute(text("DELETE FROM process_steps WHERE id = :s AND process_id = :p"),
                           {"s": step_id, "p": process_id})
        await proc.touch(conn, process_id, user.id)
    return redirect(_url(process_id, "/bearbeiten#schritte"), ok="Schritt gelöscht.")


@router.post(PAGE + "/{process_id}/dokumente", dependencies=[Depends(csrf_protect)])
async def link_document(request: Request, process_id: int, document: str = Form(""), step_id: str = Form(""),
                        user: User = EDITOR):
    anchor = f"#schritt-{step_id}" if step_id.isdigit() else "#dokumente"
    async with request.app.state.engine.begin() as conn:
        await _exists(conn, process_id)
        doc_id = await proc.find_ablage_document(conn, document)
        if doc_id is None:
            return redirect(_url(process_id, "/bearbeiten" + anchor), error="Dieses Dokument gibt es in der Ablage nicht.")
        step = int(step_id) if step_id.isdigit() else None
        if step is not None and (await conn.execute(text(
                "SELECT 1 FROM process_steps WHERE id = :s AND process_id = :p"), {"s": step, "p": process_id})).first() is None:
            raise HTTPException(404, "Schritt nicht gefunden")
        await conn.execute(text("INSERT INTO process_documents (process_id, step_id, document_id) VALUES (:p, :s, :d) "
                                "ON CONFLICT DO NOTHING"), {"p": process_id, "s": step, "d": doc_id})
        await proc.touch(conn, process_id, user.id)
    return redirect(_url(process_id, "/bearbeiten" + anchor), ok="Dokument verknüpft.")


@router.post(PAGE + "/{process_id}/dokumente/{link_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def unlink_document(request: Request, process_id: int, link_id: int, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        await conn.execute(text("DELETE FROM process_documents WHERE id = :l AND process_id = :p"),
                           {"l": link_id, "p": process_id})
        await proc.touch(conn, process_id, user.id)
    return redirect(_url(process_id, "/bearbeiten#dokumente"), ok="Verknüpfung entfernt.")


# --- Ablauf ------------------------------------------------------------------------------------------

def _flow_id(value: str) -> int | None:
    return int(value) if value.isdigit() else None


@router.post(PAGE + "/{process_id}/ablauf", dependencies=[Depends(csrf_protect)])
async def add_flow(request: Request, process_id: int, kind: str = Form("schritt"), lane: str = Form(""),
                   label: str = Form(""), user: User = EDITOR):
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
                    user: User = EDITOR):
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
async def move_flow(request: Request, process_id: int, flow_id: int, richtung: str = Form("hoch"), user: User = EDITOR):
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
async def delete_flow(request: Request, process_id: int, flow_id: int, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        await conn.execute(text("DELETE FROM process_flow WHERE id = :f AND process_id = :p"), {"f": flow_id, "p": process_id})
        await proc.touch(conn, process_id, user.id)
    return redirect(_url(process_id, "/bearbeiten#ablauf"), ok="Element gelöscht.")


# --- Freigeben, überprüfen, löschen ---------------------------------------------------------------------

@router.post(PAGE + "/{process_id}/freigeben", dependencies=[Depends(csrf_protect)])
async def release(request: Request, process_id: int, note: str = Form(""), user: User = ADMIN):
    try:
        async with request.app.state.engine.begin() as conn:
            version = await proc.release(conn, process_id, user.id, note, date.today())
    except proc.ProcessError as exc:
        return redirect(_url(process_id), error=str(exc))
    log.info("Prozess freigegeben", extra={"by": user.id, "process_id": process_id, "version": version})
    return redirect(_url(process_id), ok=f"Version {version} freigegeben.")


@router.post(PAGE + "/{process_id}/ueberprueft", dependencies=[Depends(csrf_protect)])
async def reviewed(request: Request, process_id: int, note: str = Form(""), user: User = EDITOR):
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
