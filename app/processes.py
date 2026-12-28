"""Prozesse: Prozesslandkarte und Steckbriefe.

Ein Prozess gehört zu einem Bereich der Landkarte (Führung, Kern, Unterstützung; weitere legt der Administrator
an), dort optional zu einer Prozessgruppe (z. B. IT unter Unterstützung, auch verschachtelt), hat einen Prozesseigner (Abteilung aus dem
Organigramm), ist Managementsystemen zugeordnet (anpassbar) und beschreibt Ziel, Vorgaben, Kennzahlen, Risiken und
die Prozesskette (Schritte mit Eingang, Ergebnis, Dokumenten, Stellen, Hilfsmitteln, Risiken).

Geltungsbereich: ohne Angabe gilt ein Prozess für die ganze Unternehmensgruppe (global), sonst für die gewählten
Gesellschaften und Abteilungen. Eine Gesellschaft kann eine eigene Variante ableiten (Kopie mit eigener Freigabe und Version); in
der Ansicht dieser Gesellschaft ersetzt die Variante den Ausgangsprozess.

Nur Administratoren bearbeiten; jede Änderung macht aus einem freigegebenen Prozess wieder einen Entwurf. Beim
Freigeben steigt die Version, und der ganze Steckbrief wird als Fassung gespeichert (Historie). Überprüft wird im
eingestellten Turnus; ist der Termin erreicht, gilt der Prozess als „Überprüfung fällig“.
"""

import json
import re
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urlencode

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import files, titles
from app.digits import is_number

COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
RISK_LEVELS = ("niedrig", "mittel", "hoch")
# Darstellung der Schritte in der Sicht: untereinander an einer Linie (ein Ablauf) oder nebeneinander als Spalten
# mit den Angaben in gemeinsamen Zeilen (die Schritte sind Teilprozesse, die für sich stehen)
LAYOUTS = ("liste", "spalten")
FLOW_KINDS = (("start", "Start"), ("schritt", "Schritt"), ("entscheidung", "Entscheidung"), ("ende", "Ende"))
FLOW_KIND_LABELS = dict(FLOW_KINDS)
REVIEW_NOTICE_DAYS = 14  # so lange vor dem Termin zeigt die Landkarte „Überprüfung fällig“
# Entwürfe sieht nur, wer Prozesse bearbeiten oder freigeben darf. Alle anderen sehen einen Prozess `p` erst mit
# seiner ersten freigegebenen Fassung (version > 0) und lesen diese, auch wenn schon wieder daran gearbeitet wird.
RELEASED_SQL = "(:drafts OR p.version > 0)"


# Ein freigegebener Prozess, an dem wieder gearbeitet wird (status 'entwurf', version > 0): Wer keine Entwürfe sieht,
# liest überall seine freigegebene Fassung, auch den Titel in Listen und Verweisen und bei der Suche (B-49).
# READER_JOIN hängt sie als rv an; rv.content ist nur dann gesetzt. Beides braucht den Parameter :drafts.
READER_JOIN = ("LEFT JOIN process_versions rv ON rv.process_id = p.id AND rv.version = p.version AND NOT :drafts "
               "AND p.status = 'entwurf'")


def reader_title(alias: str = "p", drafts: str = ":drafts") -> str:
    """SQL für den Titel, wie ihn die Person liest; ohne READER_JOIN, für beliebige Abfragen. drafts: 'false' für
    Stellen, an denen immer die freigegebene Fassung gilt."""
    return (f"CASE WHEN NOT {drafts} AND {alias}.status = 'entwurf' THEN COALESCE((SELECT rt.content->>'title' "
            f"FROM process_versions rt WHERE rt.process_id = {alias}.id AND rt.version = {alias}.version), "
            f"{alias}.title) ELSE {alias}.title END")


def sees_drafts(user) -> bool:
    return user.can("processes.edit") or user.can("processes.release")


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
    """Eine Angabe je Zeile (oder durch Komma getrennt, wenn es nur eine Zeile ist; ein Komma in Klammern trennt
    nicht: „Infrastruktur (Server, Netzwerke)“ ist eine Angabe)."""
    parts = value.splitlines() if "\n" in value.strip() else re.split(r",(?![^()]*\))", value)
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
    """Je Zeile: „mittel: Zu weitreichende Rechte | Rezertifizierung halbjährlich“, also Stufe, Risiko und nach dem
    senkrechten Strich die Maßnahme dagegen. Beides darf fehlen: Ohne Stufe ist das Risiko noch nicht bewertet
    (level ""), ohne Strich gibt es noch keine Maßnahme."""
    risks = []
    for line in value.splitlines():
        if not line.strip():
            continue
        line, _, measure = line.partition("|")
        level, _, rest = line.partition(":")
        if not (rest.strip() and level.strip().lower() in RISK_LEVELS):
            level, rest = "", line
        risks.append({"level": level.strip().lower(), "text": " ".join(rest.split())[:300],
                      "measure": " ".join(measure.split())[:300]})
    return [r for r in risks if r["text"]][:20]


def kpis_text(kpis: list[dict]) -> str:
    return "\n".join(" | ".join([k.get("name", ""), k.get("target", ""), k.get("frequency", "")]).rstrip(" |")
                     for k in kpis)


def risks_text(risks: list[dict]) -> str:
    return "\n".join((f"{r['level']}: " if r.get("level") else "") + r.get("text", "")
                     + (f" | {r['measure']}" if r.get("measure") else "") for r in risks)


async def risk_register(conn: AsyncConnection, *, drafts: bool) -> list[dict]:
    """Alle Risiken aller Prozesse im aktuellen Stand, die schwersten zuerst, die ohne Stufe am Ende: die der Schritte
    (Stufe und Maßnahme, soweit angegeben) und die des ganzen Prozesses (ohne beides). Ohne drafts: nur
    Freigegebenes, bei einem Prozess in Arbeit aus seiner letzten freigegebenen Fassung."""
    rows = (await conn.execute(text(
        "SELECT p.id, p.title, p.status, p.version, p.risks AS overall, s.title AS step, s.risks, s.detail_id, "
        "row_number() OVER (PARTITION BY p.id ORDER BY s.position, s.id) AS number "
        f"FROM processes p LEFT JOIN process_steps s ON s.process_id = p.id WHERE {RELEASED_SQL} "
        "ORDER BY lower(p.title), p.id, number"), {"drafts": drafts})).mappings().all()
    register, seen = [], set()
    for r in rows:
        base = {"process_id": r["id"], "process": r["title"], "draft": drafts and r["status"] == "entwurf"}
        first = r["id"] not in seen
        seen.add(r["id"])
        if not drafts and r["status"] == "entwurf":  # in Arbeit: es gilt die freigegebene Fassung
            if not first:
                continue
            released = await released_content(conn, r["id"], r["version"]) or {}
            base["process"] = released.get("title") or r["title"]  # auch ihr Titel, nicht der Arbeitstitel (B-58)
            register += [{**base, "level": "", "text": t, "measure": "", "step": "", "number": 0}
                         for t in released.get("risks") or []]
            register += [{**base, "level": k.get("level", ""), "text": k.get("text", ""), "measure": k.get("measure", ""),
                          "step": s.get("title", ""), "number": number}
                         for number, s in enumerate(released.get("steps") or [], 1) if not s.get("detail")
                         for k in s.get("risks") or []]
            continue
        if first:
            register += [{**base, "level": "", "text": t, "measure": "", "step": "", "number": 0} for t in r["overall"]]
        register += [{**base, "level": k.get("level", ""), "text": k.get("text", ""), "measure": k.get("measure", ""),
                      "step": r["step"], "number": r["number"]}
                     for k in (r["risks"] or []) if r["detail_id"] is None]  # sonst gelten die des eigenen Prozesses
    order = {"hoch": 0, "mittel": 1, "niedrig": 2, "": 3}
    return sorted(register, key=lambda k: (order.get(k["level"], 3), k["process"].lower(), k["number"]))


async def content(conn: AsyncConnection, process_id: int) -> dict | None:
    """Der ganze Steckbrief als Wörterbuch (so wird er auch als Fassung gespeichert)."""
    row = (await conn.execute(text(
        f"SELECT p.*, u.name AS owner_unit, {titles.sql('l')} AS owner_lead, g.name AS group_name, b.title AS base_title, "
        "a.name AS category_label FROM processes p LEFT JOIN org_units u ON u.id = p.owner_unit_id "
        "LEFT JOIN org_people l ON l.id = u.lead_id AND NOT l.hidden LEFT JOIN process_groups g ON g.id = p.group_id "
        "LEFT JOIN processes b ON b.id = p.variant_of LEFT JOIN process_areas a ON a.key = p.category "
        "WHERE p.id = :id"), {"id": process_id})).mappings().one_or_none()
    if row is None:
        return None
    companies = (await conn.execute(text(
        "SELECT c.id, c.name FROM process_companies pc JOIN org_companies c ON c.id = pc.company_id "
        "WHERE pc.process_id = :id ORDER BY lower(c.name)"), {"id": process_id})).mappings().all()
    scope_units = (await conn.execute(text(
        "SELECT u.id, u.name FROM process_units pu JOIN org_units u ON u.id = pu.unit_id "
        "WHERE pu.process_id = :id ORDER BY lower(u.name)"), {"id": process_id})).mappings().all()
    docs = (await conn.execute(text(
        "SELECT pd.id AS link_id, pd.step_id, d.id, d.filename, d.ext FROM process_documents pd "
        "JOIN documents d ON d.id = pd.document_id WHERE pd.process_id = :id ORDER BY lower(d.filename)"),
        {"id": process_id})).mappings().all()
    steps = (await conn.execute(text(
        "SELECT s.id, s.position, s.title, s.description, s.inputs, s.outputs, s.roles, s.tools, s.risks, "
        "s.detail_id, d.title AS detail_title FROM process_steps s LEFT JOIN processes d ON d.id = s.detail_id "
        "WHERE s.process_id = :id ORDER BY s.position, s.id"), {"id": process_id})).mappings().all()
    flow = (await conn.execute(text(
        "SELECT id, kind, lane, label, sublabel, description, next_id, yes_id, no_id, step_id FROM process_flow "
        "WHERE process_id = :id ORDER BY position, id"), {"id": process_id})).mappings().all()
    by_step: dict[int | None, list[dict]] = {}
    for d in docs:
        by_step.setdefault(d["step_id"], []).append(
            {"link_id": d["link_id"], "id": d["id"], "filename": d["filename"], "ext": d["ext"]})
    return {
        "id": row["id"], "title": row["title"], "category": row["category"], "position": row["position"],
        "group_id": row["group_id"], "group_name": row["group_name"], "variant_of": row["variant_of"],
        "base_title": row["base_title"], "companies": [dict(c) for c in companies],
        "units": [dict(u) for u in scope_units], "category_label": row["category_label"] or "",
        "owner_unit_id": row["owner_unit_id"], "owner_unit": row["owner_unit"], "owner_lead": row["owner_lead"],
        "owner_label": row["owner_label"], "systems": list(row["systems"]), "status": row["status"],
        "version": row["version"], "purpose": row["purpose"], "requirements": list(row["requirements"]),
        "kpis": list(row["kpis"]), "risks": list(row["risks"]), "notes": row["notes"],
        "review_months": row["review_months"], "layout": row["layout"],
        "next_review": row["next_review"].isoformat() if row["next_review"] else None,
        "documents": by_step.get(None, []),
        "steps": [{**{k: (list(v) if isinstance(v, list | tuple) else v) for k, v in s.items()},
                   "documents": by_step.get(s["id"], [])} for s in steps],
        "flow": [dict(f) for f in flow],
    }


def summarize(c: dict) -> dict:
    """Ein ganzer Prozess als ein Schritt: was ein Schritt eines anderen Prozesses zeigt, wenn dieser Prozess sein
    eigener Prozess ist. Stellen, Hilfsmittel, Risiken und Dokumente aller Schritte zusammen (Risiken und Dokumente des
    ganzen Prozesses dazu), jeweils einmal; Ausgang: alle Ausgänge der Schritte; Eingang: alle Eingänge, die nicht
    einer der Schritte selbst liefert (was innen entsteht, kommt nicht von außen). Beschreibung: Ziel und Zweck."""
    steps = c.get("steps") or []

    def key(value) -> str:
        return " ".join(str(value).split()).lower()

    def once(values) -> list:
        seen, kept = set(), []
        for value in values:
            if key(value) and key(value) not in seen:
                seen.add(key(value))
                kept.append(value)
        return kept

    made = {key(v) for s in steps for v in s.get("outputs") or []}
    risks = [{"level": r.get("level", ""), "text": r.get("text", ""), "measure": r.get("measure", "")}
             for s in steps for r in s.get("risks") or []]
    risks += [{"level": "", "text": t, "measure": ""} for t in c.get("risks") or []]
    known, documents = set(), []
    for d in [*(c.get("documents") or []), *(d for s in steps for d in s.get("documents") or [])]:
        if d["id"] not in known:
            known.add(d["id"])
            documents.append(d)
    by_text = {key(r["text"]): r for r in reversed(risks)}  # das erste Vorkommen gilt (das eines Schritts mit Stufe)
    return {
        "description": c.get("purpose") or "",
        "roles": once(v for s in steps for v in s.get("roles") or []),
        "inputs": once(v for s in steps for v in s.get("inputs") or [] if key(v) not in made),
        "outputs": once(v for s in steps for v in s.get("outputs") or []),
        "tools": once(v for s in steps for v in s.get("tools") or []),
        "risks": [by_text[k] for k in once(key(r["text"]) for r in risks)],
        "documents": documents,
    }


async def released_content(conn: AsyncConnection, process_id: int, version: int) -> dict | None:
    """Eine freigegebene Fassung, wie sie gespeichert wurde."""
    return (await conn.execute(text("SELECT content FROM process_versions WHERE process_id = :p AND version = :v"),
                               {"p": process_id, "v": version})).scalar_one_or_none()


async def without_drafts(conn: AsyncConnection, c: dict) -> dict:
    """Für alle, die keine Entwürfe sehen: Verweise auf Prozesse ohne freigegebene Fassung entfallen (eigener Prozess
    eines Schritts, Kasten im Ablauf). Der Schritt selbst bleibt, wie er freigegeben wurde."""
    hidden = set((await conn.execute(text("SELECT id FROM processes WHERE version = 0"))).scalars())

    def flow(items: list[dict] | None) -> list[dict]:
        return [{**n, "detail_id": None, "detail_title": ""} if n.get("detail_id") in hidden else n for n in items or []]

    steps = []
    for step in c.get("steps") or []:
        if step.get("detail_id") in hidden:
            step = {k: v for k, v in step.items() if k != "detail"} | {"detail_id": None, "detail_title": ""}
        elif step.get("detail"):
            step = {**step, "detail": {**step["detail"], "flow": flow(step["detail"].get("flow"))}}
        steps.append(step)
    return {**c, "steps": steps}


async def with_details(conn: AsyncConnection, c: dict, seen: frozenset[int] = frozenset(), *, drafts: bool = True) -> dict:
    """Der Steckbrief, wie er gelesen wird: Hat ein Schritt einen eigenen Prozess (detail_id), gelten dessen Angaben
    statt der eigenen des Schritts (summarize), und zwar aus dessen letzter freigegebener Fassung; gibt es noch
    keine, aus seinem Entwurf (ohne drafts: dann bleibt der Schritt, wie er ist). step["detail"] nennt Prozess und
    Fassung (version 0: Entwurf). Der Name des Schritts bleibt. Verweist ein Einzelprozess im Kreis zurück, bleibt
    der Schritt, wie er ist."""
    seen = seen | {c["id"]}
    steps = []
    for step in c.get("steps") or []:
        detail_id = step.get("detail_id")
        source, version = None, 0
        if detail_id and detail_id not in seen:
            released = (await conn.execute(text(
                "SELECT version, content FROM process_versions WHERE process_id = :d ORDER BY version DESC LIMIT 1"),
                {"d": detail_id})).one_or_none()
            if released is not None:
                source, version = released.content, released.version  # dort ist schon aufgelöst, was darunter hängt
            elif drafts:
                draft = await content(conn, detail_id)
                source = await with_details(conn, draft, seen) if draft else None
        if source is None:
            steps.append(step)
        else:
            steps.append({**step, **summarize(source),
                          "detail": {"id": detail_id, "title": step.get("detail_title") or "", "version": version,
                                     "flow": linked_flow(source)}})
    return {**c, "steps": steps}


def linked_flow(c: dict) -> list[dict]:
    """Der Ablauf, jedes Element mit dem eigenen Prozess seines Schritts (detail_id, detail_title): Dorthin führt der
    Kasten im Diagramm."""
    steps = {s["id"]: s for s in c.get("steps") or []}
    return [{**f, "detail_id": steps.get(f.get("step_id"), {}).get("detail_id"),
             "detail_title": steps.get(f.get("step_id"), {}).get("detail_title") or ""} for f in c.get("flow") or []]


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
    # mit den Angaben der eigenen Prozesse der Schritte, wie sie jetzt gelten: Die Fassung bleibt, wie sie freigegeben
    # wurde. Ein eigener Prozess ohne freigegebene Fassung bleibt draußen: Sein Entwurf wäre sonst mit freigegeben,
    # für alle lesbar und durchsuchbar (B-49); der Schritt zeigt bis dahin seine eigenen Angaben
    snapshot = {**(await with_details(conn, current, drafts=False)), "status": "freigegeben", "version": version}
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
            if a["cy"] == b["cy"] and any(a["cx"] < n["cx"] < b["cx"] and n["cy"] == a["cy"] for n in nodes):
                # in derselben Bahn liegt etwas dazwischen: außen herum statt hindurch, „nein“ unten, sonst oben
                side = 1 if label == "nein" else -1
                y = a["cy"] + side * (LANE_H / 2 - 13)
                path = f"M{a['cx']},{a['cy'] + side * a['h'] / 2} V{y} H{b['cx']} V{b['cy'] + side * b['h'] / 2}"
                lx, ly = a["cx"] + 10, y + (-6 if side > 0 else 14)
            elif label == "ja" and a["cy"] != b["cy"]:  # „ja“ geht aus der Raute nach unten bzw. oben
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
    place = " › ".join(p for p in (c.get("category_label") or "", c.get("group_name") or "") if p)
    scope = ", ".join([co["name"] for co in c.get("companies") or []]
                      + [f"Abteilung {u['name']}" for u in c.get("units") or []])
    head = [f"Prozess {c['title']} ({place}, Version {c['version']}).",
            f"Variante von „{c['base_title']}“." if c.get("base_title") else "",
            f"Gilt für: {scope}." if scope else "Gilt für die ganze Unternehmensgruppe.",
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
                 "Risiken: " + "; ".join(
                     r["text"] + (f" (Maßnahme: {r['measure']})" if r.get("measure") else "")
                     for r in step.get("risks", [])) + "." if step.get("risks") else ""]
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
    title = search_title(c)
    document_id = (await conn.execute(text(
        "INSERT INTO documents (source_id, path, filename, ext, size_bytes, mtime, sha256, status, location, indexed_at) "
        "VALUES (:s, :p, :n, 'prozess', 0, now(), :v, 'ok', :loc, now()) ON CONFLICT (source_id, path) DO UPDATE SET "
        "filename = EXCLUDED.filename, mtime = now(), sha256 = EXCLUDED.sha256, status = 'ok', error = NULL, "
        "location = EXCLUDED.location, indexed_at = now() RETURNING id"),
        {"s": source, "p": str(c["id"]), "n": title, "v": f"prozess-v{c['version']}",
         "loc": " › ".join(p for p in ("Prozesse", c.get("category_label") or "", c.get("group_name") or "") if p)})
    ).scalar_one()
    await conn.execute(text("DELETE FROM chunks WHERE document_id = :d"), {"d": document_id})
    for order, (heading, body) in enumerate(_sections(c)):
        await conn.execute(text(
            "INSERT INTO chunks (document_id, ord, heading_path, page, text, token_count) VALUES (:d, :o, :h, NULL, :t, :n)"),
            {"d": document_id, "o": order, "h": f"{title} > {heading}", "t": body[:20000],
             "n": max(1, int(len(body.split()) * 1.4))})
    return document_id


def search_title(c: dict) -> str:
    """Name in Suche und KI; eine Variante trägt ihre Gesellschaft im Namen."""
    if c.get("variant_of") and c.get("companies"):
        return f"{c['title']} ({', '.join(co['name'] for co in c['companies'])})"
    return c["title"]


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


async def reindex(conn: AsyncConnection) -> int:
    """Die Suche an den Bestand angleichen, wenn Prozesse oder der Suchindex aus einer Sicherung kommen: Einträge zu
    Prozessen, die es nicht gibt oder die nicht freigegeben sind, gehen; alle freigegebenen stehen danach mit ihrer
    geltenden Fassung darin. Liefert deren Zahl."""
    await conn.execute(text(
        "DELETE FROM documents d USING sources s WHERE s.id = d.source_id AND s.kind = 'prozess' AND NOT EXISTS "
        "(SELECT 1 FROM processes p WHERE p.version > 0 AND CAST(p.id AS text) = d.path)"))
    rows = (await conn.execute(text(
        "SELECT v.content FROM processes p JOIN process_versions v ON v.process_id = p.id AND v.version = p.version "
        "WHERE p.version > 0 ORDER BY p.id"))).scalars().all()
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


async def org_roles(conn: AsyncConnection) -> dict[str, tuple[str, str]]:
    """Stellen und Positionen des Organigramms: klein geschriebener Name -> (Name, Adresse im Organigramm). Darüber
    wird eine Stelle eines Schritts zum Verweis, wenn es im Organigramm eine gleichen Namens gibt: zuerst eine
    Position, sonst die Stelle einer Abteilung, sonst die Geschäftsführung einer Gesellschaft."""
    rows = (await conn.execute(text(
        "SELECT name, 'position' AS key, id, 1 AS rank FROM org_positions "
        "UNION ALL SELECT p.title, 'einheit', p.unit_id, 2 FROM org_people p "
        "JOIN org_units u ON u.id = p.unit_id AND NOT u.hidden WHERE p.title <> '' AND NOT p.hidden "
        "UNION ALL SELECT a.title, 'einheit', a.unit_id, 2 FROM org_assignments a "  # Stelle nur mit weiteren Personen
        "JOIN org_units u ON u.id = a.unit_id AND NOT u.hidden JOIN org_people p ON p.id = a.person_id AND NOT p.hidden "
        "WHERE a.title <> '' "
        "UNION ALL SELECT l.title, 'gesellschaft', l.company_id, 3 "
        "FROM org_company_leads l JOIN org_companies c ON c.id = l.company_id AND NOT c.hidden WHERE l.title <> '' "
        "ORDER BY 4, 1"))).all()
    found: dict[str, tuple[str, str]] = {}
    for name, key, ident, _ in rows:
        target = {key: ident} if key == "position" else {key: ident, "stelle": name}
        found.setdefault(" ".join(name.split()).lower(), (name, "/organigramm?" + urlencode(target)))
    return found


async def role_processes(conn: AsyncConnection, role: str, *, drafts: bool) -> list[dict]:
    """Prozesse, in deren Schritten diese Stelle steht (für das Organigramm). Schritte mit eigenem Prozess zählen
    nicht: Für sie gelten dessen Angaben, und der nennt die Stelle selbst. Ohne drafts zählen bei einem Prozess in
    Arbeit die Schritte seiner freigegebenen Fassung."""
    rows = await conn.execute(text(
        f"SELECT DISTINCT p.id, COALESCE(rv.content->>'title', p.title) AS title, p.variant_of, "
        f"lower(COALESCE(rv.content->>'title', p.title)) AS sort FROM processes p {READER_JOIN} "
        f"WHERE {RELEASED_SQL} AND CASE WHEN rv.content IS NOT NULL THEN EXISTS (SELECT 1 FROM "
        "jsonb_array_elements(rv.content->'steps') st, jsonb_array_elements_text(st->'roles') r "
        "WHERE st->>'detail_id' IS NULL AND lower(r) = lower(:t)) ELSE EXISTS (SELECT 1 FROM process_steps s, "
        "unnest(s.roles) r WHERE s.process_id = p.id AND s.detail_id IS NULL AND lower(r) = lower(:t)) END "
        "ORDER BY sort, p.id"), {"t": " ".join(role.split()), "drafts": drafts})
    return [dict(r) for r in rows.mappings()]


async def interfaces(conn: AsyncConnection, c: dict, *, drafts: bool) -> dict:
    """Schnittstellen zu anderen Prozessen. Nennt ein Eingang oder Ausgang eines Schritts den Namen eines anderen
    Prozesses, ist das ein Verweis dorthin: Der Prozess erhält etwas von ihm (Eingang) bzw. liefert an ihn (Ausgang).
    Dasselbe gilt umgekehrt, wenn ein anderer Prozess diesen hier nennt. Ist dieser Prozess als eigener Prozess eines
    Schritts hinterlegt (detail_id), ist er Teil jenes Prozesses (part_of). Liefert die Adressen je Name (urls) und die
    Listen (receives, delivers, part_of) mit id und title. Varianten zählen nicht als Ziel."""
    own = c.get("variant_of") or c["id"]
    others = {r.key: {"id": r.id, "title": r.title} for r in await conn.execute(text(
        f"SELECT p.id, {reader_title()} AS title, lower({reader_title()}) AS key FROM processes p "
        f"WHERE p.variant_of IS NULL AND p.id <> :id AND {RELEASED_SQL} ORDER BY p.id DESC"),
        {"id": own, "drafts": drafts})}
    sides: dict[str, dict[int, dict]] = {"receives": {}, "delivers": {}, "part_of": {}}
    for step in c.get("steps", []):
        for field_, side in (("inputs", "receives"), ("outputs", "delivers")):
            for name in step.get(field_) or []:
                other = others.get(" ".join(name.split()).lower())
                if other:
                    sides[side][other["id"]] = other
    wanted = " ".join(c["title"].split()).lower()
    found = [(r.id, r.title, r.gives, r.takes, r.part) for r in await conn.execute(text(
        "SELECT DISTINCT p.id, p.title, EXISTS (SELECT 1 FROM unnest(s.outputs) x WHERE lower(x) = :t) AS gives, "
        "EXISTS (SELECT 1 FROM unnest(s.inputs) x WHERE lower(x) = :t) AS takes, "
        f"COALESCE(s.detail_id = :id, false) AS part FROM processes p {READER_JOIN} "
        "JOIN process_steps s ON s.process_id = p.id WHERE p.variant_of IS NULL AND p.id <> :id "
        f"AND {RELEASED_SQL} AND rv.content IS NULL"), {"t": wanted, "id": own, "drafts": drafts})]
    # Prozesse in Arbeit, für alle ohne Entwürfe: Es zählen die Schritte der freigegebenen Fassung
    for r in await conn.execute(text(
            f"SELECT p.id, rv.content FROM processes p {READER_JOIN} WHERE p.variant_of IS NULL AND p.id <> :id "
            "AND rv.content IS NOT NULL"), {"id": own, "drafts": drafts}):
        for step in r.content.get("steps") or []:
            names = {side: {" ".join(str(v).split()).lower() for v in step.get(side) or []} for side in ("outputs", "inputs")}
            found.append((r.id, r.content.get("title") or "", wanted in names["outputs"], wanted in names["inputs"],
                          step.get("detail_id") == own))
    for other_id, title, gives, takes, part in found:
        other = {"id": other_id, "title": title}
        if gives:  # der andere nennt diesen Prozess als Ausgang: er liefert hierher
            sides["receives"][other_id] = other
        if takes:
            sides["delivers"][other_id] = other
        if part:
            sides["part_of"][other_id] = other
    return {"urls": {key: f"/prozesse/{other['id']}" for key, other in others.items()},
            **{side: sorted(hits.values(), key=lambda o: o["title"].lower()) for side, hits in sides.items()}}


async def detail_options(conn: AsyncConnection, c: dict) -> list[dict]:
    """Prozesse, die sich als eigener Prozess eines Schritts wählen lassen: alle außer dem Prozess selbst, seinem
    Ausgangsprozess und Varianten."""
    rows = await conn.execute(text(
        "SELECT id, title FROM processes WHERE variant_of IS NULL AND id NOT IN (:id, :base) ORDER BY lower(title), id"),
        {"id": c["id"], "base": c.get("variant_of") or c["id"]})
    return [dict(r) for r in rows.mappings()]


async def find_ablage_document(conn: AsyncConnection, value: str, user) -> int | None:
    """Dokument der Ablage über Dateiname oder ID. Dokumente in Ordnern, die diese Person nicht sehen darf
    (files.closed_folders), gibt es für sie nicht."""
    closed = await files.closed_folders(conn, user)
    return (await conn.execute(text(
        "SELECT d.id FROM documents d JOIN sources s ON s.id = d.source_id WHERE s.kind = 'upload' "
        "AND (CAST(d.id AS text) = :v OR lower(d.filename) = lower(:v)) AND NOT (d.folder_id = ANY(:closed)) "
        "ORDER BY d.id LIMIT 1"), {"v": value.strip(), "closed": list(closed)})).scalar_one_or_none()


async def without_closed(conn: AsyncConnection, user, c: dict) -> dict:
    """Der Steckbrief ohne verknüpfte Dokumente aus Ordnern der Ablage, die diese Person nicht sehen darf – am
    Prozess, an den Schritten und in allem, was Schritte von ihrem eigenen Prozess übernehmen."""
    closed = await files.closed_folders(conn, user)
    if not closed:
        return c
    hidden = set((await conn.execute(text("SELECT id FROM documents WHERE folder_id = ANY(:closed)"),
                                     {"closed": list(closed)})).scalars())

    def walk(value):
        if isinstance(value, dict):
            return {key: [d for d in item if not (isinstance(d, dict) and d.get("id") in hidden)]
                    if key == "documents" and isinstance(item, list) else walk(item) for key, item in value.items()}
        if isinstance(value, list):
            return [walk(item) for item in value]
        return value

    return walk(c)


# --- Managementsysteme, Prozessgruppen, Baum der Landkarte -----------------------------------------------

async def areas(conn: AsyncConnection) -> list[dict]:
    """Bereiche der Landkarte in ihrer Reihenfolge (Schlüssel, Name, Untertitel, Farbe)."""
    rows = await conn.execute(text("SELECT id, key, name, subtitle, color, position FROM process_areas "
                                   "ORDER BY position, lower(name)"))
    return [dict(r) for r in rows.mappings()]


async def systems(conn: AsyncConnection) -> list[dict]:
    rows = await conn.execute(text("SELECT id, key, name, color, position FROM process_systems ORDER BY position, lower(name)"))
    return [dict(r) for r in rows.mappings()]


def system_key(name: str, taken: set[str]) -> str:
    """Fester Schlüssel für ein neues System oder einen neuen Bereich (aus dem Namen, eindeutig)."""
    base = re.sub(r"[^a-z0-9]+", "-", name.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
                  .replace("ß", "ss")).strip("-")[:40] or "system"
    key, number = base, 2
    while key in taken:
        key, number = f"{base}-{number}", number + 1
    return key


@dataclass
class Group:
    id: int
    category: str
    parent_id: int | None
    name: str
    position: int
    children: list["Group"] = field(default_factory=list)
    items: list[dict] = field(default_factory=list)
    depth: int = 0

    def count(self) -> int:
        return sum(item_size(i) for i in self.items) + sum(c.count() for c in self.children)


def item_size(item: dict) -> int:
    """Ein Prozess im Baum samt den Teilprozessen, die unter ihm hängen."""
    return 1 + sum(item_size(c) for c in item.get("children") or ())


async def step_parents(conn: AsyncConnection) -> dict[int, int]:
    """Teilprozess -> Hauptprozess: Ein Prozess, der als eigener Prozess eines Schritts hinterlegt ist (detail_id),
    gehört zu dem Prozess dieses Schritts. Bei mehreren gilt der erste nach Namen; Varianten zählen nicht als
    Hauptprozess. Die Reihenfolge folgt den Schritten. Wer im Kreis auf sich selbst zurückführt, bleibt ohne."""
    rows = await conn.execute(text(
        "SELECT s.detail_id, s.process_id FROM process_steps s JOIN processes p ON p.id = s.process_id "
        "WHERE s.detail_id IS NOT NULL AND s.detail_id <> s.process_id AND p.variant_of IS NULL "
        "ORDER BY lower(p.title), p.id, s.position, s.id"))
    parents: dict[int, int] = {}
    for child, parent in rows:
        parents.setdefault(child, parent)
    for child in list(parents):
        seen, current = {child}, parents.get(child)
        while current is not None and current not in seen:
            seen.add(current)
            current = parents.get(current)
        if current == child:
            del parents[child]
    return parents


def ancestors(parents: dict[int, int], process_id: int) -> list[int]:
    """Die Hauptprozesse über einem Teilprozess, der oberste zuerst."""
    chain: list[int] = []
    while (process_id := parents.get(process_id)) is not None and process_id not in chain:
        chain.insert(0, process_id)
    return chain


def nest_items(areas: list[dict], parents: dict[int, int]) -> None:
    """Hängt im Baum jeden Teilprozess unter seinen Hauptprozess (item["children"]) statt an seine Gruppe; fehlt der
    Hauptprozess im Baum (Filter), bleibt der Teilprozess, wo er ist. Zählt die Bereiche danach neu."""
    lists: list[list[dict]] = []

    def collect(groups: list[Group]) -> None:
        for g in groups:
            lists.append(g.items)
            collect(g.children)

    for area in areas:
        lists.append(area["loose"])
        collect(area["groups"])
    by_id = {item["id"]: item for items in lists for item in items}
    for child, parent in parents.items():
        if child in by_id and parent in by_id:
            by_id[parent].setdefault("children", []).append(by_id[child])
            for items in lists:
                if by_id[child] in items:
                    items.remove(by_id[child])
    for area in areas:
        area["count"] = sum(item_size(i) for i in area["loose"]) + sum(g.count() for g in area["groups"])


async def groups(conn: AsyncConnection) -> dict[int, Group]:
    rows = await conn.execute(text("SELECT id, category, parent_id, name, position FROM process_groups "
                                   "ORDER BY position, lower(name)"))
    return {r.id: Group(r.id, r.category, r.parent_id, r.name, r.position) for r in rows}


def group_tree(area_list: list[dict], by_id: dict[int, Group],
               items: list[dict] | None = None) -> dict[str, tuple[list[Group], list[dict]]]:
    """Je Bereich: (Gruppen der obersten Ebene, Prozesse ohne Gruppe). Prozesse hängen an ihrer Gruppe. Arbeitet auf
    Kopien, damit mehrere Bäume aus denselben Gruppen nebeneinander bestehen."""
    by_id = {k: Group(g.id, g.category, g.parent_id, g.name, g.position) for k, g in by_id.items()}
    tree: dict[str, tuple[list[Group], list[dict]]] = {a["key"]: ([], []) for a in area_list}
    for g in by_id.values():
        parent = by_id.get(g.parent_id) if g.parent_id else None
        if parent and parent.category == g.category and not _group_cycle(by_id, g.id):
            parent.children.append(g)
        else:
            tree[g.category][0].append(g)
    for item in items or []:
        group = by_id.get(item.get("group_id") or 0)
        (group.items if group else tree[item["category"]][1]).append(item)

    def depth(gs: list[Group], level: int) -> None:
        for g in gs:
            g.depth = level
            depth(g.children, level + 1)

    for roots, _ in tree.values():
        depth(roots, 0)
    return tree


def _group_cycle(by_id: dict[int, Group], group_id: int) -> bool:
    """Liegt die Gruppe in einem Kreis (dann steht sie oben, statt zu verschwinden)?"""
    seen, current = set(), by_id.get(group_id)
    while current is not None and current.parent_id:
        if current.parent_id == group_id or current.id in seen:
            return True
        seen.add(current.id)
        current = by_id.get(current.parent_id)
    return False


def placements(area_list: list[dict], by_id: dict[int, Group]) -> list[tuple[str, str]]:
    """Auswahl „Einordnung“: Bereich oder Gruppe (eingerückt), als Wert 'kern' bzw. 'g:12'."""
    tree = group_tree(area_list, by_id)
    options = []

    def walk(gs: list[Group]) -> None:
        for g in gs:
            options.append((f"g:{g.id}", "\u2003" * (g.depth + 1) + g.name))
            walk(g.children)

    for area in area_list:
        options.append((area["key"], area["name"]))
        walk(tree[area["key"]][0])
    return options


async def resolve_placement(conn: AsyncConnection, value: str) -> tuple[str, int | None] | None:
    """'kern' -> ('kern', None), 'g:12' -> (Bereich der Gruppe, 12); ungültig -> None."""
    if (await conn.execute(text("SELECT 1 FROM process_areas WHERE key = :k"), {"k": value})).first():
        return value, None
    if value.startswith("g:") and is_number(value[2:]):
        category = (await conn.execute(text("SELECT category FROM process_groups WHERE id = :id"),
                                       {"id": int(value[2:])})).scalar_one_or_none()
        if category:
            return category, int(value[2:])
    return None


# --- Geltungsbereich und Varianten -------------------------------------------------------------------------

async def companies(conn: AsyncConnection) -> list[dict]:
    rows = await conn.execute(text(
        "SELECT id, name, CASE WHEN logo IS NULL THEN 0 ELSE logo_version END AS logo FROM org_companies "
        "ORDER BY position, lower(name)"))
    return [dict(r) for r in rows.mappings()]


# Prozesse, die für eine Gesellschaft bzw. Abteilung gelten. :co ist die Gesellschaft (0: keine), :units die
# Abteilungen, deren Bezug zählt (bei einer Gesellschaft: alle ihre Abteilungen; bei einer Abteilung: sie selbst und
# ihre Oberabteilungen). Es gilt, was global ist (kein Bezug eingetragen), ausdrücklich für die Gesellschaft oder für
# eine der Abteilungen; die eigene Variante der Gesellschaft ersetzt den Ausgangsprozess. Ohne beides: alle Prozesse
# außer Varianten.
APPLIES_SQL = (
    "((:co = 0 AND cardinality(CAST(:units AS bigint[])) = 0 AND p.variant_of IS NULL) "
    "OR ((:co <> 0 OR cardinality(CAST(:units AS bigint[])) > 0) AND ("
    "(p.variant_of IS NULL AND ((NOT EXISTS (SELECT 1 FROM process_companies pc WHERE pc.process_id = p.id) "
    "AND NOT EXISTS (SELECT 1 FROM process_units pu WHERE pu.process_id = p.id)) "
    "OR EXISTS (SELECT 1 FROM process_companies pc WHERE pc.process_id = p.id AND pc.company_id = :co) "
    "OR EXISTS (SELECT 1 FROM process_units pu WHERE pu.process_id = p.id AND pu.unit_id = ANY(CAST(:units AS bigint[])))) "
    "AND NOT EXISTS (SELECT 1 FROM processes v JOIN process_companies vc ON vc.process_id = v.id "
    "WHERE v.variant_of = p.id AND vc.company_id = :co)) "
    "OR (p.variant_of IS NOT NULL AND EXISTS (SELECT 1 FROM process_companies pc WHERE pc.process_id = p.id "
    "AND pc.company_id = :co)))))"
)


async def unit_scope(conn: AsyncConnection) -> tuple[dict[int, int | None], dict[int, int | None]]:
    """Je Abteilung: Oberabteilung und Gesellschaft (die eigene, sonst die der Oberabteilung)."""
    rows = (await conn.execute(text("SELECT id, parent_id, company_id FROM org_units"))).all()
    parents = {r.id: r.parent_id for r in rows}
    own = {r.id: r.company_id for r in rows}
    company: dict[int, int | None] = {}
    for unit in parents:
        seen, current = set(), unit
        while current is not None and current not in seen and own.get(current) is None:
            seen.add(current)
            current = parents.get(current)
        company[unit] = own.get(current) if current is not None and current not in seen else None
    return parents, company


async def unit_options(conn: AsyncConnection) -> list[dict]:
    """Abteilungen für Auswahllisten; gleiche Namen sind über die Gesellschaft unterscheidbar."""
    _, company = await unit_scope(conn)
    names = dict((await conn.execute(text("SELECT id, name FROM org_companies"))).all())
    rows = (await conn.execute(text("SELECT id, name FROM org_units WHERE NOT hidden ORDER BY lower(name), id"))).all()
    return [{"id": r.id, "name": f"{r.name} · {names[company[r.id]]}" if company.get(r.id) in names else r.name}
            for r in rows]


def scope_for(parents: dict[int, int | None], company: dict[int, int | None], *, company_id: int = 0,
              unit_id: int = 0) -> tuple[int, list[int]]:
    """Werte für APPLIES_SQL: (Gesellschaft, Abteilungen)."""
    if unit_id in parents:
        chain, current = [], unit_id
        while current is not None and current not in chain:
            chain.append(current)
            current = parents.get(current)
        return company.get(unit_id) or 0, chain
    if company_id:
        return company_id, [u for u, c in company.items() if c == company_id]
    return 0, []


async def derive_variant(conn: AsyncConnection, base_id: int, company_id: int, user_id: int) -> int:
    """Variante für eine Gesellschaft: Kopie des aktuellen Stands (Schritte, Ablauf, Dokumente) als Entwurf ohne
    Version. Je Gesellschaft gibt es höchstens eine Variante eines Prozesses."""
    base = (await conn.execute(text("SELECT variant_of FROM processes WHERE id = :id"), {"id": base_id})).one_or_none()
    if base is None:
        raise ProcessError("Den Prozess gibt es nicht mehr.")
    if base.variant_of is not None:
        raise ProcessError("Aus einer Variante lässt sich keine weitere Variante ableiten.")
    if (await conn.execute(text("SELECT 1 FROM org_companies WHERE id = :c"), {"c": company_id})).first() is None:
        raise ProcessError("Diese Gesellschaft gibt es nicht.")
    if (await conn.execute(text(
            "SELECT 1 FROM processes v JOIN process_companies vc ON vc.process_id = v.id WHERE v.variant_of = :b "
            "AND vc.company_id = :c"), {"b": base_id, "c": company_id})).first():
        raise ProcessError("Für diese Gesellschaft gibt es schon eine Variante.")
    new_id = (await conn.execute(text(
        "INSERT INTO processes (title, category, position, owner_unit_id, owner_label, systems, purpose, requirements, "
        "kpis, risks, notes, review_months, layout, group_id, variant_of, updated_by) SELECT title, category, position, "
        "owner_unit_id, owner_label, systems, purpose, requirements, kpis, risks, notes, review_months, layout, group_id, "
        "id, :u "
        "FROM processes WHERE id = :b RETURNING id"), {"b": base_id, "u": user_id})).scalar_one()
    await conn.execute(text("INSERT INTO process_companies (process_id, company_id) VALUES (:p, :c)"),
                       {"p": new_id, "c": company_id})
    steps = {}
    for s in (await conn.execute(text("SELECT * FROM process_steps WHERE process_id = :b ORDER BY position, id"),
                                 {"b": base_id})).mappings():
        steps[s["id"]] = (await conn.execute(text(
            "INSERT INTO process_steps (process_id, position, title, description, inputs, outputs, roles, tools, risks, "
            "detail_id) VALUES (:p, :pos, :t, :d, :i, :o, :r, :tl, CAST(:rk AS jsonb), :det) RETURNING id"),
            {"p": new_id, "pos": s["position"], "t": s["title"], "d": s["description"], "i": s["inputs"],
             "o": s["outputs"], "r": s["roles"], "tl": s["tools"], "rk": json.dumps(s["risks"]),
             "det": s["detail_id"]})).scalar_one()
    await conn.execute(text(
        "INSERT INTO process_documents (process_id, step_id, document_id) SELECT :p, NULL, document_id "
        "FROM process_documents WHERE process_id = :b AND step_id IS NULL"), {"p": new_id, "b": base_id})
    for old, new in steps.items():
        await conn.execute(text(
            "INSERT INTO process_documents (process_id, step_id, document_id) SELECT :p, :new, document_id "
            "FROM process_documents WHERE process_id = :b AND step_id = :old"),
            {"p": new_id, "b": base_id, "old": old, "new": new})
    flow = (await conn.execute(text("SELECT * FROM process_flow WHERE process_id = :b ORDER BY position, id"),
                               {"b": base_id})).mappings().all()
    ids = {}
    for f in flow:
        ids[f["id"]] = (await conn.execute(text(
            "INSERT INTO process_flow (process_id, position, kind, lane, label, sublabel, description, step_id) "
            "VALUES (:p, :pos, :k, :l, :t, :st, :d, :s) RETURNING id"),
            {"p": new_id, "pos": f["position"], "k": f["kind"], "l": f["lane"], "t": f["label"], "st": f["sublabel"],
             "d": f["description"], "s": steps.get(f["step_id"])})).scalar_one()
    for f in flow:  # Verbindungen auf die neuen Elemente umstellen
        await conn.execute(text("UPDATE process_flow SET next_id = :n, yes_id = :y, no_id = :no WHERE id = :id"),
                           {"n": ids.get(f["next_id"]), "y": ids.get(f["yes_id"]), "no": ids.get(f["no_id"]),
                            "id": ids[f["id"]]})
    return new_id
