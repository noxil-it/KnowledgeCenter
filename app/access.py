"""Berechtigungen: Gruppen, einzeln vergebbare Rechte und Module.

- **Gruppen** legt ein Administrator an. Mitglieder sind von Hand eingetragene Benutzer und, wenn die Gruppe mit
  einer Gruppe aus dem Verzeichnis verknüpft ist (Microsoft 365: Objekt-ID, Active Directory: Name), alle, die
  diese Gruppe bei der Anmeldung mitbringen.
- **Standardgruppen** gibt es immer: Leser (alle Angemeldeten), Redakteure und Administratoren (STANDARD_GROUPS,
  Kennzeichen `system_key`). Sie lassen sich umbenennen, aber nicht löschen. Wer zu Redakteuren oder
  Administratoren gehört, steht am Konto (`users.role`, gesetzt unter Benutzer oder aus dem Verzeichnis); in der
  Oberfläche gibt es dafür nur Gruppen, keine Rollen.
- **Rechte** werden an Gruppen oder einzelne Benutzer vergeben. Administratoren haben immer alle Rechte.
- **Module** sind an, aus oder im Testbetrieb. Im Testbetrieb sieht ein Modul nur, wer dafür eingetragen ist
  (Recht `modul.<Schlüssel>`), und jeder Administrator. Ein ausgeschaltetes Modul sieht niemand.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

# Schlüssel, Modul, Beschriftung
RIGHTS = (
    ("apps.edit", "start", "Anwendungen der Startseite bearbeiten (Kacheln für alle oder eine Abteilung)"),
    ("news.write", "nachrichten", "Nachrichten erstellen, veröffentlichen und bearbeiten"),
    ("spaces.manage", "bereiche", "Bereiche anlegen und verwalten (Name, Rechte, Löschen)"),
    ("forms.create", "formulare", "Formulare erstellen und veröffentlichen"),
    ("phones.edit", "telefonliste", "Telefonliste bearbeiten"),
    ("phones.export", "telefonliste", "Telefonliste drucken und exportieren"),
    ("owners.edit", "dateneigentuemer", "Dateneigentümer eintragen und bearbeiten"),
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
MODULES = (("nachrichten", "Nachrichten"), ("bereiche", "Bereiche"), ("formulare", "Formulare"),
           ("telefonliste", "Telefonliste"), ("dateneigentuemer", "Dateneigentümer"), ("it", "IT-Infrastruktur"),
           ("suche", "Fragen & Suchen"), ("dokumente", "Dokumente"), ("organigramm", "Organigramm"),
           ("prozesse", "Prozesse"), ("ueberpruefungen", "Überprüfungen"), ("kenntnisnahme", "Kenntnisnahme"), ("massnahmen", "Maßnahmen"))
MODULE_LABELS = dict(MODULES)
# wozu ein Recht gehört: ein Modul oder die Startseite (die ist kein Modul, sie lässt sich nicht abschalten)
RIGHT_AREAS = {"start": "Start", **MODULE_LABELS}
DEFAULT_OFF = frozenset({"kenntnisnahme"})  # zuschaltbare Module: aus, bis die Verwaltung sie einschaltet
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
MODULE_PREFIXES = (("/nachrichten", "nachrichten"), ("/bereiche", "bereiche"), ("/formulare", "formulare"),
                   ("/telefonliste", "telefonliste"), ("/dateneigentuemer", "dateneigentuemer"),
                   ("/it-infrastruktur", "it"), ("/suchen", "suche"),
                   ("/api/search", "suche"), ("/api/answer", "suche"), ("/api/feedback", "suche"),
                   ("/ablage", "dokumente"), ("/organigramm", "organigramm"), ("/prozesse", "prozesse"),
                   ("/ueberpruefungen", "ueberpruefungen"), ("/kenntnisnahme", "kenntnisnahme"),
                   ("/massnahmen", "massnahmen"),
                   # Schnittstelle für andere Programme (app/api/v1): dieselben Module
                   ("/api/v1/news", "nachrichten"), ("/api/v1/spaces", "bereiche"), ("/api/v1/pages", "bereiche"),
                   ("/api/v1/forms", "formulare"), ("/api/v1/phones", "telefonliste"),
                   ("/api/v1/owners", "dateneigentuemer"), ("/api/v1/it", "it"), ("/api/v1/search", "suche"),
                   ("/api/v1/org", "organigramm"), ("/api/v1/processes", "prozesse"),
                   ("/api/v1/documents", "dokumente"), ("/api/v1/reviews", "ueberpruefungen"))
# Quellenarten der Suche, die zu einem Modul gehören: Ist es zu, erscheinen ihre Treffer nicht
SOURCE_MODULES = {"seite": "bereiche", "prozess": "prozesse"}

# `u` ist die Zeile aus users, `g` die aus user_groups
MEMBER = ("(EXISTS (SELECT 1 FROM user_group_members m WHERE m.group_id = g.id AND m.user_id = u.id) "
          "OR (g.directory_key <> '' AND lower(g.directory_key) = ANY(u.groups)) "
          # Standardgruppen: zu „Leser“ gehören alle, zu den anderen, wer am Konto so eingetragen ist
          "OR g.system_key = 'leser' OR (g.system_key <> '' AND g.system_key = u.role))")
# Rechte eines Benutzers als text[] (ohne die, die Administratoren ohnehin haben)
RIGHTS_SQL = (
    "(SELECT coalesce(array_agg(DISTINCT r.right_key), '{}') FROM right_grants r WHERE "
    "(r.kind = 'benutzer' AND r.value = CAST(u.id AS text)) "
    f"OR (r.kind = 'gruppe' AND EXISTS (SELECT 1 FROM user_groups g WHERE CAST(g.id AS text) = r.value AND {MEMBER})))")
# Hat der Benutzer mit Überprüfungen zu tun: verantwortlich, als Prüfer eingetragen oder in einer prüfenden Gruppe
HAS_REVIEWS_SQL = (
    "(EXISTS (SELECT 1 FROM reviews rv WHERE rv.responsible_id = u.id) "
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
        "SELECT g.id, g.name, g.description, g.directory_key, g.system_key, "
        f"(SELECT count(*) FROM users u WHERE u.active AND {MEMBER}) AS members FROM user_groups g "
        # zuerst die Standardgruppen (Leser, Redakteure, Administratoren), dann die eigenen nach Namen
        "ORDER BY array_position(ARRAY['leser', 'redakteur', 'admin'], g.system_key), lower(g.name)"))).mappings().all()
    return [dict(r) for r in rows]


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
    """Aktive Mitglieder einer Gruppe: von Hand eingetragen oder über die verknüpfte Verzeichnisgruppe."""
    return list((await conn.execute(text(
        f"SELECT u.id FROM users u, user_groups g WHERE g.id = :g AND u.active AND {MEMBER} ORDER BY u.id"),
        {"g": group_id})).scalars())


async def grants(conn: AsyncConnection) -> dict[str, list[dict]]:
    """Vergebene Rechte je Schlüssel, mit Beschriftung des Empfängers."""
    rows = (await conn.execute(text(
        "SELECT r.right_key, r.kind, r.value, coalesce(g.name, u.display_name) AS name FROM right_grants r "
        "LEFT JOIN user_groups g ON r.kind = 'gruppe' AND CAST(g.id AS text) = r.value "
        "LEFT JOIN users u ON r.kind = 'benutzer' AND CAST(u.id AS text) = r.value "
        "ORDER BY r.kind DESC, lower(coalesce(g.name, u.display_name, r.value))"))).mappings().all()
    found: dict[str, list[dict]] = {}
    for r in rows:
        label = f"{'Gruppe' if r['kind'] == 'gruppe' else 'Benutzer'}: {r['name'] or 'gelöscht'}"
        found.setdefault(r["right_key"], []).append({"kind": r["kind"], "value": r["value"], "label": label})
    return found
