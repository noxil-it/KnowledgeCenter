"""Startseite des Intranets: was eine Person sieht, richtet sich nach ihrer Abteilung und ihrem Standort.

Abteilung und Standort kommen aus dem Organigramm oder der Telefonliste, über die E-Mail-Adresse des Kontos.
Nachrichten gehen an alle, an eine Abteilung oder an einen Standort. Kacheln für Anwendungen sind je Abteilung
vorgegeben; eigene kann jede Person ergänzen. Der Systemstatus kommt aus der IT-Infrastruktur (app.it).
"""

import json
import re
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import photos, titles
from app.audience import PROFILES

WEEKDAYS = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")
MONTHS = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November",
          "Dezember")
TILE_COLORS = ("badge-doc", "badge-sheet", "badge-slide", "badge-pdf", "badge-process")

# Felder der Startseite (angeordnet im Bearbeiten-Modus der Startseite): Schlüssel -> (Beschriftung, Art).
# Karten sind klein und passen in jede Zone; Blöcke
# brauchen Platz und stehen nur in der Haupt- oder Seitenspalte.
WIDGETS = {
    "formulare": ("Offene Umfragen", "karte"), "ueberpruefungen": ("Überprüfungen", "karte"),
    "systemstatus": ("Systemstatus", "karte"), "bereiche": ("Neu in Ihren Bereichen", "karte"),
    "aufgaben": ("Meine Aufgaben", "karte"), "mitteilungen": ("Mitteilungen", "karte"),
    "nachrichten": ("Nachrichten", "block"), "umfrage": ("Umfrage", "block"),
    "brett": ("Schwarzes Brett", "block"), "anwendungen": ("Ihre Anwendungen", "block"),
    "telefonliste": ("Telefonliste", "block"), "neu_im_team": ("Neu im Team", "block"),
}
# Zu welchem Modul ein Feld gehört: Ist es für die Person zu, erscheint das Feld nicht
WIDGET_MODULES = {"formulare": "formulare", "ueberpruefungen": "ueberpruefungen", "systemstatus": "it",
                  "bereiche": "bereiche", "aufgaben": "bereiche", "nachrichten": "nachrichten",
                  "brett": "brett", "umfrage": "formulare",
                  "telefonliste": "telefonliste", "neu_im_team": "telefonliste"}
ZONES = (("oben", "Oben (Karten)"), ("haupt", "Hauptspalte"), ("seite", "Seitenspalte"))
DEFAULT_LAYOUT = {"oben": ["formulare", "ueberpruefungen", "systemstatus", "bereiche"], "haupt": ["nachrichten"],
                  "seite": ["umfrage", "anwendungen", "telefonliste", "neu_im_team"]}


def clean_layout(raw: str) -> dict[str, list[str]]:
    """Anordnung der Startseite aus dem gespeicherten JSON; Unbekanntes, Doppeltes und Blöcke in der Kartenzeile
    fallen weg. Leer oder unlesbar: die Vorgabe."""
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return {zone: list(keys) for zone, keys in DEFAULT_LAYOUT.items()}
    seen: set[str] = set()
    layout = {}
    for zone, _label in ZONES:
        keys = []
        for key in data.get(zone) if isinstance(data.get(zone), list) else []:
            if key in WIDGETS and key not in seen and not (zone == "oben" and WIDGETS[key][1] == "block"):
                seen.add(key)
                keys.append(key)
        layout[zone] = keys
    return layout


async def my_tasks(conn: AsyncConnection, user_id: int, limit: int = 4) -> list:
    """Offene Aufgaben aus den Bereichen, die dieser Person zugewiesen sind."""
    return (await conn.execute(text(
        "SELECT t.text, t.due, p.id AS page_id, p.title AS page FROM page_tasks t JOIN pages p ON p.id = t.page_id "
        "WHERE t.assignee_id = :u AND NOT t.done ORDER BY t.due NULLS LAST, t.id LIMIT :l"),
        {"u": user_id, "l": limit})).mappings().all()


@dataclass(frozen=True)
class Profile:
    department: str = ""
    location: str = ""

    @property
    def params(self) -> dict:
        return {"dep": self.department, "loc": self.location}


async def profile_of(conn: AsyncConnection, user_id: int) -> Profile:
    row = (await conn.execute(text(f"SELECT dep, loc FROM ({PROFILES}) prof WHERE id = :u"),
                              {"u": user_id})).one_or_none()
    return Profile(row.dep, row.loc) if row else Profile()


def greeting(display_name: str, now: datetime) -> str:
    name = display_name.split(",", 1)[1] if "," in display_name else display_name
    first = (titles.bare(name).split() or [""])[0]  # mit dem Vornamen, ohne Titel
    hello = "Guten Morgen" if now.hour < 11 else "Guten Tag" if now.hour < 18 else "Guten Abend"
    return f"{hello}, {first}." if first else f"{hello}."


def long_date(day: date) -> str:
    return f"{WEEKDAYS[day.weekday()]}, {day.day}. {MONTHS[day.month - 1]} {day.year}"


def tile_short(name: str) -> str:
    words = re.findall(r"[A-Za-zÄÖÜäöü0-9]+", name)
    if len(words) == 1:
        return words[0][:3].upper() if words[0].isupper() else words[0][:1].upper()
    return "".join(w[0] for w in words[:3]).upper()


def tile_color(name: str) -> str:
    return TILE_COLORS[sum(name.encode()) % len(TILE_COLORS)]


# Kacheln gelten für alle oder für eine Abteilung. Eigene Kacheln je Person gibt es seit 0.63.0 nicht mehr
# (Migration 0056 hat sie samt der Spalte user_id entfernt). Seit 0.78.0 gibt es Gruppen: ein Eintrag ohne Adresse
# (is_group), dessen Verlinkungen mit group_id auf ihn zeigen. Gruppen stehen nur ganz oben, nie in einer Gruppe.
# position ordnet unter Geschwistern: die Einträge ganz oben untereinander, die Verlinkungen je Gruppe.
TILE_ORDER = "position, lower(name), id"


def tile_look(row) -> dict:
    return {**row, "short": tile_short(row["name"]), "color": tile_color(row["name"])}


def tile_tree(rows, keep_empty: bool) -> list[dict]:
    """Die Einträge ganz oben in ihrer Reihenfolge; eine Gruppe trägt ihre Verlinkungen unter `links`. Fehlt die
    Gruppe einer Verlinkung unter den Zeilen (für diese Person nicht sichtbar), fehlt auch die Verlinkung."""
    tiles = [tile_look(r) for r in rows]
    groups = {t["id"]: t for t in tiles if t["is_group"]}
    for group in groups.values():
        group["links"] = []
    top = []
    for tile in tiles:
        if tile["group_id"] is None:
            top.append(tile)
        elif tile["group_id"] in groups:
            groups[tile["group_id"]]["links"].append(tile)
    return [t for t in top if keep_empty or not t["is_group"] or t["links"]]


async def list_tiles(conn: AsyncConnection, profile: Profile) -> list[dict]:
    """Die Kacheln einer Person: die für alle und die für ihre Abteilung, in der eingestellten Reihenfolge. Eine
    Verlinkung in einer Gruppe sieht, wer die Gruppe und die Verlinkung sehen darf; Gruppen ohne sichtbare
    Verlinkung fehlen."""
    rows = (await conn.execute(text(
        "SELECT id, name, hint, url, is_group, group_id FROM app_tiles WHERE "
        "(department = '' OR (:dep <> '' AND lower(department) = lower(:dep))) "
        f"ORDER BY {TILE_ORDER}"), profile.params)).mappings().all()
    return tile_tree(rows, keep_empty=False)


async def all_tiles(conn: AsyncConnection) -> list[dict]:
    """Alle Kacheln zum Bearbeiten, in der Reihenfolge der Startseite, Gruppen mit ihren Verlinkungen."""
    rows = (await conn.execute(text(
        f"SELECT id, name, hint, url, department, is_group, group_id FROM app_tiles ORDER BY {TILE_ORDER}"))).mappings().all()
    return tile_tree(rows, keep_empty=True)


def find_tile(tiles: list[dict], tile_id: int | None) -> dict | None:
    """Sucht einen Eintrag im Baum von `all_tiles`, auch unter den Verlinkungen der Gruppen."""
    for tile in tiles:
        for one in (tile, *tile.get("links", ())):
            if one["id"] == tile_id:
                return one
    return None


async def _siblings(conn: AsyncConnection, group_id: int | None) -> list[int]:
    return list((await conn.execute(text(
        f"SELECT id FROM app_tiles WHERE group_id IS NOT DISTINCT FROM :g ORDER BY {TILE_ORDER}"),
        {"g": group_id})).scalars())


async def _renumber(conn: AsyncConnection, ids: list[int]) -> None:
    for position, one in enumerate(ids, start=1):
        await conn.execute(text("UPDATE app_tiles SET position = :p WHERE id = :t"), {"p": position, "t": one})


async def move_tile(conn: AsyncConnection, tile_id: int, step: int) -> bool:
    """Schiebt einen Eintrag unter seinen Geschwistern um einen Platz nach oben (-1) oder unten (1) und zählt
    deren Plätze dabei neu durch. Geschwister sind die Einträge ganz oben oder die Verlinkungen derselben Gruppe."""
    row = (await conn.execute(text("SELECT group_id FROM app_tiles WHERE id = :t"), {"t": tile_id})).first()
    if row is None:
        return False
    ids = await _siblings(conn, row.group_id)
    at = ids.index(tile_id)
    to = at + step
    if 0 <= to < len(ids):
        ids[at], ids[to] = ids[to], ids[at]
    await _renumber(conn, ids)
    return True


async def remove_tile(conn: AsyncConnection, tile_id: int) -> str | None:
    """Entfernt einen Eintrag und sagt, was er war ("gruppe" oder "kachel"). Die Verlinkungen einer Gruppe bleiben
    als einzelne Kacheln an der Stelle stehen, an der die Gruppe stand."""
    row = (await conn.execute(text("SELECT is_group FROM app_tiles WHERE id = :t"), {"t": tile_id})).first()
    if row is None:
        return None
    if not row.is_group:
        await conn.execute(text("DELETE FROM app_tiles WHERE id = :t"), {"t": tile_id})
        return "kachel"
    top, links = await _siblings(conn, None), await _siblings(conn, tile_id)
    await conn.execute(text("DELETE FROM app_tiles WHERE id = :t"), {"t": tile_id})  # group_id der Verlinkungen wird leer
    at = top.index(tile_id)
    await _renumber(conn, top[:at] + links + top[at + 1:])
    return "gruppe"


async def new_colleagues(conn: AsyncConnection, days: int = 30) -> list:
    """Personen, deren Eintrittsdatum höchstens `days` Tage zurückliegt (der Abgleich der Telefonliste liest es
    aus dem Verzeichnis nach `joined_at`). Wann jemand in die Telefonliste kam (B-29) oder wann sein Konto
    angelegt wurde (B-30), zählt nicht. Ohne Eintrittsdatum gilt niemand als neu, ein künftiges zählt ab dem Tag."""
    return (await conn.execute(text(
        f"SELECT e.name, {titles.sql('e')} AS full_name, e.title, e.department, e.location, e.joined_at, "
        "ph.id AS photo_id, ph.version AS photo_v "
        f"FROM phone_entries e {photos.JOIN.format(p='e')} WHERE e.source <> 'hand' "
        "AND e.kind = 'person' AND e.joined_at > now() - make_interval(days => :d) AND e.joined_at <= now() "
        "ORDER BY e.joined_at DESC, e.id LIMIT 5"), {"d": days})).mappings().all()


def welcome_news(name: str, items: list[dict]) -> int | None:
    """Die Nachricht zum Eintritt einer Person: die neueste der Nachrichten, die ihren Namen im Titel trägt (so legt
    die Vorlage „Neueintritt: [Name]“ sie an). `items` sind die Nachrichten, die der Leser sehen darf."""
    wanted = " ".join(name.lower().split())
    found = [n for n in items if wanted and wanted in " ".join(n["title"].lower().split())]
    return max(found, key=lambda n: (n["created_at"], n["id"]))["id"] if found else None
