"""IT-Infrastruktur: Systeme, ihre Störungen und Wartungen, Ausfallzeiten.

Eine Störung ist ein Ausfall (das System steht; zählt als Ausfallzeit) oder eine Beeinträchtigung (läuft
eingeschränkt; zählt nicht). Wartungen sind geplant und werden getrennt ausgewiesen. Solange das Ende fehlt,
läuft die Störung noch. Die Verfügbarkeit eines Systems im Zeitraum ist der Anteil der Zeit ohne Ausfall;
überlappende Ausfälle desselben Systems zählen einmal.
"""

import io
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import i18n

KINDS = (("ausfall", "Ausfall"), ("beeintraechtigung", "Beeinträchtigung"), ("wartung", "Wartung"))
KIND_LABELS = dict(KINDS)
STATE_LABELS = {"ok": "verfügbar", "ausfall": "Ausfall", "beeintraechtigung": "beeinträchtigt", "wartung": "Wartung"}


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
    found = []
    for r in rows:
        seconds = ((r["ended_at"] or now) - r["started_at"]).total_seconds() if r["started_at"] <= now else None
        found.append({**r, "kind_label": KIND_LABELS[r["kind"]], "open": r["ended_at"] is None and r["started_at"] <= now,
                      "planned": r["started_at"] > now, "seconds": seconds,
                      "duration": "geplant" if seconds is None else duration_text(seconds)})
    return found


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
    return stats, summary(stats)


def summary(stats: list[SystemStats]) -> dict:
    """Summe über die Systeme; die Gesamtverfügbarkeit ist der Mittelwert der Systeme in Betrieb."""
    counted = [s for s in stats if s.active and s.availability is not None]
    availability = sum(s.availability for s in counted) / len(counted) if counted else None
    downtime, maintenance = sum(s.downtime for s in stats), sum(s.maintenance for s in stats)
    return {"incidents": sum(s.incidents for s in stats), "downtime": duration_text(downtime),
            "maintenance": duration_text(maintenance), "downtime_seconds": downtime, "maintenance_seconds": maintenance,
            "availability_value": availability,
            "availability": "–" if availability is None else f"{availability:.2f}".replace(".", ",") + " %"}


async def current(conn: AsyncConnection) -> dict:
    """Für die Startseite: laufende Störungen und die nächsten Wartungen."""
    now = datetime.now().astimezone()
    found = await incidents(conn, now - timedelta(seconds=1), now + timedelta(days=14))
    running = [i for i in found if i["open"] and i["kind"] != "wartung"]
    maintenance = sorted((i for i in found if i["kind"] == "wartung" and (i["open"] or i["planned"])),
                         key=lambda i: i["started_at"])
    return {"ok": not running, "running": running[::-1], "maintenance": maintenance[:2]}


def report_xlsx(stats: list[SystemStats], total: dict, history: list[dict], first: date, last: date,
                system: str | None, lang: str = "de") -> bytes:
    """Bericht als Excel-Datei mit den Filtern der Seite: Blatt „Übersicht“ (Zeitraum, System, je System Störungen,
    Ausfallzeit, Wartung, Verfügbarkeit und die Summe) und Blatt „Verlauf“ (die Störungen und Wartungen). Zeiten und
    Dauern sind Werte, mit denen die Tabellenkalkulation rechnen kann."""
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    def tr(value: str) -> str:
        return i18n.t(value, lang)

    day_format = "DD.MM.YYYY" if lang == "de" else "YYYY-MM-DD"
    moment_format, span_format = day_format + " HH:MM", "[h]:mm"
    bold = Font(bold=True)

    def put(sheet, row: int, column: int, value, number_format: str = "", font=None):
        if isinstance(value, datetime):
            value = value.astimezone().replace(tzinfo=None)  # Excel kennt keine Zeitzonen: Ortszeit des Servers
        if isinstance(value, str):
            # Steuerzeichen (aus einer gemeldeten Störung, einem Systemnamen) nimmt Excel nicht an: Die Datei käme
            # sonst gar nicht zustande, für niemanden (B-63)
            value = ILLEGAL_CHARACTERS_RE.sub("", value)
        cell = sheet.cell(row=row, column=column, value=value)
        if isinstance(value, str):
            cell.data_type = "s"  # eingegebener Text wie „=HYPERLINK(…)“ bleibt Text und wird keine Formel
        if number_format:
            cell.number_format = number_format
        if font:
            cell.font = font

    def span(seconds: float | None) -> timedelta | None:
        return None if seconds is None else timedelta(seconds=round(seconds / 60) * 60)

    def widths(sheet, values: dict[int, int]):
        for column, width in values.items():
            sheet.column_dimensions[get_column_letter(column)].width = width

    book = Workbook()
    sheet = book.active
    sheet.title = tr("Übersicht")
    put(sheet, 1, 1, tr("IT-Infrastruktur"), font=Font(bold=True, size=14))
    for row, (label, value, number_format) in enumerate((
            (tr("Zeitraum"), f"{first.strftime('%d.%m.%Y') if lang == 'de' else first.isoformat()} – "
                             f"{last.strftime('%d.%m.%Y') if lang == 'de' else last.isoformat()}", ""),
            (tr("System"), system or tr("Alle Systeme"), ""),
            (tr("Erstellt"), datetime.now().astimezone(), moment_format)), start=2):
        put(sheet, row, 1, label, font=bold)
        put(sheet, row, 2, value, number_format)
    head = 6
    for column, label in enumerate(("System", "Kategorie", "Stand", "Störungen", "Ausfallzeit", "Wartung",
                                    "Verfügbarkeit"), start=1):
        put(sheet, head, column, tr(label), font=bold)
    row = head
    for row, s in enumerate(stats, start=head + 1):
        put(sheet, row, 1, s.name)
        put(sheet, row, 2, s.category or None)
        put(sheet, row, 3, tr(STATE_LABELS[s.state] if s.active else "außer Betrieb"))
        put(sheet, row, 4, s.incidents)
        put(sheet, row, 5, span(s.downtime), span_format)
        put(sheet, row, 6, span(s.maintenance), span_format)
        put(sheet, row, 7, None if s.availability is None else s.availability / 100, "0.00%")
    if stats:
        sheet.auto_filter.ref = f"A{head}:G{row}"
    row += 1
    put(sheet, row, 1, tr("Gesamt"), font=bold)
    put(sheet, row, 4, total["incidents"], font=bold)
    put(sheet, row, 5, span(total["downtime_seconds"]), span_format, bold)
    put(sheet, row, 6, span(total["maintenance_seconds"]), span_format, bold)
    availability = total["availability_value"]
    put(sheet, row, 7, None if availability is None else availability / 100, "0.00%", bold)
    sheet.freeze_panes = f"A{head + 1}"
    widths(sheet, {1: 28, 2: 20, 3: 16, 4: 11, 5: 13, 6: 13, 7: 14})

    sheet = book.create_sheet(tr("Verlauf"))
    for column, label in enumerate(("Beginn", "Ende", "Dauer", "System", "Art", "Titel", "Beschreibung"), start=1):
        put(sheet, 1, column, tr(label), font=bold)
    for row, i in enumerate(history, start=2):
        put(sheet, row, 1, i["started_at"], moment_format)
        if i["ended_at"]:
            put(sheet, row, 2, i["ended_at"], moment_format)
        else:
            put(sheet, row, 2, tr("läuft" if i["open"] else "offen"))
        if i["seconds"] is None:
            put(sheet, row, 3, tr("geplant"))
        else:
            put(sheet, row, 3, span(i["seconds"]), span_format)
        put(sheet, row, 4, i["system"])
        put(sheet, row, 5, tr(i["kind_label"]))
        put(sheet, row, 6, i["title"])
        put(sheet, row, 7, i["description"] or None)
    sheet.auto_filter.ref = f"A1:G{max(len(history) + 1, 2)}"
    sheet.freeze_panes = "A2"
    widths(sheet, {1: 17, 2: 17, 3: 10, 4: 24, 5: 18, 6: 40, 7: 60})

    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
