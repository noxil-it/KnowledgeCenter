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
FLOW_KINDS = (("start", "Start"), ("schritt", "Schritt"), ("entscheidung", "Entscheidung"), ("ende", "Ende"))
FLOW_KIND_LABELS = dict(FLOW_KINDS)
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
    flow = (await conn.execute(text(
        "SELECT id, kind, lane, label, sublabel, description, next_id, yes_id, no_id, step_id FROM process_flow "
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
        "flow": [dict(f) for f in flow],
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
    await index_process(conn, snapshot)  # nur Freigegebenes ist durchsuchbar
    return version


# --- Ablauf als Bahnendiagramm ----------------------------------------------------------------------------

LANE_LABEL_W, LANE_H, COL_W, PAD = 150, 120, 200, 24
BOX_W, BOX_H, DIAMOND_W, DIAMOND_H = 156, 58, 128, 76


def flow_edges(flow: list[dict]) -> list[tuple[int, int, str]]:
    """Verbindungen (von, nach, Beschriftung). Ohne Angabe geht es zum nächsten Element in der Reihenfolge; ein
    Ende hat keinen Nachfolger, eine Entscheidung „ja“ und „nein“."""
    ids = [f["id"] for f in flow]
    edges = []
    for index, f in enumerate(flow):
        following = ids[index + 1] if index + 1 < len(ids) else None
        if f["kind"] == "ende":
            continue
        if f["kind"] == "entscheidung":
            for target, label in ((f.get("yes_id") or following, "ja"), (f.get("no_id"), "nein")):
                if target in ids:
                    edges.append((f["id"], target, label))
        elif (f.get("next_id") or following) in ids:
            edges.append((f["id"], f.get("next_id") or following, ""))
    return edges


def flow_layout(flow: list[dict]) -> dict | None:
    """Positionen für das Diagramm: Bahnen untereinander (in der Reihenfolge ihres ersten Auftretens), Elemente in
    ihrer Reihenfolge von links nach rechts. Verbindungen rechtwinklig, Rücksprünge unter den Bahnen entlang."""
    if not flow:
        return None
    lanes: list[str] = []
    for f in flow:
        lane = f["lane"] or "–"
        if lane not in lanes:
            lanes.append(lane)
    nodes, by_id = [], {}
    for col, f in enumerate(flow):
        lane = lanes.index(f["lane"] or "–")
        w, h = (DIAMOND_W, DIAMOND_H) if f["kind"] == "entscheidung" else (BOX_W, BOX_H)
        cx = LANE_LABEL_W + PAD + col * COL_W + COL_W / 2
        cy = lane * LANE_H + LANE_H / 2
        node = {**f, "number": col + 1, "cx": cx, "cy": cy, "w": w, "h": h, "x": cx - w / 2, "y": cy - h / 2}
        nodes.append(node)
        by_id[f["id"]] = node
    height = len(lanes) * LANE_H
    edges = []
    for source, target, label in flow_edges(flow):
        a, b = by_id[source], by_id[target]
        if b["cx"] > a["cx"]:
            x1, x2 = a["cx"] + a["w"] / 2, b["cx"] - b["w"] / 2
            if label == "ja" and a["cy"] != b["cy"]:  # „ja“ geht aus der Raute nach unten bzw. oben
                y1 = a["cy"] + (a["h"] / 2 if b["cy"] > a["cy"] else -a["h"] / 2)
                path = f"M{a['cx']},{y1} V{b['cy']} H{x2}"
                lx, ly = a["cx"] + 12, (y1 + b["cy"]) / 2
            else:
                mid = x1 + 18 if a["cy"] != b["cy"] else (x1 + x2) / 2
                path = f"M{x1},{a['cy']} H{mid} V{b['cy']} H{x2}"
                lx, ly = (x1 + mid) / 2 + 6, a["cy"] - 8
        else:  # zurück: unter den Bahnen entlang
            low = height - 10
            path = (f"M{a['cx']},{a['cy'] + a['h'] / 2} V{low} H{b['cx']} V{b['cy'] + b['h'] / 2}")
            lx, ly = (a["cx"] + b["cx"]) / 2, low - 6
        edges.append({"path": path, "label": label, "lx": lx, "ly": ly})
    return {"lanes": [{"name": name, "y": i * LANE_H} for i, name in enumerate(lanes)], "nodes": nodes, "edges": edges,
            "width": LANE_LABEL_W + PAD * 2 + len(flow) * COL_W, "height": height, "lane_h": LANE_H,
            "label_w": LANE_LABEL_W}


# --- Freigegebene Prozesse in der Suche ------------------------------------------------------------------

def _sections(c: dict) -> list[tuple[str, str]]:
    """Text des Steckbriefs in Abschnitten (Überschrift, Text) für Suche und KI."""
    owner = c.get("owner_label") or (f"Leitung {c['owner_unit']}" if c.get("owner_unit") else "")
    head = [f"Prozess {c['title']} ({CATEGORY_LABELS.get(c['category'], '')}, Version {c['version']}).",
            f"Prozesseigner: {owner}." if owner else "", c.get("purpose", ""),
            "Vorgaben: " + ", ".join(c["requirements"]) + "." if c.get("requirements") else "",
            "Kennzahlen: " + "; ".join(f"{k['name']} (Ziel {k.get('target') or '–'})" for k in c.get("kpis", [])) + "."
            if c.get("kpis") else "",
            "Risiken: " + ", ".join(c["risks"]) + "." if c.get("risks") else "", c.get("notes", "")]
    sections = [("Überblick", "\n".join(p for p in head if p))]
    for number, step in enumerate(c.get("steps", []), start=1):
        parts = [f"Schritt {number}: {step['title']}.", step.get("description", ""),
                 "Eingang: " + ", ".join(step["inputs"]) + "." if step.get("inputs") else "",
                 "Ergebnis: " + ", ".join(step["outputs"]) + "." if step.get("outputs") else "",
                 "Zuständig: " + ", ".join(step["roles"]) + "." if step.get("roles") else "",
                 "Hilfsmittel: " + ", ".join(step["tools"]) + "." if step.get("tools") else "",
                 "Dokumente: " + ", ".join(d["filename"] for d in step.get("documents", [])) + "."
                 if step.get("documents") else "",
                 "Risiken: " + ", ".join(r["text"] for r in step.get("risks", [])) + "." if step.get("risks") else ""]
        sections.append((f"Schritt {number}: {step['title']}", "\n".join(p for p in parts if p)))
    if c.get("flow"):
        names = {f["id"]: f["label"] for f in c["flow"]}
        lines_ = []
        for f in c["flow"]:
            line = f"{FLOW_KIND_LABELS.get(f['kind'], '')} „{f['label']}“" + (f" ({f['lane']})" if f.get("lane") else "")
            if f.get("description"):
                line += f": {f['description']}"
            lines_.append(line)
        lines_ += [f"„{names[a]}“ → {'(' + label + ') ' if label else ''}„{names[b]}“" for a, b, label in flow_edges(c["flow"])]
        sections.append(("Ablauf", "\n".join(lines_)))
    return [(title, body) for title, body in sections if body.strip()]


async def _process_source(conn: AsyncConnection) -> int:
    source = (await conn.execute(text("SELECT id FROM sources WHERE kind = 'prozess'"))).scalar_one_or_none()
    if source is None:
        source = (await conn.execute(text(
            "INSERT INTO sources (kind, name, root, min_role, enabled) SELECT 'prozess', CASE WHEN EXISTS (SELECT 1 FROM "
            "sources WHERE name = 'Prozesse') THEN 'Prozesse (Prozesslandkarte)' ELSE 'Prozesse' END, '', 'leser', true "
            "RETURNING id"))).scalar_one()
    return source


async def index_process(conn: AsyncConnection, c: dict) -> int:
    """Den freigegebenen Steckbrief als Dokument der Quelle „Prozesse“ ablegen (Abschnitte ohne Vektor; die rechnet
    der Indexer nach). Liefert die Dokument-ID."""
    source = await _process_source(conn)
    title = c["title"]
    document_id = (await conn.execute(text(
        "INSERT INTO documents (source_id, path, filename, ext, size_bytes, mtime, sha256, status, location, indexed_at) "
        "VALUES (:s, :p, :n, 'prozess', 0, now(), :v, 'ok', :loc, now()) ON CONFLICT (source_id, path) DO UPDATE SET "
        "filename = EXCLUDED.filename, mtime = now(), sha256 = EXCLUDED.sha256, status = 'ok', error = NULL, "
        "location = EXCLUDED.location, indexed_at = now() RETURNING id"),
        {"s": source, "p": str(c["id"]), "n": title, "v": f"prozess-v{c['version']}",
         "loc": f"Prozesse › {CATEGORY_LABELS.get(c['category'], '')}"})).scalar_one()
    await conn.execute(text("DELETE FROM chunks WHERE document_id = :d"), {"d": document_id})
    for order, (heading, body) in enumerate(_sections(c)):
        await conn.execute(text(
            "INSERT INTO chunks (document_id, ord, heading_path, page, text, token_count) VALUES (:d, :o, :h, NULL, :t, :n)"),
            {"d": document_id, "o": order, "h": f"{title} > {heading}", "t": body[:20000],
             "n": max(1, int(len(body.split()) * 1.4))})
    return document_id


async def unindex_process(conn: AsyncConnection, process_id: int) -> None:
    await conn.execute(text("DELETE FROM documents d USING sources s WHERE s.id = d.source_id AND s.kind = 'prozess' "
                            "AND d.path = :p"), {"p": str(process_id)})


async def index_missing(conn: AsyncConnection) -> int:
    """Beim Start: freigegebene Prozesse, die noch nicht in der Suche stehen (z. B. vor 0.15.0 freigegeben)."""
    rows = (await conn.execute(text(
        "SELECT v.content FROM processes p JOIN process_versions v ON v.process_id = p.id AND v.version = p.version "
        "WHERE p.version > 0 AND NOT EXISTS (SELECT 1 FROM documents d JOIN sources s ON s.id = d.source_id "
        "WHERE s.kind = 'prozess' AND d.path = CAST(p.id AS text))"))).scalars().all()
    for stored in rows:
        await index_process(conn, stored)
    return len(rows)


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
