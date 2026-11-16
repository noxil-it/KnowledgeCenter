"""Startseite des Intranets: was eine Person sieht, richtet sich nach ihrer Abteilung und ihrem Standort.

Abteilung und Standort kommen aus dem Organigramm oder der Telefonliste, über die E-Mail-Adresse des Kontos.
Nachrichten gehen an alle, an eine Abteilung oder an einen Standort. Kacheln für Anwendungen sind je Abteilung
vorgegeben; eigene kann jede Person ergänzen. Den Systemstatus pflegen Administratoren.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audience import PROFILES

AUDIENCES = (("alle", "Alle"), ("abteilung", "Abteilung"), ("standort", "Standort"))
WEEKDAYS = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")
MONTHS = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November",
          "Dezember")
TILE_COLORS = ("badge-doc", "badge-sheet", "badge-slide", "badge-pdf", "badge-process")
STATUS_KEYS = ("intranet_status", "intranet_status_text", "intranet_status_by", "intranet_status_at")
# Sichtbar für eine Person: an alle, an ihre Abteilung oder an ihren Standort
AUDIENCE_SQL = ("(n.audience = 'alle' OR (n.audience = 'abteilung' AND :dep <> '' AND lower(n.audience_value) = lower(:dep)) "
                "OR (n.audience = 'standort' AND :loc <> '' AND lower(n.audience_value) = lower(:loc)))")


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
    first = (name.split() or [""])[0]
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


async def list_news(conn: AsyncConnection, user_id: int, profile: Profile, *, everything: bool = False) -> list[dict]:
    """Nachrichten für diese Person, neueste zuerst; `everything` zeigt auch die anderer Zielgruppen."""
    rows = (await conn.execute(text(
        "SELECT n.*, a.display_name AS author, r.confirmed_at, "
        "(SELECT count(*) FROM news_reads x WHERE x.news_id = n.id) AS confirmed "
        "FROM news n LEFT JOIN users a ON a.id = n.author_id "
        "LEFT JOIN news_reads r ON r.news_id = n.id AND r.user_id = :u "
        f"WHERE (n.expires_on IS NULL OR n.expires_on >= current_date) AND (:all OR {AUDIENCE_SQL}) "
        "ORDER BY n.created_at DESC, n.id DESC LIMIT 100"),
        {"u": user_id, "all": everything, **profile.params})).mappings().all()
    return [{**r, "for": "Alle" if r["audience"] == "alle" else r["audience_value"]} for r in rows]


async def list_tiles(conn: AsyncConnection, user_id: int, profile: Profile) -> list[dict]:
    """Vorgegebene Kacheln (für alle und für die eigene Abteilung), danach die eigenen."""
    rows = (await conn.execute(text(
        "SELECT id, name, hint, url, user_id FROM app_tiles WHERE user_id = :u OR (user_id IS NULL AND "
        "(department = '' OR (:dep <> '' AND lower(department) = lower(:dep)))) "
        "ORDER BY user_id IS NOT NULL, position, lower(name)"), {"u": user_id, **profile.params})).mappings().all()
    return [{**r, "short": tile_short(r["name"]), "color": tile_color(r["name"])} for r in rows]


async def system_status(conn: AsyncConnection) -> dict:
    meta = {r.key: r.value for r in await conn.execute(text("SELECT key, value FROM meta WHERE key = ANY(:k)"),
                                                       {"k": list(STATUS_KEYS)})}
    return {"ok": meta.get("intranet_status", "ok") != "stoerung", "text": meta.get("intranet_status_text", ""),
            "by": meta.get("intranet_status_by", ""),
            "at": datetime.fromisoformat(meta["intranet_status_at"]) if meta.get("intranet_status_at") else None}


async def new_colleagues(conn: AsyncConnection, days: int = 30) -> list:
    """Personen, die seit dem ersten Abgleich der Telefonliste dazugekommen sind."""
    return (await conn.execute(text(
        "SELECT name, title, department, location, created_at FROM phone_entries WHERE source <> 'hand' "
        "AND kind = 'person' AND created_at > now() - make_interval(days => :d) "
        "AND created_at > (SELECT min(created_at) + interval '1 day' FROM phone_entries WHERE source <> 'hand') "
        "ORDER BY created_at DESC LIMIT 5"), {"d": days})).mappings().all()
