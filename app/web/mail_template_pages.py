"""Verwaltung › Anbindungen › Mitteilungen › E-Mail-Vorlagen (C-100): Betreff und Text je Ereignis anpassen, dazu
der Schluss, der für alle E-Mails gilt (C-174)."""

import asyncio
import logging

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app import audit, i18n, mailhtml, mailtemplates
from app.admin_settings import MAIL_FOOTER_AREA, SettingsError, read_form, reload_settings, save_area
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.connections import connection_url
from app.notify import RESERVED_DOMAINS, smtp_reason
from app.web.common import redirect, render, user_language

router = APIRouter(include_in_schema=False)
ADMIN = Depends(require("admin"))
PAGE = "/verwaltung/mailvorlagen"
log = logging.getLogger("kc.notify")


def _mail_html(settings, subject: str, body: str, footer: str | None = None) -> str:
    """Die E-Mail, wie sie hinausgeht (app/mailhtml.py), für die Vorschau im abgeschotteten Rahmen (C-172)."""
    return mailhtml.render(body, subject, settings, preview=True, footer=footer)


def _footer(settings, form) -> dict[str, str]:
    """Der Schluss aus dem Formular, geprüft; leer, wenn das Formular keinen mitschickt."""
    if "mail_footer" not in form:
        return {}
    return read_form(MAIL_FOOTER_AREA, form, settings)


def _event(key: str) -> mailtemplates.Event:
    event = mailtemplates.EVENTS.get(key)
    if event is None:
        raise HTTPException(404, "Diese Vorlage gibt es nicht.")
    return event


@router.get(PAGE)
async def template_list(request: Request, user: User = ADMIN, session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        stored = await mailtemplates.stored_templates(conn)
    groups: dict[str, list] = {}
    for event in mailtemplates.EVENTS.values():
        if event.key != mailtemplates.GENERAL:
            groups.setdefault(event.group, []).append(event)
    return render(request, "mail_templates.html", {
        "general": mailtemplates.EVENTS[mailtemplates.GENERAL], "groups": groups, "own": set(stored),
        "back": connection_url("vorlagen"),
    }, session=session, active="admin-connections")


@router.get(PAGE + "/{key}")
async def template_form(request: Request, key: str, user: User = ADMIN, session: Session = Depends(current_session)):
    event = _event(key)
    settings = request.app.state.settings
    async with request.app.state.engine.connect() as conn:
        stored = await mailtemplates.stored_templates(conn)
    subject, body, origin = mailtemplates.effective(stored, key, settings.app_base_url)
    sample_subject, sample_body = mailtemplates.preview(stored, settings.app_base_url, key)
    return render(request, "mail_template.html", {
        "editor": mailhtml.editor(body, subject, settings), "footer": settings.mail_footer,
        "event": event, "subject": subject, "body": body, "origin": origin, "general": key == mailtemplates.GENERAL,
        "placeholders": [("{" + name + "}", meaning) for name, meaning in event.placeholders],
        "sample": {"subject": sample_subject, "html": _mail_html(settings, sample_subject, sample_body)},
        "limits": {"subject": mailtemplates.SUBJECT_MAX, "body": mailtemplates.BODY_MAX},
        "mail_ready": request.app.state.mailer.enabled,
    }, session=session, active="admin-connections")


@router.post(PAGE + "/{key}", dependencies=[Depends(csrf_protect)])
async def save_template(request: Request, key: str, subject: str = Form(""), body: str = Form(""), user: User = ADMIN):
    """Vorlage speichern; der Schluss (für alle E-Mails) steht als Einstellung im Protokoll, wenn er sich ändert."""
    event = _event(key)
    settings = request.app.state.settings
    try:
        footer = _footer(settings, await request.form())
        async with request.app.state.engine.begin() as conn:
            stored = await mailtemplates.stored_templates(conn)
            *current, origin = mailtemplates.effective(stored, key, settings.app_base_url)
            # nur der Schluss geändert: keine eigene Vorlage anlegen, die dann der allgemeinen nicht mehr folgt
            if origin == "eigen" or mailtemplates.clean(key, subject, body) != tuple(current):
                await mailtemplates.save(conn, key, subject, body)
                await audit.record(conn, "mailvorlage.geaendert", user, event.label)
            changed = footer and (await save_area(conn, MAIL_FOOTER_AREA, footer, settings, request.app.state.box,
                                                  user.id)).changed
    except (mailtemplates.TemplateError, SettingsError) as exc:
        return redirect(f"{PAGE}/{key}", error=str(exc))
    if changed:
        await reload_settings(request.app)
        return redirect(f"{PAGE}/{key}", ok="Vorlage gespeichert. Der Schluss gilt ab sofort für alle E-Mails.")
    return redirect(f"{PAGE}/{key}", ok="Vorlage gespeichert.")


@router.post(PAGE + "/{key}/zuruecksetzen", dependencies=[Depends(csrf_protect)])
async def reset_template(request: Request, key: str, user: User = ADMIN):
    event = _event(key)
    async with request.app.state.engine.begin() as conn:
        if await mailtemplates.reset(conn, key):
            await audit.record(conn, "mailvorlage.zurueckgesetzt", user, event.label)
    return redirect(f"{PAGE}/{key}", ok="Eigene Vorlage entfernt.")


@router.post(PAGE + "/{key}/vorschau", dependencies=[Depends(csrf_protect)])
async def preview_template(request: Request, key: str, subject: str = Form(""), body: str = Form(""),
                           user: User = ADMIN):
    """Vorschau der Eingabe mit Beispielwerten, ohne zu speichern (JSON für die Seite)."""
    _event(key)
    settings = request.app.state.settings
    try:
        draft = mailtemplates.clean(key, subject, body)
        footer = _footer(settings, await request.form()).get("mail_footer")
    except (mailtemplates.TemplateError, SettingsError) as exc:
        return JSONResponse({"error": i18n.t(str(exc), user_language(request, user))})
    async with request.app.state.engine.connect() as conn:
        stored = await mailtemplates.stored_templates(conn)
    sample_subject, sample_body = mailtemplates.preview(stored, settings.app_base_url, key, draft)
    return JSONResponse({"subject": sample_subject, "body": sample_body,
                         "html": _mail_html(settings, sample_subject, sample_body, footer),
                         "roles": mailhtml.roles(draft[1], draft[0], settings.app_base_url)})


@router.post(PAGE + "/{key}/probe", dependencies=[Depends(csrf_protect)])
async def send_sample(request: Request, key: str, user: User = ADMIN):
    """Die gespeicherte Vorlage mit Beispielwerten an die eigene Adresse schicken."""
    _event(key)
    back = f"{PAGE}/{key}"
    mailer = request.app.state.mailer
    async with request.app.state.engine.connect() as conn:
        email = (await conn.execute(text("SELECT email FROM users WHERE id = :id"), {"id": user.id})).scalar_one()
        stored = await mailtemplates.stored_templates(conn)
    if not mailer.enabled:
        return redirect(back, error="Der E-Mail-Versand ist nicht eingerichtet.")
    if not email or email.lower().endswith(RESERVED_DOMAINS):
        return redirect(back, error="Für Ihr Konto ist keine E-Mail-Adresse hinterlegt.")
    subject, body = mailtemplates.preview(stored, request.app.state.settings.app_base_url, key)
    try:
        await asyncio.to_thread(mailer.send, email, subject, body)
    except Exception as exc:
        log.warning("Probe-E-Mail nicht verschickt", extra={"error_type": type(exc).__name__})
        return redirect(back, error=f"E-Mail an {email} nicht verschickt: {smtp_reason(exc)}")
    return redirect(back, ok=f"Probe an {email} verschickt.")
