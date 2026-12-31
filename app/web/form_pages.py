"""Umfragen und Anträge: die Listen der beiden Reiter, Baukasten, Ausfüllen, Auswertung (app/forms.py)."""

import logging
from datetime import date, datetime
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import text

from app import approvals, audience, catalogs, flowreport, flows, formpicks, forms, permgroups, productindex, syncjobs
from app.auth.deps import Forbidden, csrf_protect, current_session, require
from app.auth.service import Session, User
from app.connections import connection_url
from app.digits import is_number
from app.web.common import IntOrZero, redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.forms")
PAGE = "/formulare"
GROUPS_SETUP = connection_url("berechtigungsgruppen")  # wo die Gruppen der Verzeichnisse eingerichtet werden
MINE = "meine"  # Ansicht „Meine Anträge“ der Seite Anträge (C-298)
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


async def _insight(conn, form_id: int, user: User):
    """Ein Antragsformular für alle, die seine Anträge lesen dürfen: wem es gehört, Administratoren und wer dort
    unter „Einsicht“ steht (C-287). Dazu, ob die Person es auch bearbeiten darf."""
    form = await _form(conn, form_id, user)
    if not form["approval"] or form["is_template"]:
        raise HTTPException(404, "Diese Seite gibt es nicht.")
    owns = _owns(form, user)
    if not owns and not await flows.has_insight(conn, form_id, user.id):
        raise Forbidden("Dieses Formular gehört jemand anderem.")
    return form, owns


def _tab(form) -> str:
    """Welcher Reiter der Seitenleiste zu diesem Formular gehört."""
    return "requests" if form["approval"] else "forms"


async def _own_forms(conn, user: User, *, requests: bool, templates: bool) -> list[dict]:
    """Die eigenen Umfragen oder Antragsformulare (Administratoren: alle) oder die Vorlagen dieser Art."""
    rows = (await conn.execute(text(
        "SELECT f.id, f.title, f.status, f.deadline, f.anonymous, f.report, u.display_name AS owner, "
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
async def requests_page(request: Request, ansicht: str = "", stand: str = "", vor: IntOrZero = 0,
                        user: User = READER, session: Session = Depends(current_session)):
    # Antragsformulare und Kataloge sind zwei Rechte (C-281): Jede Ansicht gibt es mit ihrem
    can_write, can_catalogs = user.can(REQUEST_RIGHT), user.can(catalogs.RIGHT)
    state, mine, counts, more = stand if stand in dict(flows.STATES) else "", [], {}, ""
    async with request.app.state.engine.connect() as conn:
        allowed = (MINE,) + (("formulare", "vorlagen") if can_write else ()) + (("kataloge",) if can_catalogs else ())
        view = ansicht if ansicht in allowed else "antraege"
        applications = await forms.applications_for(conn, user.id) if view == "antraege" else []
        to_decide = await flows.pending_for(conn, user) if view == "antraege" else []
        insight = await flows.insight_forms(conn, user.id) if view == "antraege" else []
        if view == MINE:  # „Meine Anträge“ (C-298): selbst gestellt und für mich gestellt, mit Stand
            mine = await flows.mine(conn, user.id, state=state, before=vor, limit=flows.FILED_PAGE + 1)
            counts = await flows.mine_counts(conn, user.id)
        rows = await _own_forms(conn, user, requests=True, templates=view == "vorlagen") \
            if view in ("formulare", "vorlagen") else []
        listed = await catalogs.listing(conn) if view == "kataloge" else []
        # daneben die Gruppen der Verzeichnisse: dieselbe Art Datengrundlage, gepflegt im Verzeichnis (C-302)
        directories = await formpicks.directories(conn, request.app.state.settings) if view == "kataloge" else []
    if len(mine) > flows.FILED_PAGE:
        mine = mine[:flows.FILED_PAGE]
        more = f"{forms.REQUESTS}?{urlencode({'ansicht': MINE, **({'stand': state} if state else {}), 'vor': mine[-1]['id']})}"
    return render(request, "requests.html", {
        "view": view, "rows": rows, "catalogs": listed, "can_write": can_write, "can_catalogs": can_catalogs,
        "directories": directories, "is_admin": user.has("admin"), "groups_setup": GROUPS_SETUP,
        "applications": applications, "to_decide": to_decide, "insight": insight,
        "requests": mine, "counts": counts, "state": state, "more": more,
        "status_labels": forms.STATUS_LABELS, "states": flows.STATES},
        session=session, active="requests")


async def _create(request: Request, vorlage: str, user: User, *, requests: bool):
    async with request.app.state.engine.begin() as conn:
        if is_number(vorlage):
            template = await _form(conn, int(vorlage), user)
            if not template["is_template"] or template["approval"] != requests:
                raise HTTPException(404, "Diese Vorlage gibt es nicht.")
            form_id = await forms.copy_form(conn, template["id"], user.id, template=False)
            if requests:  # fragt, was eingerichtet ist (C-303)
                await formpicks.fit(conn, request.app.state.settings, form_id)
        else:
            form_id = (await conn.execute(text("INSERT INTO forms (title, owner_id, approval) VALUES (:t, :u, :r) "
                                               "RETURNING id"),
                                          {"t": "Neues Antragsformular" if requests else "Neue Umfrage", "u": user.id,
                                           "r": requests})).scalar_one()
            if requests:  # Vorgabe für den Ablauf: Die Führungskraft genehmigt
                await flows.save_steps(conn, form_id, flows.default_steps(), draft=True)
    return redirect(f"{PAGE}/{form_id}/bearbeiten")


@router.post(forms.SURVEYS, dependencies=[Depends(csrf_protect)])
async def create_form(request: Request, vorlage: str = Form(""), user: User = SURVEY_EDITOR):
    return await _create(request, vorlage, user, requests=False)


@router.post(forms.REQUESTS, dependencies=[Depends(csrf_protect)])
async def create_request_form(request: Request, vorlage: str = Form(""), user: User = REQUEST_EDITOR):
    """Ein Antragsformular: Was damit gestellt wird, geht zur Genehmigung an die vorgesetzte Person."""
    return await _create(request, vorlage, user, requests=True)


# --- Baukasten ----------------------------------------------------------------------------------------

async def _flow_setup(conn, settings, form_id: int, questions: list[dict]) -> dict:
    """Was der Baukasten eines Antragsformulars zum Ablauf zeigt: die Schritte, wer zuständig sein kann, bekannte
    Stellen, die Gesellschaften – und welche Verzeichnisse für die Fragen „Person“ und „Auswahl mit Zuständigen“
    eingerichtet sind (dazu die, die das Formular schon nutzt)."""
    companies = (await conn.execute(text(
        "SELECT id, name FROM org_companies WHERE NOT hidden AND NOT is_group ORDER BY position, lower(name)"))).all()
    used = {formpicks.source_of(q) for q in questions}
    on = {*permgroups.areas(settings), *used}
    # nicht eingerichtet: Der Baukasten sagt es an der Frage (C-303)
    missing = sorted(s for s in formpicks.CHOSEN if not formpicks.available(settings, {"config": {"source": s}, "kind": "eintraege"}))
    if len(permgroups.areas(settings)) > 1:  # beide eingerichtet: Die Wahl kann im Antrag fallen (C-294) …
        on |= {forms.EITHER, forms.BOTH}  # … oder ein Antrag gilt für beide (C-299)
    def parties(entries: list[dict]) -> list[dict]:
        return [{"who": p["who"], "who_value": p["who_value"], "people": {str(c): str(u) for c, u in p["people"].items()}}
                for p in entries]

    settings_of = ("kind", "title", "hint", "need", "button_ok", "button_no", "note_required", "remind_days", "due_days",
                   "due_action", "applies", "match", "stages", "can_withdraw")
    return {"steps": [{k: s[k] for k in settings_of} | {
                          "parties": parties(s["parties"]), "inform": parties(s["inform"]),
                          "conditions": flows.for_builder(s["conditions"])}
                      for s in await flows.steps_of(conn, form_id)],
            "applies": flows.APPLIES, "matches": flows.MATCHES, "subjects": flows.SUBJECTS,
            "operators": flows.OPERATORS, "conditional": flows.CONDITIONAL,
            "step_kinds": flows.STEP_KINDS, "who_labels": dict(approvals.KINDS), "who_for": flows.WHO_FOR,
            "info_who": flows.INFO_WHO, "needs": flows.NEEDS, "usual_buttons": flows.BUTTONS,
            "positions": await approvals.positions(conn), "remind_choices": flows.REMIND_DAYS,
            "due_choices": flows.DUE_DAYS, "due_actions": flows.DUE_ACTIONS, "max_stages": flows.MAX_STAGES,
            "companies": [{"id": c.id, "name": c.name} for c in companies],
            "sources_missing": missing, "groups_setup": GROUPS_SETUP,
            "person_sources": [(k, v) for k, v in forms.PERSON_SOURCES if k == "konten" or k in on],
            "item_sources": [(k, v) for k, v in forms.ITEM_SOURCES if k == "liste" or k in on]}


def _fixed(questions: list[dict], listed: list[dict]) -> list[dict]:
    """Die Fragen eines gesendeten Formulars zum Nachlesen (C-270): label, kind (wie die Art heißt) und, wo eine
    Frage aus einer Datengrundlage fragt, basis (wie sie heißt) oder catalog (id, name); notes: was an einer Frage
    „Person“ eingeschaltet ist."""
    kinds, names = dict(forms.KINDS), {c["id"]: c for c in listed}
    sources = {"person": dict(forms.PERSON_SOURCES), "eintraege": dict(forms.ITEM_SOURCES)}
    found = []
    for q in questions:
        config = q.get("config") or {}
        entry = {"label": q["label"], "kind": kinds.get(q["kind"], q["kind"]), "basis": "", "catalog": None,
                 "directory": q["kind"] == "eintraege" and config.get("source") in formpicks.CHOSEN,
                 "notes": [text for key, text in (("allow_new", "Neue Person möglich"), ("informed", "Sieht den Antrag"))
                           if q["kind"] == "person" and config.get(key)]}
        if config.get("source") == catalogs.SOURCE:
            entry["catalog"] = names.get(config.get("catalog_id"))
            entry["basis"] = "" if entry["catalog"] else "Diesen Katalog gibt es nicht mehr"
        elif q["kind"] in forms.PICK_KINDS:
            entry["basis"] = sources.get(q["kind"], {}).get(config.get("source"), "")
        found.append(entry)
    return found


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
        flow = await _flow_setup(conn, request.app.state.settings, form_id, questions) if form["approval"] else {}
        listed = await catalogs.names(conn) if form["approval"] else []
        if form["approval"]:  # wonach Bedingungen zur Person fragen können (C-283)
            choices = {**choices, **await approvals.about_choices(conn)}
        viewers = await flows.viewers_of(conn, form_id) if form["approval"] else []
    return render(request, "form_edit.html", {
        "form": form, "questions": forms.for_builder(questions), **flow, "catalogs": listed,
        "show_matches": flows.MATCHES, "show_max": forms.SHOW_MAX,
        "fixed": _fixed(questions, listed) if form["status"] != "entwurf" else [],
        # je Katalog, wonach eine Bedingung im Ablauf fragen kann: seine Währung (nur mit Preisen hat ein Antrag
        # eine Summe, C-269) und seine eigenen Felder (C-273)
        "priced": {str(c["id"]): {"name": c["name"], "currency": c["currency"] if c["with_prices"] else None,
                                  "fields": c["fields"]} for c in listed},
        "recipients": recipients, "choices": choices, "audience_kinds": audience.KINDS,
        "kinds": [k for k in forms.KINDS if form["approval"] or k[0] not in forms.PICK_KINDS],
        "total": total, "done": done, "status_labels": forms.STATUS_LABELS, "can_news": user.can("news.write"),
        "home": forms.home(form), "keep_months": flows.KEEP_MONTHS, "can_catalogs": user.can(catalogs.RIGHT),
        "viewers": viewers, "viewer_kinds": flows.VIEWER_KINDS,
        "is_admin": user.has("admin"),
    }, session=session, active=_tab(form))


@router.post(PAGE + "/{form_id}/bearbeiten", dependencies=[Depends(csrf_protect)])
async def save_form(request: Request, form_id: int, title: str = Form(""), description: str = Form(""),
                    questions: str = Form("[]"), recipients: str = Form("[]"), deadline: str = Form(""),
                    remind_days: int = Form(0), anonymous: str = Form(""), as_news: str = Form(""),
                    show_results: str = Form(""), steps: str = Form(""), keep_months: int = Form(0),
                    report: str = Form(""), audited: str = Form(""), viewers: str | None = Form(None),
                    aktion: str = Form("speichern"),
                    user: User = EDITOR):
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
            asked = forms.clean_questions(questions, approval=form["approval"]) if draft else []
            wanted = {q["config"]["catalog_id"]: q["label"] for q in asked if q["config"].get("source") == catalogs.SOURCE}
            for missing in sorted(set(wanted) - await catalogs.known(conn, list(wanted))):
                raise forms.FormError(f"„{wanted[missing]}“: Diesen Katalog gibt es nicht mehr.")
            targets = audience.clean(recipients) if draft else []
            # Einsicht (C-287): nur an einem Antragsformular, auch am gesendeten; ohne das Feld bleibt sie
            insight = flows.clean_viewers(viewers) if viewers is not None and form["approval"] and not form["is_template"] else None
            flow = await flows.checked_steps(conn, form_id, steps, draft=draft) if form["approval"] and steps else None
            # am gesendeten Formular gleich prüfen (im Entwurf beim Senden): Eine Bedingung, die nie zutreffen kann
            # (Summe ohne Preise, Feld eines fremden Katalogs), ließe den Schritt für jeden Antrag entfallen
            if flow and not draft:
                fixed = await forms.questions_of(conn, form_id)
                if found := flows.condition_problem(flow, priced=await catalogs.priced(conn, fixed),
                                                    fields=await catalogs.field_ids(conn, fixed), questions=fixed):
                    raise forms.FormError(found)
        except ValueError as exc:
            return redirect(back, error=str(exc))
        await conn.execute(text(
            "UPDATE forms SET title = :t, description = :d, deadline = :due, remind_days = :r, "
            "reminded = reminded AND deadline IS NOT DISTINCT FROM :due AND remind_days = :r WHERE id = :f"),
            {"t": title.strip()[:200], "d": description.strip()[:2000], "due": due,
             "r": max(0, min(30, remind_days)), "f": form_id})
        if form["approval"]:  # Aufbewahrung, Auswertung, Protokoll (C-279, C-280, C-295): auch am gesendeten Formular
            await conn.execute(text("UPDATE forms SET keep_months = :k, report = :r, audited = :a WHERE id = :f"),
                               {"k": keep_months if keep_months in dict(flows.KEEP_MONTHS) else 0,
                                "r": report == "on", "a": audited == "on", "f": form_id})
            if insight is not None:
                await flows.save_viewers(conn, form_id, insight)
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
        if flow is not None:  # wer zuständig ist, lässt sich auch am laufenden Antragsformular ändern
            await flows.save_steps(conn, form_id, flow, draft=draft)
        if not send or form["is_template"]:
            productindex.kick(request.app)  # Suche und KI kennen die Änderung gleich
            return redirect(back, ok="Gespeichert.")
        # erst nach dem Speichern prüfen: Ein abgelehntes Senden verwirft die Eingaben nicht
        problem = ("Dieses Formular ist schon gesendet." if not draft else
                   "Das Formular hat noch keine Frage." if not any(q["kind"] != "abschnitt" for q in asked) else
                   "Bitte mindestens einen Empfänger wählen." if not targets else
                   "Die Frist liegt in der Vergangenheit." if due and due < date.today() else "")
        if not problem and form["approval"]:
            problem = flows.problem(await flows.steps_of(conn, form_id), asked,
                                    priced=await catalogs.priced(conn, asked),
                                    fields=await catalogs.field_ids(conn, asked))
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

async def _request(conn, response_id: int, user: User, *, lock: bool = False) -> dict:
    row = await flows.get(conn, response_id, lock=lock)
    if row is None or not flows.access(row, user)["view"]:
        raise HTTPException(404, "Diesen Antrag gibt es nicht.")
    return row


def _back(response_id: int) -> str:
    return f"{PAGE}/antrag/{response_id}"


@router.get(PAGE + "/antrag/{response_id:int}")
async def request_page(request: Request, response_id: int, user: User = READER,
                       session: Session = Depends(current_session)):
    settings = request.app.state.settings
    async with request.app.state.engine.connect() as conn:
        row = await _request(conn, response_id, user)
        rights = flows.access(row, user)
        questions = await forms.questions_of(conn, row["form_id"])
        answers = dict((await conn.execute(text(
            "SELECT question_id, value FROM form_answers WHERE response_id = :r"), {"r": response_id})).all())
        for q in questions:  # ein Datum steht da wie sonst auf den Seiten: TT.MM.JJJJ
            if q["kind"] == "datum" and answers.get(q["id"]):
                answers[q["id"]] = catalogs.date_text(answers[q["id"]])
        # wer umsetzt oder umsetzen wird, ordnet einer neuen Person das angelegte Konto zu, solange der Antrag offen
        # ist (C-293)
        new = [p for p in row["people"].values() if p["is_new"] and p["source"] in permgroups.AREA_LABELS]
        assignable = bool(new) and await flows.may_assign(conn, row, user)
        accounts = {p["question_id"]: await permgroups.people(conn, settings, p["source"]) for p in new} if assignable else {}
    # woran die Person gerade handelt: die Schritte ihrer Positionen, je mit Hinweis und Knöpfen
    mine = rights["decide"] | rights["do"] | rights["answer"]  # nicht reply: Dort gilt der Hinweis den Zuständigen
    acting = {i["step"]["id"]: i["step"] for i in row["items"] if i["id"] in mine}
    # Umsetzung (C-288): was bei der Person liegt, die Zustände ihrer Schritte und was sich mitteilen lässt
    doing = [i for i in row["items"] if i["id"] in rights["do"]]
    for item in doing:  # was sich an der Position wählen lässt: die Zustände ihres Schritts, dazu der, den sie trägt
        names = [s["name"] for s in item["step"]["stages"]]
        item["stages"] = names if not item["stage"] or item["stage"] in names else [*names, item["stage"]]
    return render(request, "form_request.html", {
        "doing": doing, "stages": any(i["stages"] for i in doing), "can_tell": any(s["ready"] for i in doing for s in i["step"]["stages"]),
        "untold": [i for i in doing if i["ready"] and i["told_at"] is None],
        # für die Zahl am Knopf „Mitteilung senden“, die der Wahl in der Karte folgt: Zustand, Zustände mit Mitteilung,
        # schon gemeldet
        "stage_state": [{"id": i["id"], "stage": i["stage"], "told": i["told_at"] is not None,
                         "ready": [s["name"] for s in i["step"]["stages"] if s["ready"]]} for i in doing if i["stages"]],
        "acting": list(acting.values()), "buttons": flows.buttons,
        "step_of": {kind: next((s for s in acting.values() if s["kind"] == kind), None)
                    for kind, _label in flows.STEP_KINDS},
        "additions": [e for e in row["events"] if e["action"] == "ergaenzt"],
        "r": row, "questions": questions, "answers": answers, "other": forms.OTHER, "rights": rights,
        "single": len(row["items"]) == 1 and row["items"][0]["question_id"] is None,
        "states": dict(flows.STATES), "item_states": dict(flows.ITEM_STATES), "actions": flows.ACTIONS,
        "step_label": flows.step_label, "commands": flows.commands(row, rights["do"]),
        "needs_account": flows.needs_account(row), "assignable": assignable, "accounts": accounts,
        "after_due": {"genehmigen": "danach von selbst genehmigt", "ablehnen": "danach von selbst abgelehnt"},
        "auto": flows.AUTO, "auto_by": flows.AUTO_BY, "area_labels": permgroups.AREA_LABELS,
        "may_decide": bool(rights["decide"])}, session=session, active="requests", fresh=True)


@router.post(PAGE + "/antrag/{response_id:int}", dependencies=[Depends(csrf_protect)])
async def decide_request(request: Request, response_id: int, user: User = READER):
    """Entscheiden. Ein Antrag als Ganzes: entscheidung (genehmigen, ablehnen) und note. Mit Positionen je Position
    e_<Nr> (ja, nein) und b_<Nr> (Bemerkung); alle (genehmigen, ablehnen) entscheidet alles auf einmal, worüber die
    Person entscheiden darf."""
    form = await request.form()
    picked = str(form.get("entscheidung") or form.get("alle") or "")
    whole = {"genehmigen": True, "ablehnen": False}.get(picked)
    asked, done = 0, None
    try:
        # ein Fehler nimmt alles zurück: auch die Rückfrage, wenn die Entscheidung daneben nicht geht
        async with request.app.state.engine.begin() as conn:
            row = await _request(conn, response_id, user)
            choices = {i["id"]: (answer, str(form.get(f"b_{i['id']}", ""))) for i in row["items"]
                       if (answer := {"ja": True, "nein": False}.get(str(form.get(f"e_{i['id']}", "")))) is not None}
            # Rückfrage statt Entscheidung (C-285): für den Antrag als Ganzes oder je Position; die Bemerkung ist
            # die Frage
            questions = {i["id"]: str(form.get(f"b_{i['id']}", "")) for i in row["items"]
                         if str(form.get(f"e_{i['id']}", "")) == "frage"}
            if picked == "rueckfrage" or (questions and whole is None):
                asked = await flows.ask(conn, response_id, user, questions,
                                        everything=str(form.get("note", "")) if picked == "rueckfrage" else None)
                if asked is None:
                    raise forms.FormError("Zu diesem Antrag können Sie nichts (mehr) fragen.")
            elif whole is None and not choices:
                raise forms.FormError("Bitte genehmigen oder ablehnen.")
            if whole is not None or choices:
                done = await flows.decide(conn, response_id, user, choices,
                                          everything=None if whole is None else (whole, str(form.get("note", ""))))
    except forms.FormError as exc:
        return redirect(_back(response_id), error=str(exc))
    if asked and done is None:
        log.info("Rückfrage zum Antrag", extra={"by": user.id, "response_id": response_id, "positionen": asked})
        return redirect(_back(response_id), ok="Rückfrage gestellt.")
    if done is None:
        return redirect(_back(response_id), error="Diesen Antrag können Sie nicht (mehr) entscheiden.")
    log.info("Antrag entschieden", extra={"by": user.id, "response_id": response_id, "stand": done["approval"]})
    if done["zugestimmt"] and not done["genehmigt"] and not done["abgelehnt"]:
        return redirect(_back(response_id), ok="Zugestimmt. Es fehlen noch weitere Zustimmungen.")
    if len(done["items"]) > 1:
        return redirect(_back(response_id), ok=f"Entschieden: {done['genehmigt'] + done['zugestimmt']} genehmigt, "
                                               f"{done['abgelehnt']} abgelehnt.")
    if done["approval"] == "offen":
        return redirect(forms.REQUESTS, ok="Genehmigt. Der Antrag geht an den nächsten Schritt.")
    return redirect(forms.REQUESTS, ok=f"Antrag {done['approval']}.")


def _picked(form) -> set[int]:
    """Die angehakten Positionen der Karte „Umsetzung“ (Felder p)."""
    return {int(v) for v in form.getlist("p") if is_number(str(v))}


def _stages(form) -> dict[int, str]:
    """Die Zustände der Karte „Umsetzung“, je Position ihrer (Felder z_<Nr>)."""
    return {int(key[2:]): str(value) for key, value in form.items() if key.startswith("z_") and is_number(key[2:])}


async def _keep_stages(request: Request, response_id: int, user: User, form) -> str:
    """Was in der Karte „Umsetzung“ an Zuständen gewählt ist, gilt auch, wenn ein anderer ihrer Knöpfe gedrückt wird
    (C-289) – vorab und für sich, damit es bleibt, wenn der Knopf selbst nichts ausrichtet. Liefert den Fehler."""
    if not (wanted := _stages(form)):
        return ""
    try:
        async with request.app.state.engine.begin() as conn:
            await flows.set_stages(conn, response_id, user, wanted)
    except forms.FormError as exc:
        return str(exc)
    return ""


@router.post(PAGE + "/antrag/{response_id:int}/umgesetzt", dependencies=[Depends(csrf_protect)])
async def done_request(request: Request, response_id: int, user: User = READER):
    """Umgesetzt melden. Mit auswahl=1 nur die angehakten Positionen (p), sonst alles, was bei der Person liegt."""
    form = await request.form()
    if error := await _keep_stages(request, response_id, user, form):
        return redirect(_back(response_id), error=error)
    async with request.app.state.engine.begin() as conn:
        try:
            count = await flows.mark_done(conn, response_id, user, str(form.get("note", "")),
                                          only=_picked(form) if form.get("auswahl") else None)
        except forms.FormError as exc:
            return redirect(_back(response_id), error=str(exc))
    if count is None:
        raise HTTPException(404, "Diesen Antrag gibt es nicht.")
    log.info("Antrag umgesetzt", extra={"by": user.id, "response_id": response_id, "positionen": count})
    return redirect(_back(response_id), ok="Als umgesetzt gemeldet.")


@router.post(PAGE + "/antrag/{response_id:int}/zustand", dependencies=[Depends(csrf_protect)])
async def stage_request(request: Request, response_id: int, user: User = READER):
    """Zustände setzen, je Position ihren: z_<Nr>, einer der Zustände ihres Schritts; leer: keiner (C-288, C-289)."""
    form = await request.form()
    try:  # ein Fehler nimmt alles zurück
        async with request.app.state.engine.begin() as conn:
            count = await flows.set_stages(conn, response_id, user, _stages(form))
    except forms.FormError as exc:
        return redirect(_back(response_id), error=str(exc))
    if count is None:
        raise HTTPException(404, "Diesen Antrag gibt es nicht.")
    log.info("Antrag: Zustand gesetzt", extra={"by": user.id, "response_id": response_id, "positionen": count})
    return redirect(_back(response_id), ok="Zustand gesetzt." if count else "Der Zustand stand schon so.")


@router.post(PAGE + "/antrag/{response_id:int}/bereit", dependencies=[Depends(csrf_protect)])
async def ready_request(request: Request, response_id: int, user: User = READER):
    """Mitteilung auf Knopfdruck: was in einem Zustand mit Mitteilung steht und noch nicht gemeldet ist; note steht
    dabei (C-288, C-290)."""
    form = await request.form()
    if error := await _keep_stages(request, response_id, user, form):
        return redirect(_back(response_id), error=error)
    async with request.app.state.engine.begin() as conn:
        try:
            labels = await flows.tell_ready(conn, response_id, user, str(form.get("note", "")))
        except forms.FormError as exc:
            return redirect(_back(response_id), error=str(exc))
    if labels is None:
        raise HTTPException(404, "Diesen Antrag gibt es nicht.")
    log.info("Antrag: Zustand mitgeteilt", extra={"by": user.id, "response_id": response_id, "positionen": len(labels)})
    return redirect(_back(response_id), ok="Mitteilung gesendet.")


@router.post(PAGE + "/antrag/{response_id:int}/ergaenzen", dependencies=[Depends(csrf_protect)])
async def answer_request(request: Request, response_id: int, note: str = Form(""), user: User = READER):
    """Rückfrage: Die antragstellende Person ergänzt ihren Antrag, er geht an den nächsten Schritt."""
    async with request.app.state.engine.begin() as conn:
        try:
            count = await flows.answer(conn, response_id, user, note)
        except forms.FormError as exc:
            return redirect(_back(response_id), error=str(exc))
    if count is None:
        raise HTTPException(404, "Diesen Antrag gibt es nicht.")
    log.info("Antrag ergänzt", extra={"by": user.id, "response_id": response_id, "positionen": count})
    return redirect(_back(response_id), ok="Ergänzung gesendet.")


@router.post(PAGE + "/antrag/{response_id:int}/streichen", dependencies=[Depends(csrf_protect)])
async def strike_item(request: Request, response_id: int, item: IntOrZero = Form(0), note: str = Form(""),
                      user: User = READER):
    async with request.app.state.engine.begin() as conn:
        try:
            label = await flows.strike(conn, response_id, item, user, note)
        except forms.FormError as exc:
            return redirect(_back(response_id), error=str(exc))
    if label is None:
        raise HTTPException(404, "Diesen Antrag gibt es nicht.")
    return redirect(_back(response_id), ok=f"„{label}“ gestrichen.")


@router.post(PAGE + "/antrag/{response_id:int}/zurueckziehen", dependencies=[Depends(csrf_protect)])
async def withdraw_request(request: Request, response_id: int, user: User = READER):
    async with request.app.state.engine.begin() as conn:
        try:
            done = await flows.withdraw(conn, response_id, user)
        except forms.FormError as exc:
            return redirect(_back(response_id), error=str(exc))
    if done is None:
        raise HTTPException(404, "Diesen Antrag gibt es nicht.")
    return redirect(_back(response_id), ok="Antrag zurückgezogen.")


@router.post(PAGE + "/antrag/{response_id:int}/konto", dependencies=[Depends(csrf_protect)])
async def assign_account(request: Request, response_id: int, frage: IntOrZero = Form(0), konto: IntOrZero = Form(0),
                         abgleich: str = Form(""), user: User = READER):
    """Neue Person: das angelegte Konto zuordnen. abgleich=1 liest vorher das Verzeichnis neu, damit ein eben
    angelegtes Konto in der Liste steht."""
    async with request.app.state.engine.connect() as conn:
        row = await _request(conn, response_id, user)
        allowed = await flows.may_assign(conn, row, user)
    if abgleich == "1":
        if not allowed:
            raise HTTPException(404, "Diesen Antrag gibt es nicht.")
        done = await syncjobs.run(request.app, permgroups.JOB)
        if done.status != "ok":
            return redirect(_back(response_id), error=f"Abgleich fehlgeschlagen: {done.error}")
        return redirect(_back(response_id), ok="Verzeichnis neu gelesen.")
    async with request.app.state.engine.begin() as conn:
        try:
            name = await flows.assign(conn, request.app.state.settings, response_id, frage, user, konto)
        except forms.FormError as exc:
            return redirect(_back(response_id), error=str(exc))
    if name is None:
        raise HTTPException(404, "Diesen Antrag gibt es nicht.")
    return redirect(_back(response_id), ok=f"Konto „{name}“ zugeordnet.")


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
        picks = await formpicks.prepare(conn, request.app.state.settings, questions, user) if form["approval"] else {}
        # das Ergebnis für Teilnehmende: nach der eigenen Antwort, oder wenn die Umfrage vorbei ist
        result = await forms.shared_result(conn, form) if form["show_results"] and not form["approval"] \
            and state["is_recipient"] and not state["may_answer"] and form["status"] != "entwurf" else None
    return render(request, "form_fill.html", {
        "form": form, "questions": questions, "widths": forms.card_widths(questions), "owns": _owns(form, user),
        "other": forms.OTHER, "result": result, "picks": picks, "modes": formpicks.MODES,
        "rules": forms.show_rules(questions),
        "home": forms.home(form), "minimum": forms.ANONYMOUS_MIN, **state}, session=session, active=_tab(form))


def _tree(groups: list[dict], settings) -> dict:
    """Gruppen aus dem Active Directory als Baum ihrer Organisationseinheiten: name, count (alle Gruppen darunter),
    groups (unmittelbar darin) und children."""
    base_list = permgroups.bases(settings)
    root = {"name": "", "count": 0, "groups": [], "nodes": {}}
    for group in groups:
        node = root
        node["count"] += 1
        for name in permgroups.units_below(group["dn"], base_list):
            node = node["nodes"].setdefault(name.lower(), {"name": name, "count": 0, "groups": [], "nodes": {}})
            node["count"] += 1
        node["groups"].append(group)

    def done(node: dict) -> dict:
        return {"name": node["name"], "count": node["count"], "groups": node["groups"],
                "children": [done(child) for child in sorted(node["nodes"].values(), key=lambda n: n["name"].lower())]}

    return done(root)


@router.get(PAGE + "/{form_id}/auswahl/{question_id:int}")
async def items_fragment(request: Request, form_id: int, question_id: int, person: IntOrZero = 0, neu: str = "",
                         art: str = "", wie: IntOrZero = 0, bereich: str = "", user: User = READER,
                         session: Session = Depends(current_session)):
    """Die Gruppen aus dem Verzeichnis, die sich in einer „Auswahl mit Zuständigen“ für die gewählte Person wählen
    lassen – als Stück der Seite, das sie nachlädt, sobald die Person feststeht oder wechselt. person: ihre Nummer
    aus der Liste (0: die antragstellende); neu=1: Es gibt sie noch nicht, ihr fehlt jede Gruppe; art=wie und wie:
    stattdessen die Gruppen dieser zweiten Person; bereich: das Verzeichnis, wenn es erst im Antrag gewählt wird
    (C-294)."""
    app, settings = request.app, request.app.state.settings
    context: dict = {"problem": "", "groups": [], "tree": None, "sections": [], "total": 0, "held": 0, "like": None,
                     "labels": {}, "missing": []}
    async with app.state.engine.connect() as conn:
        form = await _form(conn, form_id, user)
        state = await _fill_state(conn, form, user)
        if not form["approval"] or not (_owns(form, user) or (state["is_recipient"] and form["status"] != "entwurf")):
            raise HTTPException(404, "Dieses Formular gibt es nicht.")
        questions = await forms.questions_of(conn, form_id)
        question = next((q for q in questions if q["id"] == question_id and q["kind"] == "eintraege"
                         and formpicks.source_of(q) in formpicks.CHOSEN), None)
        if question is None or not formpicks.available(settings, question):
            raise HTTPException(404, "Diese Auswahl gibt es nicht.")
        source = formpicks.source_of(question)
        if source == forms.EITHER:
            on = permgroups.areas(settings)
            source = on[0] if len(on) == 1 else bereich if bereich in on else ""
            if not source:
                raise HTTPException(404, "Diese Auswahl gibt es nicht.")
        everyone = await formpicks.people(conn, settings, source)
        chosen = {"new": True} if neu == "1" else next((p for p in everyone if p["id"] == person), None) if person \
            else await formpicks.own(conn, user, source, everyone)
    like = next((p for p in everyone if p["id"] == wie), None) if art == "wie" and question["config"].get("like") else None
    if chosen is None:
        context["problem"] = "Bitte erst die Person wählen." if person or formpicks.person_question(questions, question) \
            else "Sie stehen nicht im Verzeichnis."
    elif art == "wie" and like is None:
        context["problem"] = "Bitte wählen, wessen Rechte die Person bekommen soll."
    elif like is not None and like["id"] == chosen.get("id"):
        context["problem"] = "Das ist dieselbe Person."
    else:
        try:
            offered = await formpicks.offer(app, question, chosen, like, source)
        except forms.FormError as exc:
            context["problem"] = str(exc)
        else:
            groups = offered["groups"]
            # aus dem Active Directory als Baum der Organisationseinheiten, aus Microsoft 365 nach Art
            ad, rest = [g for g in groups if g["area"] == "ad"], [g for g in groups if g["area"] != "ad"]
            context.update(groups=groups, total=len(groups), held=offered["held"], like=like,
                           tree=_tree(ad, settings) if ad else None,
                           sections=[(section, [g for g in rest if g["section"] == section])
                                     for section in dict.fromkeys(g["section"] for g in rest)],
                           # beide Verzeichnisse (C-299): Überschrift je Verzeichnis und wo die Person kein Konto hat
                           labels=permgroups.AREA_LABELS if source == forms.BOTH else {},
                           missing=[permgroups.AREA_LABELS[a] for a in offered.get("missing", ())])
    return render(request, "form_items.html", {**context, "name": f"q{question_id}"}, session=session, fresh=True)


@router.post(PAGE + "/{form_id}", dependencies=[Depends(csrf_protect)])
async def submit_form(request: Request, form_id: int, user: User = READER):
    data = await request.form()
    app = request.app

    def closed():
        return redirect("/" if data.get("zurueck") == "start" else f"{PAGE}/{form_id}",
                        error="Dieses Formular nimmt von Ihnen keine Antwort mehr an.")

    async with app.state.engine.connect() as conn:
        form = await _form(conn, form_id, user)
        state = await _fill_state(conn, form, user)
        if not state["is_recipient"] or form["status"] == "entwurf":
            raise HTTPException(404, "Dieses Formular gibt es nicht.")
        if not state["may_answer"]:
            return closed()
        questions = await forms.questions_of(conn, form_id)
    try:
        # nur die Fragen, die bei diesen Antworten erscheinen (C-276)
        asked = forms.shown(questions, data)
        answers = forms.read_answers(asked, data)
        # Person und Auswahl mit Zuständigen: fragt das Verzeichnis, deshalb vor der Transaktion
        picks = await formpicks.read(app, asked, data, user) if form["approval"] else formpicks.Picks()
    except forms.FormError as exc:
        return redirect(f"{PAGE}/{form_id}", error=str(exc))
    async with app.state.engine.begin() as conn:
        form = await _form(conn, form_id, user)
        if not (await _fill_state(conn, form, user))["may_answer"]:
            return closed()
        try:
            response_id = await forms.store_response(conn, form, user.id, {**answers, **picks.answers})
        except forms.FormError as exc:
            return redirect(f"{PAGE}/{form_id}", error=str(exc))
        if form["approval"]:
            at, kind = await flows.submitted(conn, form, response_id, user, picks.items, picks.people)
            # wozu er dort liegt, sagt die Art des Schritts (B-86); ohne „bei wem“ und ohne Art: Kein Schritt galt
            # für ihn, er ist schon durch
            purpose = {"genehmigung": " zur Genehmigung", "umsetzung": " zur Umsetzung"}.get(kind, "")
            done = (f"Antrag gestellt. Er liegt bei {at}{purpose}." if at else
                    "Antrag gestellt. Bitte ergänzen Sie ihn noch." if kind == "rueckfrage" else
                    "Antrag gestellt. Eine Genehmigung war nicht nötig.")
            return redirect(f"{PAGE}/antrag/{response_id}", ok=done, new_id=response_id)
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


def _filed_state(stand: str) -> str:
    """Die Ansicht der Liste aller Anträge: ein Stand oder „umsetzen“ (Genehmigtes wartet auf die Umsetzung)."""
    return stand if stand in dict(flows.STATES) or stand == flows.WAITING else ""


@router.get(PAGE + "/{form_id}/antraege")
async def filed_page(request: Request, form_id: int, stand: str = "", q: str = "", vor: IntOrZero = 0,
                     user: User = READER, session: Session = Depends(current_session)):
    """Alle Anträge eines Antragsformulars (C-287), neueste zuerst: für den Eigentümer, Administratoren und alle
    unter „Einsicht“. q sucht nach Person und Position, stand=umsetzen zeigt, was auf die Umsetzung wartet (C-297)."""
    state, query = _filed_state(stand), q.strip()[:100]
    async with request.app.state.engine.connect() as conn:
        form, owns = await _insight(conn, form_id, user)
        rows = await flows.filed(conn, form_id, state=state, before=vor, limit=flows.FILED_PAGE + 1, query=query)
        counts = await flows.filed_counts(conn, form_id, query)
    more = ""
    if len(rows) > flows.FILED_PAGE:
        rows = rows[:flows.FILED_PAGE]
        more = f"{PAGE}/{form_id}/antraege?{urlencode({'stand': state, **({'q': query} if query else {}), 'vor': rows[-1]['id']})}"
    return render(request, "form_filed.html", {
        "form": form, "owns": owns, "rows": rows, "counts": counts, "state": state, "more": more, "q": query,
        "filter": urlencode({k: v for k, v in (("stand", state), ("q", query)) if v}),
        "states": flows.STATES, "waiting": flows.WAITING}, session=session, active="requests")


@router.get(PAGE + "/{form_id}/antraege.csv")
async def filed_csv(request: Request, form_id: int, stand: str = "", q: str = "", user: User = READER):
    """Die Anträge eines Formulars als CSV, eine Zeile je Position, mit den Filtern der Seite (C-297)."""
    async with request.app.state.engine.connect() as conn:
        form, _owns = await _insight(conn, form_id, user)
        content = await flows.export_csv(conn, form_id, await forms.questions_of(conn, form_id),
                                         state=_filed_state(stand), query=q.strip()[:100])
    name = quote(form["title"].replace("/", "-")[:80] + " – Anträge.csv")
    return Response(content, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}"})


@router.get(PAGE + "/{form_id}/auswertung")
async def report_page(request: Request, form_id: int, jahr: IntOrZero = 0, user: User = READER,
                      session: Session = Depends(current_session)):
    """Auswertung der Anträge eines Jahres (C-280), wenn das Formular sie führt: Kennzahlen, Diagramme, Tabelle;
    „Drucken / PDF“ macht daraus den Jahresbericht. Für den Eigentümer, Administratoren und alle unter „Einsicht“."""
    async with request.app.state.engine.connect() as conn:
        form, owns = await _insight(conn, form_id, user)
        if not form["report"]:
            raise HTTPException(404, "Diese Seite gibt es nicht.")
        years = await flowreport.years(conn, form_id, date.today())
        year = jahr if jahr in years else years[0]
        report = await flowreport.report(conn, form_id, year)
    return render(request, "form_report.html", {
        "form": form, "owns": owns, "r": report, "years": years, "year": year, "printed": datetime.now().astimezone(),
        "keeps": dict(flows.KEEP_MONTHS).get(form["keep_months"], "") if form["keep_months"] else ""},
        session=session, active="requests", fresh=True)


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
