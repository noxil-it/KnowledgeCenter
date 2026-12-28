"""IT-Infrastruktur: Systeme, ihre Störungen und Wartungen, Ausfallzeiten.

Es gibt drei Arten: Ausfall (das System steht; zählt als Ausfallzeit), Störung (läuft eingeschränkt; zählt nicht;
im Programm und in der Datenbank „beeintraechtigung“, so hieß die Art bis 0.145.1) und Wartung (geplant, wird
getrennt ausgewiesen). „Störung“ ist zugleich der Oberbegriff für Ausfall und Störung. Solange das Ende fehlt,
läuft die Störung noch. Die Verfügbarkeit eines Systems im Zeitraum ist der Anteil der Zeit ohne Ausfall;
überlappende Ausfälle desselben Systems zählen einmal.
"""

import io
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import i18n
from app.charts import curve

KINDS = (("ausfall", "Ausfall"), ("beeintraechtigung", "Störung"), ("wartung", "Wartung"))
KIND_LABELS = dict(KINDS)
STATE_LABELS = {"ok": "verfügbar", "ausfall": "Ausfall", "beeintraechtigung": "gestört", "wartung": "Wartung"}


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
        "AND coalesce(i.ended_at, 'infinity') > :start AND (CAST(:sys AS numeric) IS NULL OR i.system_id = :sys) "  # numeric: jede Zahl, auch eine zu große (B-84)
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


def timeline(stats: list[SystemStats], history: list[dict], start: datetime, end: datetime, now: datetime) -> dict | None:
    """Zeitstrahl (C-242): je System eine Zeile über den Zeitraum, darauf Ausfälle, Störungen und Wartungen
    an ihrer Stelle. left und width sind Prozent des Zeitraums. Laufendes reicht bis jetzt, Geplantes ohne Ende bis
    zum Ende des Zeitraums. Systeme außer Betrieb stehen nur da, wenn im Zeitraum etwas war."""
    span = (end - start).total_seconds()
    if span <= 0 or not stats:
        return None
    marks: dict[int, list[dict]] = {}
    for i in sorted(history, key=lambda i: (i["started_at"], i["id"])):
        a = max(i["started_at"], start)
        b = min(i["ended_at"] or (end if i["planned"] else max(now, a)), end)
        if b <= a and not (i["open"] and start <= a < end):
            continue
        marks.setdefault(i["system_id"], []).append({
            **i, "left": round((a - start).total_seconds() / span * 100, 3),
            "width": round(max((b - a).total_seconds(), 0) / span * 100, 3)})
    rows = [{"id": s.id, "name": s.name, "active": s.active, "marks": marks.get(s.id, [])}
            for s in stats if s.active or s.id in marks]
    if not rows:
        return None
    # Striche der Achse: je Tag, je Woche, alle zwei Wochen oder je Monatsanfang, höchstens rund ein Dutzend
    first, days = start.astimezone().date(), round(span / 86400)
    step = 1 if days <= 10 else 7 if days <= 70 else 14 if days <= 150 else 0
    ticks, day = [], first
    while len(ticks) < 40:
        moment = datetime.combine(day, time.min).astimezone()
        if moment >= end:
            break
        if moment >= start:
            ticks.append({"x": round((moment - start).total_seconds() / span * 100, 3), "label": f"{day:%d.%m.}"})
        day = day + timedelta(days=step) if step else (day.replace(day=1) + timedelta(days=32)).replace(day=1)
    if step == 0 and len(ticks) > 13:
        ticks = ticks[::-(-len(ticks) // 13)]
    if len(ticks) > 1 and ticks[1]["x"] - ticks[0]["x"] < 6:  # der erste Tag stünde im Datum des Monatsanfangs
        ticks = ticks[1:]
    seen = {m["kind"] for row in rows for m in row["marks"]}
    return {"rows": rows, "ticks": ticks, "kinds": [(kind, label) for kind, label in KINDS if kind in seen],
            "now": round((now - start).total_seconds() / span * 100, 3) if start < now and (end - now).total_seconds() > span * 0.03 else None}


UPTIME_WEIGHTS = (1, 2, 3, 4, 3, 2, 1)  # der Trend mittelt über sieben Punkte, der Punkt selbst zählt am meisten
UPTIME_FLOORS = (99.9, 99.5, 99, 98, 95, 90, 80, 50, 0)  # unteres Ende der Skala, das erste unter dem tiefsten Wert


def _percent(value: float) -> str:
    return f"{value:.2f}".replace(".", ",") + " %"


def uptime(stats: list[SystemStats], history: list[dict], start: datetime, end: datetime, now: datetime) -> dict | None:
    """Verfügbarkeit über den Zeitraum als Diagramm (C-243): je Abschnitt (Tag, ab gut vier Monaten Woche, ab gut
    zwei Jahren vier Wochen) der Mittelwert der Systeme in Betrieb als Punkt, darüber der Trend (gewichtetes Mittel
    über sieben Punkte um den Punkt herum) als glatte Linie und die Spanne zwischen dem System mit dem niedrigsten
    und dem mit dem höchsten Trend als Band; dazu je Abschnitt Zahl und Dauer von Ausfall und Störung
    (über die Systeme summiert) für die Balken.
    x ist Prozent des Zeitraums wie im Zeitstrahl, y Prozent der Zeichenfläche von oben."""
    until = min(end, now)
    systems = [s for s in stats if s.active] or list(stats)
    span = (end - start).total_seconds()
    if not systems or until <= start or span < 2 * 86400:
        return None
    days = span / 86400
    size = 1 if days <= 124 else 7 if days <= 868 else 28
    spans = {s.id: [(i["started_at"], i["ended_at"] or now) for i in history
                    if i["system_id"] == s.id and i["kind"] == "ausfall" and i["started_at"] <= now] for s in systems}
    faults = {s.id: [(i["started_at"], i["ended_at"] or now) for i in history
                     if i["system_id"] == s.id and i["kind"] != "wartung" and i["started_at"] <= now] for s in systems}
    buckets, begin = [], start
    while begin < until:
        stop = min(begin + timedelta(days=size), end)
        buckets.append((begin, min(stop, until), stop))
        begin = stop

    def rolling(values: list[float]) -> list[float]:
        """Gewichtetes Mittel um jeden Punkt; am Rand zählen die Nachbarn, die es gibt."""
        half, found = len(UPTIME_WEIGHTS) // 2, []
        for n in range(len(values)):
            near = [(UPTIME_WEIGHTS[k - n + half], values[k]) for k in range(max(0, n - half), min(len(values), n + half + 1))]
            found.append(sum(w * v for w, v in near) / sum(w for w, _v in near))
        return found

    per_system = [[100 * (1 - overlap_seconds(spans[s.id], a, b) / (b - a).total_seconds()) for a, b, _stop in buckets]
                  for s in systems]
    values = [sum(column) / len(column) for column in zip(*per_system, strict=True)]
    trend = rolling(values)
    trends = [rolling(series) for series in per_system]
    low, high = ([min(column) for column in zip(*trends, strict=True)], [max(column) for column in zip(*trends, strict=True)])
    banded = len(systems) > 1
    deepest = min(values + (low if banded else []))
    floor = next(f for f in UPTIME_FLOORS if f <= deepest - (100 - deepest) * 0.15)
    counts = [sum(1 for own in faults.values() for a, b in own if a < until_ and b > begin_)
              for begin_, until_, _stop in buckets]
    lost = [sum(overlap_seconds(own, begin_, until_) for own in faults.values()) for begin_, until_, _stop in buckets]
    top = max(lost)

    def hours(seconds: float) -> str:
        if seconds < 3600:
            return f"{max(1, round(seconds / 60))} min" if seconds > 0 else ""
        return f"{seconds / 3600:.1f}".replace(".0", "").replace(".", ",") + " h"

    def y(value: float) -> float:
        return round((100 - value) / (100 - floor) * 100, 2)

    points = []
    for n, (begin_, _until, stop) in enumerate(buckets):
        first, last = begin_.astimezone().date(), (stop - timedelta(seconds=1)).astimezone().date()
        points.append({
            "x": round(((begin_ - start).total_seconds() + (stop - begin_).total_seconds() / 2) / span * 100, 3),
            "y": y(values[n]), "ty": y(trend[n]), "value": _percent(values[n]), "trend": _percent(trend[n]),
            "range": f"{_percent(low[n])} – {_percent(high[n])}" if banded else "", "count": counts[n],
            "lost": hours(lost[n]), "h": max(6, round(lost[n] / top * 100)) if lost[n] else 0,
            "label": f"{first:%d.%m.%Y}" if first == last else f"{first:%d.%m.}–{last:%d.%m.%Y}"})
    path = [(p["x"], p["ty"]) for p in points]
    line = band = ""
    if len(points) > 1:
        line = f"M{path[0][0]:.2f},{path[0][1]:.2f} " + curve(path)
        if banded:
            upper = [(p["x"], y(high[n])) for n, p in enumerate(points)]
            lower = [(p["x"], y(low[n])) for n, p in enumerate(points)][::-1]
            band = (f"M{upper[0][0]:.2f},{upper[0][1]:.2f} {curve(upper)} L{lower[0][0]:.2f},{lower[0][1]:.2f} "
                    f"{curve(lower)} Z")

    def tick(value: float) -> str:
        return f"{value:.2f}".rstrip("0").rstrip(".").replace(".", ",") + " %"

    return {"points": points, "line": line, "band": band, "dots": len(points) <= 93, "top": bool(top),
            "slot": round(size * 86400 / span * 100, 3), "unit": {1: "je Tag", 7: "je Woche", 28: "je 4 Wochen"}[size],
            "ticks": [{"y": 0, "label": tick(100)}, {"y": 50, "label": tick((100 + floor) / 2)},
                      {"y": 100, "label": tick(floor)}]}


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
