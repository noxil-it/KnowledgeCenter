"""IT-Infrastruktur: Systeme, ihre Störungen und Wartungen, Ausfallzeiten.

Eine Störung ist ein Ausfall (das System steht; zählt als Ausfallzeit) oder eine Beeinträchtigung (läuft
eingeschränkt; zählt nicht). Wartungen sind geplant und werden getrennt ausgewiesen. Solange das Ende fehlt,
läuft die Störung noch. Die Verfügbarkeit eines Systems im Zeitraum ist der Anteil der Zeit ohne Ausfall;
überlappende Ausfälle desselben Systems zählen einmal.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

KINDS = (("ausfall", "Ausfall"), ("beeintraechtigung", "Beeinträchtigung"), ("wartung", "Wartung"))
KIND_LABELS = dict(KINDS)


def duration_text(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes <= 0:
        return "–" if seconds <= 0 else "< 1 min"
    days, rest = divmod(minutes, 1440)
    hours, mins = divmod(rest, 60)
    parts = [f"{days} T" if days else "", f"{hours} h" if hours else "", f"{mins} min" if mins and not days else ""]
    return " ".join(p for p in parts if p)


def overlap_seconds(spans: list[tuple[datetime, datetime]], start: datetime, end: datetime) -> float:
    """Gesamtdauer der Zeitspannen innerhalb von [start, end); Überlappungen zählen einmal."""
    clipped = sorted((max(a, start), min(b, end)) for a, b in spans if a < end and b > start)
    total, cursor = 0.0, start
    for a, b in clipped:
        a = max(a, cursor)
        if b > a:
            total += (b - a).total_seconds()
            cursor = b
    return total


@dataclass
class SystemStats:
    id: int
    name: str
    category: str
    active: bool
    state: str  # ok | ausfall | beeintraechtigung | wartung
    incidents: int = 0
    downtime: float = 0.0
    maintenance: float = 0.0
    availability: float | None = None

    @property
    def downtime_text(self) -> str:
        return duration_text(self.downtime)

    @property
    def maintenance_text(self) -> str:
        return duration_text(self.maintenance)

    @property
    def availability_text(self) -> str:
        return "–" if self.availability is None else f"{self.availability:.2f}".replace(".", ",") + " %"


async def incidents(conn: AsyncConnection, start: datetime, end: datetime, system_id: int | None = None) -> list[dict]:
    """Störungen und Wartungen, die den Zeitraum berühren, neueste zuerst."""
    rows = (await conn.execute(text(
        "SELECT i.id, i.system_id, s.name AS system, i.kind, i.title, i.description, i.started_at, i.ended_at "
        "FROM it_incidents i JOIN it_systems s ON s.id = i.system_id WHERE i.started_at < :end "
        "AND coalesce(i.ended_at, 'infinity') > :start AND (CAST(:sys AS integer) IS NULL OR i.system_id = :sys) "
        "ORDER BY i.started_at DESC, i.id DESC"), {"start": start, "end": end, "sys": system_id})).mappings().all()
    now = datetime.now().astimezone()
    return [{**r, "kind_label": KIND_LABELS[r["kind"]], "open": r["ended_at"] is None and r["started_at"] <= now,
             "planned": r["started_at"] > now,
             "duration": duration_text(((r["ended_at"] or now) - r["started_at"]).total_seconds())
             if r["started_at"] <= now else "geplant"} for r in rows]


async def overview(conn: AsyncConnection, start: datetime, end: datetime) -> tuple[list[SystemStats], dict]:
    """Je System Stand, Zahl der Störungen, Ausfallzeit und Verfügbarkeit im Zeitraum; dazu die Summe."""
    now = datetime.now().astimezone()
    until = min(end, now)  # was noch nicht vergangen ist, zählt nicht
    systems = (await conn.execute(text(
        "SELECT id, name, category, active FROM it_systems ORDER BY NOT active, lower(category), lower(name)"))).all()
    found = await incidents(conn, start, max(end, now + timedelta(days=1)))
    stats = []
    for s in systems:
        own = [i for i in found if i["system_id"] == s.id]
        running = {i["kind"] for i in own if i["open"]}
        state = next((k for k in ("ausfall", "beeintraechtigung", "wartung") if k in running), "ok")
        entry = SystemStats(s.id, s.name, s.category, s.active, state)
        if until > start:
            spans = {kind: [(i["started_at"], i["ended_at"] or now) for i in own if i["kind"] == kind]
                     for kind in ("ausfall", "wartung")}
            entry.incidents = sum(1 for i in own if i["kind"] != "wartung" and i["started_at"] < until)
            entry.downtime = overlap_seconds(spans["ausfall"], start, until)
            entry.maintenance = overlap_seconds(spans["wartung"], start, until)
            entry.availability = 100 * (1 - entry.downtime / (until - start).total_seconds())
        stats.append(entry)
    counted = [s for s in stats if s.active and s.availability is not None]
    total = {"incidents": sum(s.incidents for s in stats), "downtime": duration_text(sum(s.downtime for s in stats)),
             "maintenance": duration_text(sum(s.maintenance for s in stats)),
             "availability": (f"{sum(s.availability for s in counted) / len(counted):.2f}".replace(".", ",") + " %")
             if counted else "–"}
    return stats, total


async def current(conn: AsyncConnection) -> dict:
    """Für die Startseite: laufende Störungen und die nächsten Wartungen."""
    now = datetime.now().astimezone()
    found = await incidents(conn, now - timedelta(seconds=1), now + timedelta(days=14))
    running = [i for i in found if i["open"] and i["kind"] != "wartung"]
    maintenance = sorted((i for i in found if i["kind"] == "wartung" and (i["open"] or i["planned"])),
                         key=lambda i: i["started_at"])
    return {"ok": not running, "running": running[::-1], "maintenance": maintenance[:2]}
