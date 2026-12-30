"""Formulare: Umfragen und Anträge an Benutzer, Abteilungen, Standorte oder Gruppen.

Ein Formular ist entweder eine Umfrage (Reiter „Umfragen“) oder ein Antragsformular mit einem Ablauf aus
Genehmigung und Umsetzung (Reiter „Anträge“, app/flows.py); was es ist, steht mit dem Anlegen fest. Beide entstehen
im selben Baukasten.

Ein Formular entsteht als Entwurf, wird gesendet (läuft) und endet von Hand oder mit der Frist. Fragen lassen sich
nur im Entwurf ändern. Empfänger bekommen eine Mitteilung (und damit eine E-Mail, wenn der Versand eingerichtet
ist), auf Wunsch eine Erinnerung vor der Frist. Bei anonymen Formularen steht an der Antwort kein Benutzer; wer
geantwortet hat, steht getrennt davon, und Ergebnisse gibt es erst ab ANONYMOUS_MIN Antworten.
"""

import csv
import hashlib
import io
import json
from collections import Counter
from datetime import date, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import audience, catalogs, charts, conditions, csvsafe
from app.digits import is_number
from app.notify import add_notification

KINDS = (("auswahl", "Auswahl (einfach)"), ("mehrfach", "Auswahl (mehrfach)"), ("text", "Text"),
         ("bewertung", "Bewertung 1–5"), ("janein", "Ja / Nein"), ("datum", "Datum"), ("abschnitt", "Abschnitt"),
         ("kenntnis", "Kenntnisnahme"), ("person", "Person"), ("eintraege", "Auswahl mit Zuständigen"))
# Nur in Antragsformularen (C-260): eine Person aus einem Verzeichnis, und eine Auswahl, in der jeder Eintrag eine
# zuständige Person hat. Ihre Antworten liest app/formpicks.py; im Antrag steht der Name bzw. die Liste der Einträge.
PICK_KINDS = ("person", "eintraege")
# Eine Frage kann davon abhängen, wie Fragen davor beantwortet sind (C-276, C-277): Sie erscheint nur dann. An der
# Frage steht config.show = {match, conditions: [{on: Stelle der anderen Frage im Formular, op, value}]}.
# Vergleichen lassen sich die Antworten auf Fragen dieser Arten (auch die Schritte eines Ablaufs fragen danach,
# app/flows.py); je Art diese Vergleiche:
COMPARABLE = ("auswahl", "mehrfach", "janein", "bewertung", "text", "datum")
SHOW_OPS = {"auswahl": ("ist", "nicht"), "mehrfach": ("enthaelt", "nicht"), "janein": ("ja", "nein"),
            "bewertung": ("ab", "unter", "ist"), "text": ("ist", "nicht", "enthaelt"), "datum": ("ab", "unter", "ist"),
            "person": ("ja", "nein")}
SHOW_OP_LABELS = {"ist": "ist", "nicht": "ist nicht", "enthaelt": "enthält", "ab": "ab", "unter": "unter",
                  "ja": "ist Ja", "nein": "ist Nein"}
DATE_OP_LABELS = {"ab": "ab dem", "unter": "vor dem", "ist": "ist am"}  # so heißen die Vergleiche bei einem Datum
# … und bei einer Frage „Person“ mit „Neue Person möglich“ (C-293): Sie lässt sich fragen, ob die Person neu ist
NEW_OP_LABELS = {"ja": "ist eine neue Person", "nein": "ist keine neue Person"}
SHOW_VALUE = 200
# Bedingungen je Frage (C-277), verknüpft mit „alle“ oder „eine“; ein Eintrag kann eine Gruppe aus bis zu so
# vielen Bedingungen sein, mit eigener Verknüpfung (C-284)
SHOW_MAX = 6
# „verzeichnis“ (C-294): Active Directory oder Microsoft 365 – welches, wählt die Person im Antrag
EITHER = "verzeichnis"
# „beide“ (C-299): Active Directory und Microsoft 365 in einem Antrag – die Person einmal gewählt, ihre Konten in
# beiden Verzeichnissen einander zugeordnet (permgroups.everyone), Gruppen aus beiden zur Wahl
BOTH = "beide"
PERSON_SOURCES = (("konten", "Benutzerkonten"), ("ad", "Active Directory"), ("m365", "Microsoft 365"),
                  (EITHER, "Active Directory oder Microsoft 365"), (BOTH, "Active Directory und Microsoft 365"))
ITEM_SOURCES = (("liste", "Eigene Liste"), ("ad", "Gruppen: Active Directory"), ("m365", "Gruppen: Microsoft 365"),
                (EITHER, "Gruppen: Active Directory oder Microsoft 365"),
                (BOTH, "Gruppen: Active Directory und Microsoft 365"))
BODY_MAX = 8000  # Text einer Kenntnisnahme
KIND_LABELS = dict(KINDS)
STATUS_LABELS = {"entwurf": "Entwurf", "laeuft": "Läuft", "beendet": "Beendet"}
ANONYMOUS_MIN = 5
# So viele Anträge nimmt ein Formular von einer Person an einem Tag an. Jeder Antrag benachrichtigt die Genehmigenden
# (auch per E-Mail); ohne Grenze füllt ein einzelnes Konto deren Postfach und die Liste der Anträge (B-75).
REQUESTS_PER_DAY = 20
# SQL auf forms f: Das Formular läuft (gesendet, keine Vorlage, Frist nicht vorbei)
RUNNING = "f.status = 'laeuft' AND NOT f.is_template AND (f.deadline IS NULL OR f.deadline >= current_date)"
OTHER = "Sonstiges"
PAGE, SURVEYS, REQUESTS = "/formulare", "/umfragen", "/antraege"
BAR_KINDS = ("auswahl", "mehrfach", "janein", "bewertung")
LONG_KINDS = ("abschnitt", "text", "kenntnis", "person", "eintraege")  # brauchen auf der Seite die ganze Breite
OPTIONS = {False: 30, True: 200}  # so viele Optionen fasst eine Auswahl; True: Auswahl mit Zuständigen
COURSE_DAYS = 180  # so viele Tage zeigt der Verlauf des Rücklaufs höchstens
QUICK_KINDS = ("auswahl", "mehrfach", "janein")  # was sich auf der Startseite mit einem Klick beantworten lässt
# Wer ein Formular (Alias f) kennt: Administratoren, wer es angelegt hat, und seine Empfänger. Die Parameter liefert
# visible_for(); so nennen auch andere Seiten (Verknüpfungen der Bereiche) nur Formulare, die die Person sieht.
VISIBLE = ("(:form_admin OR f.owner_id = :form_user OR EXISTS (SELECT 1 FROM form_recipients fr, "
           f"({audience.PROFILES}) fp WHERE fr.form_id = f.id AND fp.id = :form_user AND {audience.matches('fr', 'fp')}))")


def visible_for(user) -> dict:
    return {"form_admin": user.has("admin"), "form_user": user.id}


def home(form) -> str:
    """Der Reiter, zu dem das Formular gehört."""
    return REQUESTS if form["approval"] else SURVEYS


NEW = {False: "Neue Umfrage", True: "Neues Antragsformular"}


class FormError(ValueError):
    """Ungültige Eingabe, mit einer Meldung für die Oberfläche."""


# --- Fragen -------------------------------------------------------------------------------------------

def _owner(value) -> int | None:
    return int(value) if is_number(str(value)) and int(value) > 0 else None


def comparable(q: dict) -> bool:
    """Nach der Antwort auf diese Frage lässt sich fragen (Bedingung an einer Frage oder an einem Schritt): die Arten
    COMPARABLE und eine Frage „Person“, die auch eine neue Person nennen kann – ob sie neu ist (C-293)."""
    return q["kind"] in COMPARABLE or (q["kind"] == "person" and bool((q.get("config") or {}).get("allow_new")))


def clean_questions(raw: str, *, approval: bool = False) -> list[dict]:
    """Fragen aus dem Baukasten (JSON) prüfen. approval: ein Antragsformular, nur dort gibt es PICK_KINDS."""
    try:
        items = json.loads(raw or "[]")
    except ValueError:
        raise FormError("Die Fragen sind nicht lesbar.") from None
    if not isinstance(items, list) or len(items) > 100:
        raise FormError("Ein Formular hat höchstens 100 Fragen.")
    questions = []
    for item in items:
        if not isinstance(item, dict) or item.get("kind") not in KIND_LABELS:
            raise FormError("Die Fragen sind nicht lesbar.")
        label = " ".join(str(item.get("label", "")).split())[:300]
        if not label:
            raise FormError("Jede Frage braucht einen Text.")
        kind = item["kind"]
        if kind in PICK_KINDS and not approval:
            raise FormError(f"„{label}“: Diese Frageart gibt es nur in Antragsformularen.")
        options, config = [], {}
        raw_options = item.get("options") if isinstance(item.get("options"), list) else []
        cleaned = [" ".join(str(o).split())[:120] for o in raw_options[:OPTIONS[kind == "eintraege"]]]
        if kind == "person":
            source = item.get("source") if item.get("source") in dict(PERSON_SOURCES) else "konten"
            # informed (C-292): Die Person sieht den Antrag und erfährt das Ergebnis
            config = {"source": source, "allow_new": bool(item.get("allow_new")), "informed": bool(item.get("informed"))}
        elif kind == "eintraege" and item.get("source") in ("ad", "m365", EITHER, BOTH):
            config = {"source": item["source"], "like": bool(item.get("like"))}
            # welches Verzeichnis, wählt die Person an der Frage „Person“ davor (C-294)
            if item["source"] == EITHER and not any(q["kind"] == "person" and q["config"].get("source") == EITHER
                                                    for q in questions):
                raise FormError(f"„{label}“: Diese Datengrundlage braucht davor eine Frage „Person“ mit "
                                "„Active Directory oder Microsoft 365“.")
        elif kind == "eintraege" and catalogs.from_builder(item.get("source")):
            # ein Katalog (C-266): Die Einträge stehen dort, nicht an der Frage
            config = {"source": catalogs.SOURCE, "catalog_id": catalogs.from_builder(item["source"])}
        elif kind == "eintraege":
            # je Eintrag das Konto, das über ihn entscheidet (owners, in der Reihenfolge der Einträge)
            owners = item.get("owners") if isinstance(item.get("owners"), list) else []
            pairs = dict(reversed([(o, _owner(owners[i]) if i < len(owners) else None)
                                   for i, o in enumerate(cleaned) if o]))
            options = [o for o in dict.fromkeys(cleaned) if o]
            config = {"source": "liste", "owners": {o: pairs[o] for o in options if pairs[o]}}
        if kind in ("auswahl", "mehrfach"):
            options = list(dict.fromkeys(o for o in cleaned if o))
        if kind in ("auswahl", "mehrfach") or config.get("source") == "liste":
            if not options:
                raise FormError(f"„{label}“ braucht mindestens eine Option.")
        body = str(item.get("body", "")).replace("\r\n", "\n").strip()[:BODY_MAX] if kind == "kenntnis" else ""
        if kind == "kenntnis" and not body:
            raise FormError(f"„{label}“ braucht den Text, der zur Kenntnis zu nehmen ist.")
        if isinstance(item.get("show"), dict):
            config = {**config, "show": _show(item["show"], label, questions)}
        questions.append({"kind": kind, "label": label, "options": options, "body": body, "config": config,
                          # eine Kenntnisnahme ist immer Pflicht: Ohne sie geht das Formular nicht ab
                          "required": kind == "kenntnis" or (bool(item.get("required")) and kind != "abschnitt"),
                          "other": bool(item.get("other")) and kind in ("auswahl", "mehrfach")})
    return questions


def _show(raw: dict, label: str, before: list[dict]) -> dict:
    """Die Bedingungen, unter denen eine Frage erscheint, prüfen. before: die Fragen, die davor stehen."""
    listed = raw.get("conditions") if isinstance(raw.get("conditions"), list) else [raw]
    if not listed:
        raise FormError(f"„{label}“: Bitte die Bedingung fürs Anzeigen angeben.")
    if len(listed) > SHOW_MAX:
        raise FormError(f"„{label}“: Fürs Anzeigen gibt es höchstens {SHOW_MAX} Bedingungen.")
    found = []
    for entry in listed:
        entry = entry if isinstance(entry, dict) else {}
        if isinstance(entry.get("conditions"), list):  # eine Gruppe: „… und (B oder C)“
            if not 1 <= len(entry["conditions"]) <= SHOW_MAX:
                raise FormError(f"„{label}“: Eine Gruppe hat eine bis {SHOW_MAX} Bedingungen.")
            found.append({"match": "eine" if entry.get("match") == "eine" else "alle",
                          "conditions": [_show_one(c if isinstance(c, dict) else {}, label, before)
                                         for c in entry["conditions"]]})
        else:
            found.append(_show_one(entry, label, before))
    return {"match": "eine" if raw.get("match") == "eine" else "alle", "conditions": found}


def _show_one(raw: dict, label: str, before: list[dict]) -> dict:
    place = raw.get("on")
    if not isinstance(place, int) or isinstance(place, bool) or not 1 <= place <= len(before) \
            or not comparable(before[place - 1]):
        raise FormError(f"„{label}“: Die Bedingung fürs Anzeigen braucht eine Frage, die davor steht.")
    asked, op = before[place - 1], raw.get("op")
    value = " ".join(str(raw.get("value", "")).split())[:SHOW_VALUE]
    if op not in SHOW_OPS[asked["kind"]] or (not value and asked["kind"] not in ("janein", "person")):
        raise FormError(f"„{label}“: Bitte die Bedingung fürs Anzeigen angeben.")
    if asked["kind"] in ("janein", "person"):
        value = ""
    elif asked["kind"] == "bewertung":
        if value not in ("1", "2", "3", "4", "5"):
            raise FormError(f"„{label}“: Bitte die Bedingung fürs Anzeigen angeben.")
    elif asked["kind"] == "datum":
        if conditions.day(value) is None:
            raise FormError(f"„{label}“: Die Bedingung fürs Anzeigen braucht ein Datum.")
        value = conditions.day(value).isoformat()
    elif asked["kind"] != "text":
        # so, wie die Option heißt: Der Vergleich beim Ausfüllen achtet nicht auf Groß und Klein
        value = next((o for o in asked["options"] if conditions.same(o, value, numeric=False)), "")
        if not value:
            raise FormError(f"„{label}“: Die Bedingung fürs Anzeigen nennt eine Option, die „{asked['label']}“ nicht hat.")
    return {"on": place, "op": op, "value": value}


def show_of(q: dict) -> dict | None:
    """Wann die Frage erscheint: {match, conditions}; None: immer."""
    show = (q.get("config") or {}).get("show")
    if not show:
        return None
    # 0.162.0 kannte eine einzige Bedingung und schrieb sie ohne Liste
    return show if "conditions" in show else {"match": "alle", "conditions": [show]}


def show_rules(questions: list[dict]) -> dict[int, dict]:
    """Je Frage mit Bedingungen, was die Seite zum Ausfüllen braucht: match und je Bedingung (rules) das Feld der
    anderen Frage (q), ihre Art und ihr Text, Vergleich und Wert (say: wie er dasteht). Eine Gruppe steht als
    {match, rules} in der Liste."""
    found = {}
    for place, q in enumerate(questions, 1):
        rules = []
        for entry in (show_of(q) or {}).get("conditions", ()):
            if "conditions" in entry:
                inner = [r for c in entry["conditions"] if (r := _rule(questions, place, c))]
                if inner:
                    rules.append({"match": entry["match"], "rules": inner})
            elif rule := _rule(questions, place, entry):
                rules.append(rule)
        if rules:
            found[q["id"]] = {"match": show_of(q)["match"], "rules": rules}
    return found


def _rule(questions: list[dict], place: int, c: dict) -> dict | None:
    """Eine Bedingung für die Seite zum Ausfüllen; None: Sie nennt keine Frage, die davor steht."""
    if not 1 <= c["on"] < place:
        return None
    asked = questions[c["on"] - 1]
    said = ("enthält nicht" if (asked["kind"], c["op"]) == ("mehrfach", "nicht")
            else DATE_OP_LABELS[c["op"]] if asked["kind"] == "datum"
            else NEW_OP_LABELS[c["op"]] if asked["kind"] == "person" else SHOW_OP_LABELS[c["op"]])
    return {"q": f"q{asked['id']}", "kind": asked["kind"], "label": asked["label"], "op": c["op"],
            "value": c["value"], "text": said,
            "say": catalogs.date_text(c["value"]) if asked["kind"] == "datum" else c["value"]}


def shown(questions: list[dict], form) -> list[dict]:
    """Die Fragen, die bei diesen Eingaben erscheinen. Eine Frage, deren Bedingungen nicht zutreffen (alle oder
    eine davon, je nach Verknüpfung), zählt nicht: Sie ist keine Pflicht, und was für sie mitkommt, bleibt liegen.
    Eine Bedingung auf eine Frage, die selbst nicht erscheint, trifft nicht zu."""
    rules, hidden, found = show_rules(questions), set(), []
    by_name = {f"q{q['id']}": q for q in questions}
    def holds(r: dict) -> bool:
        return r["q"] not in hidden and conditions.met(_plain(by_name[r["q"]], form), r["op"], r["value"],
                                                       numeric=False)

    for q in questions:
        if rule := rules.get(q["id"]):
            listed = [{"match": r["match"], "conditions": r["rules"]} if "rules" in r else r for r in rule["rules"]]
            if not conditions.together(listed, rule["match"], holds):
                hidden.add(f"q{q['id']}")
                continue
        found.append(q)
    return found


def for_builder(questions: list[dict]) -> list[dict]:
    """Fragen, wie der Baukasten sie liest: die Einstellungen aus config stehen flach an der Frage."""
    found = []
    for q in questions:
        config = q.get("config") or {}
        owners = config.get("owners") or {}
        found.append({**{k: q[k] for k in ("kind", "label", "required", "other", "options", "body")},
                      "source": f"{catalogs.PREFIX}{config.get('catalog_id')}" if config.get("source") == catalogs.SOURCE
                      else config.get("source", ""), "allow_new": bool(config.get("allow_new")),
                      "informed": bool(config.get("informed")), "like": bool(config.get("like")), "owners": [str(owners.get(o) or "") for o in q["options"]],
                      "show": show_of(q)})
    return found


async def questions_of(conn: AsyncConnection, form_id: int) -> list[dict]:
    rows = (await conn.execute(text(
        "SELECT id, kind, label, required, other, options, body, config FROM form_questions WHERE form_id = :f "
        "ORDER BY position, id"),
        {"f": form_id})).mappings().all()
    return [dict(r) for r in rows]


async def replace_questions(conn: AsyncConnection, form_id: int, questions: list[dict]) -> None:
    await conn.execute(text("DELETE FROM form_questions WHERE form_id = :f"), {"f": form_id})
    for position, q in enumerate(questions, 1):
        await conn.execute(text(
            "INSERT INTO form_questions (form_id, position, kind, label, required, other, options, body, config) "
            "VALUES (:f, :p, :k, :l, :r, :o, cast(:opt AS jsonb), :b, cast(:c AS jsonb))"),
            {"f": form_id, "p": position, "k": q["kind"], "l": q["label"], "r": q["required"], "o": q["other"],
             "opt": json.dumps(q["options"]), "b": q.get("body", ""), "c": json.dumps(q.get("config") or {})})


async def copy_form(conn: AsyncConnection, form_id: int, owner_id: int, *, template: bool) -> int:
    """Formular samt Fragen kopieren: als Vorlage ablegen oder aus einer Vorlage ein neues beginnen."""
    new_id = (await conn.execute(text(
        "INSERT INTO forms (title, description, anonymous, approval, show_results, keep_months, report, audited, "
        "is_template, owner_id) SELECT title, description, anonymous, approval, show_results, keep_months, report, "
        "audited, :t, :o "
        "FROM forms WHERE id = :f RETURNING id"),
        {"f": form_id, "t": template, "o": owner_id})).scalar_one()
    await conn.execute(text(
        "INSERT INTO form_questions (form_id, position, kind, label, required, other, options, body, config) "
        "SELECT :n, position, kind, label, required, other, options, body, config FROM form_questions "
        "WHERE form_id = :f ORDER BY position, id"), {"n": new_id, "f": form_id})
    # der Ablauf: Schritte mit ihren Einstellungen, wer zuständig ist und wer je Gesellschaft eingetragen ist
    columns = ("position, kind, title, hint, need, button_ok, button_no, note_required, remind_days, due_days, "
               "due_action, applies, match, conditions, stages, can_withdraw")
    await conn.execute(text(f"INSERT INTO form_steps (form_id, {columns}) SELECT :n, {columns} FROM form_steps "
                            "WHERE form_id = :f"), {"n": new_id, "f": form_id})
    await conn.execute(text(
        "INSERT INTO form_step_parties (step_id, position, role, who, who_value) "
        "SELECT t.id, p.position, p.role, p.who, p.who_value FROM form_step_parties p "
        "JOIN form_steps s ON s.id = p.step_id AND s.form_id = :f "
        "JOIN form_steps t ON t.form_id = :n AND t.position = s.position ORDER BY p.id"), {"n": new_id, "f": form_id})
    await conn.execute(text(
        "INSERT INTO form_approvers (form_id, party_id, company_id, user_id) SELECT :n, q.id, a.company_id, a.user_id "
        "FROM form_approvers a JOIN form_step_parties p ON p.id = a.party_id JOIN form_steps s ON s.id = p.step_id "
        "JOIN form_steps t ON t.form_id = :n AND t.position = s.position "
        "JOIN form_step_parties q ON q.step_id = t.id AND q.role = p.role AND q.position = p.position "
        "WHERE a.form_id = :f"), {"n": new_id, "f": form_id})
    return new_id


# --- Empfänger ----------------------------------------------------------------------------------------

async def recipient_ids(conn: AsyncConnection, form_id: int) -> list[int]:
    return list((await conn.execute(text(
        f"SELECT prof.id FROM ({audience.PROFILES}) prof WHERE prof.human AND EXISTS (SELECT 1 FROM form_recipients r "
        f"WHERE r.form_id = :f AND {audience.matches()})"), {"f": form_id})).scalars())


async def open_for(conn: AsyncConnection, user_id: int) -> list:
    """Laufende Formulare, die diese Person noch nicht beantwortet hat, nach Frist."""
    return (await conn.execute(text(
        f"SELECT f.id, f.title, f.deadline, f.anonymous, f.show_results FROM forms f, ({audience.PROFILES}) prof "
        f"WHERE prof.id = :u AND {RUNNING} AND NOT f.approval "
        f"AND EXISTS (SELECT 1 FROM form_recipients r WHERE r.form_id = f.id AND {audience.matches()}) "
        "AND NOT EXISTS (SELECT 1 FROM form_done d WHERE d.form_id = f.id AND d.user_id = :u) "
        "ORDER BY f.deadline NULLS LAST, f.id"), {"u": user_id})).mappings().all()


async def shared_result(conn: AsyncConnection, form) -> dict:
    """Was Teilnehmende vom Ergebnis sehen, wenn die Umfrage es zeigt: je Auswahlfrage die Balken – keine Texte,
    keine Daten, nichts aus „Sonstiges“, keine Namen. Anonyme Umfragen erst ab ANONYMOUS_MIN Antworten."""
    responses = await responses_of(conn, form["id"])
    hidden = form["anonymous"] and len(responses) < ANONYMOUS_MIN
    shown = [] if hidden else released(form, responses)  # anonym und läuft noch: nur volle Fünferschübe (B-74)
    summary = [{**s, "texts": []} for s in summarize(await questions_of(conn, form["id"]), shown)
               if s["kind"] in BAR_KINDS] if shown else []
    return {"hidden": hidden, "count": len(responses), "summary": summary}


async def quick_for(conn: AsyncConnection, user_id: int) -> dict | None:
    """Für die Startseite: die neueste laufende Umfrage an diese Person, die aus einer einzigen Auswahlfrage besteht.
    Unbeantwortet steht sie zum Abstimmen da; beantwortet mit ihrem Ergebnis, wenn die Umfrage es zeigt."""
    rows = (await conn.execute(text(
        "SELECT * FROM (SELECT f.id, f.title, f.deadline, f.anonymous, f.show_results, "
        "EXISTS (SELECT 1 FROM form_done d WHERE d.form_id = f.id AND d.user_id = :u) AS done "
        f"FROM forms f, ({audience.PROFILES}) prof WHERE prof.id = :u AND {RUNNING} AND NOT f.approval "
        f"AND EXISTS (SELECT 1 FROM form_recipients r WHERE r.form_id = f.id AND {audience.matches()}) "
        "AND (SELECT count(*) FROM form_questions q WHERE q.form_id = f.id AND q.kind <> 'abschnitt') = 1) one "
        "WHERE one.show_results OR NOT one.done ORDER BY one.id DESC LIMIT 10"), {"u": user_id})).mappings().all()
    for row in rows:
        question = next(q for q in await questions_of(conn, row["id"]) if q["kind"] != "abschnitt")
        if question["kind"] not in QUICK_KINDS or question["other"]:
            continue
        return {**row, "question": question, "result": await shared_result(conn, row) if row["done"] else None}
    return None


async def applications_for(conn: AsyncConnection, user_id: int) -> list:
    """Laufende Anträge (Formulare mit Genehmigung), die diese Person stellen kann; beliebig oft."""
    return (await conn.execute(text(
        f"SELECT f.id, f.title FROM forms f, ({audience.PROFILES}) prof "
        f"WHERE prof.id = :u AND {RUNNING} AND f.approval "
        f"AND EXISTS (SELECT 1 FROM form_recipients r WHERE r.form_id = f.id AND {audience.matches()}) "
        "ORDER BY lower(f.title)"), {"u": user_id})).mappings().all()


async def notify_recipients(conn: AsyncConnection, form, *, reminder: bool) -> int:
    """Mitteilung an alle Empfänger, die noch nicht geantwortet haben. Liefert die Anzahl."""
    done = set((await conn.execute(text("SELECT user_id FROM form_done WHERE form_id = :f"),
                                   {"f": form["id"]})).scalars())
    until = f" Bitte bis {form['deadline']:%d.%m.%Y} ausfüllen." if form["deadline"] else ""
    targets = [u for u in await recipient_ids(conn, form["id"]) if u not in done]
    for user_id in targets:
        await add_notification(conn, user_id, "form_reminder" if reminder else "form_new",
                               ("Erinnerung: " if reminder else f"{NEW[bool(form['approval'])]}: ") + form["title"],
                               (form["description"][:300] + until).strip(), f"/formulare/{form['id']}",
                               data={"formular": form["title"], "beschreibung": form["description"][:300],
                                     "frist": f"{form['deadline']:%d.%m.%Y}" if form["deadline"] else ""})
    return len(targets)


async def send_due_reminders(conn: AsyncConnection, today: date) -> int:
    """Für die Hintergrundschleife: abgelaufene Formulare beenden, fällige Erinnerungen verschicken."""
    await conn.execute(text("UPDATE forms SET status = 'beendet' WHERE status = 'laeuft' AND deadline < :t"),
                       {"t": today})
    due = (await conn.execute(text(
        "SELECT id, title, description, deadline FROM forms WHERE status = 'laeuft' AND NOT reminded AND NOT approval "
        "AND remind_days > 0 AND deadline IS NOT NULL AND deadline - remind_days <= :t"), {"t": today})).mappings().all()
    sent = 0
    for form in due:
        sent += await notify_recipients(conn, form, reminder=True)
        await conn.execute(text("UPDATE forms SET reminded = true WHERE id = :f"), {"f": form["id"]})
    return sent


# --- Antworten ----------------------------------------------------------------------------------------

def _plain(q: dict, form) -> object:
    """Die Antwort auf eine Frage, nach der sich fragen lässt (comparable), wie sie im Formular steht; None: nicht
    beantwortet. Eine Frage „Person“: ja, wenn sie eine neue Person nennt, sonst nein."""
    name = f"q{q['id']}"
    if q["kind"] == "person":  # ob die Person neu ist (C-293)
        return "ja" if (q.get("config") or {}).get("allow_new") and str(form.get(f"{name}_neu", "")) == "1" else "nein"
    other = " ".join(str(form.get(f"{name}_sonstiges", "")).split())[:300]
    if q["kind"] == "mehrfach":
        picked = [str(v) for v in form.getlist(name)]
        chosen = [o for o in q["options"] if o in picked]
        if q["other"] and OTHER in picked and other:
            chosen.append(f"{OTHER}: {other}")
        return chosen or None
    raw = str(form.get(name, ""))
    if q["kind"] == "auswahl":
        if raw in q["options"]:
            return raw
        return f"{OTHER}: {other}" if q["other"] and raw == OTHER and other else None
    if q["kind"] == "bewertung":
        return int(raw) if raw in ("1", "2", "3", "4", "5") else None
    if q["kind"] == "janein":
        return raw if raw in ("ja", "nein") else None
    if q["kind"] == "datum":
        found = conditions.day(raw)
        return found.isoformat() if found else None
    return raw.strip()[:4000] or None


def read_answers(questions: list[dict], form) -> dict[int, object]:
    """Antworten aus dem abgesendeten Formular lesen und prüfen. Schlüssel: Nummer der Frage."""
    answers: dict[int, object] = {}
    for q in questions:
        if q["kind"] == "abschnitt" or q["kind"] in PICK_KINDS:
            continue
        name = f"q{q['id']}"
        value: object = None
        if q["kind"] == "datum":
            raw = str(form.get(name, ""))
            try:
                value = date.fromisoformat(raw).isoformat() if raw else None
            except ValueError:
                raise FormError(f"„{q['label']}“: kein gültiges Datum.") from None
        elif q["kind"] in COMPARABLE:
            value = _plain(q, form)
        elif q["kind"] == "kenntnis":
            if str(form.get(name, "")) != "ja":
                raise FormError(f"Bitte bestätigen: „{q['label']}“.")
            value = "ja"
        if value is None:
            if q["required"]:
                raise FormError(f"Bitte beantworten: „{q['label']}“.")
            continue
        answers[q["id"]] = value
    return answers


async def store_response(conn: AsyncConnection, form, user_id: int, answers: dict[int, object]) -> int:
    """Antwort speichern; liefert ihre Nummer. Ein Antrag (Formular mit Genehmigung) lässt sich beliebig oft
    stellen, alles andere beantwortet jede Person einmal."""
    first = (await conn.execute(text("INSERT INTO form_done (form_id, user_id) VALUES (:f, :u) ON CONFLICT DO NOTHING"),
                                {"f": form["id"], "u": user_id})).rowcount
    if not first and not form["approval"]:
        # zwei Abgaben zur selben Zeit: Die zweite wartet an dieser Zeile auf die erste und zählt dann nicht mehr.
        # Die Prüfung der Seite davor sieht die erste noch nicht (B-52)
        raise FormError("Dieses Formular haben Sie schon beantwortet.")
    if form["approval"] and (await conn.execute(text(
            "SELECT count(*) FROM form_responses WHERE form_id = :f AND user_id = :u "
            "AND created_at > now() - interval '1 day'"), {"f": form["id"], "u": user_id})).scalar_one() >= REQUESTS_PER_DAY:
        raise FormError("Mit diesem Formular haben Sie heute schon sehr viele Anträge gestellt. Bitte versuchen Sie es morgen wieder.")
    response_id = (await conn.execute(text(
        "INSERT INTO form_responses (form_id, user_id, created_at) VALUES (:f, :u, "
        "CASE WHEN :anon THEN date_trunc('day', now()) ELSE now() END) RETURNING id"),
        {"f": form["id"], "u": None if form["anonymous"] else user_id, "anon": form["anonymous"]})).scalar_one()
    for question_id, value in answers.items():
        await conn.execute(text("INSERT INTO form_answers (response_id, question_id, value) "
                                "VALUES (:r, :q, cast(:v AS jsonb))"),
                           {"r": response_id, "q": question_id, "v": json.dumps(value)})
    return response_id


def released(form, responses: list[dict]) -> list[dict]:
    """Die Antworten, die die Auswertung einzeln zeigt (Seite, CSV, Schnittstelle).

    Bei einer anonymen Umfrage soll niemand eine Antwort einer Person zuordnen können (B-74). Wer die laufende
    Auswertung immer wieder aufrief, sah jede neue Antwort für sich dazukommen – mit allen ihren Angaben und dem
    Zeitpunkt, zu dem sie kam – und las an der Reihenfolge ab, wer zuerst geantwortet hatte. Deshalb: solange die
    Umfrage läuft, nur in vollen Schüben von ANONYMOUS_MIN (5, 10, 15 …), und immer in einer festen Reihenfolge, die
    nichts über den Eingang sagt. Nach dem Schließen alle."""
    if not form["anonymous"]:
        return responses
    shown = responses if form["status"] != "laeuft" else responses[: len(responses) // ANONYMOUS_MIN * ANONYMOUS_MIN]
    return sorted(shown, key=lambda r: hashlib.sha256(f"{form['id']}:{r['id']}".encode()).hexdigest())


async def responses_of(conn: AsyncConnection, form_id: int) -> list[dict]:
    rows = (await conn.execute(text(
        "SELECT r.id, r.created_at, u.display_name AS name, r.approval, "
        "coalesce(jsonb_object_agg(a.question_id::text, a.value) FILTER (WHERE a.question_id IS NOT NULL), '{}') "
        "AS answers FROM form_responses r LEFT JOIN users u ON u.id = r.user_id "
        "LEFT JOIN form_answers a ON a.response_id = r.id WHERE r.form_id = :f "
        "GROUP BY r.id, u.display_name ORDER BY r.id"), {"f": form_id})).mappings().all()
    return [dict(r) for r in rows]


def _is_other(value: str) -> bool:
    return value.startswith(f"{OTHER}: ")


def card_widths(items: list) -> list[str]:
    """Je Frage, wie breit ihre Karte auf breiten Fenstern ist (die Vorlage macht daraus die Spalten).

    Kurze Fragen stehen zu zweit nebeneinander. Damit keine allein in ihrer Zeile bleibt, stehen bei einer
    ungeraden Zahl hintereinander die letzten drei zu dritt („drittel“, die letzte „drittel-ende“: wo der Platz
    für drei nicht reicht, nimmt sie die ganze Zeile). Abschnitt, Text, Kenntnisnahme und eine kurze Frage ohne
    Nachbarin gehen über die ganze Breite.
    """
    widths: list[str] = []
    run = 0

    def close() -> None:
        if run == 1:
            widths[-1] = "ganz"
        elif run % 2:
            widths[-3:] = ["drittel", "drittel", "drittel-ende"]

    for item in items:
        if item["kind"] in LONG_KINDS:
            close()
            run = 0
            widths.append("ganz")
        else:
            run += 1
            widths.append("halb")
    close()
    return widths


def summarize(questions: list[dict], responses: list[dict]) -> list[dict]:
    """Je Frage die Auswertung: Balken für Auswahl, Bewertung und Ja/Nein, sonst die Texte."""
    result = []
    number = 0
    for q in questions:
        if q["kind"] == "abschnitt":
            result.append({"kind": "abschnitt", "label": q["label"]})
            continue
        number += 1
        values = [r["answers"][str(q["id"])] for r in responses if str(q["id"]) in r["answers"]]
        entry = {"kind": q["kind"], "label": q["label"], "number": number, "count": len(values), "bars": [],
                 "texts": [], "average": None}
        if q["kind"] in ("auswahl", "mehrfach", "janein", "bewertung"):
            flat = [v for value in values for v in (value if isinstance(value, list) else [value])]
            counts = Counter(OTHER if isinstance(v, str) and _is_other(v) else str(v) for v in flat)
            if q["kind"] == "bewertung":
                keys = ["5", "4", "3", "2", "1"]
                entry["average"] = round(sum(int(v) for v in flat) / len(flat), 1) if flat else None
                # wo der Durchschnitt über den fünf Säulen steht (Mitte der Säule 1 = 10 %, der Säule 5 = 90 %)
                entry["mark"] = round((entry["average"] - 0.5) * 20, 1) if flat else None
            elif q["kind"] == "janein":
                keys = ["ja", "nein"]
            else:
                keys = [*q["options"], *([OTHER] if q["other"] else [])]
            top = max([counts[k] for k in keys] or [0]) or 1
            entry["bars"] = [{"label": {"ja": "Ja", "nein": "Nein"}.get(k, k), "count": counts[k],
                              "width": round(counts[k] / top * 100),
                              "share": round(counts[k] / len(values) * 100) if values else 0} for k in keys]
            entry["texts"] = [v[len(OTHER) + 2:] for v in flat if isinstance(v, str) and _is_other(v)]
        elif q["kind"] == "kenntnis":
            pass  # die Zahl der Bestätigungen steht an der Frage
        elif q["kind"] == "datum":
            entry["texts"] = [f"{v[8:10]}.{v[5:7]}.{v[:4]}" for v in sorted(values)]
        elif q["kind"] == "eintraege":
            entry["texts"] = [", ".join(v) if isinstance(v, list) else str(v) for v in values]
        else:
            entry["texts"] = values
        result.append(entry)
    return result


def course(form, responses: list[dict], total: int, today: date) -> dict | None:
    """Rücklauf über die Tage (C-240): je Tag die neuen Antworten und ihre Summe, als Anteil der Empfänger. Die
    Werte x und y sind Prozent der Zeichenfläche (y von oben), line und area fertige SVG-Pfade. Die Achse reicht bis
    zur Frist, wenn sie noch kommt.

    Nicht für anonyme Umfragen: Dort nennt auch die Tabelle keinen Zeitpunkt, und zusammen mit der Reihenfolge der
    Texte ließe der Tag auf die Person schließen. Nicht für Anträge (jede Person kann mehrere stellen)."""
    if form["anonymous"] or form["approval"] or not responses:
        return None
    per_day = Counter(r["created_at"].astimezone().date() for r in responses)
    first, last = min(per_day), max(per_day)
    start = min(first, form["sent_at"].astimezone().date()) if form["sent_at"] else first
    deadline = form["deadline"]
    running = form["status"] == "laeuft" and (deadline is None or deadline >= today)
    end = max(last, today if running else min(deadline, today) if deadline else last)
    limit = deadline if deadline and deadline > end else end
    start = max(start, limit - timedelta(days=COURSE_DAYS))
    span = (limit - start).days
    if span < 1:
        return None
    top = max(total, len(responses))
    done = sum(count for day, count in per_day.items() if day < start)
    days = []
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        done += per_day[day]
        days.append({"date": f"{day:%d.%m.%Y}", "new": per_day[day], "sum": done, "share": round(done / top * 100),
                     "x": round(offset / span * 100, 2), "y": round(100 - done / top * 100, 2)})
    dots = [(d["x"], d["y"]) for d in days]
    line = f"M{dots[0][0]:.2f},{dots[0][1]:.2f} {charts.curve(dots)}".strip()  # glatt, steigt aber nie über einen Wert
    return {"days": days, "line": line, "area": f"{line} L{dots[-1][0]:.2f},100 L{dots[0][0]:.2f},100 Z",
            "top": top, "start": f"{start:%d.%m.%Y}", "end": f"{limit:%d.%m.%Y}",
            "deadline": {"x": round((deadline - start).days / span * 100, 2), "date": f"{deadline:%d.%m.%Y}"}
            if deadline and start <= deadline <= limit else None}


_cell = csvsafe.cell  # keine Formeln in der Tabellenkalkulation


def export_csv(form, questions: list[dict], responses: list[dict]) -> str:
    """Antworten als CSV für Excel (Semikolon, eine Zeile je Antwort)."""
    asked = [q for q in questions if q["kind"] != "abschnitt"]
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow([*([] if form["anonymous"] else ["Zeitpunkt", "Name"]), *[_cell(q["label"]) for q in asked]])
    for r in responses:
        who = [] if form["anonymous"] else [f"{r['created_at'].astimezone():%d.%m.%Y %H:%M}", _cell(r["name"] or "")]
        writer.writerow([*who, *[_cell(r["answers"].get(str(q["id"]))) for q in asked]])
    return "﻿" + out.getvalue()
