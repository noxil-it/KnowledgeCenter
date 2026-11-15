"""Prozesse: Prozesslandkarte und Steckbriefe.

Ein Prozess gehört zu einer der drei Gruppen der Landkarte (Führung, Kern, Unterstützung), hat einen Prozesseigner
(Abteilung aus dem Organigramm), ist Managementsystemen zugeordnet und beschreibt Ziel, Vorgaben, Kennzahlen,
Risiken und die Prozesskette (Schritte mit Eingang, Ergebnis, Dokumenten, Stellen, Hilfsmitteln, Risiken).

Redakteure bearbeiten; jede Änderung macht aus einem freigegebenen Prozess wieder einen Entwurf. Administratoren
geben frei: Die Version steigt, und der ganze Steckbrief wird als Fassung gespeichert (Historie). Überprüft wird
im eingestellten Turnus; ist der Termin erreicht, gilt der Prozess als „Überprüfung fällig“.
"""

import json
from datetime import date

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

CATEGORIES = (("fuehrung", "Führungsprozesse", "steuern"), ("kern", "Kernprozesse", "Wertschöpfung"),
              ("unterstuetzung", "Unterstützungsprozesse", "ermöglichen"))
CATEGORY_LABELS = {key: label for key, label, _ in CATEGORIES}
# Managementsysteme: Schlüssel, Name, Farbe der Markierung
SYSTEMS = (("qualitaet", "Qualität", "#60a5fa"), ("arbeitssicherheit", "Arbeitssicherheit", "#facc15"),
           ("umwelt", "Umwelt", "#4ade80"), ("energie", "Energie", "#fb923c"),
           ("informationssicherheit", "Informationssicherheit", "#a78bfa"))
SYSTEM_KEYS = {key for key, _, _ in SYSTEMS}
RISK_LEVELS = ("niedrig", "mittel", "hoch")
REVIEW_NOTICE_DAYS = 14  # so lange vor dem Termin zeigt die Landkarte „Überprüfung fällig“


class ProcessError(ValueError):
    pass


def state(status: str, next_review: date | None, today: date) -> str:
    """entwurf, faellig oder freigegeben (für Punkt und Hinweis auf der Landkarte)."""
    if status == "entwurf":
        return "entwurf"
    if next_review and (next_review - today).days <= REVIEW_NOTICE_DAYS:
        return "faellig"
    return "freigegeben"


def lines(value: str, limit: int = 50) -> list[str]:
    """Eine Angabe je Zeile (oder durch Komma getrennt, wenn es nur eine Zeile ist)."""
    parts = value.splitlines() if "\n" in value.strip() else value.split(",")
    return [" ".join(p.split())[:300] for p in parts if p.strip()][:limit]


def parse_kpis(value: str) -> list[dict]:
    """Je Zeile: Name | Ziel | Messung."""
    kpis = []
    for line in value.splitlines():
        if not line.strip():
            continue
        name, target, frequency = ([" ".join(p.split()) for p in line.split("|")] + ["", ""])[:3]
        kpis.append({"name": name[:200], "target": target[:100], "frequency": frequency[:100]})
    return kpis[:20]


def parse_risks(value: str) -> list[dict]:
    """Je Zeile: „mittel: Zu weitreichende Rechte“ (ohne Stufe: mittel)."""
    risks = []
    for line in value.splitlines():
        if not line.strip():
            continue
        level, _, rest = line.partition(":")
        if rest and level.strip().lower() in RISK_LEVELS:
            risks.append({"level": level.strip().lower(), "text": " ".join(rest.split())[:300]})
        else:
            risks.append({"level": "mittel", "text": " ".join(line.split())[:300]})
    return risks[:20]


def kpis_text(kpis: list[dict]) -> str:
    return "\n".join(" | ".join([k.get("name", ""), k.get("target", ""), k.get("frequency", "")]).rstrip(" |")
                     for k in kpis)


def risks_text(risks: list[dict]) -> str:
    return "\n".join(f"{r.get('level', 'mittel')}: {r.get('text', '')}" for r in risks)


async def content(conn: AsyncConnection, process_id: int) -> dict | None:
    """Der ganze Steckbrief als Wörterbuch (so wird er auch als Fassung gespeichert)."""
    row = (await conn.execute(text(
        "SELECT p.*, u.name AS owner_unit, l.name AS owner_lead FROM processes p "
        "LEFT JOIN org_units u ON u.id = p.owner_unit_id LEFT JOIN org_people l ON l.id = u.lead_id "
        "WHERE p.id = :id"), {"id": process_id})).mappings().one_or_none()
    if row is None:
        return None
    docs = (await conn.execute(text(
        "SELECT pd.id AS link_id, pd.step_id, d.id, d.filename, d.ext FROM process_documents pd "
        "JOIN documents d ON d.id = pd.document_id WHERE pd.process_id = :id ORDER BY lower(d.filename)"),
        {"id": process_id})).mappings().all()
    steps = (await conn.execute(text(
        "SELECT id, position, title, description, inputs, outputs, roles, tools, risks FROM process_steps "
        "WHERE process_id = :id ORDER BY position, id"), {"id": process_id})).mappings().all()
    by_step: dict[int | None, list[dict]] = {}
    for d in docs:
        by_step.setdefault(d["step_id"], []).append(
            {"link_id": d["link_id"], "id": d["id"], "filename": d["filename"], "ext": d["ext"]})
    return {
        "id": row["id"], "title": row["title"], "category": row["category"], "position": row["position"],
        "owner_unit_id": row["owner_unit_id"], "owner_unit": row["owner_unit"], "owner_lead": row["owner_lead"],
        "owner_label": row["owner_label"], "systems": list(row["systems"]), "status": row["status"],
        "version": row["version"], "purpose": row["purpose"], "requirements": list(row["requirements"]),
        "kpis": list(row["kpis"]), "risks": list(row["risks"]), "notes": row["notes"],
        "review_months": row["review_months"],
        "next_review": row["next_review"].isoformat() if row["next_review"] else None,
        "documents": by_step.get(None, []),
        "steps": [{**{k: (list(v) if isinstance(v, list | tuple) else v) for k, v in s.items()},
                   "documents": by_step.get(s["id"], [])} for s in steps],
    }


async def touch(conn: AsyncConnection, process_id: int, user_id: int) -> None:
    """Nach jeder Änderung: wieder Entwurf, bis ein Administrator freigibt."""
    await conn.execute(text("UPDATE processes SET status = 'entwurf', updated_at = now(), updated_by = :u WHERE id = :id"),
                       {"u": user_id, "id": process_id})


async def release(conn: AsyncConnection, process_id: int, user_id: int, note: str, today: date) -> int:
    """Freigeben: Version + 1, Fassung speichern, nächste Überprüfung setzen (falls keine geplant ist)."""
    current = await content(conn, process_id)
    if current is None:
        raise ProcessError("Den Prozess gibt es nicht mehr.")
    if current["status"] == "freigegeben":
        raise ProcessError("Dieser Stand ist schon freigegeben.")
    if not current["steps"] or not current["purpose"]:
        raise ProcessError("Zum Freigeben braucht der Prozess mindestens Ziel und Zweck und einen Schritt.")
    version = current["version"] + 1
    snapshot = {**current, "status": "freigegeben", "version": version}
    await conn.execute(text(
        "INSERT INTO process_versions (process_id, version, content, note, released_by) "
        "VALUES (:p, :v, CAST(:c AS jsonb), :n, :u)"),
        {"p": process_id, "v": version, "c": json.dumps(snapshot, default=str), "n": note.strip()[:500], "u": user_id})
    await conn.execute(text(
        "UPDATE processes SET status = 'freigegeben', version = :v, next_review = COALESCE(next_review, "
        "CAST(:today AS date) + make_interval(months => review_months)) WHERE id = :id"),
        {"v": version, "id": process_id, "today": today})
    return version


async def mark_reviewed(conn: AsyncConnection, process_id: int, user_id: int, note: str, today: date) -> date:
    row = (await conn.execute(text(
        "UPDATE processes SET next_review = CAST(:today AS date) + make_interval(months => review_months) "
        "WHERE id = :id RETURNING next_review"), {"id": process_id, "today": today})).one_or_none()
    if row is None:
        raise ProcessError("Den Prozess gibt es nicht mehr.")
    await conn.execute(text("INSERT INTO process_reviews (process_id, reviewed_by, note) VALUES (:p, :u, :n)"),
                       {"p": process_id, "u": user_id, "n": note.strip()[:500]})
    return row.next_review


async def find_ablage_document(conn: AsyncConnection, value: str) -> int | None:
    """Dokument der Ablage über Dateiname oder ID (Ablage: für alle sichtbar, also ohne Rechtefilter)."""
    return (await conn.execute(text(
        "SELECT d.id FROM documents d JOIN sources s ON s.id = d.source_id WHERE s.kind = 'upload' "
        "AND (CAST(d.id AS text) = :v OR lower(d.filename) = lower(:v)) ORDER BY d.id LIMIT 1"),
        {"v": value.strip()})).scalar_one_or_none()
