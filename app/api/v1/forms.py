"""Umfragen: lesen, erstellen, senden und auswerten. Ein Formular gehört dem Konto, das es angelegt
hat; nur dieses Konto und Administratoren ändern es und sehen die Antworten."""

import json
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import text

from app import audience, forms
from app.api.v1.common import PREFIX, Body, Target, call_page, changed, items, on
from app.auth.deps import require
from app.auth.service import User
from app.web import form_pages as pages

router = APIRouter(prefix=f"{PREFIX}/forms", tags=["Formulare"])
EDITOR = Depends(require(pages.SURVEY_RIGHT))
FIELDS = ("title", "description", "deadline", "remind_days", "anonymous", "as_news", "show_results")


class Question(Body):
    kind: Literal["auswahl", "mehrfach", "text", "bewertung", "janein", "datum", "abschnitt", "kenntnis"]
    label: str
    required: bool = False
    other: bool = False  # bei Auswahl: zusätzlich „Sonstiges“ mit freiem Text
    options: list[str] = []
    body: str = ""  # bei „kenntnis“: der Text, den die Person vor dem Absenden bestätigt


class FormIn(Body):
    title: str
    description: str = ""
    questions: list[Question] = []
    recipients: list[Target] = []
    deadline: date | None = None
    remind_days: int = 0  # so viele Tage vor der Frist erinnern, 0: nicht
    anonymous: bool = False
    as_news: bool = False  # beim Senden zusätzlich als Nachricht (verlangt das Recht, Nachrichten zu schreiben)
    show_results: bool = False  # wer geantwortet hat, sieht die Balken der Auswahlfragen
    template_id: int | None = None  # Fragen aus dieser Vorlage, wenn `questions` leer ist
    send: bool = False  # gleich an die Empfänger senden


class FormChange(Body):
    title: str | None = None
    description: str | None = None
    questions: list[Question] | None = None
    recipients: list[Target] | None = None
    deadline: date | None = None
    remind_days: int | None = None
    anonymous: bool | None = None
    as_news: bool | None = None
    show_results: bool | None = None


async def _load(request: Request, form_id: int, user: User) -> dict:
    async with request.app.state.engine.connect() as conn:
        form = await pages._owned(conn, form_id, user)
        questions = await forms.questions_of(conn, form_id)
        recipients = (await conn.execute(text(
            "SELECT kind, value FROM form_recipients WHERE form_id = :f ORDER BY kind, value"), {"f": form_id})).all()
        done = (await conn.execute(text("SELECT count(*) FROM form_done WHERE form_id = :f"), {"f": form_id})).scalar_one()
        total = len(await forms.recipient_ids(conn, form_id))
        described = await audience.describe(conn, recipients)
    return {**{key: form[key] for key in ("id", *FIELDS, "status", "is_template", "owner", "created_at", "sent_at")},
            "questions": questions, "recipients": described, "answered": done, "recipient_count": total,
            "url": f"/formulare/{form_id}"}


def _save_values(values: dict, *, send: bool = False) -> dict:
    return {"title": values["title"], "description": values["description"],
            "questions": json.dumps([{k: q.get(k, "") for k in ("kind", "label", "required", "other", "options", "body")}
                                     for q in values["questions"]]),
            "recipients": json.dumps([{"kind": r["kind"], "value": r["value"]} for r in values["recipients"]]),
            "deadline": values["deadline"].isoformat() if values["deadline"] else "",
            "remind_days": values["remind_days"], "anonymous": on(values["anonymous"]), "as_news": on(values["as_news"]),
            "show_results": on(values["show_results"]),
            "aktion": "senden" if send else "speichern"}


@router.get("", summary="Formulare auflisten")
async def list_forms(request: Request, templates: bool = False, user: User = EDITOR):
    """Die eigenen Formulare (Administratoren: alle), mit `templates=true` die Vorlagen. Antragsformulare nur für
    Konten, die auch Antragsformulare erstellen dürfen und für die das Modul „Anträge“ offen ist."""
    async with request.app.state.engine.connect() as conn:
        rows = (await conn.execute(text(
            "SELECT f.id, f.title, f.status, f.deadline, f.anonymous, f.is_template, f.created_at, f.sent_at, "
            "u.display_name AS owner, (SELECT count(*) FROM form_done d WHERE d.form_id = f.id) AS answered "
            "FROM forms f LEFT JOIN users u ON u.id = f.owner_id WHERE f.is_template = :t "
            "AND (:t OR :admin OR f.owner_id = :u) AND (:requests OR NOT f.approval) ORDER BY f.id DESC"),
            {"t": templates, "admin": user.has("admin"), "u": user.id,
             "requests": user.sees("antraege") and user.can(pages.REQUEST_RIGHT)})).mappings().all()
    return items([dict(r) for r in rows])


@router.get("/{form_id}", summary="Ein Formular mit Fragen und Empfängern lesen")
async def get_form(request: Request, form_id: int, user: User = EDITOR):
    return await _load(request, form_id, user)


@router.post("", status_code=201, summary="Formular erstellen")
async def create_form(request: Request, body: FormIn, user: User = EDITOR):
    """Legt einen Entwurf an; mit `send: true` geht er gleich an die Empfänger. Abgelehnte Angaben hinterlassen
    keinen Entwurf."""
    done = await call_page(pages.create_form, request, user, {"vorlage": str(body.template_id or "")})
    form_id = done.number(r"/formulare/(\d+)")
    try:
        values = body.model_dump()
        if body.template_id and not body.questions:
            values["questions"] = (await _load(request, form_id, user))["questions"]
        await call_page(pages.save_form, request, user, _save_values(values, send=body.send), form_id=form_id)
    except HTTPException:
        await call_page(pages.form_action, request, user, form_id=form_id, action="loeschen")
        raise
    return await _load(request, form_id, user)


@router.patch("/{form_id}", summary="Formular ändern")
@router.put("/{form_id}", include_in_schema=False)
async def update_form(request: Request, form_id: int, body: FormChange, user: User = EDITOR):
    """Nur die angegebenen Felder ändern sich. Fragen, Empfänger, „anonym“ und „als Nachricht“ lassen sich nur
    ändern, solange das Formular ein Entwurf ist."""
    current = await _load(request, form_id, user)
    changes = changed(body)
    fixed = {"questions", "recipients", "anonymous", "as_news", "show_results"} & set(changes)
    if fixed and current["status"] != "entwurf":
        raise HTTPException(409, "Das Formular ist schon gesendet: Fragen und Empfänger lassen sich nicht mehr ändern.")
    await call_page(pages.save_form, request, user, _save_values({**current, **changes}), form_id=form_id)
    return await _load(request, form_id, user)


@router.post("/{form_id}/send", summary="Formular an die Empfänger senden")
async def send_form(request: Request, form_id: int, user: User = EDITOR):
    """Aus dem Entwurf wird ein laufendes Formular; die Empfänger bekommen eine Mitteilung."""
    current = await _load(request, form_id, user)
    if current["status"] != "entwurf":
        raise HTTPException(409, "Dieses Formular ist schon gesendet.")
    try:
        await call_page(pages.save_form, request, user, _save_values(current, send=True), form_id=form_id)
    except HTTPException as exc:
        raise HTTPException(400, str(exc.detail).removeprefix("Gespeichert, aber nicht gesendet: ")) from None
    return await _load(request, form_id, user)


@router.post("/{form_id}/remind", summary="Empfänger erinnern, die noch nicht geantwortet haben")
async def remind(request: Request, form_id: int, user: User = EDITOR):
    done = await call_page(pages.form_action, request, user, form_id=form_id, action="erinnern")
    return {"message": done.message}


@router.post("/{form_id}/close", summary="Laufendes Formular beenden")
async def close_form(request: Request, form_id: int, user: User = EDITOR):
    await call_page(pages.form_action, request, user, form_id=form_id, action="beenden")
    return await _load(request, form_id, user)


@router.delete("/{form_id}", status_code=204, summary="Formular mit seinen Antworten löschen")
async def delete_form(request: Request, form_id: int, user: User = EDITOR):
    await call_page(pages.form_action, request, user, form_id=form_id, action="loeschen")


@router.get("/{form_id}/results", summary="Formular auswerten")
async def results(request: Request, form_id: int, user: User = EDITOR):
    """Je Frage die Auswertung (`summary`) und die einzelnen Antworten (`responses`, Schlüssel: Nummer der Frage).
    Anonyme Formulare zeigen Ergebnisse erst ab fünf Antworten (`hidden`), nennen nie Namen, Zeitpunkt oder Nummer
    der Antwort und liefern, solange sie laufen, nur volle Fünferschübe (`held`: so viele Antworten warten noch)."""
    async with request.app.state.engine.connect() as conn:
        result = await pages._results(conn, form_id, user)
    form = result["form"]
    return {"id": form_id, "title": form["title"], "status": form["status"], "anonymous": form["anonymous"],
            "answered": result["count"], "recipient_count": result["total"], "hidden": result["hidden"],
            "questions": result["questions"],
            "summary": [] if result["hidden"] else forms.summarize(result["questions"], result["responses"]),
            "held": result["held"],
            "responses": [{"answers": r["answers"],
                           **({} if form["anonymous"] else {"id": r["id"], "created_at": r["created_at"], "name": r["name"]})}
                          for r in result["responses"]]}


@router.get("/{form_id}/results.csv", summary="Antworten als CSV", response_class=Response)
async def results_csv(request: Request, form_id: int, user: User = EDITOR):
    return await pages.results_csv(request, form_id, user)
