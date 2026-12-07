"""Umfang einer Freigabe: ihre Stufe (nur Titel, Volltext, Volltext und KI) und die Regeln, die ausgewählte
Dateien hochstufen (shared/depth.py) oder in die Ablage übernehmen (app/intake.py). Eine Änderung an Stufe oder
Stufen-Regeln merkt einen Abgleich vor; der stuft die Dokumente um."""

import logging

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import text

from app import audit, files, intake
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.connections import connection_url
from app.web.common import redirect, render
from shared.depth import AI, DEPTHS, FILE, FOLDER, FULLTEXT, LABELS, PATH_MAX, clean_path, clean_patterns

log = logging.getLogger("kc.web.sources")
router = APIRouter(include_in_schema=False)
ADMIN = Depends(require("admin"))
SOURCES = connection_url("freigaben")
JOB_PRIORITY_SCAN = 5  # wie app/web/admin_pages.py
RULES_MAX = 5000  # Regeln je Freigabe
LIST_MAX = 1000  # Dateien je Eingabe einer Liste


def _page(source_id: int) -> str:
    return f"/verwaltung/quellen/{source_id}/umfang"


async def _source(conn, source_id: int, kinds: tuple[str, ...] = ("share", "m365")):
    """Die Quelle, deren Umfang sich einstellen lässt: eine Freigabe oder Microsoft 365 (SharePoint, OneDrive)."""
    source = (await conn.execute(text("SELECT id, name, depth, enabled, kind FROM sources WHERE id = :id AND kind = ANY(:k)"),
                                 {"id": source_id, "k": list(kinds)})).one_or_none()
    if source is None:
        raise HTTPException(404, "Freigabe nicht gefunden")
    return source


async def _share(conn, source_id: int):
    """Nur Freigaben: Die Übernahme in die Ablage kopiert Dateien von dort."""
    return await _source(conn, source_id, ("share",))


async def _queue_scan(conn, source_id: int) -> None:
    await conn.execute(
        text("INSERT INTO jobs (kind, source_id, priority) SELECT 'scan', s.id, :p FROM sources s "
             "WHERE s.id = :s AND s.enabled AND NOT EXISTS "
             "(SELECT 1 FROM jobs j WHERE j.kind = 'scan' AND j.source_id = s.id AND j.status = 'queued')"),
        {"s": source_id, "p": JOB_PRIORITY_SCAN})


def _saved(source) -> str:
    return "Gespeichert. Der Abgleich ist vorgemerkt." if source.enabled else "Gespeichert."


@router.get("/verwaltung/quellen/{source_id}/umfang")
async def scope_page(request: Request, source_id: int, user: User = ADMIN, session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        source = await _source(conn, source_id)
        counts = {row.depth: row.n for row in await conn.execute(
            text("SELECT depth, count(*) AS n FROM documents WHERE source_id = :s GROUP BY depth"), {"s": source_id})}
        rules = (await conn.execute(
            text("SELECT r.id, r.action, r.kind, r.folder, r.pattern, r.depth, r.target_folder_id, "
                 "u.display_name AS responsible, (SELECT count(*) FROM document_origins o WHERE o.rule_id = r.id) AS copies "
                 "FROM source_rules r LEFT JOIN users u ON u.id = r.responsible_id WHERE r.source_id = :s "
                 "ORDER BY r.action DESC, r.kind DESC, lower(r.folder), r.pattern"), {"s": source_id})).mappings().all()
        root, by_id = await files.folder_tree(conn)
        people = (await conn.execute(
            text("SELECT id, display_name FROM users WHERE active ORDER BY lower(display_name)"))).mappings().all()
        last = await intake.last(conn)
    names = {folder.id: " / ".join(f.name for f in files.breadcrumb(by_id, folder.id)[1:]) for folder in by_id.values()}
    return render(request, "source_scope.html", {
        "source": source, "is_share": source.kind == "share", "depths": [(depth, LABELS[depth], counts.get(depth, 0)) for depth in DEPTHS],
        "labels": LABELS, "rules": rules, "raise_to": [(d, LABELS[d]) for d in (AI, FULLTEXT)], "back": SOURCES,
        "folders": sorted(((name, folder_id) for folder_id, name in names.items()), key=lambda item: item[0].lower()),
        "folder_names": names, "people": people, "me": user.id, "intake": last, "intake_running": intake.running(request.app),
    }, session=session, active="admin-connections")


@router.post("/verwaltung/quellen/{source_id}/umfang", dependencies=[Depends(csrf_protect)])
async def set_depth(request: Request, source_id: int, depth: str = Form(...), user: User = ADMIN):
    if depth not in DEPTHS:
        return redirect(_page(source_id), error="Unbekannte Auswahl.")
    async with request.app.state.engine.begin() as conn:
        source = await _source(conn, source_id)
        if depth != source.depth:
            await conn.execute(text("UPDATE sources SET depth = :d WHERE id = :id"), {"d": depth, "id": source_id})
            await _queue_scan(conn, source_id)
            await audit.record(conn, "quelle.stufe", user, source.name, stufe=LABELS[depth], vorher=LABELS[source.depth])
    log.info("Stufe der Quelle geändert", extra={"by": user.id, "source_id": source_id, "stufe": depth})
    return redirect(_page(source_id), ok=_saved(source))


async def _add_rules(conn, source, user: User, rows: list[dict], action: str = "stufe") -> int:
    """Regeln eintragen. Stufen-Regeln merken einen Abgleich vor; die Übernahme beginnt der Aufrufer."""
    known = (await conn.execute(text("SELECT count(*) FROM source_rules WHERE source_id = :s"),
                                {"s": source.id})).scalar_one()
    rows = rows[: max(0, RULES_MAX - known)]
    added = 0
    for row in rows:
        added += (await conn.execute(
            text("INSERT INTO source_rules (source_id, action, kind, folder, pattern, depth, target_folder_id, "
                 "responsible_id, created_by) VALUES (:s, :action, :kind, :folder, :pattern, :depth, :target, :responsible, :u) "
                 "ON CONFLICT (source_id, action, kind, folder, pattern) DO UPDATE SET depth = EXCLUDED.depth, "
                 "target_folder_id = EXCLUDED.target_folder_id, responsible_id = EXCLUDED.responsible_id"),
            {"s": source.id, "u": user.id, "action": action, "depth": None, "target": None, "responsible": None,
             **row})).rowcount
    if added and action == "stufe":
        await _queue_scan(conn, source.id)
    return added


@router.post("/verwaltung/quellen/{source_id}/umfang/regel", dependencies=[Depends(csrf_protect)])
async def add_folder_rule(request: Request, source_id: int, folder: str = Form(""), pattern: str = Form(""),
                          depth: str = Form(...), user: User = ADMIN):
    if depth not in (FULLTEXT, AI):
        return redirect(_page(source_id), error="Unbekannte Auswahl.")
    folder, pattern = clean_path(folder), clean_patterns(pattern)
    if not folder and not pattern:
        return redirect(_page(source_id), error="Bitte einen Ordner oder ein Dateimuster angeben.")
    async with request.app.state.engine.begin() as conn:
        source = await _source(conn, source_id)
        added = await _add_rules(conn, source, user, [{"kind": FOLDER, "folder": folder, "pattern": pattern, "depth": depth}])
        if added:
            await audit.record(conn, "quelle.regel", user, source.name, ordner=folder or "(ganze Freigabe)",
                               muster=pattern or "(alle Dateien)", stufe=LABELS[depth])
    if not added:
        return redirect(_page(source_id), error="Mehr Regeln lassen sich für eine Freigabe nicht anlegen.")
    return redirect(_page(source_id), ok=_saved(source))


@router.post("/verwaltung/quellen/{source_id}/umfang/liste", dependencies=[Depends(csrf_protect)])
async def add_file_rules(request: Request, source_id: int, files: str = Form(""), depth: str = Form(...),
                         user: User = ADMIN):
    if depth not in (FULLTEXT, AI):
        return redirect(_page(source_id), error="Unbekannte Auswahl.")
    paths = list(dict.fromkeys(path for path in (clean_path(line) for line in files.splitlines()) if path))
    if not paths:
        return redirect(_page(source_id), error="Bitte mindestens eine Datei angeben, eine je Zeile.")
    if len(paths) > LIST_MAX or any(len(path) >= PATH_MAX for path in paths):
        return redirect(_page(source_id), error="Die Liste ist zu lang. Bitte in mehreren Teilen eintragen.")
    async with request.app.state.engine.begin() as conn:
        source = await _source(conn, source_id)
        added = await _add_rules(conn, source, user, [{"kind": FILE, "folder": path, "pattern": "", "depth": depth}
                                                      for path in paths])
        if added:
            await audit.record(conn, "quelle.regel", user, source.name, dateien=added, stufe=LABELS[depth])
    if not added:
        return redirect(_page(source_id), error="Mehr Regeln lassen sich für eine Freigabe nicht anlegen.")
    return redirect(_page(source_id), ok=_saved(source))


@router.post("/verwaltung/quellen/{source_id}/umfang/regel/{rule_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_rule(request: Request, source_id: int, rule_id: int, user: User = ADMIN):
    async with request.app.state.engine.begin() as conn:
        source = await _source(conn, source_id)
        rule = (await conn.execute(text("DELETE FROM source_rules WHERE id = :id AND source_id = :s "
                                        "RETURNING action, kind, folder, pattern"), {"id": rule_id, "s": source_id})).one_or_none()
        if rule is not None:
            if rule.action == "stufe":
                await _queue_scan(conn, source_id)
            await audit.record(conn, "quelle.regel_entfernt", user, source.name,
                               **({"datei": rule.folder} if rule.kind == FILE else
                                  {"ordner": rule.folder or "(ganze Freigabe)", "muster": rule.pattern or "(alle Dateien)"}),
                               **({"aktion": "Übernahme in die Ablage"} if rule.action == intake.ACTION else {}))
    if rule is not None and rule.action == intake.ACTION:  # die Dokumente bleiben in der Ablage, nur die Verbindung endet
        return redirect(_page(source_id), ok="Regel entfernt. Die Dokumente bleiben in der Ablage.")
    return redirect(_page(source_id), ok=_saved(source))


@router.post("/verwaltung/quellen/{source_id}/umfang/liste/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_file_rules(request: Request, source_id: int, user: User = ADMIN):
    """Alle einzeln eingetragenen Dateien auf einmal entfernen."""
    async with request.app.state.engine.begin() as conn:
        source = await _source(conn, source_id)
        removed = (await conn.execute(text("DELETE FROM source_rules WHERE source_id = :s AND kind = 'datei' AND action = 'stufe'"),
                                      {"s": source_id})).rowcount
        if removed:
            await _queue_scan(conn, source_id)
            await audit.record(conn, "quelle.regel_entfernt", user, source.name, dateien=removed)
    return redirect(_page(source_id), ok=_saved(source))


@router.post("/verwaltung/quellen/{source_id}/umfang/ablage", dependencies=[Depends(csrf_protect)])
async def add_intake_rules(request: Request, source_id: int, folder: str = Form(""), pattern: str = Form(""),
                           files_: str = Form("", alias="files"), target: int = Form(0), responsible_id: int = Form(0),
                           user: User = ADMIN):
    """Regel „in die Ablage übernehmen“: ein Ordner mit Muster oder einzelne Dateien, dazu Zielordner und
    Verantwortlicher. Die Übernahme beginnt sofort im Hintergrund."""
    folder, pattern = clean_path(folder), clean_patterns(pattern)
    paths = list(dict.fromkeys(path for path in (clean_path(line) for line in files_.splitlines()) if path))
    if bool(paths) == bool(folder or pattern):
        return redirect(_page(source_id), error="Bitte entweder einen Ordner oder ein Dateimuster angeben oder einzelne Dateien.")
    if len(paths) > LIST_MAX or any(len(path) >= PATH_MAX for path in paths):
        return redirect(_page(source_id), error="Die Liste ist zu lang. Bitte in mehreren Teilen eintragen.")
    rows = ([{"kind": FILE, "folder": path, "pattern": ""} for path in paths]
            or [{"kind": FOLDER, "folder": folder, "pattern": pattern}])
    async with request.app.state.engine.begin() as conn:
        source = await _share(conn, source_id)
        place = (await conn.execute(text("SELECT name FROM folders WHERE id = :id"), {"id": target})).scalar_one_or_none()
        person = (await conn.execute(text("SELECT display_name FROM users WHERE id = :id AND active"),
                                     {"id": responsible_id})).scalar_one_or_none()
        if place is None or person is None:
            return redirect(_page(source_id), error="Bitte einen Zielordner und einen Verantwortlichen wählen.")
        added = await _add_rules(conn, source, user, [{**row, "target": target, "responsible": responsible_id} for row in rows],
                                 intake.ACTION)
        if added:
            await audit.record(conn, "quelle.uebernahme", user, source.name, zielordner=place, verantwortlich=person,
                               **({"dateien": added} if paths else
                                  {"ordner": folder or "(ganze Freigabe)", "muster": pattern or "(alle Dateien)"}))
    if not added:
        return redirect(_page(source_id), error="Mehr Regeln lassen sich für eine Freigabe nicht anlegen.")
    intake.start(request.app)
    return redirect(_page(source_id), ok="Gespeichert. Die Übernahme läuft.")


@router.post("/verwaltung/quellen/{source_id}/umfang/uebernehmen", dependencies=[Depends(csrf_protect)])
async def run_intake(request: Request, source_id: int, user: User = ADMIN):
    """„Jetzt übernehmen“: nicht auf den nächsten Lauf warten; versucht auch abgelehnte Dateien noch einmal."""
    async with request.app.state.engine.connect() as conn:
        await _share(conn, source_id)
    intake.start(request.app)
    return redirect(_page(source_id), ok="Die Übernahme läuft.")
