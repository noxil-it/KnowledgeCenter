"""Angaben aus dem Produkt in Suche und KI: Nachrichten, Telefonliste (mit Tätigkeitsfeldern und Anlaufstellen),
Organigramm (mit Stellen und Zuständigkeiten), laufende Formulare,
Dateneigentümer und die Systeme der IT-Infrastruktur stehen als eigene Quellen im Index, wie die Seiten der Bereiche
und die Prozesse. Die KI antwortet damit auch auf „Wer leitet die IT?“, „Wie ist die Durchwahl von …?“, „Wo stelle
ich einen Urlaubsantrag?“, „Wer ist für das Laufwerk Vertrieb verantwortlich?“ oder „Ich habe eine
Automatisierungsidee, an wen wende ich mich?“.

Je Nachricht, Eintrag der Telefonliste, Abteilung, Gesellschaft, Formular, Ort der Dateneigentümer und System gibt es
ein Dokument mit Abschnitten; die Vektoren rechnet der Indexer nach. refresh() gleicht den Index an den Bestand an: Es schreibt nur, was sich geändert hat
(Vergleich über eine Prüfsumme in documents.sha256), und entfernt, was es nicht mehr gibt. Es läuft im Hintergrund
(loop) und sofort nach einer Änderung im Produkt (kick).

Wer was findet: Nachrichten nach ihrer Zielgruppe, Formulare nur ihre Empfänger (search/fulltext.py, scope_sql), die
IT-Infrastruktur nur, wer sie ansehen darf (access.SOURCE_RIGHTS), alles nur, wenn das Modul für die Person offen ist
(access.SOURCE_MODULES). Jede dieser Quellen lässt sich in der Verwaltung ausschalten; dann stehen ihre Angaben nicht
im Index.
"""

import asyncio
import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import access, forms, it, licensing, owners, phones, richtext, titles, topics
from app.config import Settings
from app.digits import is_number
from app.news import CURRENT

log = logging.getLogger("kc.productindex")
INTERVAL_S = 300  # so oft gleicht die Anwendung den Index an den Bestand an
LOCK_KEY = 772_125  # nur ein Angleichen zur Zeit (pg_advisory_xact_lock)
TEXT_MAX = 20000
NEWS, CONTACT, ORG, FORM, OWNER, IT = "nachricht", "kontakt", "organigramm", "formular", "eigentuemer", "it"
NAMES = {NEWS: "Nachrichten", CONTACT: "Telefonliste", ORG: "Organigramm", FORM: "Umfragen und Anträge", OWNER: "Dateneigentümer",
         IT: "IT-Infrastruktur"}
IT_PAST_DAYS = 90  # so lange nennt ein System seine beendeten Störungen und Wartungen
KINDS = tuple(NAMES)


@dataclass
class Item:
    """Ein Dokument im Index: path ist seine Kennung in der Quelle, sections sind (Überschrift, Text)."""
    path: str
    title: str
    location: str
    sections: list[tuple[str, str]]

    @property
    def digest(self) -> str:
        raw = json.dumps([self.title, self.location, self.sections], ensure_ascii=False)
        return "angabe-" + hashlib.sha256(raw.encode()).hexdigest()[:40]


def target_url(kind: str, path: str) -> str | None:
    """Wohin ein Treffer führt; None, wenn die Art nicht hierher gehört."""
    if kind == NEWS and is_number(path):
        return f"/nachrichten/{path}"
    if kind == CONTACT and is_number(path):
        return f"/telefonliste?eintrag={path}"
    if kind == ORG:
        scope, _, ident = path.partition(":")
        if is_number(ident):
            return f"/organigramm?einheit={ident}#einheit" if scope == "u" else f"/organigramm?gesellschaft={ident}"
        return "/organigramm"
    if kind == FORM and is_number(path):
        return f"/formulare/{path}"
    if kind == OWNER and is_number(path):
        return f"/dateneigentuemer?eintrag={path}"
    if kind == IT and is_number(path):
        return f"/it-infrastruktur?system={path}"
    return None


def _place(prefix: str, *parts: str) -> str:
    """Ort eines Dokuments unter dem Namen seiner Quelle; leer, wenn es nichts Näheres gibt (dann steht in den
    Treffern nur die Quelle)."""
    below = [part for part in parts if part]
    return " › ".join([prefix, *below]) if below else ""


async def _topics_on(conn: AsyncConnection) -> bool:
    """Tätigkeitsfelder und Anlaufstellen nur, solange ihr Modul „an“ ist (app/topics.py)."""
    return (await access.module_states(conn))[topics.MODULE] == "an"


def _lines(pairs) -> str:
    return "\n".join(f"{label}: {value}" for label, value in pairs if value)


# --- Was im Index stehen soll ---------------------------------------------------------------------------
async def _news(conn: AsyncConnection, settings: Settings) -> list[Item]:
    """Geltende Nachrichten (keine Vorlagen, nichts Abgelaufenes), mit Datum und Zielgruppe im Text."""
    items = []
    for n in await conn.execute(text(
            f"SELECT n.id, n.title, n.body, n.audience, n.audience_value, n.created_at FROM news n WHERE {CURRENT} ORDER BY n.id")):
        head = f"Nachricht vom {n.created_at:%d.%m.%Y}" + ("" if n.audience == "alle" else f" für {n.audience_value}")
        parts = richtext.sections(n.title, n.body)
        parts[0] = (parts[0][0], f"{head}\n{parts[0][1]}")
        items.append(Item(str(n.id), n.title, "", parts))
    return items


async def _contacts(conn: AsyncConnection, settings: Settings) -> list[Item]:
    """Einträge der Telefonliste mit dem, was die Liste zeigt; eine ausgeblendete Mobilnummer steht nicht darin. Bei
    einer Person dazu ihre Tätigkeitsfelder und die Anlaufstelle ihrer Abteilung (app/topics.py): So nennt die KI
    auf „An wen wende ich mich mit …?“ die zuständige Person und die Anlaufstelle. Ein Eintrag, der Anlaufstelle
    ist, nennt die Abteilungen, für die er es ist."""
    items = []
    labels = dict(phones.KINDS)
    on = await _topics_on(conn)
    contacts = await topics.unit_contacts(conn) if on else {}
    places = await topics.person_units(conn)
    units = await topics.unit_names(conn)
    serves: dict[int, list[str]] = {}
    for contact in {c["unit_id"]: c for c in contacts.values()}.values():
        serves.setdefault(contact["id"], []).append(contact["unit"])
    for r in await phones.list_rows(conn, settings, 0, with_topics=on):
        email = r["email"].lower()
        unit = places.get(email) if email else None
        if unit is None and r["department"]:
            unit = units.get(r["department"].lower())
        contact = contacts.get(unit) if r["kind"] == "person" and unit is not None else None
        if contact and contact["id"] == r["id"]:
            contact = None
        body = _lines((
            (labels.get(r["kind"], "Person"), r["full_name"]), ("Position", r["title"]), ("Abteilung", r["department"]),
            ("Firma", r["company"]), ("Standort", r["location"]), ("Durchwahl", r["ext"]), ("Telefon", r["landline"]),
            ("Mobil", r["mobile"]), ("Kurzwahl", r["speed_dial"]), ("Fax", r["fax"]), ("E-Mail", r["email"]),
            ("Anlaufstelle für", ", ".join(f"Abteilung {name}" for name in sorted(serves.get(r["id"], []))))))
        if r["topics"]:  # zuerst, wofür die Person zuständig ist (siehe topics.ASK)
            body = f"{topics.ASK}? {topics.responsible(r['name'], r['topics'], contact)}\n{body}"
        elif contact:
            body = f"{body}\n{topics.help_text(contact)}"
        items.append(Item(str(r["id"]), r["full_name"], _place("Telefonliste", r["company"], r["department"]),
                          [(r["full_name"], body)]))
    return items


def _stellen(positions) -> list[str]:
    return [f"- {stelle.title}: {', '.join([p['full_name'] for p in stelle.people] + ['unbesetzt'] * len(stelle.vacant)) or 'unbesetzt'}"
            for stelle in positions]


def _posts(posts) -> list[str]:
    return [f"- {post.name}: {post.person_name or 'unbesetzt'}" for post in posts]


async def _org(conn: AsyncConnection, settings: Settings) -> list[Item]:
    """Je Abteilung und je Gesellschaft ein Dokument: wozu sie gehört, wer sie leitet, ihre Stellen mit den Personen,
    ihre Positionen und was unter ihr steht. Ausgeblendete Abteilungen, Gesellschaften und Personen fehlen wie im
    Organigramm (der Aufbau lässt sie weg)."""
    from app.web.org_pages import _units  # der Aufbau, wie ihn die Seite zeigt; erst hier, sonst im Kreis importiert

    _roots, by_id, _company_roots, companies, _all_posts = await _units(conn)
    extra = {r.id: r for r in await conn.execute(text(
        "SELECT u.id, u.description, d.name AS deputy FROM org_units u "
        "LEFT JOIN org_people d ON d.id = u.deputy_id AND NOT d.hidden"))}
    notes = {r.id: r.description for r in await conn.execute(text("SELECT id, description FROM org_companies"))}
    on = await _topics_on(conn)
    contacts = await topics.unit_contacts(conn) if on else {}
    person_topics = await topics.all_topics(conn) if on else {}
    duties: dict[int, list[str]] = {}  # Abteilung -> wofür ihre Personen zuständig sind
    for p in await conn.execute(text(
            f"SELECT unit_id, {titles.sql('org_people')} AS name, lower(email) AS email FROM org_people "
            "WHERE unit_id IS NOT NULL AND email <> '' "
            "AND NOT hidden AND NOT vacant ORDER BY lower(name)")):
        if person_topics.get(p.email):
            duties.setdefault(p.unit_id, []).append(
                f"- {topics.responsible(p.name, person_topics[p.email], contacts.get(p.unit_id))}")
    matrix: dict[int, list[str]] = {}
    for m in await conn.execute(text(
            "SELECT m.unit_id, m.label, coalesce(t.name, c.name) AS target FROM org_matrix m "
            "LEFT JOIN org_units t ON t.id = m.target_unit_id LEFT JOIN org_companies c ON c.id = m.target_company_id")):
        if m.target:
            matrix.setdefault(m.unit_id, []).append(f"{m.target} ({m.label})" if m.label else m.target)

    def above(node) -> str:
        if node is None:
            return ""
        kind, ident = node
        return by_id[ident].name if kind == "u" else companies[ident].name

    def company_name(unit) -> str:
        name, _, company = unit.label.partition(" · ")
        return company

    items = []
    for unit in by_id.values():
        lead = f"{unit.lead_full} ({unit.lead_title})" if unit.lead_full and unit.lead_title else unit.lead_full or ""
        info = extra.get(unit.id)
        body = _lines((("Abteilung", unit.name), ("Gesellschaft", company_name(unit)), ("Gehört zu", above(unit.above)),
                       ("Leitung", lead), ("Stellvertretung", info.deputy if info else ""), ("Standort", unit.location),
                       ("Mitarbeitende", str(unit.total) if unit.total else ""),
                       ("Unterabteilungen", ", ".join(child.name for child in unit.children)),
                       ("Fachlich zuständig für", ", ".join(matrix.get(unit.id, []))),
                       ("Allgemeine Anlaufstelle", topics.describe(contacts[unit.id]) if unit.id in contacts else ""),
                       ("Beschreibung", info.description.strip() if info else "")))
        sections = [(unit.name, body)]
        if duties.get(unit.id):  # jede Person mit der Anlaufstelle im selben Satz: Die KI nennt dann beide
            sections.append(("Ansprechpartner", "\n".join([f"{topics.ASK} in der Abteilung {unit.name}?",
                                                            *duties[unit.id]])))
        if unit.positions:
            sections.append(("Stellen", f"Stellen der Abteilung {unit.name}:\n" + "\n".join(_stellen(unit.positions))))
        if unit.posts:
            sections.append(("Positionen", f"Positionen der Abteilung {unit.name}:\n" + "\n".join(_posts(unit.posts))))
        items.append(Item(f"u:{unit.id}", unit.name, _place("Organigramm", company_name(unit)), sections))
    for company in companies.values():
        parent = companies[company.above].name if company.above in companies else ""
        body = _lines((("Gruppe" if company.group else "Gesellschaft", company.name), ("Gehört zu", parent),
                       ("Standort", company.location), ("Mitarbeitende", str(company.total) if company.total else ""),
                       ("Tochtergesellschaften", ", ".join(child.name for child in company.children)),
                       ("Abteilungen", ", ".join(unit.name for unit in company.units)),
                       ("Beschreibung", (notes.get(company.id) or "").strip())))
        sections = [(company.name, body)]
        if company.positions:
            sections.append(("Geschäftsführung", f"Leitung von {company.name}:\n" + "\n".join(_stellen(company.positions))))
        if company.posts:
            sections.append(("Positionen", f"Positionen in {company.name}:\n" + "\n".join(_posts(company.posts))))
        items.append(Item(f"c:{company.id}", company.name, _place("Organigramm", parent), sections))
    return items


async def _forms(conn: AsyncConnection, settings: Settings) -> list[Item]:
    """Laufende Umfragen und Antragsformulare: Titel, Beschreibung, Frist und die Fragen. Antworten stehen nie im Index."""
    questions: dict[int, list[str]] = {}
    for q in await conn.execute(text(
            f"SELECT q.form_id, q.kind, q.label FROM form_questions q JOIN forms f ON f.id = q.form_id WHERE {forms.RUNNING} "
            "ORDER BY q.form_id, q.position")):
        questions.setdefault(q.form_id, []).append(f"{q.label}:" if q.kind == "abschnitt" else f"- {q.label}")
    items = []
    for f in await conn.execute(text(
            f"SELECT f.id, f.title, f.description, f.deadline, f.approval, f.anonymous FROM forms f WHERE {forms.RUNNING} ORDER BY f.id")):
        what = "Antrag" if f.approval else "Umfrage"
        body = _lines(((what, f.title), ("Frist", f"{f.deadline:%d.%m.%Y}" if f.deadline else ""),
                       ("Antworten", "anonym" if f.anonymous else ""), ("Beschreibung", f.description.strip())))
        sections = [(f.title, body)]
        if questions.get(f.id):
            sections.append(("Fragen", f"Fragen {'im Antrag' if f.approval else 'der Umfrage'} „{f.title}“:\n" + "\n".join(questions[f.id])))
        items.append(Item(str(f.id), f.title, _place("Umfragen und Anträge", "Anträge" if f.approval else "Umfragen"), sections))
    return items


async def _owners(conn: AsyncConnection, settings: Settings) -> list[Item]:
    """Je Ort (Verzeichnis, SharePoint-Seite, Team, Gruppe) seine Dateneigentümer, wie die Liste sie allen zeigt:
    ohne ausgeblendete Orte, ohne ausgeblendete Mobilnummern."""
    items = []
    for r in await owners.list_rows(conn, settings, editor=False):
        if r["hidden"] or not r["id"]:
            continue
        people = [", ".join(part for part in (o["name"], o["email"], f"Telefon {o['phone']}" if o["phone"] else "",
                                             f"Mobil {o['mobile']}" if o["mobile"] else "") if part) for o in r["owners"]]
        body = _lines(((r["kind_label"], r["name"]), ("Ort", r["path"]), ("Hinweis", r["note"].strip()),
                       ("Dateneigentümer", "; ".join(people) or "nicht eingetragen")))
        items.append(Item(str(r["id"]), r["name"], _place("Dateneigentümer", r["kind_label"]), [(r["name"], body)]))
    return items


def _when(start: datetime, end: datetime | None, planned: bool) -> str:
    first, last = start.astimezone(), end.astimezone() if end else None
    if last is None:
        return f"{'ab' if planned else 'seit'} {first:%d.%m.%Y %H:%M}"
    if first.date() == last.date():
        return f"{first:%d.%m.%Y %H:%M}–{last:%H:%M}"
    return f"{first:%d.%m.%Y %H:%M} – {last:%d.%m.%Y %H:%M}"


def _incident_lines(rows: list[dict]) -> str:
    return "\n".join(f"- {i['kind_label']} {_when(i['started_at'], i['ended_at'], i['planned'])}: "
                     + " – ".join(part for part in (i["title"], i["description"].strip()) if part) for i in rows)


async def _it(conn: AsyncConnection, settings: Settings) -> list[Item]:
    """Je System der IT-Infrastruktur: Beschreibung, Stand, laufende Störungen, geplante Wartungen und was in den
    letzten Wochen war. Zeiten stehen als Zeitpunkt da, nicht als Dauer: Sonst änderte sich der Text laufend."""
    now = datetime.now().astimezone()
    found: dict[int, list[dict]] = {}
    for i in await it.incidents(conn, now - timedelta(days=IT_PAST_DAYS), now + timedelta(days=365)):
        found.setdefault(i["system_id"], []).append(i)
    states = {"ok": "in Betrieb", "ausfall": "Ausfall", "beeintraechtigung": "gestört", "wartung": "in Wartung"}
    items = []
    for s in await conn.execute(text(
            "SELECT id, name, category, description FROM it_systems WHERE active ORDER BY id")):
        own = found.get(s.id, [])
        running = [i for i in own if i["open"]]
        state = next((k for k in ("ausfall", "beeintraechtigung", "wartung") if k in {i["kind"] for i in running}), "ok")
        body = _lines((("System", s.name), ("Kategorie", s.category), ("Stand", states[state]),
                       ("Beschreibung", s.description.strip())))
        sections = [(s.name, body)]
        for heading, rows in (("Aktuell", running), ("Geplant", [i for i in own if i["planned"]][::-1]),
                              ("Verlauf", [i for i in own if not i["open"] and not i["planned"]][:20])):
            if rows:
                sections.append((heading, f"{heading} bei {s.name}:\n{_incident_lines(rows)}"))
        items.append(Item(str(s.id), s.name, _place("IT-Infrastruktur", s.category), sections))
    return items


LOADERS = {NEWS: _news, CONTACT: _contacts, ORG: _org, FORM: _forms, OWNER: _owners, IT: _it}


# --- Index angleichen -----------------------------------------------------------------------------------
async def _source(conn: AsyncConnection, kind: str):
    """Die Quelle dieser Art, bei Bedarf angelegt (eingeschaltet, für alle Angemeldeten)."""
    source = (await conn.execute(text("SELECT id, enabled FROM sources WHERE kind = :k"), {"k": kind})).one_or_none()
    if source is None:
        source = (await conn.execute(text(
            "INSERT INTO sources (kind, name, root, min_role, enabled) SELECT :k, CASE WHEN EXISTS (SELECT 1 FROM "
            "sources WHERE name = :n) THEN :n || ' (Intranet)' ELSE :n END, '', 'leser', true RETURNING id, enabled"),
            {"k": kind, "n": NAMES[kind]})).one()
    return source


async def _write(conn: AsyncConnection, source_id: int, kind: str, item: Item) -> None:
    document_id = (await conn.execute(text(
        "INSERT INTO documents (source_id, path, filename, ext, size_bytes, mtime, sha256, status, location, indexed_at) "
        "VALUES (:s, :p, :n, :e, 0, now(), :v, 'ok', :loc, now()) ON CONFLICT (source_id, path) DO UPDATE SET "
        "filename = EXCLUDED.filename, mtime = now(), sha256 = EXCLUDED.sha256, status = 'ok', error = NULL, "
        "location = EXCLUDED.location, indexed_at = now() RETURNING id"),
        {"s": source_id, "p": item.path, "n": item.title[:500], "e": kind, "v": item.digest, "loc": item.location})).scalar_one()
    await conn.execute(text("DELETE FROM chunks WHERE document_id = :d"), {"d": document_id})
    for order, (heading, body) in enumerate(item.sections):
        await conn.execute(text(
            "INSERT INTO chunks (document_id, ord, heading_path, page, text, token_count) VALUES (:d, :o, :h, NULL, :t, :n)"),
            {"d": document_id, "o": order, "h": item.title if heading == item.title else f"{item.title} > {heading}",
             "t": body[:TEXT_MAX], "n": max(1, int(len(body.split()) * 1.4))})


async def refresh(conn: AsyncConnection, settings: Settings, kinds: tuple[str, ...] = KINDS) -> dict[str, int]:
    """Den Index an den Bestand angleichen. Liefert je Art, wie viele Dokumente geschrieben oder entfernt wurden."""
    await conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LOCK_KEY})
    changed = {}
    for kind in kinds:
        source = await _source(conn, kind)
        items = {item.path: item for item in await LOADERS[kind](conn, settings)} if source.enabled else {}
        known = {row.path: row.sha256 for row in await conn.execute(
            text("SELECT path, sha256 FROM documents WHERE source_id = :s"), {"s": source.id})}
        gone = [path for path in known if path not in items]
        if gone:
            await conn.execute(text("DELETE FROM documents WHERE source_id = :s AND path = ANY(:p)"),
                               {"s": source.id, "p": gone})
        written = 0
        for path, item in items.items():
            if known.get(path) != item.digest:
                await _write(conn, source.id, kind, item)
                written += 1
        changed[kind] = written + len(gone)
    return changed


def kick(app) -> None:
    """Nach einer Änderung im Produkt (Nachricht, Formular, Dateneigentümer, System, Störung): nicht auf den nächsten
    Lauf warten."""
    event = getattr(app.state, "productindex_event", None)
    if event is not None:
        event.set()


async def loop(app) -> None:
    """Im Hintergrund: den Index regelmäßig und nach kick() angleichen."""
    event = app.state.productindex_event = asyncio.Event()
    await asyncio.sleep(20)
    while True:
        event.clear()
        try:
            if (await licensing.current(app)).valid:  # ohne Lizenz arbeitet auch im Hintergrund nichts
                async with app.state.engine.begin() as conn:
                    changed = await refresh(conn, app.state.settings)
                if any(changed.values()):
                    log.info("Angaben aus dem Produkt im Index angeglichen", extra=changed)
        except Exception as exc:  # die Schleife darf nicht enden
            log.error("Angleichen des Index fehlgeschlagen", exc_info=exc)
        try:
            await asyncio.wait_for(event.wait(), INTERVAL_S)
            await asyncio.sleep(1)  # geweckt aus einer laufenden Anfrage: Ihre Änderung ist dann gespeichert
        except TimeoutError:
            pass
