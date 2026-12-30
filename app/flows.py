"""Ablauf eines Antrags (C-259, C-261–C-264, C-269, C-273–C-275, C-282–C-286): Schritte, Positionen, entscheiden, umsetzen, ergänzen, zurückziehen,
erinnern.

Ein Antragsformular hat einen Ablauf aus Schritten in fester Reihenfolge (form_steps):

- **Genehmigung**: Wer zuständig ist (app/approvals.py), genehmigt oder lehnt ab. Der Schritt sagt, ob eine
  Zustimmung genügt oder alle zustimmen müssen, bei denen die Position liegt (need); eine Ablehnung beendet sie.
- **Umsetzung**: Wer zuständig ist, erledigt das Genehmigte und meldet es als umgesetzt; was nicht umgesetzt wird,
  streicht er.
- **Kenntnisnahme**: Wer dort eingetragen ist, erfährt vom Antrag und sieht ihn; der Antrag wartet nicht.
- **Rückfrage**: Der Antrag geht an die antragstellende Person zurück, die ihn mit einem Text ergänzt.

Je Schritt beliebig viele Einträge „Zuständig“ (form_step_parties, role zustaendig), auch gemischt, dazu wer vom
Ergebnis des Schritts erfährt (role info), eigene Beschriftungen der Knöpfe, ein Hinweis für die Zuständigen, die
Pflicht zur Bemerkung beim Ablehnen, Erinnerung und Frist.

Wann ein Schritt gilt (applies, C-269, C-273): immer, nur wenn seine Bedingungen zutreffen (wenn; match: alle oder
eine genügt) oder sonst – wenn der Schritt davor für diese Position nicht galt (eine Kette aus „wenn“ und
folgenden „sonst“; auch „sonst“ kann eigene Bedingungen tragen). Eine Bedingung (conditions: on, op, value) fragt
nach der Summe des Antrags oder nach der Position: Bezeichnung, Rubrik, Einzelpreis, Menge oder einem eigenen Feld
ihres Katalogs (feld:<Nummer>, app/catalogs.py) – oder nach der Antwort auf eine andere Frage des Formulars
(frage:<Stelle der Frage im Formular>, C-274) oder nach der antragstellenden Person: ihrer Abteilung, ihrem
Standort, ihren Gruppen (person:…, C-275; woher sie kommen: app/audience.py), ihrer Funktion, ihren Vorgesetzten,
ihrer Firma (C-283; app/approvals.py, about). Antwort und Person gelten für jede Position des Antrags gleich.
Ein Eintrag der Liste kann eine Gruppe sein ({match, conditions}, C-284): „A und (B oder C)“. Ein Datum (Feld
eines Katalogs, Frage der Art Datum, C-282) vergleicht nach Tagen (app/conditions.py). Kommt eine Position an einen Schritt, der für sie nicht gilt, geht
sie an ihm vorbei zum nächsten; der Verlauf nennt es (entfaellt). Geprüft wird in diesem Augenblick: Für die Summe
zählt, wie sie dann am Antrag steht (sums_of) – was vorher abgelehnt wurde, zählt nicht mehr mit. Was schon am
Schritt liegt, bleibt dort. Eine Rückfrage gilt immer.

Ein Antrag besteht aus Positionen (form_items): den Einträgen, die in einer Frage der Art „Auswahl mit Zuständigen“
gewählt wurden, sonst einer einzigen für den Antrag als Ganzes. Jede Position durchläuft die Schritte für sich: Über
die eine ist schon entschieden und sie wird umgesetzt, während die andere noch wartet. Abgelehnt, gestrichen oder
zurückgezogen endet sie. Der Antrag ist offen, solange eine Position unterwegs ist; danach heißt er umgesetzt (etwas
wurde umgesetzt), genehmigt (etwas kam durch, der Ablauf hat keine Umsetzung) oder abgelehnt.

Bei wem eine Position liegt, steht fest, sobald sie an ihren Schritt kommt (form_item_assignees). Liegt sie bei
niemandem, handelt, wem das Antragsformular gehört (B-79); Administratoren dürfen immer. Den eigenen Antrag
genehmigt niemand selbst – außer über einen Eintrag „Zuständige aus der Auswahl“: Wem der Eintrag gehört, der
entscheidet darüber auch, wenn er ihn selbst beantragt. Begleitgruppen (follows) folgen den Positionen, zu denen sie
gehören.

Rückfrage beim Entscheiden (C-285): Wer an einer Genehmigung entscheidet, kann stattdessen die antragstellende Person
etwas fragen (ask). Die Position bleibt an ihrem Schritt und liegt solange bei ihr (form_items.query…); mit ihrer
Ergänzung (answer) liegt sie wieder bei den Zuständigen, die Frist beginnt neu. Entscheiden lässt sich auch ohne
Antwort.

Frist mit Entscheidung (C-286): Eine Genehmigung kann sagen, was nach Ablauf ihrer Frist von selbst geschieht
(form_steps.due_action: genehmigen, ablehnen; leer: nur melden). Das erledigt die Hintergrundschleife
(decide_overdue), auch wenn Mitteilungen abgeschaltet sind; solange eine Rückfrage offen ist, wartet sie.

Die Anwendung schreibt nicht ins Verzeichnis: Für Gruppen aus dem Active Directory und aus Microsoft 365 nennt die
Umsetzung die Befehle zum Kopieren (commands).
"""

import json
import logging
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import approvals, audience, audit, catalogs, conditions, permgroups, permreq
from app.auth.service import User
from app.config import Settings
from app.digits import is_number
from app.forms import COMPARABLE, FormError
from app.notify import add_notification, muted

log = logging.getLogger("kc.flows")

STEP_KINDS = (("genehmigung", "Genehmigung"), ("umsetzung", "Umsetzung"), ("kenntnisnahme", "Kenntnisnahme"),
              ("rueckfrage", "Rückfrage"))
# wer an einem Schritt zuständig sein kann, der erste ist die Vorgabe; eine Rückfrage geht immer an die
# antragstellende Person
WHO_FOR = {"genehmigung": ("fuehrungskraft", "position", "person", "gruppe", "eintrag"),
           "umsetzung": ("gruppe", "person", "position", "fuehrungskraft"),
           "kenntnisnahme": ("fuehrungskraft", "position", "person", "gruppe", "eintrag"),
           "rueckfrage": ()}
INFO_WHO = ("gruppe", "person", "position", "fuehrungskraft")  # wer vom Ergebnis eines Schritts erfahren kann
CONDITIONAL = ("genehmigung", "umsetzung", "kenntnisnahme")  # diese Schritte können Bedingungen tragen (C-273)
APPLIES = (("immer", "immer"), ("wenn", "wenn"), ("sonst", "sonst"))
MATCHES = (("alle", "alle Bedingungen"), ("eine", "eine der Bedingungen"))
# wonach eine Bedingung fragt (eigene Felder der Kataloge: feld:<Nummer>) und wie sie vergleicht
SUBJECTS = (("summe", "Summe des Antrags"), ("eintrag", "Bezeichnung"), ("rubrik", "Rubrik"), ("preis", "Einzelpreis"),
            ("menge", "Menge"))
OPERATORS = (("ist", "ist"), ("nicht", "ist nicht"), ("enthaelt", "enthält"), ("ab", "ab"), ("unter", "unter"),
             ("ja", "ist Ja"), ("nein", "ist Nein"))
# … und nach der antragstellenden Person (C-275)
PERSON = (("person:abteilung", "Abteilung"), ("person:standort", "Standort"), ("person:gruppe", "Gruppe"),
          ("person:funktion", "Funktion"), ("person:vorgesetzte", "Vorgesetzte"), ("person:firma", "Firma"))
ABOUT = ("funktion", "vorgesetzte", "firma")  # diese Angaben kommen aus dem Organigramm (approvals.about, C-283)
MONEY = ("summe", "preis")  # der Wert ist ein Betrag in Cent
ANSWERS = COMPARABLE  # nach Antworten auf solche Fragen lässt sich fragen
MAX_CONDITIONS = 6
CONDITION_VALUE = 200
NEEDS = (("einer", "Eine Zustimmung genügt"), ("alle", "Alle müssen zustimmen"))
# die üblichen Knöpfe je Schritt: (weiter, ablehnen)
BUTTONS = {"genehmigung": ("Genehmigen", "Ablehnen"), "umsetzung": ("Als umgesetzt melden", ""),
           "rueckfrage": ("Ergänzung senden", ""), "kenntnisnahme": ("", "")}
MAX_STEPS = 8
MAX_PARTIES = 6
STEP_TITLE, BUTTON, HINT, ANSWER = 80, 40, 500, 2000
MAX_STAGES, STAGE_NAME, STAGE_NOTICE = 8, 40, 80  # Zustände je Umsetzung (C-288), Betreff ihrer Mitteilung (C-290)
ITEM_STATES = (("ausstehend", "ausstehend"), ("genehmigt", "genehmigt"), ("abgelehnt", "abgelehnt"),
               ("umgesetzt", "umgesetzt"), ("gestrichen", "gestrichen"), ("zurueckgezogen", "zurückgezogen"))
STATES = (("offen", "offen"), ("genehmigt", "genehmigt"), ("abgelehnt", "abgelehnt"), ("umgesetzt", "umgesetzt"),
          ("zurueckgezogen", "zurückgezogen"))
ACTIONS = {"gestellt": "gestellt", "genehmigt": "genehmigt", "abgelehnt": "abgelehnt", "umgesetzt": "umgesetzt",
           "gestrichen": "gestrichen", "zurueckgezogen": "zurückgezogen", "konto": "Konto zugeordnet",
           "zugestimmt": "zugestimmt", "ergaenzt": "ergänzt", "kenntnis": "zur Kenntnis", "entfaellt": "entfällt",
           "rueckfrage": "Rückfrage gestellt", "zustand": "Zustand", "bereit": "Mitteilung gesendet"}
REMIND_DAYS = (0, 1, 2, 3, 7, 14)
# Aufbewahrung (C-279): abgeschlossene Anträge eines Formulars nach so vielen Monaten löschen (forms.keep_months)
KEEP_MONTHS = ((0, "nie"), (3, "nach 3 Monaten"), (6, "nach 6 Monaten"), (12, "nach 1 Jahr"), (24, "nach 2 Jahren"),
               (36, "nach 3 Jahren"), (60, "nach 5 Jahren"), (120, "nach 10 Jahren"))
DUE_DAYS = (0, 1, 2, 3, 5, 7, 14, 30)
# was nach Ablauf der Frist einer Genehmigung von selbst geschieht (C-286)
DUE_ACTIONS = (("", "nur melden"), ("genehmigen", "genehmigen"), ("ablehnen", "ablehnen"))  # kurz: schmales Feld
# wer Einsicht in alle Anträge eines Formulars bekommen kann (C-287): wie „Senden an“, ohne „alle“
VIEWER_KINDS = tuple(kind for kind in audience.KINDS if kind[0] != "alle")
VIEWER_MAX = 20
FILED_PAGE = 50  # Anträge je Seite in der Liste eines Formulars
AUTO, AUTO_BY = "Frist abgelaufen", "automatisch"  # Bemerkung und „wer“ an einer solchen Entscheidung
# Arten der Mitteilungen (app/mailtemplates.py): etwas zu tun, das Ergebnis, zur Kenntnis
NEW, DECIDED, KNOWN = "antrag_neu", "antrag_entschieden", "antrag_kenntnis"
READY = "antrag_bereit"  # Mitteilung zu einem Zustand, auf Knopfdruck (C-288, C-290)
_STEP_COLUMNS = ("kind, title, hint, need, button_ok, button_no, note_required, remind_days, due_days, due_action, "
                 "applies, match")


def link(response_id: int) -> str:
    return f"/formulare/antrag/{response_id}"


# --- Schritte im Baukasten -----------------------------------------------------------------------------

def default_steps() -> list[dict]:
    """Der Ablauf eines neuen Antragsformulars: die Führungskraft genehmigt."""
    return clean_steps(json.dumps([{"kind": "genehmigung", "parties": [{"who": "fuehrungskraft"}]}]))


def _line(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _days(value, allowed: tuple) -> int:
    return int(value) if is_number(str(value)) and int(value) in allowed else 0


def _condition(item, number: int) -> dict | None:
    """Eine Bedingung aus dem Baukasten: on, op, value; None: unvollständig (ohne Wert) oder nicht lesbar."""
    on, op = (str(item.get("on") or ""), item.get("op")) if isinstance(item, dict) else ("", None)
    named = on in dict(SUBJECTS) or on in dict(PERSON) or any(on.startswith(p) and is_number(on[len(p):]) for p in ("feld:", "frage:"))
    if not named or op not in dict(OPERATORS):
        return None
    value = str(item.get("value") if item.get("value") is not None else "").replace("\x00", "").strip()
    try:
        if op in ("ja", "nein"):
            value = ""
        elif on in MONEY:
            if op not in ("ab", "unter"):
                return None
            value = str(catalogs.parse_price(value, total=on == "summe") or "")
        elif op in ("ab", "unter"):
            # ein Datum (C-282) bleibt eines, alles andere ist eine Zahl
            found = conditions.day(value)
            value = found.isoformat() if found else catalogs.parse_number(value) or ""
        else:
            value = value[:CONDITION_VALUE]
    except catalogs.CatalogError as exc:
        raise FormError(f"Schritt {number}: {exc}") from None
    return {"on": on, "op": op, "value": value} if value or op in ("ja", "nein") else None


def _conditions(entry: dict, number: int) -> list[dict]:
    """Die Bedingungen eines Schritts aus dem Baukasten: on, op, value. Der Wert kommt, wie man ihn tippt (1.000,00 ·
    12,5 · Text) und steht danach fest: ein Betrag in Cent, eine Zahl als "12.5", ein Datum als JJJJ-MM-TT, sonst
    der Text. Unvollständiges (ohne Wert) fällt weg. Ein Eintrag mit conditions ist eine Gruppe (C-284): match und
    ihre Bedingungen; bleibt davon eine, steht sie ohne Gruppe da. min_total: frühere Form, „nur ab dieser Summe“
    (C-269)."""
    raw = entry.get("conditions") if isinstance(entry.get("conditions"), list) else []
    if str(entry.get("min_total") or "").strip():
        raw = [*raw, {"on": "summe", "op": "ab", "value": entry["min_total"]}]
    found = []
    for item in raw[:MAX_CONDITIONS]:
        if isinstance(item, dict) and isinstance(item.get("conditions"), list):
            inner = [c for c in (_condition(i, number) for i in item["conditions"][:MAX_CONDITIONS]) if c]
            if len(inner) > 1:
                found.append({"match": item.get("match") if item.get("match") in dict(MATCHES) else "alle",
                              "conditions": inner})
            else:
                found.extend(inner)
        elif cleaned := _condition(item, number):
            found.append(cleaned)
    return found


def for_builder(listed: list[dict]) -> list[dict]:
    """Die Bedingungen eines Schritts, wie der Baukasten sie liest: die Werte, wie man sie tippt."""
    return [{"match": c["match"], "conditions": for_builder(c["conditions"])} if "conditions" in c
            else {"on": c["on"], "op": c["op"], "value": condition_text(c)} for c in listed]


def condition_text(condition: dict) -> str:
    """Der Wert einer Bedingung, wie er im Baukasten steht (Betrag 1000,00; Zahl 12,5; Datum JJJJ-MM-TT)."""
    if condition["on"] in MONEY:
        return catalogs.price_field(int(condition["value"])) if is_number(condition["value"]) else ""
    return catalogs.number_text(condition["value"]) if condition["op"] in ("ab", "unter") else condition["value"]


def _stages(raw, number: int) -> list[dict]:
    """Die Zustände einer Umsetzung aus dem Baukasten (C-288): name in der Reihenfolge, in der die Positionen sie
    durchlaufen, ready (was so steht, lässt sich der antragstellenden Person auf Knopfdruck mitteilen) und notice (der
    Betreff dieser Mitteilung, frei benannt, C-290; leer: der Name des Zustands). Leere und doppelte Namen fallen weg."""
    found: list[dict] = []
    for entry in raw if isinstance(raw, list) else []:
        name = _line(str((entry.get("name") if isinstance(entry, dict) else entry) or "").replace("\x00", ""), STAGE_NAME)
        if name and name.lower() not in [s["name"].lower() for s in found]:
            ready = isinstance(entry, dict) and bool(entry.get("ready"))
            notice = _line(str(entry.get("notice") or "").replace("\x00", ""), STAGE_NOTICE) if ready else ""
            found.append({"name": name, "ready": ready, "notice": notice})
    if len(found) > MAX_STAGES:
        raise FormError(f"Schritt {number}: Ein Schritt hat höchstens {MAX_STAGES} Zustände.")
    return found


def _clean_parties(raw, allowed: tuple) -> list[dict]:
    """Einträge „Zuständig“ oder „Informieren“ eines Schritts: who, who_value (Stelle, Gruppe) und people
    ({Gesellschaft: Konto}, Schlüssel 0: alle übrigen). Was doppelt dasteht, zählt einmal."""
    if not isinstance(raw, list) or len(raw) > MAX_PARTIES:
        raise FormError(f"Ein Schritt hat höchstens {MAX_PARTIES} Einträge je Liste.")
    parties = []
    for entry in raw:
        who = entry.get("who") if isinstance(entry, dict) else None
        if who not in allowed:
            raise FormError("Der Ablauf ist nicht lesbar.")
        people = entry.get("people") if isinstance(entry.get("people"), dict) else {}
        party = {"who": who, "who_value": _line(entry.get("who_value"), 200) if who in ("position", "gruppe") else "",
                 "people": {int(c): int(u) for c, u in people.items()
                            if is_number(str(c)) and is_number(str(u))} if who == "person" else {}}
        if party not in parties:
            parties.append(party)
    return parties


def clean_steps(raw: str) -> list[dict]:
    """Schritte aus dem Baukasten (JSON) prüfen: je Schritt kind, title, parties (zuständig), inform (erfährt das
    Ergebnis) und seine Einstellungen. Was es an einer Art von Schritt nicht gibt, fällt weg."""
    try:
        entries = json.loads(raw or "[]")
    except ValueError:
        raise FormError("Der Ablauf ist nicht lesbar.") from None
    if not isinstance(entries, list) or len(entries) > MAX_STEPS:
        raise FormError(f"Ein Ablauf hat höchstens {MAX_STEPS} Schritte.")
    steps = []
    for number, entry in enumerate(entries, 1):
        kind = entry.get("kind") if isinstance(entry, dict) else None
        if kind not in WHO_FOR:
            raise FormError("Der Ablauf ist nicht lesbar.")
        parties = entry.get("parties")
        if parties is None and "who" in entry:  # frühere Form: ein einziger Zuständiger am Schritt
            parties = [{"who": entry["who"], "who_value": entry.get("who_value"), "people": entry.get("people")}]
        waits, approves = kind != "kenntnisnahme", kind == "genehmigung"
        steps.append({
            "kind": kind, "title": _line(entry.get("title"), STEP_TITLE),
            "parties": _clean_parties(parties or [], WHO_FOR[kind]),
            "inform": _clean_parties(entry.get("inform") or [], INFO_WHO if waits else ()),
            "hint": str(entry.get("hint") or "").strip()[:HINT] if waits else "",
            "need": entry.get("need") if approves and entry.get("need") in dict(NEEDS) else "einer",
            "button_ok": _line(entry.get("button_ok"), BUTTON) if waits else "",
            "button_no": _line(entry.get("button_no"), BUTTON) if approves else "",
            "note_required": bool(entry.get("note_required")) and approves,
            "remind_days": _days(entry.get("remind_days"), REMIND_DAYS) if waits else 0,
            "due_days": _days(entry.get("due_days"), DUE_DAYS) if waits else 0,
            "due_action": "", "applies": "immer", "match": "alle", "conditions": [],
            "stages": _stages(entry.get("stages"), number) if kind == "umsetzung" else []})
        if approves and steps[-1]["due_days"] and entry.get("due_action") in ("genehmigen", "ablehnen"):
            steps[-1]["due_action"] = entry["due_action"]
        if kind in CONDITIONAL:
            conditions = _conditions(entry, number)
            applies = entry.get("applies") if entry.get("applies") in dict(APPLIES) else "wenn" if conditions else "immer"
            steps[-1].update(applies=applies, conditions=conditions if applies != "immer" else [],
                             match=entry.get("match") if entry.get("match") in dict(MATCHES) else "alle")
    return steps


async def steps_of(conn: AsyncConnection, form_id: int) -> list[dict]:
    """Die Schritte eines Antragsformulars in ihrer Reihenfolge, je mit parties und inform."""
    steps = [{**r, "parties": [], "inform": []} for r in (await conn.execute(text(
        f"SELECT id, position, {_STEP_COLUMNS}, conditions, stages FROM form_steps WHERE form_id = :f "
        "ORDER BY position, id"),
        {"f": form_id})).mappings()]
    by_id = {s["id"]: s for s in steps}
    people: dict[int, dict[int, int]] = {}
    for row in await conn.execute(text("SELECT party_id, company_id, user_id FROM form_approvers WHERE form_id = :f "
                                       "ORDER BY user_id DESC"), {"f": form_id}):
        people.setdefault(row.party_id, {})[row.company_id or 0] = row.user_id
    for row in (await conn.execute(text(
            "SELECT id, step_id, role, who, who_value FROM form_step_parties WHERE step_id = ANY(:s) "
            "ORDER BY position, id"), {"s": list(by_id)})).mappings():
        by_id[row["step_id"]]["inform" if row["role"] == "info" else "parties"].append(
            {"id": row["id"], "who": row["who"], "who_value": row["who_value"], "people": people.get(row["id"], {})})
    return steps


def step_label(step: dict | None) -> str:
    """Wie der Schritt auf den Seiten heißt: seine Bezeichnung, sonst seine Art."""
    return (step["title"] or dict(STEP_KINDS)[step["kind"]]) if step else ""


def buttons(step: dict | None) -> tuple[str, str]:
    """Wie die Knöpfe an diesem Schritt heißen: die eigenen Beschriftungen, sonst die üblichen."""
    if step is None:
        return "", ""
    usual = BUTTONS[step["kind"]]
    return step["button_ok"] or usual[0], step["button_no"] or usual[1]


async def checked_steps(conn: AsyncConnection, form_id: int, raw: str, *, draft: bool) -> list[dict]:
    """Schritte aus dem Baukasten für dieses Formular prüfen. Im Entwurf frei; an einem gesendeten Antragsformular
    stehen Zahl und Art der Schritte fest (Anträge sind unterwegs)."""
    steps = clean_steps(raw)
    if not draft and [s["kind"] for s in steps] != [s["kind"] for s in await steps_of(conn, form_id)]:
        raise FormError("Die Schritte des Ablaufs stehen fest, seit das Antragsformular gesendet ist. "
                        "Wer zuständig ist und die Einstellungen der Schritte lassen sich weiter ändern.")
    return steps


async def save_steps(conn: AsyncConnection, form_id: int, steps: list[dict], *, draft: bool) -> None:
    """Geprüften Ablauf speichern (checked_steps). An einem gesendeten Antragsformular bleiben Zahl und Art der
    Schritte; wer zuständig ist und die Einstellungen ändern sich für alles, was danach an den Schritt kommt."""
    current = await steps_of(conn, form_id)
    companies = set((await conn.execute(text("SELECT id FROM org_companies WHERE NOT hidden"))).scalars())
    if draft:
        await conn.execute(text("DELETE FROM form_steps WHERE form_id = :f"), {"f": form_id})
    for position, step in enumerate(steps, 1):
        values = {"f": form_id, "p": position, "conditions": json.dumps(step["conditions"]),
                  "stages": json.dumps(step.get("stages") or [])} | {c: step[c] for c in _STEP_COLUMNS.split(", ")}
        if draft:
            step_id = (await conn.execute(text(
                f"INSERT INTO form_steps (form_id, position, {_STEP_COLUMNS}, conditions, stages) VALUES (:f, :p, "
                + ", ".join(f":{c}" for c in _STEP_COLUMNS.split(", "))
                + ", CAST(:conditions AS jsonb), CAST(:stages AS jsonb)) RETURNING id"),
                values)).scalar_one()
        else:
            step_id = current[position - 1]["id"]
            await conn.execute(text(
                "UPDATE form_steps SET " + ", ".join(f"{c} = :{c}" for c in _STEP_COLUMNS.split(", ") if c != "kind")
                + ", conditions = CAST(:conditions AS jsonb), stages = CAST(:stages AS jsonb) WHERE id = :s"),
                {**values, "s": step_id})
            await conn.execute(text("DELETE FROM form_step_parties WHERE step_id = :s"), {"s": step_id})
        for role, parties in (("zustaendig", step["parties"]), ("info", step["inform"])):
            for number, party in enumerate(parties, 1):
                party_id = (await conn.execute(text(
                    "INSERT INTO form_step_parties (step_id, position, role, who, who_value) "
                    "VALUES (:s, :p, :r, :w, :v) RETURNING id"),
                    {"s": step_id, "p": number, "r": role, "w": party["who"], "v": party["who_value"]})).scalar_one()
                for company, user_id in party["people"].items():
                    if company and company not in companies:
                        continue
                    await conn.execute(text(
                        "INSERT INTO form_approvers (form_id, party_id, company_id, user_id) SELECT :f, :p, :c, id "
                        "FROM users WHERE id = :u AND active ON CONFLICT DO NOTHING"),
                        {"f": form_id, "p": party_id, "c": company or None, "u": user_id})


NO_PRICES = "Eine Bedingung mit Summe oder Einzelpreis braucht im Formular eine Auswahl aus einem Katalog mit Preisen."
NO_FIELD = "Eine Bedingung fragt nach einem Feld, das kein Katalog des Formulars hat."
NO_QUESTION = "Eine Bedingung fragt nach einer Frage, die das Formular nicht hat."


def condition_problem(steps: list[dict], *, priced: bool = True, fields: set[int] | None = None,
                      questions: list[dict] | None = None) -> str:
    """Was an den Bedingungen des Ablaufs nicht aufgeht; leer: nichts. priced: Das Formular fragt aus einem Katalog
    mit Preisen. fields: die eigenen Felder der Kataloge des Formulars. questions: seine Fragen in ihrer Reihenfolge
    (je None: nicht geprüft)."""
    kinds = [q["kind"] for q in questions] if questions is not None else None
    for number, step in enumerate(steps, 1):
        name = f"Schritt {number} ({step_label(step)})"
        if step["applies"] == "wenn" and not step["conditions"]:
            return f"{name}: Bitte die Bedingung angeben."
        if step["applies"] == "sonst" and (number == 1 or steps[number - 2]["applies"] == "immer"):
            return f"{name}: „Sonst“ braucht davor einen Schritt mit Bedingung."
        for condition in conditions.flat(step["conditions"]):
            if condition["on"] in MONEY and not priced:
                return f"{name}: {NO_PRICES}"
            if fields is not None and condition["on"].startswith("feld:") and int(condition["on"][5:]) not in fields:
                return f"{name}: {NO_FIELD}"
            if kinds is not None and condition["on"].startswith("frage:"):
                place = int(condition["on"][6:])
                if not 1 <= place <= len(kinds) or kinds[place - 1] not in ANSWERS:
                    return f"{name}: {NO_QUESTION}"
    return ""


def problem(steps: list[dict], questions: list[dict], *, priced: bool = True, fields: set[int] | None = None) -> str:
    """Was dem Ablauf zum Senden fehlt; leer: nichts. priced, fields: wie bei condition_problem."""
    if not any(s["kind"] in ("genehmigung", "umsetzung") for s in steps):
        return "Der Ablauf braucht mindestens eine Genehmigung oder eine Umsetzung."
    if found := condition_problem(steps, priced=priced, fields=fields, questions=questions):
        return found
    for number, step in enumerate(steps, 1):
        name = f"Schritt {number} ({step_label(step)})"
        if step["kind"] != "rueckfrage" and not step["parties"]:
            return f"{name}: Bitte eintragen, wer zuständig ist."
        for party in step["parties"] + step["inform"]:
            if party["who"] == "position" and not party["who_value"]:
                return f"{name}: Bitte die Stelle nennen."
            if party["who"] == "gruppe" and not party["who_value"]:
                return f"{name}: Bitte die Gruppe nennen."
            if party["who"] == "person" and not party["people"]:
                return f"{name}: Bitte das Konto wählen."
            if party["who"] == "eintrag" and not any(q["kind"] == "eintraege" for q in questions):
                return (f"{name}: Für „Zuständige aus der Auswahl“ braucht das Formular eine Frage der Art "
                        "„Auswahl mit Zuständigen“.")
    return ""


# --- Lesen ----------------------------------------------------------------------------------------------

def sums_of(items) -> dict[str, int]:
    """Die Summe des Antrags je Währung, in Cent: Menge × Einzelpreis über alles, was nicht abgelehnt oder gestrichen
    ist. Positionen ohne Preis zählen nicht."""
    sums: dict[str, int] = {}
    for item in items:
        if item.get("price_cents") is not None and item["state"] not in ("abgelehnt", "gestrichen"):
            sums[item["currency"]] = sums.get(item["currency"], 0) + item["quantity"] * item["price_cents"]
    return sums


def holds(condition: dict, item: dict, sums: dict[str, int], answers: dict | None = None,
          person: dict | None = None) -> bool:
    """Die Bedingung trifft auf diese Position zu. sums: die Summe des Antrags je Währung (die größte zählt).
    answers: die Antworten des Antrags nach Stelle der Frage. person: abteilung, standort, gruppe (Liste), funktion,
    vorgesetzte (Liste), firma der antragstellenden Person. Was nicht dasteht (leeres Feld, Frage nicht beantwortet, Abteilung unbekannt), ist
    leer: „ist nicht“ und „ist Nein“ treffen zu, alles andere nicht. Bei mehreren Werten (Frage mit mehreren
    Antworten, Gruppen) zählt, ob einer davon der Wert ist."""
    on, op, value = condition["on"], condition["op"], condition["value"]
    if on == "summe":
        actual = max(sums.values(), default=0)
    elif on.startswith("frage:"):
        actual = (answers or {}).get(int(on[6:]))
    elif on.startswith("person:"):
        actual = (person or {}).get(on[7:]) or None
    elif on.startswith("feld:"):
        actual = next((f["value"] for f in item.get("fields") or () if f"feld:{f['id']}" == on), None)
    elif item.get("source") != catalogs.SOURCE and on != "eintrag":
        actual = None  # Rubrik, Einzelpreis und Menge gibt es nur an Einträgen eines Katalogs
    else:
        actual = item.get({"eintrag": "label", "rubrik": "detail", "preis": "price_cents", "menge": "quantity"}[on])
    return conditions.met(actual, op, value)


def is_open(item: dict) -> bool:
    """Die Position ist unterwegs: Sie wartet auf eine Entscheidung oder auf die Umsetzung."""
    return item["state"] == "ausstehend" or (item["state"] == "genehmigt" and item["step_id"] is not None)


def is_ready(item: dict) -> bool:
    """Die Position steht an ihrer Umsetzung in einem Zustand, der sich mitteilen lässt (C-288)."""
    return notice_of(item) is not None


def notice_of(item: dict) -> str | None:
    """Der Betreff der Mitteilung zum Zustand, in dem die Position an ihrer Umsetzung steht (C-290): wie am Schritt
    benannt, sonst der Name des Zustands. None: Der Zustand hat keine Mitteilung."""
    step = item.get("step")
    if not step or step["kind"] != "umsetzung" or not is_open(item) or not item.get("stage"):
        return None
    return next((s.get("notice") or s["name"] for s in step["stages"] if s["ready"] and s["name"] == item["stage"]), None)


async def get(conn: AsyncConnection, response_id: int, *, lock: bool = False) -> dict | None:
    """Der Antrag mit Positionen (je mit ihrem Schritt, bei wem sie liegt und ihrer Frist), Personen und Verlauf.
    lock: für eine Änderung; ein zweiter Klick wartet, bis der erste fertig ist."""
    row = (await conn.execute(text(
        "SELECT r.id, r.form_id, r.user_id, r.created_at, r.approval, r.decided_at, r.decision_note, r.held_by, f.title, "
        "f.owner_id, u.display_name AS requester, d.display_name AS decider FROM form_responses r "
        "JOIN forms f ON f.id = r.form_id LEFT JOIN users u ON u.id = r.user_id LEFT JOIN users d ON d.id = r.decided_by "
        "WHERE r.approval IS NOT NULL AND r.id = :r" + (" FOR UPDATE OF r" if lock else "")),
        {"r": response_id})).mappings().one_or_none()
    if row is None:
        return None
    found = dict(row)
    steps = await steps_of(conn, found["form_id"])
    by_id = {s["id"]: s for s in steps}
    items = [dict(i) for i in (await conn.execute(text(
        "SELECT i.*, ARRAY(SELECT a.user_id FROM form_item_assignees a WHERE a.item_id = i.id ORDER BY a.user_id) "
        "AS assignees, ARRAY(SELECT a.user_id FROM form_item_assignees a WHERE a.item_id = i.id "
        "AND a.agreed_at IS NOT NULL ORDER BY a.user_id) AS agreed FROM form_items i WHERE i.response_id = :r "
        "ORDER BY coalesce(i.follows[1], i.id), i.follows <> '{}', i.id"), {"r": response_id})).mappings()]
    waiting = sorted({u for i in items if is_open(i) for u in i["assignees"]})
    names = {r.id: r.display_name for r in await conn.execute(text(
        "SELECT id, display_name FROM users WHERE id = ANY(:u) ORDER BY lower(plain_name)"), {"u": waiting})} if waiting else {}
    today = date.today()
    for item in items:
        step = item["step"] = by_id.get(item["step_id"])
        # bei wem die Position liegt; müssen alle zustimmen: wer noch fehlt
        item["at"] = ", ".join(names[u] for u in names if u in item["assignees"] and u not in item["agreed"])
        item["agreed_names"] = ", ".join(names[u] for u in names if u in item["agreed"])
        # eine offene Rückfrage (C-285): Die Position liegt solange bei der antragstellenden Person, die Frist ruht
        item["asked"] = bool(item["query"]) and is_open(item)
        if item["asked"]:
            item["at"] = found["requester"] or ""
        item["due"] = (item["since"].astimezone().date() + timedelta(days=step["due_days"])
                       if step and step["due_days"] and is_open(item) and not item["follows"] and not item["asked"]
                       else None)
        item["overdue"] = item["due"] is not None and item["due"] < today
        # Betrag der Position (Menge × Einzelpreis, in Cent); None ohne Preis
        item["total"] = item["quantity"] * item["price_cents"] if item["price_cents"] is not None else None
        item["ready"] = is_ready(item)
    still = {u for i in items if is_open(i) and not i["asked"] for u in i["assignees"] if u not in i["agreed"]}
    back = [found["requester"]] if found["requester"] and any(i["asked"] for i in items) else []
    events = [dict(e) for e in (await conn.execute(text(
        "SELECT at, user_id, user_name, action, step_title, note, labels FROM form_response_events "
        "WHERE response_id = :r ORDER BY id"), {"r": response_id})).mappings()]
    for event in events:  # ein Schritt entfiel, der nur ab einer Summe gilt: Die Bemerkung nennt sie („100000 €“)
        cents, _, currency = event["note"].partition(" ")
        event["limit"] = (int(cents), currency) if event["action"] == "entfaellt" and is_number(cents) else None
    found.update(
        steps=steps, items=items, sums=list(sums_of(items).items()), priced=any(i["total"] is not None for i in items),
        approver=", ".join([*(n for u, n in names.items() if u in still), *back]),
        people={p["question_id"]: dict(p) for p in (await conn.execute(text(
            "SELECT * FROM form_response_people WHERE response_id = :r"), {"r": response_id})).mappings()},
        events=events, viewers=await viewer_ids(conn, found["form_id"]))
    return found


def may_act(row: dict, item: dict, user: User) -> bool:
    """Darf diese Person an der Position handeln (entscheiden, umsetzen oder ergänzen, je nach Schritt)?"""
    step = item["step"]
    if step is None or item["follows"] or not is_open(item):
        return False
    assigned = item["assignees"]
    if step["kind"] == "genehmigung":
        if user.id in item["agreed"]:
            return False  # hat schon zugestimmt, es fehlen andere
        if row["user_id"] == user.id:
            # den eigenen Antrag genehmigt niemand selbst, außer über den eigenen Eintrag: Nur so steht die
            # antragstellende Person unter denen, bei denen eine Genehmigung liegt
            return user.id in assigned
    return user.has("admin") or user.id in assigned or (not assigned and user.id == row["owner_id"])


def access(row: dict, user: User) -> dict:
    """Was die Person an diesem Antrag darf. decide: Positionen, über die sie entscheidet; do: Positionen, die sie
    umsetzt; answer: Positionen, die sie ergänzt (Schritt Rückfrage); ask: Positionen, zu denen sie die
    antragstellende Person etwas fragen kann, statt zu entscheiden (C-285); reply: Positionen, an denen eine solche
    Rückfrage an sie offen ist; view: sehen (wer ihn gestellt hat, wem das Formular gehört, bei wem er liegt oder
    lag, wer von ihm erfahren hat, wer am Formular Einsicht hat)."""
    mine = [i for i in row["items"] if row["approval"] == "offen" and may_act(row, i, user)]
    at = {kind: {i["id"] for i in mine if i["step"]["kind"] == kind} for kind in ("genehmigung", "umsetzung", "rueckfrage")}
    own = row["user_id"] == user.id
    asked = {i["id"] for i in row["items"] if row["approval"] == "offen" and i["asked"] and not i["follows"]}
    took_part = user.id in row["held_by"] or any(e["user_id"] == user.id for e in row["events"])
    return {"view": (own or user.id == row["owner_id"] or user.has("admin") or bool(mine) or took_part
                     or user.id in row["viewers"]),
            "own": own, "decide": at["genehmigung"], "do": at["umsetzung"], "answer": at["rueckfrage"],
            "ask": set() if own or not row["user_id"] else at["genehmigung"] - asked, "reply": asked if own else set(),
            "withdraw": row["approval"] == "offen" and (own or user.has("admin"))}


_PENDING = (
    "SELECT r.id, r.form_id, r.created_at, f.title, u.display_name AS requester, "
    "bool_or(s.kind = 'umsetzung') AS implement, bool_or(s.kind = 'genehmigung' AND i.query = '') AS decide, "
    "bool_or(s.kind = 'rueckfrage' OR i.query <> '') AS answer, "
    "bool_or(s.due_days > 0 AND i.query = '' AND i.since::date + s.due_days < current_date) AS overdue "
    "FROM form_responses r JOIN forms f ON f.id = r.form_id LEFT JOIN users u ON u.id = r.user_id "
    "JOIN form_items i ON i.response_id = r.id AND i.step_id IS NOT NULL AND i.follows = '{}' "
    "AND i.state IN ('ausstehend', 'genehmigt') JOIN form_steps s ON s.id = i.step_id "
    # eine offene Rückfrage (C-285) liegt bei der antragstellenden Person, nicht bei den Zuständigen
    "WHERE r.approval = 'offen' AND ((i.query <> '' AND r.user_id = :u) OR (i.query = '' "
    # wer schon zugestimmt hat, hat nichts mehr zu tun
    "AND (EXISTS (SELECT 1 FROM form_item_assignees a WHERE a.item_id = i.id "
    "AND a.user_id = :u AND a.agreed_at IS NULL) OR (NOT EXISTS (SELECT 1 FROM form_item_assignees a "
    "WHERE a.item_id = i.id) AND (f.owner_id = :u OR :admin))) "
    # den eigenen Antrag genehmigt niemand selbst, außer über den eigenen Eintrag
    "AND (s.kind <> 'genehmigung' OR r.user_id IS DISTINCT FROM :u OR EXISTS (SELECT 1 FROM "
    "form_item_assignees a WHERE a.item_id = i.id AND a.user_id = :u)))) "
    "GROUP BY r.id, f.title, u.display_name ORDER BY r.id")


async def pending_for(conn: AsyncConnection, user: User) -> list[dict]:
    """Offene Anträge, an denen diese Person etwas zu tun hat: ihr zugewiesene Positionen und, ohne Zuweisung, die
    ihrer Formulare (Administratoren: alle ohne Zuweisung). decide: etwas zu entscheiden; implement: umzusetzen;
    answer: zu ergänzen; overdue: Eine Frist ist überschritten."""
    rows = (await conn.execute(text(_PENDING), {"u": user.id, "admin": user.has("admin")})).mappings().all()
    return [dict(r) for r in rows]


# --- Einsicht (C-287): wer neben dem Eigentümer alle Anträge eines Formulars und seine Auswertung sieht ----------
# Einträge wie bei „Senden an“ (app/audience.py), ohne „alle“. Einsicht heißt lesen: nichts entscheiden, nichts
# am Formular ändern.

_SEES = (f"EXISTS (SELECT 1 FROM form_viewers r, ({audience.PROFILES}) prof WHERE r.form_id = f.id AND prof.id = :u "
         f"AND prof.human AND {audience.matches()})")


def clean_viewers(raw: str) -> list[tuple[str, str]]:
    """Einsicht aus dem Baukasten (JSON-Liste aus {kind, value}); ValueError, wenn nicht lesbar."""
    return [entry for entry in audience.clean(raw, VIEWER_MAX) if entry[0] in dict(VIEWER_KINDS)]


async def viewers_of(conn: AsyncConnection, form_id: int) -> list[dict]:
    """Wer am Formular Einsicht hat, mit Beschriftung für die Oberfläche."""
    return await audience.describe(conn, (await conn.execute(text(
        "SELECT kind, value FROM form_viewers WHERE form_id = :f ORDER BY kind, value"), {"f": form_id})).all())


async def save_viewers(conn: AsyncConnection, form_id: int, entries: list[tuple[str, str]]) -> None:
    await conn.execute(text("DELETE FROM form_viewers WHERE form_id = :f"), {"f": form_id})
    for kind, value in entries:
        await conn.execute(text("INSERT INTO form_viewers (form_id, kind, value) VALUES (:f, :k, :v)"),
                           {"f": form_id, "k": kind, "v": value})


async def viewer_ids(conn: AsyncConnection, form_id: int) -> set[int]:
    """Die Konten, die am Formular Einsicht haben."""
    entries = (await conn.execute(text("SELECT kind, value FROM form_viewers WHERE form_id = :f"), {"f": form_id})).all()
    return set(await audience.user_ids(conn, [(e.kind, e.value) for e in entries]))


async def has_insight(conn: AsyncConnection, form_id: int, user_id: int) -> bool:
    return bool((await conn.execute(text(f"SELECT {_SEES} FROM forms f WHERE f.id = :f"),
                                    {"f": form_id, "u": user_id})).scalar_one_or_none())


async def insight_forms(conn: AsyncConnection, user_id: int) -> list[dict]:
    """Gesendete Antragsformulare anderer, an denen diese Person Einsicht hat; filed: gestellte Anträge, open:
    davon offen."""
    rows = (await conn.execute(text(
        "SELECT f.id, f.title, f.report, (SELECT count(*) FROM form_responses r WHERE r.form_id = f.id) AS filed, "
        "(SELECT count(*) FROM form_responses r WHERE r.form_id = f.id AND r.approval = 'offen') AS open "
        "FROM forms f WHERE f.approval AND NOT f.is_template AND f.status <> 'entwurf' "
        f"AND f.owner_id IS DISTINCT FROM :u AND {_SEES} ORDER BY lower(f.title), f.id"), {"u": user_id})).mappings().all()
    return [dict(r) for r in rows]


async def filed(conn: AsyncConnection, form_id: int, *, state: str = "", before: int = 0,
                limit: int = FILED_PAGE) -> list[dict]:
    """Die Anträge eines Formulars, neueste zuerst; state: nur dieser Stand; before: nur ältere als dieser Antrag
    (zum Blättern). approver: bei wem er liegt; asked: Eine Rückfrage an die antragstellende Person ist offen."""
    rows = (await conn.execute(text(
        "SELECT r.id, r.created_at, r.approval, r.decided_at, u.display_name AS requester, d.display_name AS decider, "
        "(SELECT string_agg(DISTINCT x.display_name, ', ') FROM form_items i JOIN form_item_assignees a ON a.item_id = i.id "
        "AND a.agreed_at IS NULL JOIN users x ON x.id = a.user_id WHERE i.response_id = r.id "
        "AND i.step_id IS NOT NULL AND i.query = '') AS approver, "
        "EXISTS (SELECT 1 FROM form_items i WHERE i.response_id = r.id AND i.step_id IS NOT NULL AND i.query <> '') AS asked "
        "FROM form_responses r LEFT JOIN users u ON u.id = r.user_id LEFT JOIN users d ON d.id = r.decided_by "
        "WHERE r.form_id = :f AND r.approval IS NOT NULL AND (:s = '' OR r.approval = :s) "
        "AND (:b = 0 OR r.id < :b) ORDER BY r.id DESC LIMIT :l"),
        {"f": form_id, "s": state if state in dict(STATES) else "", "b": before, "l": limit})).mappings().all()
    return [dict(r) for r in rows]


async def filed_counts(conn: AsyncConnection, form_id: int) -> dict[str, int]:
    """Zahl der Anträge eines Formulars je Stand; unter "" alle."""
    counts = {r.approval: r.n for r in await conn.execute(text(
        "SELECT approval, count(*) AS n FROM form_responses WHERE form_id = :f AND approval IS NOT NULL "
        "GROUP BY approval"), {"f": form_id})}
    return {"": sum(counts.values()), **{key: counts.get(key, 0) for key, _ in STATES}}


async def mine(conn: AsyncConnection, user_id: int, limit: int = 30) -> list[dict]:
    """Die eigenen Anträge, neueste zuerst; approver: bei wem sie liegen."""
    rows = (await conn.execute(text(
        "SELECT r.id, r.created_at, r.approval, f.title, d.display_name AS decider, "
        "(SELECT string_agg(DISTINCT x.display_name, ', ') FROM form_items i JOIN form_item_assignees a ON a.item_id = i.id "
        "AND a.agreed_at IS NULL JOIN users x ON x.id = a.user_id WHERE i.response_id = r.id "
        "AND i.step_id IS NOT NULL AND i.query = '') AS approver, "
        "EXISTS (SELECT 1 FROM form_items i WHERE i.response_id = r.id AND i.step_id IS NOT NULL AND i.query <> '') AS asked "
        "FROM form_responses r JOIN forms f ON f.id = r.form_id LEFT JOIN users d ON d.id = r.decided_by "
        "WHERE r.approval IS NOT NULL AND r.user_id = :u ORDER BY r.id DESC LIMIT :l"),
        {"u": user_id, "l": limit})).mappings().all()
    return [dict(r) for r in rows]


# --- Der Ablauf selbst ---------------------------------------------------------------------------------

_NO_QUERY = "query = '', query_by = NULL, query_by_name = '', query_at = NULL"  # keine Rückfrage (mehr) offen
_NO_STAGE = "stage = '', stage_by_name = '', stage_at = NULL, told_at = NULL"  # an einem neuen Schritt: kein Zustand


@dataclass
class _Deadline:
    """Wer handelt, wenn eine Frist von selbst entscheidet (C-286): niemand."""
    id: int | None = None
    display_name: str = ""


@dataclass
class _Run:
    """Ein Durchgang durch den Ablauf (Antrag gestellt, entschieden, umgesetzt, ergänzt). Merkt sich, wer dabei neu
    etwas zu tun bekommt oder etwas erfährt, und meldet es am Ende je Person einmal (tell)."""
    conn: AsyncConnection
    row: dict  # der Antrag: id, form_id, user_id, title, owner_id, items (alle Positionen, für die Summe)
    steps: list[dict]
    todo: dict[int, set[str]] = field(default_factory=dict)  # Konto -> {"genehmigung", "umsetzung", "rueckfrage"}
    seen: dict[int, tuple[dict, set[int]]] = field(default_factory=dict)  # Kenntnisnahme: Schritt -> Konten
    results: list[tuple[dict, str, dict]] = field(default_factory=list)  # (Schritt, Ergebnis, Position)
    spared: dict[int, tuple[dict, str, list[str]]] = field(default_factory=dict)  # entfällt: Schritt, Bemerkung, Positionen
    answers: dict[int, object] | None = None  # Antworten nach Stelle der Frage, sobald eine Bedingung danach fragt
    person: dict | None = None  # Abteilung, Standort, Gruppen der antragstellenden Person, ebenso
    _cache: dict[tuple[int, bool], list[int]] = field(default_factory=dict)

    def after(self, step: dict | None) -> dict | None:
        """Der Schritt nach diesem; None: Der Ablauf ist zu Ende."""
        later = self.steps if step is None else [s for s in self.steps if s["position"] > step["position"]]
        return later[0] if later else None

    def _spares(self, step: dict, item: dict, taken: bool) -> bool:
        """Der Schritt gilt für diese Position jetzt nicht: Sie geht an ihm vorbei. taken: Ein Schritt davor in
        derselben Kette aus „wenn“ und „sonst“ galt schon. Bei mehreren Währungen zählt für die Summe die größte."""
        if step["applies"] == "immer" or (step["applies"] == "sonst" and not taken and not step["conditions"]):
            return False
        sums = sums_of(self.row.get("items") or ())
        met = conditions.together(step["conditions"], step["match"],
                                  lambda c: holds(c, item, sums, self.answers, self.person))
        if not (step["applies"] == "sonst" and taken) and met:
            return False
        only = step["conditions"][0] if step["applies"] == "wenn" and len(step["conditions"]) == 1 else {}
        # gilt der Schritt allein ab einer Summe, nennt der Verlauf sie: „100000 €“
        note = (f"{only['value']} {next(iter(sums)) if len(sums) == 1 else ''}".strip()
                if (only.get("on"), only.get("op")) == ("summe", "ab") else "")
        self.spared.setdefault(step["id"], (step, note, []))[2].append(item["label"])
        return True

    async def _party(self, party: dict, item: dict, include_self: bool) -> list[int]:
        """Die Konten, die ein Eintrag „Zuständig“ oder „Informieren“ für diese Position meint."""
        if party["who"] != "eintrag":
            key = (party["id"], include_self)
            if key not in self._cache:
                self._cache[key] = await approvals.approvers_for(self.conn, party, self.row["user_id"] or 0,
                                                                 include_self=include_self)
            return self._cache[key]
        if item["owner_id"]:
            return list((await self.conn.execute(text("SELECT id FROM users WHERE id = :u AND active"),
                                                 {"u": item["owner_id"]})).scalars())
        address = item["owner_email"].strip().lower()
        if not address:
            return []
        return list((await self.conn.execute(text(
            f"SELECT o.id FROM users o WHERE o.active AND {permreq.account_is(':e')} ORDER BY o.id"),
            {"e": address})).scalars())

    async def _assignees(self, step: dict, item: dict) -> list[int]:
        """Bei wem die Position an diesem Schritt liegt: alle, die seine Einträge „Zuständig“ meinen; an einer
        Rückfrage die antragstellende Person."""
        if step["kind"] == "rueckfrage":
            return list((await self.conn.execute(text("SELECT id FROM users WHERE id = :u AND active"),
                                                 {"u": self.row["user_id"] or 0})).scalars())
        users: set[int] = set()
        for party in step["parties"]:
            users.update(await self._party(party, item, step["kind"] == "umsetzung"))
        return sorted(users)

    async def _hold(self, users) -> None:
        """Diese Konten sehen den Antrag von nun an."""
        if users:
            await self.conn.execute(text(
                "UPDATE form_responses SET held_by = ARRAY(SELECT DISTINCT x FROM unnest(held_by || :u) x ORDER BY 1) "
                "WHERE id = :r"), {"u": sorted(users), "r": self.row["id"]})

    async def enter(self, item: dict, step: dict | None) -> None:
        """Die Position kommt an diesen Schritt; ohne Schritt ist sie durch (genehmigt oder umgesetzt). An einer
        Kenntnisnahme wartet sie nicht, an einer Rückfrage nur, solange es die antragstellende Person noch gibt; ein
        Schritt, dessen Bedingungen für sie nicht zutreffen, entfällt."""
        users: list[int] = []
        wanted = {c["on"] for s in self.steps for c in conditions.flat(s["conditions"])}
        if self.answers is None:
            asked = any(on.startswith("frage:") for on in wanted)
            self.answers = {r.position: r.value for r in await self.conn.execute(text(
                "SELECT q.position, a.value FROM form_answers a JOIN form_questions q ON q.id = a.question_id "
                "WHERE a.response_id = :r"), {"r": self.row["id"]})} if asked else {}
        if self.person is None:
            asked = any(on.startswith("person:") for on in wanted)
            found = (await self.conn.execute(text(
                f"SELECT prof.dep, prof.loc, prof.groups FROM ({audience.PROFILES}) prof WHERE prof.id = :u"),
                {"u": self.row["user_id"]})).one_or_none() if asked and self.row["user_id"] else None
            self.person = {"abteilung": found.dep, "standort": found.loc, "gruppe": list(found.groups)} if found else {}
            if found and any(on == f"person:{key}" for on in wanted for key in ABOUT):
                self.person.update(await approvals.about(self.conn, self.row["user_id"]))
        # die Position kommt vom Schritt davor: Der galt für sie – ein „sonst“ gleich danach gilt dann nicht
        taken = step is not None and step["applies"] == "sonst" and step is not self.steps[0]
        while step is not None:
            if step["applies"] != "sonst":
                taken = False  # hier beginnt eine neue Kette
            if self._spares(step, item, taken):
                step = self.after(step)
                continue
            taken = True
            users = await self._assignees(step, item)
            if step["kind"] == "kenntnisnahme":
                self.seen.setdefault(step["id"], (step, set()))[1].update(users)
            elif users or step["kind"] != "rueckfrage":
                break
            step = self.after(step)
        if step is None:
            # umgesetzt ist, was jemand als umgesetzt gemeldet hat: Eine Umsetzung kann für die Position entfallen sein
            done = any(s["kind"] == "umsetzung" and s["applies"] == "immer" for s in self.steps) or bool(
                item.get("done_by_name"))
            item.update(state="umgesetzt" if done else "genehmigt", step_id=None, step=None, assignees=[], agreed=[])
        else:
            approved = step["kind"] == "umsetzung" or (step["kind"] == "rueckfrage" and any(
                s["kind"] == "genehmigung" and s["position"] < step["position"] for s in self.steps))
            item.update(state="genehmigt" if approved else "ausstehend", step_id=step["id"], step=step,
                        assignees=users, agreed=[])
            for user_id in users or ([self.row["owner_id"]] if self.row["owner_id"] else []):
                self.todo.setdefault(user_id, set()).add(step["kind"])
        item.update(query="", asked=False, stage="", stage_by_name="", stage_at=None, told_at=None, ready=False)
        await self.conn.execute(text(
            "UPDATE form_items SET state = :s, step_id = :t, since = now(), reminded_on = NULL, overdue_told = false, "
            f"{_NO_STAGE}, {_NO_QUERY} WHERE id = :i"), {"s": item["state"], "t": item["step_id"], "i": item["id"]})
        await self.conn.execute(text("DELETE FROM form_item_assignees WHERE item_id = :i"), {"i": item["id"]})
        for user_id in item["assignees"]:
            await self.conn.execute(text("INSERT INTO form_item_assignees (item_id, user_id) VALUES (:i, :u)"),
                                    {"i": item["id"], "u": user_id})
        await self._hold(item["assignees"])

    async def end(self, item: dict, state: str) -> None:
        """Die Position endet hier: abgelehnt, gestrichen oder zurückgezogen."""
        item.update(state=state, step_id=None, step=None, assignees=[], agreed=[], query="", asked=False)
        await self.conn.execute(text(f"UPDATE form_items SET state = :s, step_id = NULL, {_NO_QUERY} WHERE id = :i"),
                                {"s": state, "i": item["id"]})
        await self.conn.execute(text("DELETE FROM form_item_assignees WHERE item_id = :i"), {"i": item["id"]})

    async def note(self, user: User | None, action: str, step: dict | None = None, note: str = "",
                   labels: list[str] | tuple = (), limit: int = 500) -> None:
        await self.conn.execute(text(
            "INSERT INTO form_response_events (response_id, user_id, user_name, action, step_title, note, labels) "
            "VALUES (:r, :u, :n, :a, :s, :note, :l)"),
            {"r": self.row["id"], "u": user.id if user else None, "n": user.display_name if user else "",
             "a": action, "s": step_label(step), "note": note.strip()[:limit], "l": list(labels)})

    async def settle(self, items: list[dict]) -> str:
        """Nach jeder Änderung: Begleitgruppen folgen ihren Positionen, und der Stand des Antrags ergibt sich aus
        seinen Positionen. Liefert ihn."""
        by_id = {i["id"]: i for i in items}
        order = {s["id"]: s["position"] for s in self.steps}

        def rank(item: dict) -> tuple:
            base = {"umgesetzt": 4, "genehmigt": 3, "ausstehend": 2, "abgelehnt": 1}.get(item["state"], 0)
            return base, order.get(item["step_id"], len(order) + 1)

        for item in items:
            leads = [by_id[m] for m in item["follows"] if m in by_id]
            if not leads or item["state"] in ("gestrichen", "zurueckgezogen"):
                continue
            lead = max(leads, key=rank)  # die Position, die am weitesten ist
            if (item["state"], item["step_id"]) == (lead["state"], lead["step_id"]):
                continue
            item.update(state=lead["state"], step_id=lead["step_id"], step=lead["step"])
            await self.conn.execute(text(
                "UPDATE form_items SET state = :s, step_id = :t, decided_by_name = :by, decided_at = :at, "
                "done_by_name = :db, done_at = :da WHERE id = :i"),
                {"s": lead["state"], "t": lead["step_id"], "by": lead["decided_by_name"], "at": lead["decided_at"],
                 "db": lead["done_by_name"], "da": lead["done_at"], "i": item["id"]})
        states = {i["state"] for i in items}
        if any(is_open(i) for i in items):
            state = "offen"
        else:
            state = next((s for s in ("umgesetzt", "genehmigt", "abgelehnt") if s in states), "abgelehnt")
        await self.conn.execute(text("UPDATE form_responses SET approval = :s WHERE id = :r"),
                                {"s": state, "r": self.row["id"]})
        self.row["approval"] = state
        return state

    async def tell(self, actor: "User | _Deadline", skip: int | None = None) -> list[int]:
        """Am Ende eines Durchgangs je Person eine Mitteilung: wer neu etwas zu tun hat (liefert diese Konten), wer
        an einer Kenntnisnahme steht und wer vom Ergebnis eines Schritts erfahren soll (inform). Wer handelt (skip),
        bekommt keine. Schritte, die für eine Position entfielen, stehen danach im Verlauf."""
        told = []
        several = len(self.row.get("items") or ()) > 1
        for step, note, labels in self.spared.values():
            await self.note(None, "entfaellt", step, note, labels if several else ())
        requester = self.row["requester"] or actor.display_name
        for user_id, kinds in self.todo.items():
            if user_id == skip:
                continue
            what = next(text for kind, text in (("genehmigung", "zu genehmigen"), ("umsetzung", "umzusetzen"),
                                                ("rueckfrage", "zu ergänzen")) if kind in kinds)
            await add_notification(self.conn, user_id, NEW, f"Antrag {what}: {self.row['title']}",
                                   f"Von {requester}.", link(self.row["id"]))
            told.append(user_id)
        # zur Kenntnis: je Schritt ein Eintrag im Verlauf mit den Namen
        known: dict[int, list[str]] = {}
        for step, users in self.seen.values():
            names = list((await self.conn.execute(text(
                "SELECT display_name FROM users WHERE id = ANY(:u) ORDER BY lower(plain_name)"),
                {"u": sorted(users)})).scalars())
            if names:
                await self.note(None, "kenntnis", step, ", ".join(names), limit=2000)
            for user_id in users:
                known.setdefault(user_id, []).append(f"Von {requester}.")
        # das Ergebnis eines Schritts an alle, die dort unter „Informieren“ stehen
        many = len(self.row.get("items") or ()) > 1
        for step, outcome, item in self.results:
            line = f"{step_label(step)}: {ACTIONS[outcome]}" + (f" von {actor.display_name}" if actor.id else f" ({AUTO})")
            line = f"{item['label']} – {line}" if many else f"{line}. Antrag von {requester}."
            for party in step["inform"]:
                for user_id in await self._party(party, item, True):
                    lines = known.setdefault(user_id, [])
                    if line not in lines:
                        lines.append(line)
        for user_id, lines in known.items():
            if user_id in (skip, self.row["user_id"]) or user_id in told:
                continue
            body = "\n".join(dict.fromkeys(lines))
            await add_notification(self.conn, user_id, KNOWN, f"Antrag zur Kenntnis: {self.row['title']}",
                                   body, link(self.row["id"]))
        await self._hold(known)
        self.todo, self.seen, self.results, self.spared = {}, {}, [], {}
        return told


async def submitted(conn: AsyncConnection, form, response_id: int, user: User, items: list[dict] | tuple = (),
                    people: list[dict] | tuple = ()) -> tuple[str, str]:
    """Nach dem Absenden eines Antrags: Positionen anlegen und an den ersten Schritt geben. items und people kommen
    aus app/formpicks.py; ohne Positionen steht eine einzige für den Antrag als Ganzes. Liefert, bei wem er liegt,
    und die Art des Schritts dort (genehmigung, umsetzung, rueckfrage; leer, wenn seine Positionen an Schritten
    verschiedener Art liegen). Beides leer: Er ist schon durch (kein Schritt galt für ihn). An einer Rückfrage liegt
    er bei der antragstellenden Person selbst – dann ohne „bei wem“."""
    row = {"id": response_id, "form_id": form["id"], "user_id": user.id, "title": form["title"],
           "owner_id": form["owner_id"], "requester": user.display_name}
    run = _Run(conn, row, await steps_of(conn, form["id"]))
    for person in people:
        await conn.execute(text(
            "INSERT INTO form_response_people (response_id, question_id, source, is_new, name, email, login, "
            "external_key, dn, title, department) VALUES (:r, :q, :s, :new, :n, :e, :l, :k, :dn, :t, :d)"),
            {"r": response_id, "q": person["question_id"], "s": person["source"], "new": bool(person.get("new")),
             "n": person["name"], "e": person["email"], "l": person["login"], "k": person["external_key"],
             "dn": person["dn"], "t": person["title"], "d": person["department"]})
    entries = list(items) or [{"question_id": None, "label": form["title"]}]
    ids: dict[str, int] = {}
    stored = []
    for number, entry in enumerate(entries):
        values = {key: entry.get(key, "") for key in ("label", "raw_name", "detail", "source", "external_key", "dn",
                                                      "owner_name", "owner_email")}
        item_id = (await conn.execute(text(
            "INSERT INTO form_items (response_id, question_id, label, raw_name, detail, source, external_key, dn, "
            "owner_name, owner_email, owner_id, follows, quantity, price_cents, currency, fields) VALUES (:r, :q, :label, "
            ":raw_name, :detail, :source, :external_key, :dn, :owner_name, :owner_email, :o, :f, :qty, :price, :cur, "
            "CAST(:fields AS jsonb)) RETURNING id"),
            {**values, "r": response_id, "q": entry.get("question_id"), "o": entry.get("owner_id"),
             "qty": entry.get("quantity", 1), "price": entry.get("price_cents"), "cur": entry.get("currency", ""),
             "fields": json.dumps(entry.get("fields") or []),
             "f": [ids[key] for key in entry.get("follows", ()) if key in ids]})).scalar_one()
        ids[entry.get("key", str(number))] = item_id
        stored.append({**values, "id": item_id, "owner_id": entry.get("owner_id"), "step": None, "step_id": None,
                       "quantity": entry.get("quantity", 1), "price_cents": entry.get("price_cents"),
                       "currency": entry.get("currency", ""), "fields": entry.get("fields") or [],
                       "follows": [ids[key] for key in entry.get("follows", ()) if key in ids], "state": "ausstehend",
                       "assignees": [], "agreed": [], "decided_by_name": "", "decided_at": None, "done_by_name": "",
                       "done_at": None, "query": "", "asked": False})
    row["items"] = stored
    first = run.after(None)
    for item in stored:
        if not item["follows"]:
            await run.enter(item, first)
    await run.note(user, "gestellt")
    state = await run.settle(stored)
    told = await run.tell(user, skip=user.id)
    if state != "offen":  # kein Schritt galt für diesen Antrag (Summe, Bedingungen): schon durch
        await conn.execute(text("UPDATE form_responses SET decided_at = now() WHERE id = :r"), {"r": response_id})
        return "", ""
    kinds = {item["step"]["kind"] for item in stored if item["step"]}
    kind = kinds.pop() if len(kinds) == 1 else ""
    if kind == "rueckfrage":
        return "", kind
    if not told:
        return "der Verwaltung", kind
    names = (await conn.execute(text("SELECT display_name FROM users WHERE id = ANY(:u) ORDER BY lower(plain_name)"),
                                {"u": told})).scalars().all()
    return " oder ".join(names), kind


async def _closed(run: _Run, user: User, items: list[dict], note: str = "") -> None:
    """Der Antrag ist eben zu Ende gegangen: Wer ihn gestellt hat, erfährt das Ergebnis."""
    row = run.row
    await run.conn.execute(text("UPDATE form_responses SET decided_by = :u, decided_at = now(), decision_note = :n "
                                "WHERE id = :r"), {"u": user.id, "n": note.strip()[:500], "r": row["id"]})
    if not row["user_id"] or row["user_id"] == user.id:
        return
    labels = dict(ITEM_STATES)
    mains = [i for i in items if not i["follows"]]
    lines = [f"{i['label']}: {labels[i['state']]}" for i in mains] if len(mains) > 1 else []
    by = f"Von {user.display_name}. " if user.id else ""  # ohne Person: Die Frist hat entschieden (C-286)
    body = "\n".join([(by + note.strip()[:300]).strip(), *lines])
    await add_notification(run.conn, row["user_id"], DECIDED, f"Antrag {dict(STATES)[row['approval']]}: {row['title']}",
                           body, link(row["id"]))


async def decide(conn: AsyncConnection, response_id: int, user: User, choices: dict[int, tuple[bool, str]] | None,
                 *, everything: tuple[bool, str] | None = None) -> dict | None:
    """Über Positionen entscheiden: {Position: (genehmigt, Bemerkung)}, oder everything für alle, über die die
    Person entscheiden darf. Es zählt nur, was noch aussteht. Müssen an einem Schritt alle zustimmen, bleibt die
    Position dort, bis die letzte Zustimmung da ist (zugestimmt); eine Ablehnung beendet sie sofort. Liefert Stand
    und Zahlen; None: nicht erlaubt oder schon entschieden."""
    row = await get(conn, response_id, lock=True)
    if row is None or row["approval"] != "offen":
        return None
    rights = access(row, user)
    picked = []
    for item in row["items"]:
        choice = everything if everything is not None else (choices or {}).get(item["id"])
        if item["id"] in rights["decide"] and choice is not None:
            picked.append((item, choice[0], choice[1].strip()[:500]))
    if not picked:
        # zwei entscheiden zur selben Zeit: Die zweite Entscheidung wartet am Antrag, findet nichts mehr vor – und
        # meldet der antragstellenden Person nicht noch ein Ergebnis, womöglich das Gegenteil (B-76)
        return None
    if any(not approved and not note and item["step"]["note_required"] for item, approved, note in picked):
        raise FormError("Bitte beim Ablehnen eine Bemerkung angeben.")
    run = _Run(conn, row, row["steps"])
    done: dict[str, list[dict]] = {"zugestimmt": [], "genehmigt": [], "abgelehnt": []}
    steps: dict[str, dict] = {}
    # Abgelehntes zuerst: Was in derselben Entscheidung genehmigt wird, kommt mit der Summe weiter, die danach gilt
    for item, approved, note in sorted(picked, key=lambda entry: entry[1]):
        step = item["step"]
        missing = set(item["assignees"]) - set(item["agreed"]) - {user.id}
        if approved and step["need"] == "alle" and user.id in item["assignees"] and missing:
            outcome = "zugestimmt"
            item["agreed"] = sorted({*item["agreed"], user.id})
            await conn.execute(text("UPDATE form_item_assignees SET agreed_at = now() WHERE item_id = :i "
                                    "AND user_id = :u"), {"i": item["id"], "u": user.id})
        else:
            outcome = "genehmigt" if approved else "abgelehnt"
            item.update(note=note, decided_by_name=user.display_name)
            await conn.execute(text("UPDATE form_items SET note = :n, decided_by_name = :by, decided_at = now() "
                                    "WHERE id = :i"), {"n": note, "by": user.display_name, "i": item["id"]})
            run.results.append((step, outcome, item))
            if approved:
                await run.enter(item, run.after(step))
            else:
                await run.end(item, "abgelehnt")
        steps[outcome] = step
        done[outcome].append(item)
    note = next((n for _item, approved, n in sorted(picked, key=lambda entry: entry[1]) if n), "")
    for outcome, items in done.items():
        if items:
            await run.note(user, outcome, steps[outcome], note,
                           [i["label"] for i in items] if len(row["items"]) > 1 else ())
    state = await run.settle(row["items"])
    await run.tell(user, skip=user.id)
    if state != "offen":
        await _closed(run, user, row["items"], note)
    return {**row, "approval": state, **{outcome: len(items) for outcome, items in done.items()}}


async def ask(conn: AsyncConnection, response_id: int, user: User, questions: dict[int, str] | None,
              *, everything: str | None = None) -> int | None:
    """Rückfrage beim Entscheiden (C-285): Statt zu genehmigen oder abzulehnen, fragt die Person die antragstellende
    etwas – {Position: Frage}, oder everything für alles, worüber sie entscheiden darf. Die Position bleibt an ihrem
    Schritt und liegt bis zur Ergänzung (answer) bei der antragstellenden Person. Liefert die Zahl der Positionen;
    None: nicht erlaubt oder schon entschieden."""
    row = await get(conn, response_id, lock=True)
    if row is None or row["approval"] != "offen":
        return None
    rights = access(row, user)
    picked = [(i, (everything if everything is not None else (questions or {})[i["id"]]).strip()[:ANSWER])
              for i in row["items"] if i["id"] in rights["ask"] and (everything is not None or i["id"] in (questions or {}))]
    if not picked:
        return None
    if any(not question for _item, question in picked):
        raise FormError("Bitte die Rückfrage eintragen.")
    if not (await conn.execute(text("SELECT 1 FROM users WHERE id = :u AND active"), {"u": row["user_id"]})).first():
        raise FormError("Die antragstellende Person hat kein aktives Konto mehr.")
    run = _Run(conn, row, row["steps"])
    said: dict[tuple[int, str], list[dict]] = {}
    for item, question in picked:
        item.update(query=question, asked=True)
        await conn.execute(text(
            "UPDATE form_items SET query = :q, query_by = :u, query_by_name = :n, query_at = now(), reminded_on = NULL "
            "WHERE id = :i"), {"q": question, "u": user.id, "n": user.display_name, "i": item["id"]})
        said.setdefault((item["step"]["id"], question), []).append(item)
    for (_step, question), items in said.items():
        await run.note(user, "rueckfrage", items[0]["step"], question,
                       [i["label"] for i in items] if len(row["items"]) > 1 else (), limit=ANSWER)
    await add_notification(conn, row["user_id"], NEW, f"Antrag zu ergänzen: {row['title']}",
                           f"Rückfrage von {user.display_name}: {picked[0][1][:300]}", link(response_id))
    return len(picked)


async def answer(conn: AsyncConnection, response_id: int, user: User, note: str) -> int | None:
    """Ergänzen. An einem Schritt Rückfrage: Was bei dieser Person liegt, geht mit ihrem Text an den nächsten
    Schritt. Nach einer Rückfrage beim Entscheiden (ask): Die Position liegt wieder bei den Zuständigen ihres
    Schritts, die Frist beginnt neu; wer gefragt hat und bei wem sie liegt, erfährt es. Liefert die Zahl der
    Positionen; None: Antrag unbekannt."""
    row = await get(conn, response_id, lock=True)
    if row is None or not (rights := access(row, user))["view"]:
        return None
    todo = [i for i in row["items"] if i["id"] in rights["answer"]]
    replies = [i for i in row["items"] if i["id"] in rights["reply"]]
    if not todo and not replies:
        raise FormError("An diesem Antrag ist nichts zu ergänzen.")
    if not note.strip():
        raise FormError("Bitte die Ergänzung eintragen.")
    run = _Run(conn, row, row["steps"])
    several = len(row["items"]) > 1
    if replies:
        waiting = {u for i in replies for u in (set(i["assignees"]) - set(i["agreed"]) or {row["owner_id"]})}
        waiting |= set((await conn.execute(text("SELECT query_by FROM form_items WHERE id = ANY(:i)"),
                                           {"i": [i["id"] for i in replies]})).scalars())
        for item in replies:
            item.update(query="", asked=False)
        await conn.execute(text(f"UPDATE form_items SET {_NO_QUERY}, since = now(), reminded_on = NULL, "
                                "overdue_told = false WHERE id = ANY(:i)"), {"i": [i["id"] for i in replies]})
        await run.note(user, "ergaenzt", replies[0]["step"], note, [i["label"] for i in replies] if several else (),
                       limit=ANSWER)
        for user_id in sorted(u for u in waiting if u and u != user.id):
            await add_notification(conn, user_id, NEW, f"Rückfrage beantwortet: {row['title']}",
                                   f"Von {user.display_name}: {note.strip()[:300]}", link(response_id))
    if todo:
        step = todo[0]["step"]  # danach steht an der Position schon der nächste Schritt
        for item in todo:
            run.results.append((item["step"], "ergaenzt", item))
            await run.enter(item, run.after(item["step"]))
        await run.note(user, "ergaenzt", step, note, [i["label"] for i in todo] if several else (), limit=ANSWER)
    state = await run.settle(row["items"])
    await run.tell(user, skip=user.id)
    if state != "offen":
        await _closed(run, user, row["items"])
    return len(todo) + len(replies)


def needs_account(row: dict, item: dict | None = None) -> dict | None:
    """Die neue Person, der noch kein Konto zugeordnet ist und ohne die sich Gruppen aus dem Verzeichnis nicht
    eintragen lassen; None: keine. item: nur, wenn diese Position aus ihrem Verzeichnis kommt."""
    for person in row["people"].values():
        if person["is_new"] and not person["external_key"] and person["source"] in permgroups.AREA_LABELS \
                and (item is None or item["source"] == person["source"]):
            return person
    return None


async def mark_done(conn: AsyncConnection, response_id: int, user: User, note: str = "",
                    only: set[int] | None = None) -> int | None:
    """Was an einer Umsetzung bei dieser Person liegt, ist erledigt; only: nur diese Positionen (C-288), der Rest
    bleibt an seinem Schritt. Liefert die Zahl der Positionen; None: Antrag unbekannt oder nicht bei ihr."""
    row = await get(conn, response_id, lock=True)
    if row is None or not (rights := access(row, user))["view"]:
        return None
    todo = [i for i in row["items"] if i["id"] in rights["do"] and (only is None or i["id"] in only)]
    if not todo:
        raise FormError(PICK_FIRST if rights["do"] and only is not None
                        else "An diesem Antrag ist für Sie nichts umzusetzen.")
    if any(needs_account(row, i) for i in todo):
        raise FormError("Bitte erst das angelegte Konto zuordnen.")
    run = _Run(conn, row, row["steps"])
    step = todo[0]["step"]
    for item in todo:
        item.update(done_by_name=user.display_name, done_note=note.strip()[:500])
        await conn.execute(text("UPDATE form_items SET done_by_name = :by, done_at = now(), done_note = :n "
                                "WHERE id = :i"), {"by": user.display_name, "n": item["done_note"], "i": item["id"]})
        run.results.append((item["step"], "umgesetzt", item))
        await run.enter(item, run.after(item["step"]))
    await run.note(user, "umgesetzt", step, note, [i["label"] for i in todo] if len(row["items"]) > 1 else ())
    state = await run.settle(row["items"])
    await run.tell(user, skip=user.id)
    if state != "offen":
        await _closed(run, user, row["items"], note)
    elif row["user_id"] and row["user_id"] != user.id:  # der Rest läuft noch: Zwischenstand
        await add_notification(conn, row["user_id"], DECIDED, f"Antrag teilweise umgesetzt: {row['title']}",
                               "Umgesetzt: " + ", ".join(i["label"] for i in todo) + ".", link(response_id))
    return len(todo)


PICK_FIRST = "Bitte erst die Positionen wählen."


def _amount(item: dict) -> str:
    return f"{item['quantity']} × {item['label']}" if item.get("quantity", 1) > 1 else item["label"]


async def set_stages(conn: AsyncConnection, response_id: int, user: User, wanted: dict[int, str]) -> int | None:
    """Zustände von Positionen setzen, die bei dieser Person zur Umsetzung liegen (C-288), je Position ihren
    ({Position: Zustand}, C-289): einer der Zustände ihres Schritts, in beliebiger Reihenfolge, auch zurück; leer:
    keiner. Ein neuer Zustand gilt als noch nicht mitgeteilt. Liefert die Zahl der geänderten Positionen;
    None: Antrag unbekannt."""
    row = await get(conn, response_id, lock=True)
    if row is None or not (rights := access(row, user))["view"]:
        return None
    if not rights["do"]:
        raise FormError("An diesem Antrag ist für Sie nichts umzusetzen.")
    picked = [(i, _line(wanted[i["id"]], STAGE_NAME)) for i in row["items"] if i["id"] in rights["do"] and i["id"] in wanted]
    for item, stage in picked:
        # der Zustand, den die Position schon trägt, bleibt wählbar, auch wenn der Schritt ihn nicht mehr kennt
        if stage and stage != item["stage"] and stage not in [s["name"] for s in item["step"]["stages"]]:
            raise FormError(f"Den Zustand „{stage}“ gibt es an diesem Schritt nicht.")
    run = _Run(conn, row, row["steps"])
    changed: dict[tuple[int, str], list[dict]] = {}
    for item, stage in picked:
        if item["stage"] == stage:
            continue
        item.update(stage=stage, stage_by_name=user.display_name if stage else "", told_at=None)
        await conn.execute(text(
            "UPDATE form_items SET stage = :s, stage_by_name = :by, "
            "stage_at = CASE WHEN CAST(:s AS text) = '' THEN NULL ELSE now() END, "
            "told_at = NULL WHERE id = :i"), {"s": stage, "by": item["stage_by_name"], "i": item["id"]})
        changed.setdefault((item["step"]["id"], stage), []).append(item)
    for (_step, stage), items in changed.items():  # im Verlauf ein Eintrag je Zustand
        await run.note(user, "zustand", items[0]["step"], stage, [_amount(i) for i in items] if len(row["items"]) > 1 else ())
    return sum(len(items) for items in changed.values())


async def tell_ready(conn: AsyncConnection, response_id: int, user: User, note: str = "") -> list[str] | None:
    """Mitteilung auf Knopfdruck (C-288): Die antragstellende Person erfährt, was bei dieser Person zur Umsetzung
    liegt, in einem Zustand mit Mitteilung steht und noch nicht gemeldet ist – je Betreff eine Mitteilung (C-290:
    den Betreff nennt der Zustand, etwa „Zur Abholung bereit“); note steht dabei. Von selbst geht sie nie hinaus.
    Liefert die gemeldeten Positionen; None: Antrag unbekannt."""
    row = await get(conn, response_id, lock=True)
    if row is None or not (rights := access(row, user))["view"]:
        return None
    ready = [i for i in row["items"] if i["id"] in rights["do"] and i["ready"] and i["told_at"] is None]
    if not ready:
        raise FormError("Es gibt nichts Neues mitzuteilen.")
    if muted():
        raise FormError("Mitteilungen sind abgeschaltet.")
    if not (await conn.execute(text("SELECT 1 FROM users WHERE id = :u AND active"), {"u": row["user_id"] or 0})).first():
        raise FormError("Die antragstellende Person hat kein aktives Konto mehr.")
    note = note.strip()[:500]
    await conn.execute(text("UPDATE form_items SET told_at = now() WHERE id = ANY(:i)"), {"i": [i["id"] for i in ready]})
    run = _Run(conn, row, row["steps"])
    several = len(row["items"]) > 1
    told: dict[tuple[int, str], list[dict]] = {}
    for item in ready:
        told.setdefault((item["step"]["id"], notice_of(item)), []).append(item)
    for (_step, subject), items in told.items():  # je Betreff eine Mitteilung und ein Eintrag im Verlauf
        labels = [_amount(i) for i in items]
        await run.note(user, "bereit", items[0]["step"], "\n".join(filter(None, (subject, note))), labels if several else ())
        body = "\n".join(filter(None, (", ".join(labels) + "." if several else "", note, f"Von {user.display_name}.")))
        await add_notification(conn, row["user_id"], READY, f"{subject}: {row['title']}", body, link(response_id))
    return [_amount(i) for i in ready]


async def strike(conn: AsyncConnection, response_id: int, item_id: int, user: User, note: str) -> str | None:
    """Eine Position streichen, die bei dieser Person zur Umsetzung liegt: Sie wird nicht umgesetzt. Liefert ihre
    Bezeichnung; None: unbekannt."""
    row = await get(conn, response_id, lock=True)
    item = next((i for i in row["items"] if i["id"] == item_id), None) if row else None
    if item is None or not access(row, user)["view"]:
        return None
    if item["id"] not in access(row, user)["do"]:
        raise FormError("Diese Position lässt sich nicht (mehr) streichen.")
    run = _Run(conn, row, row["steps"])
    step = item["step"]
    await conn.execute(text("UPDATE form_items SET done_by_name = :by, done_at = now(), done_note = :n WHERE id = :i"),
                       {"by": user.display_name, "n": note.strip()[:500], "i": item_id})
    await run.end(item, "gestrichen")
    await run.note(user, "gestrichen", step, note, [item["label"]])
    if await run.settle(row["items"]) != "offen":
        await _closed(run, user, row["items"], note)
    return item["label"]


async def withdraw(conn: AsyncConnection, response_id: int, user: User) -> bool | None:
    """Antrag zurückziehen: wer ihn gestellt hat, oder ein Administrator. Was unterwegs ist, wird zurückgezogen;
    Umgesetztes und Abgelehntes bleibt stehen. Bei wem etwas lag, erfährt es. None: unbekannt oder nicht erlaubt."""
    row = await get(conn, response_id, lock=True)
    if row is None or not (row["user_id"] == user.id or user.has("admin")):
        return None
    if row["approval"] != "offen":
        raise FormError("Dieser Antrag ist schon abgeschlossen.")
    run = _Run(conn, row, row["steps"])
    waiting = {u for i in row["items"] if is_open(i) for u in i["assignees"]}
    if any(is_open(i) and not i["assignees"] and not i["follows"] for i in row["items"]) and row["owner_id"]:
        waiting.add(row["owner_id"])
    for item in row["items"]:
        if is_open(item):
            await run.end(item, "zurueckgezogen")
    await run.note(user, "zurueckgezogen")
    await conn.execute(text("UPDATE form_responses SET approval = 'zurueckgezogen', decided_by = :u, decided_at = now() "
                            "WHERE id = :r"), {"u": user.id, "r": response_id})
    for user_id in sorted(waiting - {user.id}):
        await add_notification(conn, user_id, DECIDED, f"Antrag zurückgezogen: {row['title']}",
                               f"Von {user.display_name}.", link(response_id))
    if row["user_id"] and row["user_id"] != user.id:
        await add_notification(conn, row["user_id"], DECIDED, f"Antrag zurückgezogen: {row['title']}",
                               f"Von {user.display_name}.", link(response_id))
    return True


async def assign(conn: AsyncConnection, settings: Settings, response_id: int, question_id: int, user: User,
                 person_id: int) -> str | None:
    """Der neuen Person aus einer Frage das Konto zuordnen, das angelegt wurde (aus dem Verzeichnis der Frage).
    Darf, wer an diesem Antrag umsetzt, solange er offen ist. Liefert den Namen des Kontos; None: unbekannt."""
    row = await get(conn, response_id, lock=True)
    if row is None or not (rights := access(row, user))["view"]:
        return None
    person = row["people"].get(question_id)
    if person is None or not person["is_new"] or person["source"] not in permgroups.AREA_LABELS \
            or row["approval"] != "offen" or not (rights["do"] or user.has("admin")):
        raise FormError("Diesem Antrag lässt sich kein Konto zuordnen.")
    account = await permgroups.person(conn, settings, person["source"], person_id) if person_id else None
    if account is None:
        raise FormError("Bitte das Konto aus der Liste wählen. Fehlt es dort, das Verzeichnis neu lesen.")
    await conn.execute(text(
        "UPDATE form_response_people SET external_key = :k, email = :e, login = :l, dn = :dn, account_by_name = :by, "
        "account_at = now() WHERE response_id = :r AND question_id = :q"),
        {"k": account["external_key"], "e": account["email"], "l": account["login"], "dn": account["dn"],
         "by": user.display_name, "r": response_id, "q": question_id})
    await _Run(conn, row, row["steps"]).note(user, "konto", None, account["login"] or account["email"] or account["name"])
    return account["name"]


def commands(row: dict, item_ids: set[int]) -> list[str]:
    """Befehle zum Kopieren für Gruppen aus dem Verzeichnis, die zur Umsetzung anstehen: eine Zeile je Gruppe. Die
    Person ist die aus der Frage „Person“ desselben Verzeichnisses; ohne Konto (neue Person, noch nicht zugeordnet)
    gibt es keine."""
    lines = []
    for item in row["items"]:
        if item["id"] not in item_ids and not (item["follows"] and set(item["follows"]) & item_ids):
            continue
        person = next((p for p in row["people"].values() if p["source"] == item["source"]), None)
        if item["state"] != "genehmigt" or person is None or not person["external_key"]:
            continue
        if item["source"] == "ad":
            lines.append(f"Add-ADGroupMember -Identity {permreq.ps_quote(item['dn'])} "
                         f"-Members {permreq.ps_quote(person['dn'])}")
        elif item["source"] == "m365":
            lines.append(f"New-MgGroupMember -GroupId {permreq.ps_quote(item['external_key'])} "
                         f"-DirectoryObjectId {permreq.ps_quote(person['external_key'])}")
    return lines


# --- Erinnerungen ---------------------------------------------------------------------------------------

async def send_due_reminders(conn: AsyncConnection, today: date) -> int:
    """Für die Hintergrundschleife, je Schritt eingestellt. Erinnerung: Liegt eine Position länger als remind_days
    Tage an ihrem Schritt, wird erinnert, bei wem sie liegt (ohne Zuweisung: wem das Formular gehört); danach im
    selben Abstand wieder. Frist: Ist sie überschritten (due_days Tage nach der Ankunft am Schritt), erfahren es
    dieselben und wem das Formular gehört, einmal. Je Antrag und Person eine Mitteilung. Liefert ihre Zahl.
    Ist an der Position eine Rückfrage offen (C-285), wird die antragstellende Person erinnert, und die Frist ruht."""
    if muted():
        return 0
    rows = (await conn.execute(text(
        "SELECT * FROM (SELECT i.id, i.response_id, i.since, s.kind, s.title AS step_title, f.title, f.owner_id, "
        "u.display_name AS requester, r.created_at, r.user_id, i.query <> '' AS asked, "
        "ARRAY(SELECT a.user_id FROM form_item_assignees a WHERE a.item_id = i.id AND a.agreed_at IS NULL) AS assignees, "
        "s.remind_days > 0 AND coalesce(i.reminded_on, CASE WHEN i.query <> '' THEN i.query_at::date END, "
        "i.since::date) <= :t - s.remind_days AS remind, "
        "s.due_days > 0 AND i.query = '' AND NOT i.overdue_told AND i.since::date + s.due_days < :t AS overdue "
        "FROM form_items i JOIN form_steps s ON s.id = i.step_id JOIN form_responses r ON r.id = i.response_id "
        "JOIN forms f ON f.id = r.form_id LEFT JOIN users u ON u.id = r.user_id "
        "WHERE r.approval = 'offen' AND i.follows = '{}' AND i.state IN ('ausstehend', 'genehmigt')) x "
        "WHERE remind OR overdue ORDER BY overdue DESC, response_id, id"), {"t": today})).mappings().all()
    sent: set[tuple[int, int]] = set()
    for row in rows:
        waits = {"genehmigung": "Ihre Entscheidung", "umsetzung": "die Umsetzung"}.get(row["kind"], "Ihre Ergänzung")
        holders = row["assignees"] or ([row["owner_id"]] if row["owner_id"] else [])
        if row["asked"]:
            waits, holders = "Ihre Ergänzung", [row["user_id"]] if row["user_id"] else []
        if row["overdue"]:
            holders = [*holders, *([row["owner_id"]] if row["owner_id"] and row["owner_id"] not in holders else [])]
        for user_id in holders:
            if (row["response_id"], user_id) in sent:
                continue
            sent.add((row["response_id"], user_id))
            if row["overdue"]:
                name = row["step_title"] or dict(STEP_KINDS)[row["kind"]]
                await add_notification(conn, user_id, NEW, f"Frist überschritten: {row['title']}",
                                       f"{name}: wartet seit dem {row['since'].astimezone():%d.%m.%Y}. "
                                       f"Antrag von {row['requester'] or '–'}.", link(row["response_id"]))
            else:
                await add_notification(conn, user_id, NEW, f"Erinnerung: Antrag wartet auf {waits}: {row['title']}",
                                       f"Gestellt am {row['created_at'].astimezone():%d.%m.%Y} von {row['requester'] or '–'}.",
                                       link(row["response_id"]))
    if rows:
        await conn.execute(text("UPDATE form_items SET reminded_on = :t WHERE id = ANY(:i)"),
                           {"t": today, "i": [row["id"] for row in rows if row["remind"]]})
        await conn.execute(text("UPDATE form_items SET overdue_told = true WHERE id = ANY(:i)"),
                           {"i": [row["id"] for row in rows if row["overdue"]]})
    return len(sent)


async def decide_overdue(conn: AsyncConnection, today: date) -> int:
    """Für die Hintergrundschleife (C-286): Genehmigungen, deren Frist abgelaufen ist und die sagen, was dann
    geschieht (due_action), entscheiden sich von selbst – am Tag nach der Frist, wie die Meldung „Frist
    überschritten“. Solange eine Rückfrage offen ist, nicht. Bei wem die Position lag und wer den Antrag gestellt
    hat, erfährt es; im Verlauf steht es ohne Person. Liefert die Zahl der Positionen."""
    due = (await conn.execute(text(
        "SELECT i.response_id, array_agg(i.id) AS items FROM form_items i JOIN form_steps s ON s.id = i.step_id "
        "JOIN form_responses r ON r.id = i.response_id WHERE r.approval = 'offen' AND s.kind = 'genehmigung' "
        "AND s.due_action <> '' AND s.due_days > 0 AND i.state = 'ausstehend' AND i.follows = '{}' AND i.query = '' "
        "AND i.since::date + s.due_days < :t GROUP BY i.response_id ORDER BY i.response_id"), {"t": today})).all()
    count, clock = 0, _Deadline()
    for entry in due:
        row = await get(conn, entry.response_id, lock=True)
        if row is None or row["approval"] != "offen":
            continue
        picked = [i for i in row["items"] if i["id"] in entry.items and i["step"] and i["step"]["due_action"]
                  and i["state"] == "ausstehend" and not i["asked"]]
        run = _Run(conn, row, row["steps"])
        done: dict[tuple[str, int], tuple[dict, list[dict]]] = {}  # (Ergebnis, Schritt) -> Schritt, Positionen
        held: dict[int, set[str]] = {}
        several = len(row["items"]) > 1
        # Abgelehntes zuerst: Was genehmigt wird, kommt mit der Summe weiter, die danach gilt
        for item in sorted(picked, key=lambda i: i["step"]["due_action"] == "genehmigen"):
            step = item["step"]
            outcome = "genehmigt" if step["due_action"] == "genehmigen" else "abgelehnt"
            for user_id in set(item["assignees"]) - set(item["agreed"]) or {row["owner_id"]}:
                held.setdefault(user_id, set()).add(f"{step_label(step)}: von selbst {outcome}")
            item.update(note=AUTO, decided_by_name=AUTO_BY)
            await conn.execute(text("UPDATE form_items SET note = :n, decided_by_name = :by, decided_at = now() "
                                    "WHERE id = :i"), {"n": AUTO, "by": AUTO_BY, "i": item["id"]})
            run.results.append((step, outcome, item))
            done.setdefault((outcome, step["id"]), (step, []))[1].append(item)
            if outcome == "genehmigt":
                await run.enter(item, run.after(step))
            else:
                await run.end(item, "abgelehnt")
        for (outcome, _step), (step, items) in done.items():
            await run.note(None, outcome, step, AUTO, [i["label"] for i in items] if several else ())
        state = await run.settle(row["items"])
        await run.tell(clock)
        for user_id, lines in held.items():
            if user_id and user_id != row["user_id"]:
                await add_notification(conn, user_id, KNOWN, f"{AUTO}: {row['title']}",
                                       ". ".join(sorted(lines)) + f". Antrag von {row['requester'] or '–'}.",
                                       link(row["id"]))
        if state != "offen":
            await _closed(run, clock, row["items"], AUTO)
        count += len(picked)
    return count


# --- Aufbewahrung (C-279) ------------------------------------------------------------------------------

async def purge(conn: AsyncConnection) -> int:
    """Abgeschlossene Anträge löschen, deren letzte Änderung länger zurückliegt, als ihr Formular sie aufbewahrt
    (forms.keep_months; 0: nie). Offene Anträge bleiben, gleich wie alt. Letzte Änderung: der jüngste Eintrag im
    Verlauf. Liefert ihre Zahl; das Protokoll hält sie je Formular fest."""
    removed = (await conn.execute(text(
        "DELETE FROM form_responses r USING forms f WHERE f.id = r.form_id AND f.approval AND f.keep_months > 0 "
        "AND r.approval <> 'offen' AND GREATEST(r.created_at, r.decided_at, (SELECT max(e.at) FROM "
        "form_response_events e WHERE e.response_id = r.id)) < now() - make_interval(months => f.keep_months) "
        "RETURNING f.id, f.title, f.keep_months"))).all()
    by_form: dict[int, list] = {}
    for row in removed:
        by_form.setdefault(row.id, [row.title, row.keep_months, 0])[2] += 1
    for title, months, count in by_form.values():
        await audit.record(conn, "antrag.geloescht", None, title, anzahl=count, monate=months)
    return len(removed)
