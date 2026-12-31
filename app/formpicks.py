"""Fragearten „Person“ und „Auswahl mit Zuständigen“ in Antragsformularen (C-260).

**Person**: eine Person aus einem Verzeichnis – den Benutzerkonten der Anwendung oder, für Berechtigungen, den
Personen aus dem Active Directory bzw. aus Microsoft 365 (app/permgroups.py). Vorgabe ist die antragstellende
Person selbst. Mit „Neue Person möglich“ lässt sich stattdessen jemand nennen, den es noch nicht gibt (Vorname,
Nachname); das Konto ordnet später zu, wer den Antrag umsetzt (app/flows.py). Mit „Sieht den Antrag“ (informed,
C-292) sieht die Person den Antrag und erfährt das Ergebnis.

Mit dem Verzeichnis „Active Directory oder Microsoft 365“ (forms.EITHER, C-294) wählt die antragstellende Person im
Antrag, welches gemeint ist (Feld q<Nr>_bereich); eine „Auswahl mit Zuständigen“ derselben Datengrundlage dahinter
folgt dieser Wahl. Am Antrag steht danach das gewählte Verzeichnis (ad, m365).

**Auswahl mit Zuständigen**: Einträge zum Ankreuzen, jeder mit einer Person, die über ihn entscheidet. Jeder
gewählte Eintrag wird eine Position des Antrags.

- Eigene Liste: Die Einträge und ihre Zuständigen stehen im Antragsformular.
- Katalog (app/catalogs.py, C-266): Die Einträge und ihre Zuständigen stehen in einem Katalog, der einmal gepflegt
  und in beliebig vielen Antragsformularen verwendet wird. Zur Wahl steht der Katalog von jetzt. Führt er Preise und
  Mengen (C-267), trägt jede Position Menge, Einzelpreis und Währung von jetzt (Feld q<Nr>_m<Eintrag>).
- Gruppen aus dem Active Directory oder aus Microsoft 365: der Katalog der Berechtigungsgruppen mit seinen Regeln
  und Eigentümern (app/permgroups.py). Zur Wahl steht, was die Person noch nicht hat. Die Person ist die aus der
  Frage „Person“ desselben Verzeichnisses davor, sonst die antragstellende. Mit „Wie eine andere Person“ stehen
  stattdessen die Gruppen einer zweiten Person zur Wahl, angekreuzt. Begleitgruppen kommen von selbst dazu.

Mit „Active Directory und Microsoft 365“ (forms.BOTH, C-299) gilt ein Antrag für beide Verzeichnisse: Die Person
steht einmal zur Wahl (permgroups.everyone ordnet ihre Konten einander zu), die Auswahl dahinter zeigt die Gruppen
beider Verzeichnisse – je Verzeichnis für das Konto, das die Person dort hat; ohne Konto dort keine. Am Antrag
steht die Person mit dem Verzeichnis ihres Eintrags (ad, wenn sie dort steht), jede Position mit ihrem.
"""

from dataclasses import dataclass, field

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import audience, catalogs, permgroups
from app.auth.service import User
from app.config import Settings
from app.digits import is_number
from app.forms import BOTH, EITHER, PICK_KINDS, FormError

DIRECTORY = tuple(permgroups.AREA_LABELS)  # Quellen, die aus dem Verzeichnis kommen
LISTED = (*DIRECTORY, BOTH)  # … mit einer Liste der Personen aus dem Verzeichnis, auch aus beiden zusammen (C-299)
CHOSEN = (*LISTED, EITHER)  # … und die, bei der die Person im Antrag wählt, aus welchem (C-294)
MODES = (("einzeln", "Einzelne Rechte"), ("wie", "Wie eine andere Person"))
NAME_LENGTH = 100  # Vorname und Nachname einer neuen Person


@dataclass
class Picks:
    """Was die Fragen dieser Arten ergeben haben: answers (wie es im Antrag steht), people und items für
    flows.submitted."""
    answers: dict[int, object] = field(default_factory=dict)
    people: list[dict] = field(default_factory=list)
    items: list[dict] = field(default_factory=list)


def source_of(question: dict) -> str:
    return (question.get("config") or {}).get("source", "")


def available(settings: Settings, question: dict) -> bool:
    """Die Quelle der Frage ist eingerichtet (ein Verzeichnis nur, wenn sein Bereich eingeschaltet ist)."""
    source = source_of(question)
    if source in (EITHER, BOTH):
        return bool(permgroups.areas(settings))
    return source not in DIRECTORY or source in permgroups.areas(settings)


def area_of(settings: Settings, question: dict, data) -> str:
    """Das Verzeichnis einer Frage „Person“: ihr eigenes oder, mit „Active Directory oder Microsoft 365“, das im
    Antrag gewählte (q<Nr>_bereich; ist nur eines eingerichtet, dieses). Leer: nichts Gültiges gewählt."""
    source, on = source_of(question), permgroups.areas(settings)
    if source != EITHER:
        return source
    if len(on) == 1:
        return on[0]
    picked = str(data.get(f"q{question['id']}_bereich", ""))
    return picked if picked in on else ""


def person_question(questions: list[dict], question: dict) -> dict | None:
    """Die Frage „Person“, auf die sich eine Auswahl aus dem Verzeichnis bezieht: die letzte davor mit demselben
    Verzeichnis."""
    found = None
    for q in questions:
        if q["id"] == question["id"]:
            break
        if q["kind"] == "person" and source_of(q) == source_of(question):
            found = q
    return found


async def people(conn: AsyncConnection, settings: Settings, source: str) -> list[dict]:
    """Die Personen einer Quelle in einer Form: id, name, email, login, title, department, dn, external_key."""
    if source == BOTH:  # jede Person einmal, mit ihren Konten je Verzeichnis (accounts)
        return await permgroups.everyone(conn, settings)
    if source in DIRECTORY:
        return await permgroups.people(conn, settings, source)
    return [{**r, "title": "", "dn": "", "external_key": str(r["id"]), "area": "konten"} for r in (await conn.execute(text(
        f"SELECT prof.id, prof.display_name AS name, CASE WHEN u.email_self THEN '' ELSE coalesce(u.email, '') END AS email, "
        f"u.username AS login, prof.dep AS department FROM ({audience.PROFILES}) prof JOIN users u ON u.id = prof.id "
        "WHERE prof.human ORDER BY lower(prof.plain_name), prof.id"))).mappings()]


async def own(conn: AsyncConnection, user: User, source: str, everyone: list[dict]) -> dict | None:
    """Der Eintrag der Person selbst in dieser Quelle."""
    if source not in LISTED:
        return next((p for p in everyone if p["id"] == user.id), None)
    mine = await permgroups.addresses_of(conn, user.id)
    return next((p for p in everyone if {a[key].lower() for a in (p, *p.get("accounts", {}).values())
                                         for key in ("email", "login")} & mine), None)


def new_person(first: str, last: str) -> dict:
    """Eine Person, die noch kein Konto hat, in der Form der Personen aus dem Verzeichnis (permgroups.people)."""
    first, last = " ".join(first.split()), " ".join(last.split())
    if not first or not last:
        raise FormError("Bitte Vorname und Nachname der neuen Person angeben.")
    if max(len(first), len(last)) > NAME_LENGTH:
        raise FormError(f"Vorname und Nachname fassen je höchstens {NAME_LENGTH} Zeichen.")
    return {"id": 0, "new": True, "external_key": "", "name": f"{first} {last}", "email": "", "login": "", "dn": "",
            "title": "", "department": "", "fields": []}


def _by_id(everyone: list[dict], raw) -> dict | None:
    return next((p for p in everyone if p["id"] == int(raw)), None) if is_number(str(raw)) else None


def _read_person(question: dict, data, everyone: list[dict]) -> dict | None:
    """Die Person aus den Feldern der Frage: q<Nr> (Nummer aus der Liste) oder, neu, q<Nr>_vorname und _nachname."""
    name = f"q{question['id']}"
    if question["config"].get("allow_new") and str(data.get(f"{name}_neu", "")) == "1":
        try:
            return new_person(str(data.get(f"{name}_vorname", "")), str(data.get(f"{name}_nachname", "")))
        except FormError as exc:
            raise FormError(f"„{question['label']}“: {exc}") from None
    return _by_id(everyone, data.get(name, ""))


def account_in(person: dict | None, area: str) -> dict | None:
    """Das Konto einer Person in einem Verzeichnis (C-299); None: Dort hat sie keines. Eine neue Person gilt in
    jedem als neu."""
    if person is None or person.get("new"):
        return person
    if "accounts" in person:
        return person["accounts"].get(area)
    return person if person.get("area") == area else None


async def offer(app, question: dict, person: dict | None, like: dict | None, area: str = "") -> dict:
    """Was sich in einer Auswahl aus dem Verzeichnis für diese Person wählen lässt (permgroups.offer): groups, open,
    held. like: die Person, deren Gruppen übernommen werden sollen. area: das Verzeichnis, wenn es erst im Antrag
    gewählt wird (C-294). Die Mitgliedschaften kommen frisch aus dem Verzeichnis.

    Für beide Verzeichnisse (BOTH, C-299) dazu areas: das Angebot je Verzeichnis, in dem die Person ein Konto hat,
    und missing: die Verzeichnisse, in denen sie keines hat. Hat die zweite Person dort keines, gibt es von dort
    nichts zu übernehmen."""
    settings, area = app.state.settings, area or source_of(question)
    if area == BOTH:
        parts, missing = {}, []
        for one in permgroups.areas(settings):
            account, their = account_in(person, one), account_in(like, one)
            if account is None:
                missing.append(one)
            elif like is None or their is not None:
                parts[one] = await offer(app, question, account, their, one)
        return {"groups": [g for o in parts.values() for g in o["groups"]],
                "open": [g for o in parts.values() for g in o["open"]],
                "held": sum(o["held"] for o in parts.values()), "areas": parts, "missing": missing}
    try:
        held = await permgroups.memberships(app, area, person, nested=True) if person and not person.get("new") else set()
        theirs = await permgroups.memberships(app, area, like, nested=False) if like else None
    except permgroups.PermGroupError as exc:
        raise FormError(str(exc)) from None
    async with app.state.engine.connect() as conn:
        return await permgroups.offer(conn, settings, area, held, theirs)


def _directory_items(question: dict, offered: dict, chosen_ids: list[int], settings: Settings) -> list[dict]:
    """Die gewählten Gruppen als Positionen, dahinter ihre Begleitgruppen."""
    by_id = {g["id"]: g for g in offered["groups"]}
    chosen = [by_id[i] for i in dict.fromkeys(chosen_ids) if i in by_id]
    if len(chosen) > permgroups.MAX_GROUPS:
        raise FormError(f"Ein Antrag fasst höchstens {permgroups.MAX_GROUPS} Gruppen.")
    rule = permgroups.rules(settings)

    def entry(group: dict, owner: dict, follows: list[str]) -> dict:
        return {"question_id": question["id"], "key": f"{question['id']}:{group['id']}", "label": group["display"],
                "raw_name": group["name"], "detail": group["section"], "source": group["area"],
                "external_key": group["external_key"], "dn": group["dn"], "owner_name": owner["owner_name"] or "",
                "owner_email": (owner["owner_email"] or "").strip(), "owner_id": None, "follows": follows}

    found = [entry(group, group, []) for group in chosen]
    for group in permgroups.companions(chosen, offered["open"], rule):
        mains = [c for c in chosen if permgroups.companions([c], [group], rule)]
        found.append(entry(group, mains[0], [f"{question['id']}:{c['id']}" for c in mains]))
    return found


async def list_owners(conn: AsyncConnection, question: dict) -> dict[str, dict]:
    """Eigene Liste: je Eintrag das Konto, das entscheidet ({Eintrag: {id, name}}); nur aktive Konten."""
    owners = (question.get("config") or {}).get("owners") or {}
    ids = sorted({int(u) for u in owners.values() if u})
    names = {r.id: r.display_name for r in await conn.execute(text(
        "SELECT id, display_name FROM users WHERE id = ANY(:u) AND active"), {"u": ids})} if ids else {}
    return {option: {"id": owners[option], "name": names[owners[option]]} for option in question["options"]
            if owners.get(option) in names}


async def read(app, questions: list[dict], data, user: User) -> Picks:
    """Die Antworten auf die Fragen dieser Arten aus dem abgesendeten Formular lesen und prüfen (FormError)."""
    settings = app.state.settings
    picks = Picks()
    chosen: dict[int, dict | None] = {}  # je Frage „Person“ die gewählte
    areas: dict[int, str] = {}  # … und ihr Verzeichnis
    lists: dict[str, list[dict]] = {}
    for q in questions:
        if q["kind"] not in PICK_KINDS:
            continue
        source, name = source_of(q), f"q{q['id']}"
        if not available(settings, q):
            raise FormError(f"„{q['label']}“: Dieses Verzeichnis ist nicht eingerichtet.")
        asked = person_question(questions, q) if q["kind"] == "eintraege" and source in CHOSEN else None
        if q["kind"] == "person":
            source = areas[q["id"]] = area_of(settings, q, data)
            if not source:
                raise FormError(f"„{q['label']}“: Bitte das Verzeichnis wählen.")
        elif source == EITHER:  # folgt der Frage „Person“ davor
            source = areas.get(asked["id"], "") if asked else ""
            if not source:
                raise FormError(f"„{q['label']}“: Bitte erst die Person wählen.")
        if q["kind"] == "person" or source in LISTED:
            if source not in lists:
                async with app.state.engine.connect() as conn:
                    lists[source] = await people(conn, settings, source)
        if q["kind"] == "person":
            person = _read_person(q, data, lists[source])
            chosen[q["id"]] = person
            if person is None:
                if q["required"]:
                    raise FormError(f"Bitte beantworten: „{q['label']}“.")
                continue
            picks.answers[q["id"]] = person["name"]
            if source == BOTH:  # am Antrag steht das Verzeichnis ihres Eintrags; eine neue Person bekommt ihr Konto im ersten
                source = permgroups.areas(settings)[0] if person.get("new") else person["area"]
            picks.people.append({**person, "question_id": q["id"], "source": source,
                                 "informed": bool(q["config"].get("informed"))})
            continue
        if source == catalogs.SOURCE:
            async with app.state.engine.connect() as conn:
                catalog = await catalogs.offered(conn, q["config"].get("catalog_id"))
            if catalog is None:
                raise FormError(f"„{q['label']}“: Diesen Katalog gibt es nicht mehr.")
            wanted = {int(v) for v in data.getlist(name) if is_number(str(v))}
            items = []
            for e in catalog["entries"]:
                if e["id"] not in wanted:
                    continue
                amount = str(data.get(f"{name}_m{e['id']}", "") or "1").strip()
                if not is_number(amount) or not 1 <= int(amount) <= e["max"]:
                    raise FormError(f"„{q['label']}“: Von „{e['name']}“ gibt es höchstens {e['max']}." if e["max"] > 1
                                    else f"„{q['label']}“: „{e['name']}“ gibt es nur einmal.")
                items.append({"question_id": q["id"], "key": f"{q['id']}:k{e['id']}", "label": e["name"],
                              "detail": e["category"], "source": catalogs.SOURCE, "external_key": str(e["id"]),
                              "owner_id": e["owner_id"], "owner_name": e["owner_name"], "quantity": int(amount),
                              "price_cents": e["price_cents"], "fields": e["fields"],
                              "currency": catalog["currency"] if e["price_cents"] is not None else ""})
        elif source == "liste":
            async with app.state.engine.connect() as conn:
                owners = await list_owners(conn, q)
            wanted = {str(v) for v in data.getlist(name)}
            items = [{"question_id": q["id"], "key": f"{q['id']}:{n}", "label": option,
                      "owner_id": owners.get(option, {}).get("id"), "owner_name": owners.get(option, {}).get("name", "")}
                     for n, option in enumerate(q["options"]) if option in wanted]
        else:
            if asked is not None:
                person = chosen.get(asked["id"])
            else:
                async with app.state.engine.connect() as conn:
                    person = await own(conn, user, source, lists[source])
            if person is None:
                raise FormError(f"„{q['label']}“: Bitte erst die Person wählen." if asked is not None else
                                f"„{q['label']}“: Sie stehen nicht im Verzeichnis.")
            like = None
            if q["config"].get("like") and str(data.get(f"{name}_art", "")) == "wie":
                like = _by_id(lists[source], data.get(f"{name}_wie", ""))
                if like is None or (not person.get("new") and like["id"] == person["id"]):
                    raise FormError(f"„{q['label']}“: Bitte aus der Liste wählen, wessen Rechte die Person bekommen soll.")
            offered = await offer(app, q, person, like, source)
            wanted = [int(v) for v in data.getlist(name) if is_number(str(v))]
            # je Verzeichnis für sich: Begleitgruppen kommen aus demselben wie ihre Gruppe
            items = [i for part in offered.get("areas", {"": offered}).values()
                     for i in _directory_items(q, part, wanted, settings)]
            if sum(not i["follows"] for i in items) > permgroups.MAX_GROUPS:
                raise FormError(f"Ein Antrag fasst höchstens {permgroups.MAX_GROUPS} Gruppen.")
        mains = [i for i in items if not i.get("follows")]
        if not mains:
            if q["required"]:
                raise FormError(f"Bitte beantworten: „{q['label']}“.")
            continue
        picks.answers[q["id"]] = [f"{i['quantity']} × {i['label']}" if i.get("quantity", 1) > 1 else i["label"]
                                  for i in mains]
        picks.items.extend(items)
    return picks


async def prepare(conn: AsyncConnection, settings: Settings, questions: list[dict], user: User) -> dict[int, dict]:
    """Was die Seite zum Ausfüllen je Frage dieser Arten braucht: people (Liste zur Wahl), own (Vorgabe), owners
    (eigene Liste), catalog (Katalog, catalogs.offered), ready (Quelle eingerichtet, Katalog vorhanden), person
    (Nummer der Frage „Person“, auf die sich die Auswahl bezieht). Wird das Verzeichnis erst im Antrag gewählt
    (C-294), stehen people und own je eingerichtetem Verzeichnis unter areas: [{key, label, people, own}]."""
    found: dict[int, dict] = {}
    lists: dict[str, list[dict]] = {}
    for q in questions:
        if q["kind"] not in PICK_KINDS:
            continue
        source = source_of(q)
        entry = {"ready": available(settings, q), "source": source, "people": [], "own": None, "owners": {},
                 "person": None, "like": bool(q["config"].get("like")), "areas": []}
        if entry["ready"] and source == EITHER:
            for area in permgroups.areas(settings):
                if area not in lists:
                    lists[area] = await people(conn, settings, area)
                entry["areas"].append({"key": area, "label": permgroups.AREA_LABELS[area], "people": lists[area],
                                       "own": await own(conn, user, area, lists[area])})
        elif entry["ready"] and (q["kind"] == "person" or source in LISTED):
            if source not in lists:
                lists[source] = await people(conn, settings, source)
            entry["people"] = lists[source]
            entry["own"] = await own(conn, user, source, lists[source])
        if q["kind"] == "eintraege" and source == catalogs.SOURCE:
            entry["catalog"] = await catalogs.offered(conn, q["config"].get("catalog_id"))
            entry["ready"] = entry["catalog"] is not None
        elif q["kind"] == "eintraege" and source == "liste":
            entry["owners"] = await list_owners(conn, q)
        elif q["kind"] == "eintraege":
            asked = person_question(questions, q)
            entry["person"] = asked["id"] if asked else None
        found[q["id"]] = entry
    return found


async def directories(conn: AsyncConnection, settings: Settings) -> list[dict]:
    """Die eingeschalteten Verzeichnisse für die Übersicht der Kataloge (C-302): area, label, groups (Gruppen zur
    Wahl), forms (Antragsformulare, die Gruppen von dort anbieten), synced_at (letzter Abgleich)."""
    areas = permgroups.areas(settings)
    if not areas:
        return []
    groups = await permgroups.catalog(conn, settings)
    used = (await conn.execute(text(
        "SELECT q.config ->> 'source', q.form_id FROM form_questions q "
        "WHERE q.kind = 'eintraege' AND q.config ->> 'source' = ANY(:s)"), {"s": list(CHOSEN)})).all()
    synced = (await permgroups.sync_state(conn)).synced_at
    return [{"area": area, "label": permgroups.AREA_LABELS[area], "synced_at": synced,
             "groups": sum(g["area"] == area for g in groups),
             "forms": len({form for source, form in used if source == area or source not in DIRECTORY})}
            for area in areas]


async def fit(conn: AsyncConnection, settings: Settings, form_id: int) -> None:
    """Ein Formular aus einer Vorlage an die eingerichteten Verzeichnisse anpassen (C-303): Ist genau eines
    eingeschaltet, fragen „Person“ und „Auswahl mit Zuständigen“ dieses – gleich, welches die Vorlage nennt. Sind
    beide eingeschaltet, steht alles zur Wahl; ist keines eingeschaltet, bleibt die Vorlage, wie sie ist (der
    Baukasten sagt es)."""
    areas = permgroups.areas(settings)
    if len(areas) == 1:
        await conn.execute(text(
            "UPDATE form_questions SET config = jsonb_set(config, '{source}', to_jsonb(CAST(:a AS text))) "
            "WHERE form_id = :f AND kind = ANY(:k) AND config ->> 'source' = ANY(:s)"),
            {"a": areas[0], "f": form_id, "k": list(PICK_KINDS), "s": list(CHOSEN)})
