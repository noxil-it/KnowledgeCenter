"""Umfragen und Anträge: die Listen der beiden Reiter, Baukasten, Ausfüllen, Auswertung (app/forms.py)."""

import logging
from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import text

from app import approvals, audience, forms, productindex
from app.auth.deps import Forbidden, csrf_protect, current_session, require
from app.auth.service import Session, User
from app.web.common import redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.forms")
PAGE = "/formulare"
READER = Depends(require("leser"))
# Umfragen und Anträge sind zwei Module mit je einem Recht zum Erstellen (C-248). Ein einzelnes Formular liegt für
# beide unter /formulare/<Nummer>: Zu welchem Modul es gehört und welches Recht es verlangt, steht an ihm (approval).
SURVEY_RIGHT, REQUEST_RIGHT = "forms.create", "requests.create"
SURVEY_EDITOR, REQUEST_EDITOR = Depends(require(SURVEY_RIGHT)), Depends(require(REQUEST_RIGHT))
EDITOR = Depends(require(f"{SURVEY_RIGHT}|{REQUEST_RIGHT}"))  # ein einzelnes Formular: welches Recht gilt, prüft _owned


def _module(form) -> str:
    return "antraege" if form["approval"] else "umfragen"


def _right(form) -> str:
    return REQUEST_RIGHT if form["approval"] else SURVEY_RIGHT


async def _form(conn, form_id: int, user: User):
    """Das Formular; 404 auch dann, wenn sein Modul (Umfragen oder Anträge) für die Person zu ist."""
    row = (await conn.execute(text(
        "SELECT f.*, u.display_name AS owner FROM forms f LEFT JOIN users u ON u.id = f.owner_id WHERE f.id = :f"),
        {"f": form_id})).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Dieses Formular gibt es nicht.")
    if not user.sees(_module(row)):
        raise HTTPException(404, "Diese Seite gibt es nicht.")
    return row


def _owns(form, user: User) -> bool:
    return user.has("admin") or (user.can(_right(form)) and form["owner_id"] == user.id)


async def _owned(conn, form_id: int, user: User):
    form = await _form(conn, form_id, user)
    if not user.can(_right(form)):  # das Recht hängt an der Art: Umfragen oder Antragsformulare erstellen
        raise Forbidden
    if not _owns(form, user):
        raise Forbidden("Dieses Formular gehört jemand anderem.")
    return form


def _tab(form) -> str:
    """Welcher Reiter der Seitenleiste zu diesem Formular gehört."""
    return "requests" if form["approval"] else "forms"


async def _own_forms(conn, user: User, *, requests: bool, templates: bool) -> list[dict]:
    """Die eigenen Umfragen oder Antragsformulare (Administratoren: alle) oder die Vorlagen dieser Art."""
    rows = (await conn.execute(text(
        "SELECT f.id, f.title, f.status, f.deadline, f.anonymous, u.display_name AS owner, "
        "(SELECT count(*) FROM form_done d WHERE d.form_id = f.id) AS done, "
        "(SELECT count(*) FROM form_responses r WHERE r.form_id = f.id) AS filed "
        "FROM forms f LEFT JOIN users u ON u.id = f.owner_id WHERE f.is_template = :t AND f.approval = :r "
        "AND (:t OR :admin OR f.owner_id = :u) ORDER BY f.id DESC"),
        {"t": templates, "r": requests, "admin": user.has("admin"), "u": user.id})).mappings().all()
    return [{**r, "total": len(await forms.recipient_ids(conn, r["id"])) if r["status"] != "entwurf" else 0}
            for r in rows]


@router.get(PAGE)
async def old_list(request: Request, user: User = READER):
    """Die frühere Liste „Formulare“: Umfragen und Anträge haben je ihren eigenen Reiter."""
    query = f"?{request.url.query}" if request.url.query else ""
    return redirect(f"{forms.SURVEYS if user.sees('umfragen') else forms.REQUESTS}{query}")


@router.get(forms.SURVEYS)
async def forms_page(request: Request, ansicht: str = "", user: User = READER,
                     session: Session = Depends(current_session)):
    can_write = user.can(SURVEY_RIGHT)
    async with request.app.state.engine.connect() as conn:
        waiting = await forms.open_for(conn, user.id)
        view = ansicht if ansicht in ("meine", "vorlagen") and can_write else "fuermich"
        rows = await _own_forms(conn, user, requests=False, templates=view == "vorlagen") if view != "fuermich" else []
        answered = (await conn.execute(text(
            "SELECT f.id, f.title, f.show_results FROM form_done d JOIN forms f ON f.id = d.form_id "
            "WHERE d.user_id = :u AND NOT f.approval ORDER BY f.id DESC LIMIT 20"),
            {"u": user.id})).mappings().all() if view == "fuermich" else []
    return render(request, "forms.html", {
        "view": view, "waiting": waiting, "rows": rows, "answered": answered, "can_write": can_write,
        "status_labels": forms.STATUS_LABELS}, session=session, active="forms")


@router.get(forms.REQUESTS)
async def requests_page(request: Request, ansicht: str = "", user: User = READER,
                        session: Session = Depends(current_session)):
    can_write = user.can(REQUEST_RIGHT)
    async with request.app.state.engine.connect() as conn:
        view = ansicht if ansicht in ("formulare", "vorlagen") and can_write else "antraege"
        applications = await forms.applications_for(conn, user.id)
        to_decide = await approvals.pending_for(conn, user)
        mine = await approvals.mine(conn, user.id)
        rows = await _own_forms(conn, user, requests=True, templates=view == "vorlagen") if view != "antraege" else []
    return render(request, "requests.html", {
        "view": view, "rows": rows, "can_write": can_write, "applications": applications, "to_decide": to_decide,
        "requests": mine, "status_labels": forms.STATUS_LABELS}, session=session, active="requests")


async def _create(request: Request, vorlage: str, user: User, *, requests: bool):
    async with request.app.state.engine.begin() as conn:
        if vorlage.isdigit():
            template = await _form(conn, int(vorlage), user)
            if not template["is_template"] or template["approval"] != requests:
                raise HTTPException(404, "Diese Vorlage gibt es nicht.")
            form_id = await forms.copy_form(conn, template["id"], user.id, template=False)
        else:
            form_id = (await conn.execute(text("INSERT INTO forms (title, owner_id, approval) VALUES (:t, :u, :r) "
                                               "RETURNING id"),
                                          {"t": "Neues Antragsformular" if requests else "Neue Umfrage", "u": user.id,
                                           "r": requests})).scalar_one()
    return redirect(f"{PAGE}/{form_id}/bearbeiten")


@router.post(forms.SURVEYS, dependencies=[Depends(csrf_protect)])
async def create_form(request: Request, vorlage: str = Form(""), user: User = SURVEY_EDITOR):
    return await _create(request, vorlage, user, requests=False)


@router.post(forms.REQUESTS, dependencies=[Depends(csrf_protect)])
async def create_request_form(request: Request, vorlage: str = Form(""), user: User = REQUEST_EDITOR):
    """Ein Antragsformular: Was damit gestellt wird, geht zur Genehmigung an die vorgesetzte Person."""
    return await _create(request, vorlage, user, requests=True)


# --- Baukasten ----------------------------------------------------------------------------------------

async def _approval_setup(conn, form_id: int) -> dict:
    """Was der Baukasten eines Antragsformulars zur Genehmigung zeigt: Arten, bekannte Stellen, die Gesellschaften
    und wer je Gesellschaft eingetragen ist (Schlüssel 0: alle übrigen)."""
    companies = (await conn.execute(text(
        "SELECT id, name FROM org_companies WHERE NOT hidden AND NOT is_group ORDER BY position, lower(name)"))).all()
    chosen = {r.company_id or 0: r.user_id for r in await conn.execute(text(
        "SELECT company_id, user_id FROM form_approvers WHERE form_id = :f"), {"f": form_id})}
    return {"approver_kinds": approvals.KINDS, "positions": await approvals.positions(conn),
            "companies": [{"id": c.id, "name": c.name} for c in companies], "approvers": chosen}


async def _save_approval(conn, request: Request, form_id: int, kind: str, position: str) -> None:
    """Wer genehmigt, aus dem Baukasten: Art, Stelle und je Gesellschaft das Konto (Felder approver_c<Nummer>,
    approver_c0 für alle übrigen). Unbekannte Gesellschaften und Konten fallen weg."""
    if kind not in approvals.KIND_KEYS:
        return
    await conn.execute(text("UPDATE forms SET approver_kind = :k, approver_position = :p WHERE id = :f"),
                       {"k": kind, "p": " ".join(position.split())[:200], "f": form_id})
    data = await request.form()
    companies = set((await conn.execute(text("SELECT id FROM org_companies WHERE NOT hidden"))).scalars())
    await conn.execute(text("DELETE FROM form_approvers WHERE form_id = :f"), {"f": form_id})
    for key, value in data.items():
        number = key.removeprefix("approver_c")
        if not key.startswith("approver_c") or not number.isascii() or not number.isdigit() \
                or not (str(value).isascii() and str(value).isdigit()):
            continue
        if int(number) and int(number) not in companies:
            continue
        await conn.execute(text(
            "INSERT INTO form_approvers (form_id, company_id, user_id) SELECT :f, :c, id FROM users "
            "WHERE id = :u AND active ON CONFLICT DO NOTHING"),
            {"f": form_id, "c": int(number) or None, "u": int(value)})


def _approval_problem(form, chosen: int) -> str:
    if form["approver_kind"] == "position" and not form["approver_position"]:
        return "Bitte die Stelle nennen, die genehmigt."
    if form["approver_kind"] == "person" and not chosen:
        return "Bitte eintragen, wer genehmigt."
    return ""


@router.get(PAGE + "/{form_id}/bearbeiten")
async def edit_page(request: Request, form_id: int, user: User = EDITOR, session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        form = await _owned(conn, form_id, user)
        questions = await forms.questions_of(conn, form_id)
        recipients = await audience.describe(conn, (await conn.execute(text(
            "SELECT kind, value FROM form_recipients WHERE form_id = :f ORDER BY kind, value"), {"f": form_id})).all())
        choices = await audience.choices(conn)
        total = len(await forms.recipient_ids(conn, form_id))
        done = (await conn.execute(text("SELECT count(*) FROM form_done WHERE form_id = :f"),
                                   {"f": form_id})).scalar_one()
        approval = await _approval_setup(conn, form_id) if form["approval"] else {}
    return render(request, "form_edit.html", {
        "form": form, "questions": [{k: q[k] for k in ("kind", "label", "required", "other", "options", "body")}
                                    for q in questions], **approval,
        "recipients": recipients, "choices": choices, "kinds": forms.KINDS, "audience_kinds": audience.KINDS,
        "total": total, "done": done, "status_labels": forms.STATUS_LABELS, "can_news": user.can("news.write"),
        "home": forms.home(form),
    }, session=session, active=_tab(form))


@router.post(PAGE + "/{form_id}/bearbeiten", dependencies=[Depends(csrf_protect)])
async def save_form(request: Request, form_id: int, title: str = Form(""), description: str = Form(""),
                    questions: str = Form("[]"), recipients: str = Form("[]"), deadline: str = Form(""),
                    remind_days: int = Form(0), anonymous: str = Form(""), as_news: str = Form(""),
                    show_results: str = Form(""), approver_kind: str = Form(""), approver_position: str = Form(""),
                    aktion: str = Form("speichern"), user: User = EDITOR):
    back = f"{PAGE}/{form_id}/bearbeiten"
    try:
        due = date.fromisoformat(deadline) if deadline else None
    except ValueError:
        return redirect(back, error="Die Frist ist kein gültiges Datum.")
    send = aktion == "senden"
    async with request.app.state.engine.begin() as conn:
        form = await _owned(conn, form_id, user)
        draft = form["status"] == "entwurf"
        try:
            if not title.strip():
                raise forms.FormError("Bitte einen Titel angeben.")
            asked = forms.clean_questions(questions) if draft else []
            targets = audience.clean(recipients) if draft else []
        except ValueError as exc:
            return redirect(back, error=str(exc))
        await conn.execute(text(
            "UPDATE forms SET title = :t, description = :d, deadline = :due, remind_days = :r, "
            "reminded = reminded AND deadline IS NOT DISTINCT FROM :due AND remind_days = :r WHERE id = :f"),
            {"t": title.strip()[:200], "d": description.strip()[:2000], "due": due,
             "r": max(0, min(30, remind_days)), "f": form_id})
        if draft:
            await conn.execute(text("UPDATE forms SET anonymous = :a, as_news = :n, show_results = :s WHERE id = :f"),
                               # die Nachricht zum Formular setzt das Recht „Nachrichten erstellen“ voraus (C-39);
                               # ein Antrag kann nicht anonym sein und zeigt kein Ergebnis
                               {"a": anonymous == "on" and not form["approval"],
                                "s": show_results == "on" and not form["approval"],
                                "n": as_news == "on" and user.can("news.write"), "f": form_id})
            await forms.replace_questions(conn, form_id, asked)
            await conn.execute(text("DELETE FROM form_recipients WHERE form_id = :f"), {"f": form_id})
            for kind, value in targets:
                await conn.execute(text("INSERT INTO form_recipients (form_id, kind, value) VALUES (:f, :k, :v)"),
                                   {"f": form_id, "k": kind, "v": value})
        if form["approval"]:  # wer genehmigt, lässt sich auch am laufenden Antragsformular ändern
            await _save_approval(conn, request, form_id, approver_kind, approver_position)
        if not send or form["is_template"]:
            productindex.kick(request.app)  # Suche und KI kennen die Änderung gleich
            return redirect(back, ok="Gespeichert.")
        # erst nach dem Speichern prüfen: Ein abgelehntes Senden verwirft die Eingaben nicht
        problem = ("Dieses Formular ist schon gesendet." if not draft else
                   "Das Formular hat noch keine Frage." if not any(q["kind"] != "abschnitt" for q in asked) else
                   "Bitte mindestens einen Empfänger wählen." if not targets else
                   "Die Frist liegt in der Vergangenheit." if due and due < date.today() else "")
        if not problem and form["approval"]:
            chosen = (await conn.execute(text("SELECT count(*) FROM form_approvers WHERE form_id = :f"),
                                         {"f": form_id})).scalar_one()
            problem = _approval_problem(await _form(conn, form_id, user), chosen)
        if problem:
            return redirect(back, error=f"Gespeichert, aber nicht gesendet: {problem}")
        await conn.execute(text("UPDATE forms SET status = 'laeuft', sent_at = now() WHERE id = :f"), {"f": form_id})
        form = await _form(conn, form_id, user)
        count = await forms.notify_recipients(conn, form, reminder=False)
        if form["as_news"] and user.can("news.write"):
            for kind, value in targets:
                if kind in ("alle", "abteilung", "standort"):
                    await conn.execute(text(
                        "INSERT INTO news (title, body, audience, audience_value, link_url, link_label, expires_on, "
                        "author_id) VALUES (:t, :b, :a, :v, :l, :ll, :x, :u)"),
                        {"t": form["title"], "b": form["description"], "a": kind, "v": value,
                         "ll": "Zum Antrag" if form["approval"] else "Zur Umfrage",
                         "l": f"{PAGE}/{form_id}", "x": form["deadline"], "u": user.id})
    log.info("Formular gesendet", extra={"by": user.id, "form_id": form_id, "empfaenger": count})
    productindex.kick(request.app)  # Suche und KI kennen die Änderung gleich
    return redirect(back, ok=f"Gesendet an {count} {'Person' if count == 1 else 'Personen'}.")


# --- Anträge und Genehmigungen (vor /{form_id}/{action}: sonst griffe jene Route zuerst) ------------------------------------------------------------------------

async def _request(conn, response_id: int, user: User) -> dict:
    row = await approvals.get(conn, response_id)
    if row is None or not approvals.may_see(row, user):
        raise HTTPException(404, "Diesen Antrag gibt es nicht.")
    return row


@router.get(PAGE + "/antrag/{response_id:int}")
async def request_page(request: Request, response_id: int, user: User = READER,
                       session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        row = await _request(conn, response_id, user)
        questions = await forms.questions_of(conn, row["form_id"])
        answers = dict((await conn.execute(text(
            "SELECT question_id, value FROM form_answers WHERE response_id = :r"), {"r": response_id})).all())
    return render(request, "form_request.html", {
        "r": row, "questions": questions, "answers": answers, "other": forms.OTHER,
        "may_decide": approvals.may_decide(row, user) and row["approval"] == "offen"}, session=session, active="requests")


@router.post(PAGE + "/antrag/{response_id:int}", dependencies=[Depends(csrf_protect)])
async def decide_request(request: Request, response_id: int, entscheidung: str = Form(""), note: str = Form(""),
                         user: User = READER):
    if entscheidung not in ("genehmigen", "ablehnen"):
        return redirect(f"{PAGE}/antrag/{response_id}", error="Bitte genehmigen oder ablehnen.")
    async with request.app.state.engine.begin() as conn:
        await _request(conn, response_id, user)
        done = await approvals.decide(conn, response_id, user, entscheidung == "genehmigen", note)
    if done is None:
        return redirect(f"{PAGE}/antrag/{response_id}", error="Diesen Antrag können Sie nicht (mehr) entscheiden.")
    log.info("Antrag entschieden", extra={"by": user.id, "response_id": response_id, "stand": done["approval"]})
    return redirect(forms.REQUESTS, ok=f"Antrag {done['approval']}.")


@router.post(PAGE + "/{form_id}/{action}", dependencies=[Depends(csrf_protect)])
async def form_action(request: Request, form_id: int, action: str, user: User = EDITOR):
    if action not in ("vorlage", "beenden", "erinnern", "loeschen"):
        raise HTTPException(404, "Diese Seite gibt es nicht.")
    async with request.app.state.engine.begin() as conn:
        form = await _owned(conn, form_id, user)
        if action == "vorlage":
            await forms.copy_form(conn, form_id, user.id, template=True)
            return redirect(f"{forms.home(form)}?ansicht=vorlagen", ok="Als Vorlage gespeichert.")
        if action == "loeschen":
            await conn.execute(text("DELETE FROM forms WHERE id = :f"), {"f": form_id})
            log.info("Formular gelöscht", extra={"by": user.id, "form_id": form_id})
            productindex.kick(request.app)  # Suche und KI kennen die Änderung gleich
            own = "formulare" if form["approval"] else "meine"
            return redirect(f"{forms.home(form)}?ansicht={'vorlagen' if form['is_template'] else own}",
                            ok="Antragsformular gelöscht." if form["approval"] else "Umfrage gelöscht.")
        if form["status"] != "laeuft":
            return redirect(f"{PAGE}/{form_id}/bearbeiten", error="Das Formular läuft nicht.")
        if action == "beenden":
            await conn.execute(text("UPDATE forms SET status = 'beendet' WHERE id = :f"), {"f": form_id})
            productindex.kick(request.app)  # Suche und KI kennen die Änderung gleich
            return redirect(f"{PAGE}/{form_id}/bearbeiten", ok="Antragsformular geschlossen." if form["approval"] else "Umfrage beendet.")
        count = await forms.notify_recipients(conn, form, reminder=True)
    return redirect(f"{PAGE}/{form_id}/bearbeiten", ok=f"Erinnerung an {count} {'Person' if count == 1 else 'Personen'}.")


# --- Ausfüllen ----------------------------------------------------------------------------------------

async def _fill_state(conn, form, user: User) -> dict:
    is_recipient = user.id in await forms.recipient_ids(conn, form["id"])
    done = bool((await conn.execute(text("SELECT 1 FROM form_done WHERE form_id = :f AND user_id = :u"),
                                    {"f": form["id"], "u": user.id})).scalar_one_or_none())
    running = form["status"] == "laeuft" and not (form["deadline"] and form["deadline"] < date.today())
    done = done and not form["approval"]  # ein Antrag lässt sich beliebig oft stellen
    return {"is_recipient": is_recipient, "done": done, "may_answer": is_recipient and running and not done}


@router.get(PAGE + "/{form_id}")
async def fill_page(request: Request, form_id: int, user: User = READER, session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        form = await _form(conn, form_id, user)
        state = await _fill_state(conn, form, user)
        if not (_owns(form, user) or (state["is_recipient"] and form["status"] != "entwurf" and not form["is_template"])):
            raise HTTPException(404, "Dieses Formular gibt es nicht.")
        questions = await forms.questions_of(conn, form_id)
        # das Ergebnis für Teilnehmende: nach der eigenen Antwort, oder wenn die Umfrage vorbei ist
        result = await forms.shared_result(conn, form) if form["show_results"] and not form["approval"] \
            and state["is_recipient"] and not state["may_answer"] and form["status"] != "entwurf" else None
    return render(request, "form_fill.html", {
        "form": form, "questions": questions, "widths": forms.card_widths(questions), "owns": _owns(form, user),
        "other": forms.OTHER, "result": result,
        "home": forms.home(form), "minimum": forms.ANONYMOUS_MIN, **state}, session=session, active=_tab(form))


@router.post(PAGE + "/{form_id}", dependencies=[Depends(csrf_protect)])
async def submit_form(request: Request, form_id: int, user: User = READER):
    data = await request.form()
    async with request.app.state.engine.begin() as conn:
        form = await _form(conn, form_id, user)
        state = await _fill_state(conn, form, user)
        if not state["is_recipient"] or form["status"] == "entwurf":
            raise HTTPException(404, "Dieses Formular gibt es nicht.")
        if not state["may_answer"]:
            return redirect("/" if data.get("zurueck") == "start" else f"{PAGE}/{form_id}",
                            error="Dieses Formular nimmt von Ihnen keine Antwort mehr an.")
        try:
            answers = forms.read_answers(await forms.questions_of(conn, form_id), data)
            response_id = await forms.store_response(conn, form, user.id, answers)
        except forms.FormError as exc:
            return redirect(f"{PAGE}/{form_id}", error=str(exc))
        if form["approval"]:
            at = await approvals.submitted(conn, form, response_id, user)
            return redirect(f"{PAGE}/antrag/{response_id}", ok=f"Antrag gestellt. Er liegt bei {at} zur Genehmigung.",
                            new_id=response_id)
    # von der Startseite dorthin zurück; zeigt die Umfrage ihr Ergebnis, dann zu ihm
    back = "/" if data.get("zurueck") == "start" else f"{PAGE}/{form_id}" if form["show_results"] else forms.SURVEYS
    return redirect(back, ok="Danke, Ihre Antwort ist gespeichert.")


# --- Auswertung ---------------------------------------------------------------------------------------

async def _results(conn, form_id: int, user: User) -> dict:
    form = await _owned(conn, form_id, user)
    questions = await forms.questions_of(conn, form_id)
    responses = await forms.responses_of(conn, form_id)
    hidden = form["anonymous"] and len(responses) < forms.ANONYMOUS_MIN
    shown = [] if hidden else forms.released(form, responses)
    return {"form": form, "questions": questions, "responses": shown, "hidden": hidden,
            "held": 0 if hidden else len(responses) - len(shown),  # anonym und läuft noch: warten auf die volle Fünf
            "count": len(responses), "total": len(await forms.recipient_ids(conn, form_id))}


@router.get(PAGE + "/{form_id}/antworten")
async def results_page(request: Request, form_id: int, user: User = EDITOR,
                       session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        result = await _results(conn, form_id, user)
    summary = forms.summarize(result["questions"], result["responses"])
    return render(request, "form_results.html", {
        **result, "summary": summary, "widths": forms.card_widths(summary),
        "course": forms.course(result["form"], result["responses"], result["total"], date.today()),
        "minimum": forms.ANONYMOUS_MIN, "status_labels": forms.STATUS_LABELS},
        session=session, active=_tab(result["form"]))


@router.get(PAGE + "/{form_id}/antworten.csv")
async def results_csv(request: Request, form_id: int, user: User = EDITOR):
    async with request.app.state.engine.connect() as conn:
        result = await _results(conn, form_id, user)
    if result["hidden"]:
        raise HTTPException(404, f"Ergebnisse gibt es ab {forms.ANONYMOUS_MIN} Antworten.")
    name = quote(result["form"]["title"].replace("/", "-")[:80] + ".csv")
    return Response(forms.export_csv(result["form"], result["questions"], result["responses"]),
                    media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}"})
