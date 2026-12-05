"""Überprüfungen einrichten und erledigen, Mitteilungen lesen."""

import logging
from datetime import date

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import text

from app import files, notify, reviews
from app.auth.deps import Forbidden, csrf_protect, current_session, require
from app.auth.service import Session, User
from app.search.fulltext import folder_paths
from app.web.common import redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.reviews")
EDITOR = Depends(require("docs.responsible"))
READER = Depends(require("leser"))


def _back(folder_id: str) -> str:
    """Zurück in den Ordner der Ablage, aus dem das Formular kam, sonst zur Liste der Überprüfungen."""
    return f"/dokumente?ordner={int(folder_id)}#ordner-{int(folder_id)}" if folder_id.isdigit() else "/ueberpruefungen"


async def _visible(conn, user: User, document_id: int) -> None:
    """Ein Dokument in einem Ordner, den diese Person nicht sehen darf, gibt es für sie nicht (404)."""
    if await files.document_closed(conn, user, document_id):
        raise HTTPException(404, "Dokument nicht gefunden")


@router.get("/ueberpruefungen")
async def reviews_page(request: Request, ansicht: str = "meine", user: User = READER,
                       session: Session = Depends(current_session)):
    settings = request.app.state.settings
    show_all = ansicht == "alle" and user.can("docs.responsible")
    today = date.today()
    async with request.app.state.engine.connect() as conn:
        rows = await reviews.list_reviews(conn, user=user, only_mine=not show_all)
        paths = folder_paths((await conn.execute(text("SELECT id, parent_id, name FROM folders"))).all())
        closed = await files.closed_folders(conn, user)
        people = (await conn.execute(text(
            "SELECT id, display_name FROM users WHERE active ORDER BY lower(display_name)"))).mappings().all()
        groups = (await conn.execute(text("SELECT id, name FROM user_groups ORDER BY lower(name)"))).mappings().all()
    items = [
        {**row, "status": reviews.status_of(row["next_due"], today, settings.review_notice_days),
         # eigene Überprüfung in einem Ordner, den die Person nicht sehen darf: Termin ja, Ort nein
         "location": "" if row["folder_id"] in closed else paths.get(row["folder_id"], ""), "days": (row["next_due"] - today).days,
         "may_complete": user.can("docs.responsible") or row["responsible_id"] == user.id,
         # „Als geprüft melden“: als eingetragener Prüfer oder für eine prüfende Gruppe, der man angehört
         "can_check": any(r["id"] == user.id and not r["checked"] for r in row["reviewers"])
         or any(g["member"] and not g["checked"] for g in row["review_groups"])}
        for row in rows
    ]
    return render(request, "reviews.html", {"items": items, "show_all": show_all, "can_see_all": user.can("docs.responsible"),
                                            "people": people, "groups": groups}, session=session, active="reviews")


@router.post("/ueberpruefungen/dokument/{document_id}", dependencies=[Depends(csrf_protect)])
async def set_review(request: Request, document_id: int, interval_months: int = Form(...), responsible_id: int = Form(...),
                     next_due: str = Form(""), folder_id: str = Form(""), user: User = EDITOR):
    try:
        due = date.fromisoformat(next_due) if next_due else None
    except ValueError:
        return redirect(_back(folder_id), error="Der Termin ist kein gültiges Datum.")
    try:
        async with request.app.state.engine.begin() as conn:
            await _visible(conn, user, document_id)
            due = await reviews.set_review(conn, document_id=document_id, interval_months=interval_months,
                                           responsible_id=responsible_id, next_due=due, user=user, today=date.today())
    except reviews.ReviewError as exc:
        return redirect(_back(folder_id), error=str(exc))
    log.info("Überprüfung eingerichtet", extra={"by": user.id, "document_id": document_id})
    return redirect(_back(folder_id), ok=f"Überprüfung eingerichtet. Nächster Termin: {reviews.german_date(due)}.")


@router.post("/ueberpruefungen/dokument/{document_id}/entfernen", dependencies=[Depends(csrf_protect)])
async def remove_review(request: Request, document_id: int, folder_id: str = Form(""), user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        await _visible(conn, user, document_id)
        await reviews.remove_review(conn, document_id)
    return redirect(_back(folder_id), ok="Die Überprüfung ist entfernt. Das Protokoll bleibt erhalten.")


@router.post("/ueberpruefungen/dokument/{document_id}/erledigt", dependencies=[Depends(csrf_protect)])
async def complete_review(request: Request, document_id: int, note: str = Form(""), ansicht: str = Form("meine"),
                          user: User = READER):
    target = f"/ueberpruefungen?ansicht={'alle' if ansicht == 'alle' else 'meine'}"
    try:
        async with request.app.state.engine.begin() as conn:
            due = await reviews.mark_reviewed(conn, document_id=document_id, user=user, note=note, today=date.today())
    except reviews.NotAllowed:
        raise Forbidden("Diese Überprüfung erledigt die verantwortliche Person oder wer Überprüfungen einrichten darf.") from None
    except reviews.ReviewError as exc:
        return redirect(target, error=str(exc))
    log.info("Überprüfung erledigt", extra={"by": user.id, "document_id": document_id})
    return redirect(target, ok=f"Als überprüft eingetragen. Nächster Termin: {reviews.german_date(due)}.")


@router.post("/ueberpruefungen/dokument/{document_id}/pruefer", dependencies=[Depends(csrf_protect)])
async def set_reviewers(request: Request, document_id: int, ansicht: str = Form("meine"), user: User = READER):
    target = f"/ueberpruefungen?ansicht={'alle' if ansicht == 'alle' else 'meine'}"
    form = await request.form()
    chosen = [int(v) for v in form.getlist("reviewers") if str(v).isdigit()]
    chosen_groups = [int(v) for v in form.getlist("groups") if str(v).isdigit()]
    try:
        async with request.app.state.engine.begin() as conn:
            count = await reviews.set_reviewers(conn, document_id=document_id, user_ids=chosen, user=user,
                                                group_ids=chosen_groups)
    except reviews.NotAllowed:
        raise Forbidden("Prüfer legt die verantwortliche Person fest oder wer Überprüfungen einrichten darf.") from None
    except reviews.ReviewError as exc:
        return redirect(target, error=str(exc))
    log.info("Prüfer festgelegt", extra={"by": user.id, "document_id": document_id, "pruefer": count})
    return redirect(target, ok="Keine Prüfer mehr eingetragen." if not count else
                    f"{count} Prüfer eingetragen." if count > 1 else "Ein Prüfer eingetragen.")


@router.post("/ueberpruefungen/dokument/{document_id}/geprueft", dependencies=[Depends(csrf_protect)])
async def checked(request: Request, document_id: int, note: str = Form(""), ansicht: str = Form("meine"),
                  user: User = READER):
    target = f"/ueberpruefungen?ansicht={'alle' if ansicht == 'alle' else 'meine'}"
    try:
        async with request.app.state.engine.begin() as conn:
            await reviews.mark_checked(conn, document_id=document_id, user=user, note=note)
    except reviews.NotAllowed:
        raise Forbidden("Für dieses Dokument sind Sie nicht als Prüfer eingetragen.") from None
    except reviews.ReviewError as exc:
        return redirect(target, error=str(exc))
    log.info("Prüfung vermerkt", extra={"by": user.id, "document_id": document_id})
    return redirect(target, ok="Ihre Prüfung ist vermerkt.")


@router.get("/mitteilungen")
async def notifications_page(request: Request, user: User = READER, session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        items = await notify.list_notifications(conn, user.id)
    return render(request, "notifications.html", {"items": items}, session=session, active="notifications")


@router.post("/mitteilungen/gelesen", dependencies=[Depends(csrf_protect)])
async def read_all(request: Request, user: User = READER):
    async with request.app.state.engine.begin() as conn:
        await notify.mark_read(conn, user.id)
    return redirect("/mitteilungen")


@router.post("/mitteilungen/{notification_id}/gelesen", dependencies=[Depends(csrf_protect)])
async def read_one(request: Request, notification_id: int, weiter: str = Form(""), user: User = READER):
    """Als gelesen vermerken und, wenn die Mitteilung auf eine Seite zeigt, dorthin gehen."""
    async with request.app.state.engine.begin() as conn:
        await notify.mark_read(conn, user.id, notification_id)
        link = (
            await conn.execute(text("SELECT link FROM notifications WHERE id = :id AND user_id = :u"),
                               {"id": notification_id, "u": user.id})
        ).scalar_one_or_none()
    return redirect(link if weiter == "1" and link and link.startswith("/") and not link.startswith("//") else "/mitteilungen")
