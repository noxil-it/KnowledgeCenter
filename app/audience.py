"""Zielgruppen: an wen sich ein Formular oder ein Bereich richtet.

Eine Zielgruppe ist eine Liste aus Einträgen (Art, Wert): alle, eine Abteilung, ein Standort, eine Gruppe oder ein
einzelner Benutzer. Abteilung und Standort einer Person kommen aus dem Organigramm, sonst aus der Telefonliste,
zugeordnet über die E-Mail-Adresse des Kontos. Als Gruppe zählt der Name einer Gruppe der Anwendung (Verwaltung ›
Berechtigungen) ebenso wie eine Gruppe, die die Anmeldung über Microsoft 365 oder Active Directory mitbringt.
"""

import json

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.access import GROUP_NAMES_SQL, HUMAN
from app.notify import add_notification, muted

KINDS = (("alle", "Alle"), ("abteilung", "Abteilung"), ("standort", "Standort"), ("gruppe", "Gruppe"),
         ("benutzer", "Benutzer"))
KIND_LABELS = dict(KINDS)


def _lookup(column: str) -> str:
    org = "coalesce(un.name, p.department)" if column == "department" else "p.location"
    return (f"coalesce((SELECT nullif({org}, '') FROM org_people p LEFT JOIN org_units un ON un.id = p.unit_id "
            "WHERE p.email <> '' AND lower(p.email) = lower(u.email) ORDER BY p.id LIMIT 1), "
            f"(SELECT nullif(e.{column}, '') FROM phone_entries e WHERE e.email <> '' AND lower(e.email) = lower(u.email) "
            "ORDER BY e.id LIMIT 1), '')")


# Aktive Konten mit Abteilung (dep), Standort (loc) und Gruppen. human: kein Dienstkonto der Schnittstelle; nur
# diese zählen als Empfänger (Mitteilungen, Formulare), Rechte gelten für alle Konten
PROFILES = (f"SELECT u.id, u.display_name, u.groups || {GROUP_NAMES_SQL} AS groups, {_lookup('department')} AS dep, "
            f"{_lookup('location')} AS loc, u.{HUMAN} AS human FROM users u WHERE u.active")


def matches(entry: str = "r", profile: str = "prof") -> str:
    """SQL-Bedingung: Der Zielgruppen-Eintrag `entry` trifft auf die Person `profile` (Zeile aus PROFILES) zu."""
    r, p = entry, profile
    return (f"({r}.kind = 'alle' OR ({r}.kind = 'abteilung' AND {p}.dep <> '' AND lower({r}.value) = lower({p}.dep)) "
            f"OR ({r}.kind = 'standort' AND {p}.loc <> '' AND lower({r}.value) = lower({p}.loc)) "
            f"OR ({r}.kind = 'gruppe' AND lower({r}.value) = ANY({p}.groups)) "
            f"OR ({r}.kind = 'benutzer' AND {r}.value = {p}.id::text))")


def clean(raw: str, limit: int = 50) -> list[tuple[str, str]]:
    """Zielgruppe aus dem Formular (JSON-Liste aus {kind, value}) prüfen; Doppelte und Leere fallen weg."""
    try:
        items = json.loads(raw or "[]")
    except ValueError:
        raise ValueError("Die Empfänger sind nicht lesbar.") from None
    if not isinstance(items, list):
        raise ValueError("Die Empfänger sind nicht lesbar.")
    found: dict[tuple[str, str], None] = {}
    for item in items[:limit]:
        kind = str(item.get("kind", "")) if isinstance(item, dict) else ""
        value = str(item.get("value", "")).strip()[:200] if isinstance(item, dict) else ""
        if kind not in KIND_LABELS or (kind != "alle" and not value):
            continue
        if kind == "benutzer" and not value.isdigit():
            continue
        found[(kind, "" if kind == "alle" else value)] = None
    return list(found)


async def from_form(conn: AsyncConnection, form) -> list[tuple[str, str]]:
    """Zielgruppe aus den Feldern des Bausteins _audience.html: aud_kind und der Wert zur gewählten Art. Ein
    Benutzer wird über seinen Namen gewählt; ist der Name nicht eindeutig oder unbekannt: ValueError."""
    kind = str(form.get("aud_kind", "alle"))
    if kind not in KIND_LABELS:
        raise ValueError("Unbekannte Zielgruppe.")
    if kind == "alle":
        return [("alle", "")]
    value = " ".join(str(form.get(f"aud_{kind}", "")).split())[:200]
    if not value:
        raise ValueError(f"{KIND_LABELS[kind]}: Bitte einen Wert angeben.")
    if kind == "benutzer":
        ids = (await conn.execute(text("SELECT id FROM users WHERE active AND lower(display_name) = lower(:n)"),
                                  {"n": value})).scalars().all()
        if len(ids) != 1:
            raise ValueError(f"Benutzer „{value}“ gibt es nicht oder nicht eindeutig.")
        value = str(ids[0])
    return [(kind, value)]


async def describe(conn: AsyncConnection, entries: list) -> list[dict]:
    """Einträge (kind, value) mit Beschriftung für die Oberfläche; Benutzer mit ihrem Namen."""
    ids = [int(e.value) for e in entries if e.kind == "benutzer" and str(e.value).isdigit()]
    names = {}
    if ids:
        names = {str(r.id): r.display_name for r in await conn.execute(
            text("SELECT id, display_name FROM users WHERE id = ANY(:i)"), {"i": ids})}
    return [{"kind": e.kind, "value": e.value,
             "label": "Alle" if e.kind == "alle" else
             f"{KIND_LABELS[e.kind]}: {names.get(e.value, '?') if e.kind == 'benutzer' else e.value}"} for e in entries]


async def choices(conn: AsyncConnection) -> dict:
    """Was zur Auswahl steht: Abteilungen, Standorte, Gruppen und Benutzer."""
    departments = (await conn.execute(text(
        "SELECT name FROM org_units WHERE NOT hidden UNION SELECT department FROM phone_entries WHERE department <> '' "
        "ORDER BY 1"))).scalars().all()
    locations = (await conn.execute(text(
        "SELECT location FROM org_people WHERE location <> '' UNION SELECT location FROM phone_entries "
        "WHERE location <> '' ORDER BY 1"))).scalars().all()
    groups = (await conn.execute(text(
        "SELECT name FROM user_groups UNION SELECT unnest(groups) FROM users WHERE active ORDER BY 1"))).scalars().all()
    users = [{"id": str(r.id), "name": r.display_name} for r in await conn.execute(text(
        "SELECT id, display_name FROM users WHERE active ORDER BY lower(display_name)"))]
    return {"abteilung": list(departments), "standort": list(locations), "gruppe": list(groups), "benutzer": users}


async def user_ids(conn: AsyncConnection, entries: list[tuple[str, str]]) -> list[int]:
    """Aktive Benutzer (ohne Dienstkonten), auf die mindestens einer der Einträge (Art, Wert) zutrifft."""
    if not entries:
        return []
    return list((await conn.execute(text(
        f"SELECT prof.id FROM ({PROFILES}) prof WHERE prof.human AND EXISTS (SELECT 1 FROM unnest(CAST(:kinds AS text[]), "
        f"CAST(:vals AS text[])) AS r(kind, value) WHERE {matches()}) ORDER BY prof.id"),
        {"kinds": [k for k, _ in entries], "vals": [v for _, v in entries]})).scalars())


async def notify(conn: AsyncConnection, entries: list[tuple[str, str]], kind: str, title: str, body: str, link: str,
                 *, skip: int | None = None, template: str = "", data: dict[str, str] | None = None) -> int:
    """Mitteilung an eine Zielgruppe; mit eingerichtetem Versand geht sie auch per E-Mail. Liefert die Anzahl
    (0, wenn Mitteilungen abgeschaltet sind). template und data: für die E-Mail-Vorlage (app.mailtemplates)."""
    if muted():
        return 0
    targets = [u for u in await user_ids(conn, entries) if u != skip]
    for user_id in targets:
        await add_notification(conn, user_id, kind, title[:300], body[:1000], link, template=template, data=data)
    return len(targets)
