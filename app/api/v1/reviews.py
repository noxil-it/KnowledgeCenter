"""Überprüfungen: Dokumente der Ablage, die regelmäßig geprüft werden. Einrichten und entfernen verlangt das Recht
„Überprüfungen einrichten und Verantwortliche ändern“; erledigen darf auch die verantwortliche Person, eine
Rückmeldung gibt, wer zur Prüfung eingetragen ist. Einen Entwurf lädt man an der Oberfläche hoch."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import text

from app import reviews
from app.api.v1.common import PREFIX, Body, call_page, items
from app.auth.deps import require
from app.auth.service import User
from app.web import review_pages as pages

router = APIRouter(prefix=f"{PREFIX}/reviews", tags=["Überprüfungen"])
READER = Depends(require("leser"))
EDITOR = Depends(require("docs.responsible"))


class ReviewIn(Body):
    interval_months: int  # Turnus
    responsible_id: int | None = None  # verantwortliche Person des Dokuments; ohne Angabe bleibt sie
    next_due: date | None = None  # ohne Angabe: heute plus Turnus


class Reviewers(Body):
    users: list[int] = []  # Konten, die zusätzlich prüfen
    groups: list[int] = []  # Gruppen: Es genügt die Prüfung eines Mitglieds


class Note(Body):
    note: str = ""


class Report(Body):
    result: Literal["ohne", "vorschlag"] = "ohne"  # keine Änderungen oder Änderungsvorschlag
    note: str = ""  # bei „vorschlag“ Pflicht: was sich ändern soll


async def _rows(request: Request, user: User, *, everything: bool) -> list[dict]:
    today, notice = date.today(), request.app.state.settings.review_notice_days
    async with request.app.state.engine.connect() as conn:
        rows = await reviews.list_reviews(conn, user=user, only_mine=not everything)
    return [{**{key: r[key] for key in ("document_id", "filename", "folder_id", "interval_months", "next_due",
                                         "responsible_id", "responsible", "last_reviewed_at", "last_reviewed_by",
                                         "last_note", "reviewers", "review_groups")},
             "status": reviews.status_of(r["next_due"], today, notice), "days": (r["next_due"] - today).days}
            for r in rows]


async def _one(request: Request, document_id: int, user: User) -> dict:
    row = next((r for r in await _rows(request, user, everything=True) if r["document_id"] == document_id), None)
    if row is None:
        raise HTTPException(404, "Für dieses Dokument gibt es keine Überprüfung.")
    async with request.app.state.engine.connect() as conn:
        log = (await conn.execute(text(
            "SELECT l.reviewed_at, l.due, l.next_due, l.note, u.display_name AS reviewed_by FROM review_log l "
            "LEFT JOIN users u ON u.id = l.reviewed_by WHERE l.document_id = :d ORDER BY l.reviewed_at DESC, l.id DESC "
            "LIMIT 100"), {"d": document_id})).mappings().all()
    return {**row, "log": [dict(entry) for entry in log]}


@router.get("", summary="Überprüfungen auflisten")
async def list_reviews(request: Request, scope: Literal["mine", "all"] = "mine", user: User = READER):
    """Nach Termin sortiert. `mine`: wofür dieses Konto verantwortlich oder zur Prüfung eingetragen ist. `all` zeigt
    alle nur denen, die Überprüfungen einrichten dürfen; `status` ist `planned`, `due` (bald fällig) oder `overdue`."""
    return items(await _rows(request, user, everything=scope == "all"))


@router.get("/{document_id}", summary="Überprüfung eines Dokuments mit Verlauf")
async def get_review(request: Request, document_id: int, user: User = READER):
    return await _one(request, document_id, user)


@router.put("/{document_id}", summary="Überprüfung einrichten oder ändern")
async def set_review(request: Request, document_id: int, body: ReviewIn, user: User = EDITOR):
    await call_page(pages.set_review, request, user, {
        "interval_months": body.interval_months, "responsible_id": body.responsible_id,
        "next_due": body.next_due.isoformat() if body.next_due else ""}, document_id=document_id)
    return await _one(request, document_id, user)


@router.delete("/{document_id}", status_code=204, summary="Überprüfung entfernen")
async def remove_review(request: Request, document_id: int, user: User = EDITOR):
    """Das Protokoll der bisherigen Überprüfungen bleibt erhalten."""
    await _one(request, document_id, user)
    await call_page(pages.remove_review, request, user, document_id=document_id)


@router.post("/{document_id}/complete", summary="Als überprüft eintragen")
async def complete(request: Request, document_id: int, body: Note | None = None, user: User = READER):
    """Der nächste Termin rückt um den Turnus weiter; die Prüfvermerke beginnen neu."""
    await call_page(pages.complete_review, request, user, {"note": body.note if body else ""}, document_id=document_id)
    return await _one(request, document_id, user)


@router.put("/{document_id}/reviewers", summary="Prüfende festlegen")
async def set_reviewers(request: Request, document_id: int, body: Reviewers, user: User = READER):
    """Ersetzt die Liste der Prüfenden und der prüfenden Gruppen. Das darf die verantwortliche Person und wer
    Überprüfungen einrichten darf, nicht die Prüfenden selbst."""
    await call_page(pages.set_reviewers, request, user, {"reviewers": body.users, "groups": body.groups},
                    document_id=document_id)
    return await _one(request, document_id, user)


@router.post("/{document_id}/checked", summary="Rückmeldung als Prüfende geben")
async def checked(request: Request, document_id: int, body: Report | None = None, user: User = READER):
    """`ohne`: keine Änderungen; `vorschlag`: Änderungsvorschlag mit Text in `note`. Bis die Überprüfung erledigt
    ist, ersetzt eine neue Rückmeldung die eigene frühere. In der Liste steht sie je Prüfendem als `result`
    (`entwurf`: hat einen Entwurf hochgeladen; leer mit `checked`: Vermerk aus einer früheren Version)."""
    body = body or Report()
    await call_page(pages.checked, request, user, {"note": body.note, "ergebnis": body.result}, document_id=document_id)
    return await _one(request, document_id, user)
