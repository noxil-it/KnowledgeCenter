"""Berechtigungen: Gruppen, einzeln vergebbare Rechte und Module.

- **Gruppen** legt ein Administrator an. Mitglieder sind von Hand eingetragene Benutzer und alle, die bei der
  Anmeldung eine der zugeordneten Gruppen aus dem Verzeichnis mitbringen (user_group_directory; Microsoft 365:
  Objekt-ID, Active Directory: Name; beliebig viele je Gruppe), dazu alle, die zu einer der eingetragenen
  Abteilungen gehören (user_group_departments).
- **Standardgruppen** gibt es immer: Leser (alle Angemeldeten), Redakteure und Administratoren (STANDARD_GROUPS,
  Kennzeichen `system_key`). Sie lassen sich umbenennen, aber nicht löschen. Wer zu Redakteuren oder
  Administratoren gehört, steht am Konto (`users.role`, gesetzt unter Benutzer oder aus dem Verzeichnis); in der
  Oberfläche gibt es dafür nur Gruppen, keine Rollen.
- **Rechte** werden an Gruppen, Abteilungen oder einzelne Benutzer vergeben. Administratoren haben immer alle
  Rechte.
- **Abteilung** einer Person (DEPARTMENT_SQL): aus dem Organigramm, sonst aus der Telefonliste, zugeordnet über die
  E-Mail-Adresse des Kontos. Wer Organigramm oder Telefonliste bearbeiten darf, bestimmt damit, wer zu einer
  Abteilung gehört, und so auch, wer deren Gruppen und Rechte bekommt.
- **Module** sind an, aus oder im Testbetrieb. Im Testbetrieb sieht ein Modul nur, wer dafür eingetragen ist
  (Recht `modul.<Schlüssel>`), und jeder Administrator. Ein ausgeschaltetes Modul sieht niemand.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

# Schlüssel, Modul, Beschriftung
RIGHTS = (
    ("apps.edit", "start", "Anwendungen der Startseite bearbeiten (Kacheln für alle oder eine Abteilung)"),
    ("news.write", "nachrichten", "Nachrichten erstellen, veröffentlichen und bearbeiten"),
    ("board.edit", "brett", "Schwarzes Brett verwalten (Seiten, Inhalte, Anzeige ohne Anmeldung)"),
    ("spaces.manage", "bereiche", "Bereiche anlegen und verwalten (Name, Rechte, Löschen)"),
    ("forms.create", "umfragen", "Umfragen erstellen und veröffentlichen"),
    ("requests.create", "antraege", "Antragsformulare erstellen und veröffentlichen"),
    ("catalogs.edit", "antraege", "Kataloge pflegen"),
    ("phones.edit", "telefonliste", "Telefonliste bearbeiten"),
    ("phones.export", "telefonliste", "Telefonliste drucken und exportieren"),
    ("owners.edit", "dateneigentuemer", "Dateneigentümer eintragen und bearbeiten"),
    ("permreq.create", "berechtigungsantraege", "Berechtigungen beantragen"),
    ("permreq.manage", "berechtigungsantraege", "Berechtigungsanträge umsetzen und verwalten"),
    ("it.view", "it", "IT-Infrastruktur ansehen"),
    ("it.manage", "it", "Systeme, Störungen und Wartungen pflegen"),
    ("search.stats", "suche", "Auswertung der Suche ansehen"),
    ("docs.edit", "dokumente", "Dokumente hochladen und bearbeiten"),
    ("docs.responsible", "dokumente", "Überprüfungen einrichten und Verantwortliche ändern"),
    ("org.edit", "organigramm", "Organigramm bearbeiten"),
    ("processes.edit", "prozesse", "Prozesse erstellen und bearbeiten"),
    ("processes.release", "prozesse", "Prozesse freigeben"),
    ("ack.manage", "kenntnisnahme", "Kenntnisnahme verlangen und auswerten"),
    ("actions.manage", "massnahmen", "Maßnahmen anlegen, zuweisen und alle sehen"),
)
RIGHT_KEYS = {key for key, _module, _label in RIGHTS}
MODULES = (("nachrichten", "Nachrichten"), ("brett", "Schwarzes Brett"),
           ("bereiche", "Bereiche"), ("umfragen", "Umfragen"), ("antraege", "Anträge"),
           ("telefonliste", "Telefonliste"), ("dateneigentuemer", "Dateneigentümer"),
           ("berechtigungsantraege", "Berechtigungsanträge"), ("it", "IT-Infrastruktur"),
           ("suche", "Fragen & Suchen"), ("dokumente", "Dokumente"), ("organigramm", "Organigramm"),
           ("taetigkeitsfelder", "Tätigkeitsfelder"),
           ("prozesse", "Prozesse"), ("ueberpruefungen", "Überprüfungen"), ("kenntnisnahme", "Kenntnisnahme"), ("massnahmen", "Maßnahmen"))
MODULE_LABELS = dict(MODULES)
# wozu ein Recht gehört: ein Modul oder die Startseite (die ist kein Modul, sie lässt sich nicht abschalten)
RIGHT_AREAS = {"start": "Start", **MODULE_LABELS}
DEFAULT_OFF = frozenset({"kenntnisnahme", "berechtigungsantraege", "brett"})  # zuschaltbare Module: aus, bis die Verwaltung sie einschaltet
STATES = (("an", "an"), ("test", "Testbetrieb"), ("aus", "aus"))
# Standardgruppen: Kennzeichen (zugleich der Wert von users.role), Name und Beschreibung bei der Anlage
STANDARD_GROUPS = (("leser", "Leser", "Alle angemeldeten Benutzer"), ("redakteur", "Redakteure", "Pflegen Inhalte"),
                   ("admin", "Administratoren", "Haben immer alle Rechte und verwalten die Anwendung"))
STANDARD_LABELS = {key: name for key, name, _description in STANDARD_GROUPS}
# Dienstkonten der Schnittstelle (app/apikeys.py) stehen in users mit diesem auth_provider. Sie haben Gruppen und
# Rechte wie Benutzer, sind aber keine Menschen: Mitteilungen und Empfängerzahlen lassen sie aus (HUMAN).
SERVICE_PROVIDER = "api"
HUMAN = f"auth_provider <> '{SERVICE_PROVIDER}'"
# Welcher Pfad zu welchem Modul gehört. Einzelne Dokumente (/dokumente/<Nummer>/…) bleiben erreichbar, auch wenn
# der Reiter Dokumente aus ist: Suche, Bereiche und Prozesse verweisen darauf.
MODULE_PREFIXES = (("/nachrichten", "nachrichten"), ("/brett", "brett"), ("/bereiche", "bereiche"),
                   # ein einzelnes Formular (/formulare/<Nummer>) gehört je nach Art zu Umfragen oder Anträgen: Das
                   # prüft die Seite, sobald sie es geladen hat (form_pages._form)
                   ("/umfragen", "umfragen"), ("/antraege", "antraege"), ("/formulare/antrag", "antraege"),
                   ("/telefonliste", "telefonliste"), ("/dateneigentuemer", "dateneigentuemer"),
                   ("/berechtigungsantraege", "berechtigungsantraege"),
                   ("/it-infrastruktur", "it"), ("/suchen", "suche"),
                   ("/api/search", "suche"), ("/api/answer", "suche"), ("/api/feedback", "suche"),
                   ("/ablage", "dokumente"), ("/organigramm", "organigramm"), ("/prozesse", "prozesse"),
                   ("/ueberpruefungen", "ueberpruefungen"), ("/kenntnisnahme", "kenntnisnahme"),
                   ("/massnahmen", "massnahmen"), ("/taetigkeitsfelder", "taetigkeitsfelder"),
                   # Schnittstelle für andere Programme (app/api/v1): dieselben Module
                   ("/api/v1/news", "nachrichten"), ("/api/v1/spaces", "bereiche"), ("/api/v1/pages", "bereiche"),
                   ("/api/v1/forms", "umfragen"), ("/api/v1/phones", "telefonliste"),
                   ("/api/v1/owners", "dateneigentuemer"), ("/api/v1/it", "it"), ("/api/v1/search", "suche"),
                   ("/api/v1/org", "organigramm"), ("/api/v1/processes", "prozesse"),
                   ("/api/v1/documents", "dokumente"), ("/api/v1/reviews", "ueberpruefungen"))
# Quellenarten der Suche, die zu einem Modul gehören: Ist es zu, erscheinen ihre Treffer nicht. Formulare gehören
# je nach Art zu Umfragen oder Anträgen (FORM_MODULES): Die Quellenart fällt erst weg, wenn beide zu sind; ist nur
# eines zu, blendet die Suche dessen Formulare aus (AccessScope.forms).
FORM_MODULES = ("umfragen", "antraege")
SOURCE_MODULES = {"seite": ("bereiche",), "prozess": ("prozesse",), "nachricht": ("nachrichten",),
                  "kontakt": ("telefonliste",), "organigramm": ("organigramm",), "formular": FORM_MODULES,
                  "eigentuemer": ("dateneigentuemer",), "it": ("it",)}
# Quellenarten, die zusätzlich ein Recht brauchen: Die IT-Infrastruktur sieht nur, wer sie ansehen darf
SOURCE_RIGHTS = {"it": "it.view"}

MAX_DIRECTORY = 50  # so viele Gruppen aus dem Verzeichnis lassen sich einer Gruppe zuordnen
MAX_DEPARTMENTS = 30  # so viele Abteilungen lassen sich einer Gruppe zuordnen


# Die E-Mail-Adresse des Kontos `u`, klein – aber nur eine, die das Verzeichnis oder die Verwaltung eingetragen
# hat. Über die Adresse hängen Abteilung, Standort, der eigene Eintrag der Telefonliste, Tätigkeitsfelder und die
# Rolle als Vorgesetzter, Eigentümer einer Berechtigungsgruppe oder Dateneigentümer am Konto. Eine unter „Mein
# Konto“ selbst eingetragene Adresse (email_self) dient nur für Mitteilungen: Sonst trüge sich jemand die absehbare
# Adresse einer Person ein, die noch nirgends geführt wird, und bekäme all das, sobald sie eingetragen wird (B-59).
PROVEN_EMAIL = "(CASE WHEN u.email_self THEN NULL ELSE lower(u.email) END)"


def profile_value(column: str) -> str:
    """SQL: Abteilung (`department`) oder Standort (`location`) des Kontos `u`, leer, wenn unbekannt. Aus dem
    Organigramm (bei der Abteilung die Einheit der Person), sonst aus der Telefonliste; zugeordnet über die
    E-Mail-Adresse, soweit sie belegt, wer das Konto ist (PROVEN_EMAIL)."""
    org = "coalesce(un.name, p.department)" if column == "department" else "p.location"
    return (f"coalesce((SELECT nullif({org}, '') FROM org_people p LEFT JOIN org_units un ON un.id = p.unit_id "
            f"WHERE p.email <> '' AND lower(p.email) = {PROVEN_EMAIL} ORDER BY p.id LIMIT 1), "
            f"(SELECT nullif(e.{column}, '') FROM phone_entries e WHERE e.email <> '' AND lower(e.email) = {PROVEN_EMAIL} "
            "ORDER BY e.id LIMIT 1), '')")


DEPARTMENT_SQL = profile_value("department")

# `u` ist die Zeile aus users, `g` die aus user_groups
MEMBER = ("(EXISTS (SELECT 1 FROM user_group_members m WHERE m.group_id = g.id AND m.user_id = u.id) "
          "OR EXISTS (SELECT 1 FROM user_group_directory gd WHERE gd.group_id = g.id AND gd.directory_key = ANY(u.groups)) "
          # Abteilungen der Gruppe; die Abteilung des Kontos wird nur gesucht, wenn die Gruppe welche hat
          f"OR EXISTS (SELECT 1 FROM user_group_departments ga WHERE ga.group_id = g.id AND lower(ga.department) = lower({DEPARTMENT_SQL})) "
          # Standardgruppen: zu „Leser“ gehören alle, zu den anderen, wer am Konto so eingetragen ist
          "OR g.system_key = 'leser' OR (g.system_key <> '' AND g.system_key = u.role))")
# Rechte eines Benutzers als text[] (ohne die, die Administratoren ohnehin haben)
RIGHTS_SQL = (
    "(SELECT coalesce(array_agg(DISTINCT r.right_key), '{}') FROM right_grants r WHERE "
    "(r.kind = 'benutzer' AND r.value = CAST(u.id AS text)) "
    f"OR (r.kind = 'abteilung' AND lower(r.value) = lower({DEPARTMENT_SQL})) "
    f"OR (r.kind = 'gruppe' AND EXISTS (SELECT 1 FROM user_groups g WHERE CAST(g.id AS text) = r.value AND {MEMBER})))")
# Hat der Benutzer mit Überprüfungen zu tun: verantwortlich, als Prüfer eingetragen oder in einer prüfenden Gruppe
HAS_REVIEWS_SQL = (
    "(EXISTS (SELECT 1 FROM reviews rv JOIN documents rd ON rd.id = rv.document_id WHERE rd.responsible_id = u.id) "
    "OR EXISTS (SELECT 1 FROM review_reviewers rr WHERE rr.user_id = u.id) "
    f"OR EXISTS (SELECT 1 FROM review_groups rg JOIN user_groups g ON g.id = rg.group_id WHERE {MEMBER}))")
# Namen der Gruppen eines Benutzers, klein geschrieben (für Zielgruppen neben den Gruppen aus dem Verzeichnis)
GROUP_NAMES_SQL = f"ARRAY(SELECT lower(g.name) FROM user_groups g WHERE {MEMBER})"


def module_of(path: str) -> str | None:
    if path == "/dokumente":
        return "dokumente"
    return next((module for prefix, module in MODULE_PREFIXES if path == prefix or path.startswith(prefix + "/")), None)


async def module_states(conn: AsyncConnection) -> dict[str, str]:
    """Stand jedes Moduls. Ohne Eintrag gilt „an“, bei zuschaltbaren Modulen (DEFAULT_OFF) „aus“."""
    states = {key: "aus" if key in DEFAULT_OFF else "an" for key, _label in MODULES}
    states.update({r.key: r.state for r in await conn.execute(text("SELECT key, state FROM modules"))})
    return states


def closed_modules(states: dict[str, str], is_admin: bool, rights: frozenset[str]) -> frozenset[str]:
    """Module, die diese Person nicht sieht: ausgeschaltete und solche im Testbetrieb, für die sie nicht eingetragen ist."""
    return frozenset(key for key, _label in MODULES
                     if states.get(key, "an") == "aus"
                     or (states.get(key, "an") == "test" and not (is_admin or f"modul.{key}" in rights)))


async def groups(conn: AsyncConnection) -> list[dict]:
    rows = (await conn.execute(text(
        "SELECT g.id, g.name, g.description, g.system_key, "
        f"(SELECT count(*) FROM users u WHERE u.active AND {MEMBER}) AS members FROM user_groups g "
        # zuerst die Standardgruppen (Leser, Redakteure, Administratoren), dann die eigenen nach Namen
        "ORDER BY array_position(ARRAY['leser', 'redakteur', 'admin'], g.system_key), lower(g.name)"))).mappings().all()
    linked = await directory_links(conn)
    departments = await group_departments(conn)
    return [{**r, "directory": linked.get(r["id"], []), "departments": departments.get(r["id"], [])} for r in rows]


async def group_departments(conn: AsyncConnection) -> dict[int, list[str]]:
    """Abteilungen je Gruppe: Wer dazugehört, ist Mitglied."""
    found: dict[int, list[str]] = {}
    for r in await conn.execute(text("SELECT group_id, department FROM user_group_departments ORDER BY lower(department)")):
        found.setdefault(r.group_id, []).append(r.department)
    return found


async def set_departments(conn: AsyncConnection, group_id: int, departments: list[str]) -> list[str]:
    """Die Abteilungen einer Gruppe ersetzen. Doppelte (ohne Groß- und Kleinschreibung) und Leere fallen weg, es
    bleiben höchstens MAX_DEPARTMENTS. Liefert die Namen, wie sie jetzt gelten."""
    names: dict[str, str] = {}
    for raw in departments:
        name = " ".join((raw or "").split())[:120]
        if name and len(names) < MAX_DEPARTMENTS:
            names.setdefault(name.lower(), name)
    await conn.execute(text("DELETE FROM user_group_departments WHERE group_id = :g"), {"g": group_id})
    for name in names.values():
        await conn.execute(text("INSERT INTO user_group_departments (group_id, department) VALUES (:g, :d)"),
                           {"g": group_id, "d": name})
    return sorted(names.values(), key=str.lower)


async def directory_links(conn: AsyncConnection, group_id: int | None = None) -> dict[int, list[dict]]:
    """Zugeordnete Gruppen aus dem Verzeichnis je Gruppe: Schlüssel (klein geschrieben) und Name zur Anzeige."""
    found: dict[int, list[dict]] = {}
    for r in await conn.execute(text(
            "SELECT group_id, directory_key, coalesce(nullif(label, ''), directory_key) AS label FROM user_group_directory "
            "WHERE CAST(:g AS integer) IS NULL OR group_id = :g ORDER BY lower(coalesce(nullif(label, ''), directory_key)), "
            "directory_key"), {"g": group_id}):
        found.setdefault(r.group_id, []).append({"key": r.directory_key, "label": r.label})
    return found


async def set_directory(conn: AsyncConnection, group_id: int, entries: list[tuple[str, str]]) -> list[str]:
    """Die Gruppen aus dem Verzeichnis einer Gruppe ersetzen: (Schlüssel, Name). Doppelte und Leere fallen weg, es
    bleiben höchstens MAX_DIRECTORY. Liefert die Namen, wie sie jetzt gelten."""
    kept: dict[str, str] = {}
    for key, label in entries:
        key = key.strip().lower()[:200]
        if key and key not in kept and len(kept) < MAX_DIRECTORY:
            kept[key] = " ".join(label.split())[:200] or key
    await conn.execute(text("DELETE FROM user_group_directory WHERE group_id = :g"), {"g": group_id})
    for key, label in kept.items():
        await conn.execute(text("INSERT INTO user_group_directory (group_id, directory_key, label) VALUES (:g, :k, :l)"),
                           {"g": group_id, "k": key, "l": label})
    return sorted(kept.values(), key=str.lower)


async def standard_labels(conn: AsyncConnection) -> dict[str, str]:
    """Namen der Standardgruppen je Kennzeichen (leser, redakteur, admin). Fehlt eine, etwa in einem Bestand, der an
    der Migration vorbei entstanden ist, wird sie angelegt."""
    found = {r.system_key: r.name for r in await conn.execute(text(
        "SELECT system_key, name FROM user_groups WHERE system_key <> ''"))}
    for key, name, description in STANDARD_GROUPS:
        if key not in found:
            found[key] = (await conn.execute(text(
                "INSERT INTO user_groups (name, description, system_key) SELECT CASE WHEN EXISTS (SELECT 1 FROM user_groups "
                "WHERE name = :n) THEN :n || ' (Standard)' ELSE :n END, :d, :k RETURNING name"),
                {"n": name, "d": description, "k": key})).scalar_one()
    return found


async def member_ids(conn: AsyncConnection, group_id: int) -> list[int]:
    """Aktive Mitglieder einer Gruppe: von Hand eingetragen, über eine zugeordnete Gruppe aus dem Verzeichnis oder
    über ihre Abteilung."""
    return list((await conn.execute(text(
        f"SELECT u.id FROM users u, user_groups g WHERE g.id = :g AND u.active AND {MEMBER} ORDER BY u.id"),
        {"g": group_id})).scalars())


async def grants(conn: AsyncConnection) -> dict[str, list[dict]]:
    """Vergebene Rechte je Schlüssel, mit Beschriftung des Empfängers."""
    rows = (await conn.execute(text(
        "SELECT r.right_key, r.kind, r.value, coalesce(g.name, u.display_name) AS name FROM right_grants r "
        "LEFT JOIN user_groups g ON r.kind = 'gruppe' AND CAST(g.id AS text) = r.value "
        "LEFT JOIN users u ON r.kind = 'benutzer' AND CAST(u.id AS text) = r.value "
        "ORDER BY array_position(ARRAY['gruppe', 'abteilung', 'benutzer'], r.kind), lower(coalesce(g.name, u.plain_name, r.value))"))).mappings().all()
    found: dict[str, list[dict]] = {}
    for r in rows:
        if r["kind"] == "abteilung":
            label = f"Abteilung: {r['value']}"
        else:
            label = f"{'Gruppe' if r['kind'] == 'gruppe' else 'Benutzer'}: {r['name'] or 'gelöscht'}"
        found.setdefault(r["right_key"], []).append({"kind": r["kind"], "value": r["value"], "label": label})
    return found
