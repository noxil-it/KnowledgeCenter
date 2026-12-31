"""Auswertung der Anträge eines Antragsformulars (C-280): ein Kalenderjahr in Zahlen; „Drucken / PDF“ macht daraus
den Jahresbericht. Je Formular einschaltbar (forms.report); es sieht sie, wem das Formular gehört.

Gezählt wird, was jetzt in der Datenbank steht. Mit einer Löschfrist am Formular (forms.keep_months, app/flows.py)
fehlen die gelöschten Anträge; die Seite sagt das.
"""

from collections import Counter
from datetime import date, datetime
from statistics import median

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import audience

MONTHS = ("Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez")
REPORT_YEARS = 6  # so viele Jahre stehen höchstens zur Wahl
REPORT_TOP = 8


def span(hours: float | None) -> tuple[str, str]:
    """Dauer als (Zahl, Einheit) für die Anzeige: Stunden bis zwei Tage, darüber Tage mit einer Stelle."""
    if hours is None:
        return "–", ""
    if hours < 1:
        return "< 1", "Std."
    if hours < 48:
        return str(round(hours)), "Std."
    days = f"{hours / 24:.1f}".replace(".", ",").removesuffix(",0")
    return days, "Tag" if days == "1" else "Tage"


# Stand einer Position, wie die Auswertung ihn nennt: Eine genehmigte Position ohne Schritt ist fertig, mit Schritt
# wartet sie auf die Umsetzung (flows.is_open)
OUTCOMES = (("umgesetzt", "Umgesetzt"), ("genehmigt", "Genehmigt"), ("umzusetzen", "Genehmigt, noch umzusetzen"),
            ("ausstehend", "Wartet auf die Entscheidung"), ("abgelehnt", "Abgelehnt"), ("gestrichen", "Gestrichen"),
            ("zurueckgezogen", "Zurückgezogen"))
# die Spalten der Tabelle „Nach Monat“: wozu jeder Stand zählt
BUCKETS = {"umgesetzt": "granted", "genehmigt": "granted", "umzusetzen": "open", "ausstehend": "open",
           "abgelehnt": "rejected", "gestrichen": "other", "zurueckgezogen": "other"}
NOT_COUNTED = ("abgelehnt", "gestrichen", "zurueckgezogen")  # zählt nicht in die Summe


def _share(part: int, whole: int) -> int:
    return round(100 * part / whole) if whole else 0


async def years(conn: AsyncConnection, form_id: int, today: date) -> list[int]:
    """Jahre mit Anträgen, das laufende zuerst und immer dabei."""
    first = (await conn.execute(text("SELECT min(created_at) FROM form_responses WHERE form_id = :f"),
                                {"f": form_id})).scalar()
    start = first.astimezone().year if first else today.year
    return list(range(today.year, max(min(start, today.year), today.year - REPORT_YEARS + 1) - 1, -1))


async def report(conn: AsyncConnection, form_id: int, year: int) -> dict:
    """Die Anträge eines Kalenderjahres (nach dem Tag, an dem sie gestellt wurden), so wie sie jetzt stehen.
    Gezählt werden die gewählten Positionen; Begleitgruppen, die nur mitlaufen, bleiben außen vor. picks: Das
    Formular hat eine Auswahl, ein Antrag also mehrere Positionen – sonst ist die eine Position der Antrag selbst.
    Dauern sind Mediane ab dem Antrag. Abteilungen: die der antragstellenden Person, wie sie heute eingetragen ist."""
    start, end = datetime(year, 1, 1).astimezone(), datetime(year + 1, 1, 1).astimezone()
    rows = (await conn.execute(text(
        "SELECT r.id, r.user_id, r.created_at, i.id AS item, i.label, i.question_id, i.state, i.step_id, "
        "       i.decided_at, i.done_at, i.quantity, i.price_cents, i.currency "
        "FROM form_responses r LEFT JOIN form_items i ON i.response_id = r.id AND i.follows = '{}' "
        "WHERE r.form_id = :f AND r.approval IS NOT NULL AND r.created_at >= :a AND r.created_at < :b "
        "ORDER BY r.id, i.id"), {"f": form_id, "a": start, "b": end})).all()
    people = {r.user_id for r in rows if r.user_id}
    department = {p.id: p.dep for p in await conn.execute(text(
        f"SELECT prof.id, prof.dep FROM ({audience.PROFILES}) prof WHERE prof.id = ANY(:u)"), {"u": list(people)})} \
        if people else {}
    months = [{"label": label, "requests": 0, "items": 0, "granted": 0, "rejected": 0, "other": 0, "open": 0}
              for label in MONTHS]
    states = {key: 0 for key, _ in OUTCOMES}
    departments, entries, sums = Counter(), {}, Counter()
    seen, pending, approved, rejected, picks = set(), set(), 0, 0, False
    to_decision, to_done = [], []
    for r in rows:
        month = months[r.created_at.astimezone().month - 1]
        if r.id not in seen:
            seen.add(r.id)
            month["requests"] += 1
            departments[(department.get(r.user_id) or "").strip()] += 1
        if r.item is None:
            continue
        state = "umzusetzen" if r.state == "genehmigt" and r.step_id is not None else r.state
        picks = picks or r.question_id is not None
        month["items"] += 1
        month[BUCKETS[state]] += 1
        states[state] += 1
        if BUCKETS[state] == "open":
            pending.add(r.id)
        entry = entries.setdefault(r.label, {"label": r.label, "count": 0})
        entry["count"] += r.quantity
        if r.price_cents is not None and state not in NOT_COUNTED:
            sums[r.currency] += r.quantity * r.price_cents
        if r.decided_at:
            approved += state != "abgelehnt"
            rejected += state == "abgelehnt"
            to_decision.append((r.decided_at - r.created_at).total_seconds() / 3600)
        if state == "umgesetzt" and r.done_at:
            to_done.append((r.done_at - r.created_at).total_seconds() / 3600)
    total, count = sum(states.values()), len(seen)
    peak = max((m["requests"] for m in months), default=0)
    for m in months:
        m["height"] = round(100 * m["requests"] / peak, 1) if peak else 0

    def ranked(found: list[dict]) -> list[dict]:
        found = sorted(found, key=lambda e: (-e["count"], e["label"].lower()))[:REPORT_TOP]
        top = found[0]["count"] if found else 0
        return [{**e, "width": round(100 * e["count"] / top, 1) if top else 0} for e in found]

    return {
        "year": year, "requests": count, "items": total, "open": len(pending), "picks": picks,
        "per_request": f"{total / count:.1f}".replace(".", ",") if count else "–",
        "sums": sorted(sums.items()),  # je Währung, in Cent
        "months": months,
        "outcomes": [{"key": key, "label": label, "count": states[key], "share": _share(states[key], total),
                      "width": round(100 * states[key] / max(states.values()), 1) if total else 0}
                     for key, label in OUTCOMES if states[key]],
        "decided": approved + rejected, "approved": approved, "rejected": rejected,
        "approved_share": _share(approved, approved + rejected),
        "to_decision": span(median(to_decision) if to_decision else None),
        "to_done": span(median(to_done) if to_done else None), "implemented": bool(to_done) or bool(states["umzusetzen"]),
        "top_entries": ranked(list(entries.values())) if picks else [],
        "departments": ranked([{"label": name, "count": n} for name, n in departments.items()]),
    }
