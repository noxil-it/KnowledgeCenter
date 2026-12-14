"""Kenntnisnahme: was die Person noch bestätigen soll, Anforderungen für Prozesse und Dokumente, Auswertung."""

import csv
import io
import logging
from datetime import date

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import text

from app import acks, audience, audit
from app import processes as proc
from app.acks import PAGE
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.csvsafe import cell
from app.web.common import IntOrZero, redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.acks")
READER = Depends(require("leser"))
MANAGER = Depends(require("ack.manage"))
SOURCES = ("prozess", "dokument", "nachricht", "seite")


@router.get(PAGE)
async def ack_page(request: Request, art: str = "", ziel: IntOrZero = 0, user: User = READER,
                   session: Session = Depends(current_session)):
    """art und ziel füllen das Formular vor (Verweis „Kenntnisnahme verlangen“ am Prozess)."""
    manager = user.can("ack.manage")
    async with request.app.state.engine.connect() as conn:
        mine = await acks.mine(conn, user)
        context = {"mine": mine, "manager": manager}
        if manager:
            processes = (await conn.execute(text(
                f"SELECT p.id, {proc.reader_title('p', 'false')} AS title FROM processes p WHERE p.version > 0 "
                f"ORDER BY lower({proc.reader_title('p', 'false')})"))).mappings().all()
            context.update(items=await acks.overview(conn, user), processes=processes, kinds=acks.KINDS,
                           audience_kinds=audience.KINDS, choices=await audience.choices(conn),
                           preset={"art": art if art in dict(acks.KINDS) else "prozess", "ziel": ziel})
    return render(request, "acks.html", context, session=session, active="acks")


@router.post(PAGE, dependencies=[Depends(csrf_protect)])
async def create_request(request: Request, user: User = MANAGER):
    form = await request.form()
    kind = str(form.get("art", ""))
    raw_id = str(form.get("process_id" if kind == "prozess" else "document_id", ""))
    raw_due = str(form.get("due_on", "")).strip()
    try:
        due_on = date.fromisoformat(raw_due) if raw_due else None
    except ValueError:
        return redirect(PAGE, error="Das Datum ist nicht gültig.")
    if not raw_id.isdigit():
        return redirect(PAGE, error="Bitte einen Prozess wählen." if kind == "prozess"
                        else "Bitte ein Dokument aus den Vorschlägen wählen.")
    async with request.app.state.engine.begin() as conn:
        try:
            entries = await audience.from_form(conn, form)
            request_id = await acks.create(conn, kind, int(raw_id), entries, due_on, str(form.get("note", "")), user)
        except ValueError as exc:
            return redirect(PAGE, error=str(exc))
        item = await acks.find(conn, kind, request_id)
        await audit.record(conn, "kenntnisnahme.verlangt", user, item.title, art=item.label, empfaenger=item.total)
    log.info("Kenntnisnahme verlangt", extra={"by": user.id, "request_id": request_id})
    return redirect(PAGE, ok=f"Kenntnisnahme verlangt: {item.total} {'Person' if item.total == 1 else 'Personen'} "
                             "benachrichtigt.", new_id=request_id)


@router.post(PAGE + "/{request_id:int}/bestaetigen", dependencies=[Depends(csrf_protect)])
async def confirm(request: Request, request_id: int, weiter: str = Form(""), user: User = READER):
    async with request.app.state.engine.begin() as conn:
        done = await acks.confirm(conn, request_id, user)
    back = weiter if weiter.startswith("/") and not weiter.startswith("//") and "\\" not in weiter else PAGE
    if not done:
        return redirect(back, error="Diese Kenntnisnahme ist nicht (mehr) an Sie gerichtet.")
    return redirect(back, ok="Zur Kenntnis genommen.")


@router.get(PAGE + "/auswertung/{source}/{item_id:int}")
async def report(request: Request, source: str, item_id: int, format: str = "", user: User = MANAGER,
                 session: Session = Depends(current_session)):
    if source not in SOURCES:
        raise HTTPException(404, "Diese Auswertung gibt es nicht.")
    async with request.app.state.engine.connect() as conn:
        item = await acks.find(conn, source, item_id) if await acks.visible(conn, user, source, item_id) else None
        if item is None:
            raise HTTPException(404, "Diese Auswertung gibt es nicht.")
        people = await acks.people(conn, source, item_id)
    if format == "csv":
        out = io.StringIO()
        writer = csv.writer(out, delimiter=";")
        writer.writerow(["Name", "Abteilung", "Bestätigt am"])
        for p in people:
            when = p["confirmed_at"].astimezone().strftime("%d.%m.%Y %H:%M") if p["confirmed_at"] else ""
            writer.writerow([cell(p["name"]), cell(p["department"]), when])
        return Response("﻿" + out.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="kenntnisnahme-{source}-{item_id}.csv"'})
    return render(request, "ack_report.html", {"item": item, "people": people}, session=session, active="acks")


async def _own(conn, user: User, request_id: int) -> None:
    """Eine Anforderung, deren Auswertung die Person nicht sehen darf, gibt es für sie nicht (404)."""
    if not await acks.request_visible(conn, user, request_id):
        raise HTTPException(404, "Diese Kenntnisnahme gibt es nicht.")


@router.post(PAGE + "/{request_id:int}/erinnern", dependencies=[Depends(csrf_protect)])
async def remind(request: Request, request_id: int, user: User = MANAGER):
    async with request.app.state.engine.begin() as conn:
        await _own(conn, user, request_id)
        count = await acks.remind(conn, request_id)
    return redirect(PAGE, ok=f"{count} {'Person' if count == 1 else 'Personen'} erinnert.")


@router.post(PAGE + "/{request_id:int}/schliessen", dependencies=[Depends(csrf_protect)])
async def close(request: Request, request_id: int, oeffnen: str = Form(""), user: User = MANAGER):
    async with request.app.state.engine.begin() as conn:
        await _own(conn, user, request_id)
        if not await acks.close(conn, request_id, reopen=oeffnen == "1"):
            raise HTTPException(404, "Diese Kenntnisnahme gibt es nicht.")
        title = (await conn.execute(text("SELECT title FROM ack_requests WHERE id = :id"), {"id": request_id})).scalar_one()
        await audit.record(conn, "kenntnisnahme.geschlossen", user, title, wieder_geoeffnet=oeffnen == "1")
    return redirect(PAGE, ok="Wieder geöffnet." if oeffnen == "1" else "Abgeschlossen.")


@router.post(PAGE + "/{request_id:int}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete(request: Request, request_id: int, user: User = MANAGER):
    async with request.app.state.engine.begin() as conn:
        await _own(conn, user, request_id)
        title = (await conn.execute(text("DELETE FROM ack_requests WHERE id = :id RETURNING title"),
                                    {"id": request_id})).scalar_one_or_none()
        if title is None:
            raise HTTPException(404, "Diese Kenntnisnahme gibt es nicht.")
        await audit.record(conn, "kenntnisnahme.geloescht", user, title)
    return redirect(PAGE, ok="Gelöscht.")
