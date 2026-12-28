"""Maßnahmenliste: eigene und alle Maßnahmen, anlegen (frei oder aus Risiko, Überprüfung, Störung), Stand ändern."""

import logging
from datetime import date

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import text

from app import actions, audit
from app.access import HUMAN
from app.actions import PAGE
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.digits import is_number
from app.notify import add_notification
from app.web.common import IntOrZero, redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.actions")
READER = Depends(require("leser"))
MANAGER = Depends(require("actions.manage"))
VIEWS = (("meine", "Meine"), ("alle", "Alle offenen"), ("erledigt", "Erledigt"))


def _due(raw: str) -> date | None:
    try:
        return date.fromisoformat(raw.strip()) if raw.strip() else None
    except ValueError:
        raise actions.ActionError("Die Frist ist kein gültiges Datum.") from None


@router.get(PAGE)
async def action_page(request: Request, ansicht: str = "", quelle: str = "", ref: IntOrZero = 0, titel: str = "",
                      user: User = READER, session: Session = Depends(current_session)):
    """quelle, ref und titel füllen das Formular vor (Verweis „Maßnahme“ am Risiko, an der Überprüfung, an der
    Störung)."""
    manager = user.can("actions.manage")
    view = ansicht if ansicht in dict(VIEWS) else "meine"
    async with request.app.state.engine.connect() as conn:
        items = await actions.listing(conn, user, view)
        context = {"items": items, "view": view, "views": VIEWS, "manager": manager, "states": actions.STATES,
                   "source_labels": actions.SOURCE_LABELS, "today": date.today()}
        if manager:
            preset = {"kind": quelle if quelle in actions.SOURCE_LABELS and ref else "frei", "ref": ref,
                      "title": " ".join(titel.split())[:300], "label": ""}
            try:
                preset["label"] = await actions.source_label(conn, user, preset["kind"], ref)
            except actions.ActionError:
                preset.update(kind="frei", ref=0)
            people = (await conn.execute(text(
                f"SELECT display_name FROM users WHERE active AND {HUMAN} ORDER BY lower(plain_name)"))).scalars().all()
            context.update(preset=preset, people=people)
    return render(request, "actions.html", context, session=session, active="actions")


@router.post(PAGE, dependencies=[Depends(csrf_protect)])
async def create_action(request: Request, title: str = Form(""), description: str = Form(""),
                        responsible: str = Form(""), due_on: str = Form(""), source_kind: str = Form("frei"),
                        source_ref: str = Form(""), user: User = MANAGER):
    async with request.app.state.engine.begin() as conn:
        try:
            action_id = await actions.create(
                conn, user, title=title, description=description, due_on=_due(due_on),
                responsible_id=await actions.user_by_name(conn, responsible), source_kind=source_kind,
                source_ref=int(source_ref) if is_number(source_ref) else None)
        except actions.ActionError as exc:
            return redirect(PAGE + "#neu", error=str(exc))
        await audit.record(conn, "massnahme.angelegt", user, " ".join(title.split())[:300],
                           verantwortlich=" ".join(responsible.split()))
    log.info("Maßnahme angelegt", extra={"by": user.id, "action_id": action_id})
    return redirect(PAGE + "?ansicht=alle", ok="Maßnahme angelegt.", new_id=action_id)


@router.post(PAGE + "/{action_id:int}/stand", dependencies=[Depends(csrf_protect)])
async def change_status(request: Request, action_id: int, status: str = Form(""), note: str = Form(""),
                        ansicht: str = Form(""), user: User = READER):
    back = PAGE + (f"?ansicht={ansicht}" if ansicht in dict(VIEWS) else "")
    async with request.app.state.engine.begin() as conn:
        action = await actions.get(conn, action_id, user)
        if action is None:
            raise HTTPException(404, "Diese Maßnahme gibt es nicht.")
        try:
            await actions.set_status(conn, action, user, status, note)
        except actions.ActionError as exc:
            return redirect(back, error=str(exc))
        await audit.record(conn, "massnahme.stand", user, action["title"], stand=actions.STATE_LABELS[status])
    return redirect(back, ok=f"Stand: {actions.STATE_LABELS[status]}.")


@router.post(PAGE + "/{action_id:int}", dependencies=[Depends(csrf_protect)])
async def update_action(request: Request, action_id: int, title: str = Form(""), description: str = Form(""),
                        responsible: str = Form(""), due_on: str = Form(""), user: User = MANAGER):
    async with request.app.state.engine.begin() as conn:
        action = await actions.get(conn, action_id, user)
        if action is None:
            raise HTTPException(404, "Diese Maßnahme gibt es nicht.")
        try:
            clean = " ".join(title.split())[:300]
            if not clean:
                raise actions.ActionError("Bitte angeben, was zu tun ist.")
            person = await actions.user_by_name(conn, responsible)
            due = _due(due_on)
        except actions.ActionError as exc:
            return redirect(PAGE + "?ansicht=alle", error=str(exc))
        await conn.execute(text(
            "UPDATE actions SET title = :t, description = :d, responsible_id = :p, due_on = :due, "
            "reminded_on = CASE WHEN due_on IS DISTINCT FROM :due THEN NULL ELSE reminded_on END WHERE id = :id"),
            {"t": clean, "d": description.strip()[:2000], "p": person, "due": due, "id": action_id})
        if person != action["responsible_id"] and person != user.id:
            await add_notification(conn, person, "massnahme", f"Neue Maßnahme: {clean}",
                                           f"Von {user.display_name}.", PAGE)
    return redirect(PAGE + "?ansicht=alle", ok="Gespeichert.")


@router.post(PAGE + "/{action_id:int}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_action(request: Request, action_id: int, user: User = MANAGER):
    async with request.app.state.engine.begin() as conn:
        title = (await conn.execute(text("DELETE FROM actions WHERE id = :id RETURNING title"),
                                    {"id": action_id})).scalar_one_or_none()
        if title is None:
            raise HTTPException(404, "Diese Maßnahme gibt es nicht.")
        await audit.record(conn, "massnahme.geloescht", user, title)
    return redirect(PAGE + "?ansicht=alle", ok="Maßnahme gelöscht.")
