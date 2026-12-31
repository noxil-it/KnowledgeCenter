"""Anträge (C-303): zwei Vorlagen für Antragsformulare – Berechtigung beantragen, Ausstattung bestellen

Revision ID: 0127
"""

import json

from alembic import op
from sqlalchemy import text

revision = "0127"
down_revision = "0126"
branch_labels = None
depends_on = None

PERMISSION, SHOP, CATALOG = "Berechtigung beantragen", "Ausstattung bestellen", "Ausstattung (Beispiel)"
# Wer umsetzt, weiß erst die Installation: Die Vorlagen nennen die Standardgruppe, die es immer gibt.
GROUP = "Administratoren"
NEW_PERSON = {"match": "alle", "conditions": [{"on": 1, "op": "ja", "value": ""}]}  # „Für wen“ nennt eine neue Person

# Vorlage: Titel, Beschreibung, ins Protokoll, Fragen (Art, Bezeichnung, Pflicht, config), Schritte
# Die Datengrundlage „beide“ passt sich beim Verwenden an die eingerichteten Verzeichnisse an (formpicks.fit).
TEMPLATES = [
    {"title": PERMISSION, "audited": True,
     "description": "Mitgliedschaft in Gruppen des Verzeichnisses. Über jede Gruppe entscheidet, wer dafür zuständig "
                    "ist; danach wird sie eingetragen.",
     "questions": [
         ("person", "Für wen", True, {"source": "beide", "allow_new": True, "informed": True}),
         ("datum", "Eintritt am", False, {"show": NEW_PERSON}),
         ("text", "Funktion", False, {"show": NEW_PERSON}),
         ("eintraege", "Welche Gruppen", True, {"source": "beide", "like": True}),
         ("text", "Begründung", True, {})],
     "steps": [
         {"kind": "kenntnisnahme", "title": "Neues Konto anlegen", "applies": "wenn",
          "conditions": [{"on": "frage:1", "op": "ja", "value": ""}], "who": ("gruppe", GROUP)},
         {"kind": "genehmigung", "title": "Genehmigung durch die Dateneigentümer", "remind_days": 3,
          "who": ("eintrag", "")},
         {"kind": "umsetzung", "title": "Umsetzung durch die IT", "remind_days": 3, "can_withdraw": True,
          "who": ("gruppe", GROUP)}]},
    {"title": SHOP, "audited": False,
     "description": "Geräte, Zubehör und Büroausstattung aus dem Katalog. Die Führungskraft gibt frei, ab 1.000 € "
                    "eine zweite Stelle; danach wird beschafft und ausgegeben.",
     "questions": [
         # für wen bestellt wird (vorbelegt: man selbst); die Person sieht den Antrag und erfährt mit, wenn die
         # Ausstattung zur Abholung bereitliegt (C-304)
         ("person", "Für wen", True, {"source": "konten", "allow_new": False, "informed": True}),
         ("eintraege", "Was wird gebraucht", True, {"source": "katalog"}),  # catalog_id: der Katalog von unten
         ("datum", "Benötigt bis", False, {}),
         ("text", "Wofür", True, {})],
     "steps": [
         {"kind": "genehmigung", "title": "Freigabe durch die Führungskraft", "remind_days": 3,
          "who": ("fuehrungskraft", "")},
         {"kind": "genehmigung", "title": "Freigabe ab 1.000 €", "applies": "wenn",
          "conditions": [{"on": "summe", "op": "ab", "value": "100000"}], "who": ("gruppe", GROUP)},
         {"kind": "umsetzung", "title": "Beschaffung und Ausgabe", "button_ok": "Als ausgegeben melden",
          "stages": [{"name": "bestellt", "ready": False, "notice": ""},
                     {"name": "geliefert", "ready": True, "notice": "Zur Abholung bereit"}],
          "who": ("gruppe", GROUP)}]},
]
CATALOG_TEXT = "Beispiel zum Anpassen: Einträge, Preise und Zuständige nach eigenem Bedarf ändern."
# Rubrik, Bezeichnung, Beschreibung, Preis in Cent, Höchstmenge (None: eins)
ENTRIES = [
    ("Geräte", "Notebook", "mit Netzteil", 120000, None),
    ("Geräte", "Bildschirm", "", 25000, 2),
    ("Geräte", "Dockingstation", "", 18000, None),
    ("Geräte", "Mobiltelefon", "", 50000, None),
    ("Zubehör", "Maus und Tastatur", "", 5000, None),
    ("Zubehör", "Headset", "", 8000, None),
    ("Zubehör", "Webcam", "", 6000, None),
    ("Büro", "Bürostuhl", "", 35000, None),
    ("Büro", "Schreibtisch, höhenverstellbar", "", 60000, None),
]

_FORM = "(SELECT id FROM forms WHERE is_template AND owner_id IS NULL AND title = :t ORDER BY id DESC LIMIT 1)"
_STEP = f"(SELECT id FROM form_steps WHERE form_id = {_FORM} AND position = :sp)"
_CATALOG = "(SELECT id FROM catalogs WHERE name = :c ORDER BY id LIMIT 1)"


def seed() -> list[tuple[str, dict]]:
    """Was einzutragen ist, als Anweisungen mit ihren Werten – für die Migration und für die Tests."""
    found: list[tuple[str, dict]] = [
        ("INSERT INTO catalogs (name, description, with_prices, with_quantities) SELECT :c, :d, true, true "
         "WHERE NOT EXISTS (SELECT 1 FROM catalogs WHERE lower(name) = lower(:c))", {"c": CATALOG, "d": CATALOG_TEXT})]
    # Felder und Einträge nur in den eben angelegten Katalog: Gab es einen dieses Namens schon, bleibt er, wie er ist
    empty = f"NOT EXISTS (SELECT 1 FROM catalog_entries WHERE catalog_id = {_CATALOG})"
    for position, (name, kind) in enumerate((("Preis", "preis"), ("Höchstmenge", "menge")), 1):
        found.append((
            f"INSERT INTO catalog_fields (catalog_id, position, name, kind) SELECT {_CATALOG}, :p, :n, :k WHERE {empty} "
            f"AND NOT EXISTS (SELECT 1 FROM catalog_fields WHERE catalog_id = {_CATALOG} AND kind = :k)",
            {"c": CATALOG, "p": position, "n": name, "k": kind}))
    found.append((
        "INSERT INTO catalog_entries (catalog_id, position, name, category, description, price_cents, max_quantity) "
        f"SELECT {_CATALOG}, e.position, e.name, e.category, e.description, e.price_cents, e.max_quantity "
        "FROM jsonb_to_recordset(CAST(:e AS jsonb)) AS e(position int, name text, category text, description text, "
        f"price_cents int, max_quantity int) WHERE {empty} ORDER BY e.position",
        {"c": CATALOG, "e": json.dumps([
            {"position": n, "category": category, "name": name, "description": description, "price_cents": price,
             "max_quantity": most} for n, (category, name, description, price, most) in enumerate(ENTRIES, 1)])}))
    for template in TEMPLATES:
        title = {"t": template["title"]}
        found.append((
            "INSERT INTO forms (title, description, is_template, approval, report, audited) "
            "VALUES (:t, :d, true, true, true, :a)", {**title, "d": template["description"], "a": template["audited"]}))
        for position, (kind, label, required, config) in enumerate(template["questions"], 1):
            catalog = config.get("source") == "katalog"
            found.append((
                "INSERT INTO form_questions (form_id, position, kind, label, required, config) "
                f"VALUES ({_FORM}, :p, :k, :l, :r, CAST(:cfg AS jsonb)"
                + (f" || jsonb_build_object('catalog_id', {_CATALOG})" if catalog else "") + ")",
                {**title, "p": position, "k": kind, "l": label, "r": required, "cfg": json.dumps(config),
                 **({"c": CATALOG} if catalog else {})}))
        for position, step in enumerate(template["steps"], 1):
            found.append((
                "INSERT INTO form_steps (form_id, position, kind, title, need, button_ok, remind_days, applies, match, "
                f"conditions, stages, can_withdraw) VALUES ({_FORM}, :sp, :k, :n, 'einer', :b, :rd, :ap, 'alle', "
                "CAST(:cond AS jsonb), CAST(:st AS jsonb), :w)",
                {**title, "sp": position, "k": step["kind"], "n": step["title"], "b": step.get("button_ok", ""),
                 "rd": step.get("remind_days", 0), "ap": step.get("applies", "immer"),
                 "cond": json.dumps(step.get("conditions", [])), "st": json.dumps(step.get("stages", [])),
                 "w": step.get("can_withdraw", False)}))
            found.append((
                "INSERT INTO form_step_parties (step_id, position, role, who, who_value) "
                f"VALUES ({_STEP}, 1, 'zustaendig', :who, :v)",
                {**title, "sp": position, "who": step["who"][0], "v": step["who"][1]}))
    return found


def unseed() -> list[tuple[str, dict]]:
    return [("DELETE FROM forms WHERE is_template AND owner_id IS NULL AND title = ANY(:t)", {"t": [PERMISSION, SHOP]}),
            ("DELETE FROM catalogs c WHERE c.name = :c AND c.created_by IS NULL AND NOT EXISTS (SELECT 1 FROM "
             "form_questions q WHERE q.config ->> 'source' = 'katalog' AND q.config ->> 'catalog_id' = CAST(c.id AS text))",
             {"c": CATALOG})]


def upgrade() -> None:
    for statement, values in seed():
        op.get_bind().execute(text(statement), values)


def downgrade() -> None:
    for statement, values in unseed():
        op.get_bind().execute(text(statement), values)
