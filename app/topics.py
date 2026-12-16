"""Tätigkeitsfelder: wofür eine Person zuständig ist („Automatisierungen“, „M365“, „Client-Management“), und die
Anlaufstelle einer Abteilung (C-146).

Tätigkeitsfelder sind eine freie Liste von Stichpunkten je Person. Sie hängen an der E-Mail-Adresse (person_topics)
und erscheinen so überall, wo die Person steht: Telefonliste, Organigramm, Suche und KI (app/productindex.py).
Pflegen darf sie

- die Person selbst (E-Mail-Adresse ihres Kontos),
- ihre Führungskräfte: wer laut Organigramm über ihr steht (approvals.superiors: Vorgesetzte laut Verzeichnis,
  Leitungen ihrer Abteilung und der Abteilungen darüber, Geschäftsführung ihrer Gesellschaft),
- Administratoren für alle.

Die Anlaufstelle einer Abteilung ist ein Eintrag der Telefonliste (etwa „IT-Support“, org_units.contact_entry_id).
Sie gilt auch für die Unterabteilungen, solange die keine eigene haben. Im Index steht sie bei jeder Person der
Abteilung: Wer die KI fragt, an wen er sich wenden soll, bekommt die zuständige Person und die Anlaufstelle.

Beides gehört zum Modul „Tätigkeitsfelder“. Wer es nicht sieht (aus, oder Testbetrieb ohne Eintrag), sieht weder
Felder noch Anlaufstelle und kann nichts pflegen. In Suche und KI stehen sie nur, solange das Modul „an“ ist: Der
Index gilt für alle, im Testbetrieb sähen ihn sonst auch die, die das Modul nicht sehen.
"""

import re

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import approvals, titles
from app.auth.service import User

MODULE = "taetigkeitsfelder"  # Modul (app/access.py): aus, an oder im Testbetrieb
MAX_TOPICS = 20
MAX_LENGTH = 60
_SPLIT = re.compile(r"[;\n]")


def clean(values: list[str]) -> list[str]:
    """Stichpunkte, wie sie gespeichert werden: ohne doppelte Leerzeichen, jeder einmal (ohne Rücksicht auf Groß- und
    Kleinschreibung), höchstens MAX_TOPICS. Ein Semikolon trennt wie ein neuer Stichpunkt („KI; M365“)."""
    found: list[str] = []
    seen: set[str] = set()
    for value in values:
        for part in _SPLIT.split(value or ""):
            item = " ".join(part.split())[:MAX_LENGTH].strip()
            if item and item.lower() not in seen:
                seen.add(item.lower())
                found.append(item)
    return found[:MAX_TOPICS]


async def all_topics(conn: AsyncConnection) -> dict[str, list[str]]:
    """E-Mail-Adresse (klein) -> Tätigkeitsfelder."""
    return {r.email: list(r.topics) for r in await conn.execute(text(
        "SELECT email, topics FROM person_topics WHERE cardinality(topics) > 0"))}


async def of(conn: AsyncConnection, email: str) -> list[str]:
    found = (await conn.execute(text("SELECT topics FROM person_topics WHERE email = :e"),
                                {"e": email.strip().lower()})).scalar_one_or_none()
    return list(found or [])


async def save(conn: AsyncConnection, email: str, topics: list[str], user_id: int) -> None:
    email = email.strip().lower()
    if not topics:
        await conn.execute(text("DELETE FROM person_topics WHERE email = :e"), {"e": email})
        return
    await conn.execute(text(
        "INSERT INTO person_topics (email, topics, updated_by, updated_at) VALUES (:e, :t, :u, now()) "
        "ON CONFLICT (email) DO UPDATE SET topics = EXCLUDED.topics, updated_by = EXCLUDED.updated_by, "
        "updated_at = now()"), {"e": email, "t": topics, "u": user_id})


async def own_email(conn: AsyncConnection, user_id: int) -> str:
    """Die Adresse des Kontos, soweit sie belegt, wer es ist (access.PROVEN_EMAIL); sonst leer."""
    return ((await conn.execute(text("SELECT CASE WHEN email_self THEN NULL ELSE lower(email) END FROM users WHERE id = :u"),
                                {"u": user_id})).scalar_one_or_none() or "").strip()


async def editable(conn: AsyncConnection, user: User) -> frozenset[str] | None:
    """E-Mail-Adressen der Personen, deren Tätigkeitsfelder dieser Benutzer pflegen darf; None: alle (Administratoren)."""
    if user.has("admin"):
        return None
    own = await own_email(conn, user.id)
    if not own:
        return frozenset()
    found = {own}
    people, units, leads = await approvals.structure(conn)
    mine = {pid for pid, p in people.items() if p["email"] == own}
    if mine:
        by_key = approvals.person_keys(people)
        for pid, p in people.items():
            if p["email"] and p["email"] not in found and mine.intersection(
                    approvals.superiors(pid, people, units, leads, by_key)):
                found.add(p["email"])
    return frozenset(found)


def may_edit(allowed: frozenset[str] | None, email: str | None) -> bool:
    email = (email or "").strip().lower()
    return bool(email) and (allowed is None or email in allowed)


async def person_name(conn: AsyncConnection, email: str) -> str | None:
    """Name der Person mit dieser E-Mail-Adresse aus Organigramm, Telefonliste oder Konten; None, wenn es sie nicht gibt."""
    return (await conn.execute(text(
        f"SELECT name FROM (SELECT {titles.sql('org_people')} AS name, 1 AS o FROM org_people "
        "WHERE lower(email) = :e AND NOT vacant "
        f"UNION ALL SELECT {titles.sql('phone_entries')}, 2 FROM phone_entries WHERE lower(email) = :e "
        "UNION ALL SELECT display_name, 3 FROM users WHERE lower(email) = :e AND NOT email_self) x ORDER BY o LIMIT 1"),
        {"e": email.strip().lower()})).scalar_one_or_none()


# --- Anlaufstellen ----------------------------------------------------------------------------------------

def describe(entry: dict) -> str:
    """Anlaufstelle in einer Zeile: Name, Telefon, E-Mail. Eine Mobilnummer nur bei Einträgen, die keine Person sind."""
    phone = entry["landline"] or (entry["mobile"] if entry["kind"] != "person" else "")
    return ", ".join(part for part in (entry["name"], f"Telefon {phone}" if phone else "",
                                       f"E-Mail {entry['email']}" if entry["email"] else "") if part)


# --- Texte für Suche und KI -------------------------------------------------------------------------------
# Ausgeschriebene Sätze statt „Feld: Wert“: Der Reranker verbindet „an wen wende ich mich mit meiner
# Automatisierungsidee?“ nur so mit „Automatisierungen“ (gemessen am 08.12.2026, C-146).
ASK = "Wer ist wofür zuständig, an wen wende ich mich"


def _joined(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} und {items[-1]}"


def responsible(name: str, items: list[str], contact: dict | None = None) -> str:
    """Wofür die Person zuständig ist; mit der Anlaufstelle ihrer Abteilung im selben Satz, sonst nennt die KI sie
    nicht mit (gemessen am 08.12.2026)."""
    also = f" und an die allgemeine Anlaufstelle der Abteilung {contact['unit']} ({describe(contact)})" if contact else ""
    return (f"{name} ist zuständig für {_joined(items)}. Mit Fragen und Ideen zu diesen Themen wenden Sie sich an "
            f"{name}{also}.")


def help_text(contact: dict) -> str:
    return (f"Allgemeine Anlaufstelle der Abteilung {contact['unit']}: {describe(contact)}. Bei allgemeinen Anliegen "
            f"wenden Sie sich an die Anlaufstelle {contact['name']}.")


async def unit_contacts(conn: AsyncConnection) -> dict[int, dict]:
    """Abteilung -> ihre Anlaufstelle: die eigene oder die der nächsten Oberabteilung, die eine hat. Jede Angabe
    nennt dazu, an welcher Abteilung sie eingetragen ist (unit_id, unit)."""
    units = {r.id: r for r in await conn.execute(text(
        "SELECT id, parent_id, contact_entry_id, name FROM org_units WHERE NOT hidden"))}
    wanted = [u.contact_entry_id for u in units.values() if u.contact_entry_id]
    if not wanted:
        return {}
    entries = {r["id"]: dict(r) for r in (await conn.execute(text(
        f"SELECT id, kind, {titles.sql('phone_entries')} AS name, landline, mobile, email FROM phone_entries "
        "WHERE id = ANY(:ids)"),
        {"ids": wanted})).mappings()}
    found = {}
    for unit_id in units:
        seen, current = set(), units[unit_id]
        while current is not None and current.id not in seen:
            if current.contact_entry_id in entries:
                found[unit_id] = {**entries[current.contact_entry_id], "unit_id": current.id, "unit": current.name}
                break
            seen.add(current.id)
            current = units.get(current.parent_id) if current.parent_id else None
    return found


async def person_units(conn: AsyncConnection) -> dict[str, int]:
    """E-Mail-Adresse (klein) -> Abteilung der Person im Organigramm."""
    found: dict[str, int] = {}
    for r in await conn.execute(text(
            "SELECT lower(email) AS email, unit_id FROM org_people WHERE email <> '' AND unit_id IS NOT NULL "
            "AND NOT hidden AND NOT vacant ORDER BY id")):
        found.setdefault(r.email, r.unit_id)
    return found


async def unit_names(conn: AsyncConnection) -> dict[str, int]:
    """Name einer Abteilung (klein) -> Abteilung, nur für Namen, die es genau einmal gibt (für Einträge der
    Telefonliste ohne Platz im Organigramm: ihre Abteilung laut Verzeichnis)."""
    found: dict[str, int] = {}
    twice = set()
    for r in await conn.execute(text("SELECT id, lower(name) AS name FROM org_units WHERE NOT hidden")):
        if r.name in found:
            twice.add(r.name)
        found[r.name] = r.id
    return {name: unit_id for name, unit_id in found.items() if name not in twice}
