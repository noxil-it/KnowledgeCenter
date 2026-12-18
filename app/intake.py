"""Übernahme in die Ablage: Dateien einer Freigabe, die eine Regel auswählt, als Dokumente der Ablage führen.

Die erste Übernahme kopiert die Datei und veröffentlicht sie sofort (wer die Regel anlegt, hat sie ausgewählt). Ändert
sich die Datei auf der Freigabe, entsteht in der Ablage ein Entwurf: Veröffentlicht bleibt die bisherige Fassung, bis
der Verantwortliche den Entwurf freigibt oder verwirft (app/files.py). Die Datei der Freigabe ist in der Suche
ausgeblendet, solange die Verbindung besteht (document_origins).

Der Lauf geht nicht selbst durch die Freigabe: Er nimmt den Stand, den der Abgleich des Indexers in documents führt
(Größe, Änderungsdatum), und liest nur Dateien, die neu sind oder sich geändert haben.
"""

import asyncio
import json
import logging
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from sqlalchemy import text

from app import files, licensing, reviews, storage, virus
from app.notify import add_notification
from shared import smb
from shared.depth import AI, FOLDER, TITLE, Matcher, Rule

log = logging.getLogger("kc.intake")
INTERVAL_S = 300  # so oft sieht die Anwendung nach neuen und geänderten Dateien
ACTION = "ablage"
NOTIFY_KIND = "dokument_entwurf"
PROBLEMS_SHOWN = 5

_RULES = ("SELECT r.id, r.source_id, r.kind, r.folder, r.pattern, r.target_folder_id, r.responsible_id, r.created_by, "
          "s.name AS source_name, s.root, s.access, s.smb FROM source_rules r JOIN sources s ON s.id = r.source_id "
          "WHERE r.action = 'ablage' AND s.kind = 'share' AND s.enabled ORDER BY r.id")
_FILES = ("SELECT d.id, d.path, d.filename, d.size_bytes, d.mtime, o.document_id AS copy_id, o.size_bytes AS seen_size, "
          "o.mtime AS seen_mtime, o.sha256 AS seen_sha FROM documents d "
          "LEFT JOIN document_origins o ON o.origin_id = d.id WHERE d.source_id = :s ORDER BY d.path")


def _lock(app) -> asyncio.Lock:
    if getattr(app.state, "intake_lock", None) is None:
        app.state.intake_lock = asyncio.Lock()
    return app.state.intake_lock


def _read(settings, box, rule, path: str):
    """Die Datei der Freigabe in Blöcken: direkt vom Dateiserver oder aus dem eingehängten Ordner."""
    if rule.access == "smb":
        yield from smb.iter_chunks(smb.target_from_stored(rule.smb, box), path)
        return
    with storage.resolve(Path(settings.shares_dir) / rule.root, path).open("rb") as handle:
        while chunk := handle.read(1 << 20):
            yield chunk


def _below(rule, path: str) -> tuple[str, ...]:
    """Unterordner zwischen dem Ordner der Regel und der Datei. Eine Ordner-Regel legt sie im Zielordner genauso an;
    einzeln eingetragene Dateien liegen direkt im Zielordner."""
    return PurePosixPath(path[len(rule.folder):].lstrip("/")).parts[:-1] if rule.kind == FOLDER else ()


async def _target_folder(conn, rule, path: str) -> int:
    folder_id = rule.target_folder_id
    for name in _below(rule, path):
        folder_id = await files.ensure_folder(conn, folder_id, name, rule.created_by)
    return folder_id


def _known_folder(folders: dict, rule, path: str) -> int | None:
    """Der Zielordner, wenn es ihn schon gibt (zum Prüfen des Namens, bevor die Datei kopiert wird)."""
    folder_id = rule.target_folder_id
    for name in _below(rule, path):
        folder_id = folders.get((folder_id, " ".join(name.split()).lower()))
        if folder_id is None:
            return None
    return folder_id


async def _take(app, rule, doc) -> str:
    """Eine Datei übernehmen. Liefert „neu“, „entwurf“ oder „gleich“ (nur das Änderungsdatum war neu)."""
    settings = app.state.settings
    base = Path(settings.upload_dir)
    key, filename, size, sha256 = await asyncio.to_thread(
        storage.store_stream, _read(settings, app.state.box, rule, doc.path), base, doc.filename,
        settings.upload_max_mb << 20, settings.allowed_exts)
    seen = {"size": doc.size_bytes, "mtime": doc.mtime, "sha": sha256, "origin": doc.id, "rule": rule.id}
    unused = None  # Datei, die nach dem Abschluss von der Platte muss
    try:
        await virus.guard(app, filename=filename, user_id=None, path=storage.resolve(base, key))
        async with app.state.engine.begin() as conn:
            if doc.copy_id is None:
                folder_id = await _target_folder(conn, rule, doc.path)
                document_id = await files.add_document(conn, folder_id=folder_id, key=key, filename=filename, size=size,
                                                       sha256=sha256, user_id=rule.created_by)
                await conn.execute(text("UPDATE documents SET responsible_id = :r WHERE id = :d"),
                                   {"r": rule.responsible_id, "d": document_id})
                await conn.execute(
                    text("INSERT INTO document_origins (document_id, origin_id, rule_id, size_bytes, mtime, sha256) "
                         "VALUES (:d, :origin, :rule, :size, :mtime, :sha)"), {**seen, "d": document_id})
                # die Regel des Zielordners: Überprüfung für alles, was neu hineinkommt
                await reviews.apply_folder_rule(conn, document_ids=[document_id], today=datetime.now(UTC).date())
                outcome = "neu"
            else:
                await conn.execute(text("UPDATE document_origins SET size_bytes = :size, mtime = :mtime, sha256 = :sha, "
                                        "synced_at = now() WHERE origin_id = :origin"), seen)
                if sha256 == doc.seen_sha:
                    outcome, unused = "gleich", key  # derselbe Inhalt: Die Kopie wird nicht gebraucht
                else:
                    version, unused = await files.add_draft(conn, document_id=doc.copy_id, key=key, filename=filename,
                                                            size=size, sha256=sha256, user_id=None)
                    target = (await conn.execute(
                        text("SELECT filename, folder_id, responsible_id FROM documents WHERE id = :d"),
                        {"d": doc.copy_id})).one()
                    if target.responsible_id is not None:
                        await add_notification(
                            conn, target.responsible_id, NOTIFY_KIND,
                            f"Neue Fassung wartet auf Freigabe: „{target.filename}“",
                            f"Die Datei wurde auf der Freigabe „{rule.source_name}“ geändert. Veröffentlicht bleibt die "
                            f"bisherige Fassung, bis Sie Fassung {version} freigeben oder verwerfen.",
                            f"/dokumente?ordner={target.folder_id}#dok-{doc.copy_id}", data={"dokument": target.filename})
                    outcome = "entwurf"
    except BaseException:
        storage.remove(base, key)
        raise
    if unused:
        storage.remove(base, unused)
    return outcome


async def run(app, retry: bool = False) -> dict:
    """Ein Lauf über alle Regeln „in die Ablage übernehmen“. Liefert Zahlen und die ersten Probleme. retry: auch
    Dateien noch einmal versuchen, die in ihrem Stand schon abgelehnt wurden (Name vergeben, Dateityp, Größe)."""
    result = {"neu": 0, "entwuerfe": 0, "probleme": []}
    if retry or getattr(app.state, "intake_failed", None) is None:
        app.state.intake_failed = {}
    failed: dict[int, tuple] = app.state.intake_failed
    async with _lock(app):
        async with app.state.engine.connect() as conn:
            rules = (await conn.execute(text(_RULES))).all()
        handled: set[int] = set()  # eine Datei gehört zur ersten Regel, die sie auswählt
        for rule in rules:
            matcher = Matcher(TITLE, [Rule(rule.kind, rule.folder, rule.pattern, AI)])
            async with app.state.engine.connect() as conn:
                docs = (await conn.execute(text(_FILES), {"s": rule.source_id})).all()
                taken = {(row.folder_id, row.name) for row in await conn.execute(
                    text("SELECT folder_id, lower(filename) AS name FROM documents WHERE folder_id IS NOT NULL"))}
                folders = {(row.parent_id, row.name): row.id for row in await conn.execute(
                    text("SELECT id, parent_id, lower(name) AS name FROM folders"))}
            for doc in docs:
                if doc.id in handled or matcher.depth(doc.path) != AI:
                    continue
                handled.add(doc.id)
                state = (doc.size_bytes, doc.mtime)
                if doc.copy_id is not None and (doc.seen_size, doc.seen_mtime) == state:
                    continue
                if failed.get(doc.id, (None,))[0] == state:  # in diesem Stand schon abgelehnt: nicht wieder kopieren
                    result["probleme"].append(failed[doc.id][1])
                    continue
                place = (_known_folder(folders, rule, doc.path), doc.filename.lower())
                try:
                    if doc.copy_id is None and place in taken:
                        raise files.FilesError(f"„{doc.filename}“ gibt es im Zielordner schon.")
                    outcome = await _take(app, rule, doc)
                except (storage.UploadError, files.FilesError) as exc:
                    failed[doc.id] = (state, str(exc))
                    result["probleme"].append(str(exc))
                    continue
                except Exception as exc:  # Dateiserver nicht erreichbar, Datei inzwischen weg: der nächste Lauf versucht es
                    log.warning("Übernahme einer Datei fehlgeschlagen", extra={"document_id": doc.id, "error": smb.describe(exc)})
                    result["probleme"].append(f"„{doc.filename}“ ließ sich nicht lesen.")
                    continue
                if outcome == "neu":
                    taken.add(place)  # zwei gleichnamige Dateien einer Liste: nur die erste
                result["neu"] += outcome == "neu"
                result["entwuerfe"] += outcome == "entwurf"
        problems = len(result["probleme"])
        result["probleme"] = result["probleme"][:PROBLEMS_SHOWN] + ([f"und {problems - PROBLEMS_SHOWN} weitere"]
                                                                   if problems > PROBLEMS_SHOWN else [])
        async with app.state.engine.begin() as conn:
            for key, value in (("intake_at", datetime.now(UTC).isoformat()), ("intake_result", json.dumps(result))):
                await conn.execute(text("INSERT INTO meta (key, value) VALUES (:k, :v) "
                                        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"), {"k": key, "v": value})
    if result["neu"] or result["entwuerfe"] or problems:
        log.info("Übernahme in die Ablage", extra={"neu": result["neu"], "entwuerfe": result["entwuerfe"], "probleme": problems})
    return result


def running(app) -> bool:
    return _lock(app).locked()


def start(app) -> bool:
    """Einen Lauf im Hintergrund beginnen (Knopf „Jetzt übernehmen“). False: Es läuft schon einer."""
    if running(app):
        return False

    async def job() -> None:
        try:
            await run(app, retry=True)
        except Exception as exc:
            log.error("Übernahme in die Ablage fehlgeschlagen", exc_info=exc)

    app.state.intake_task = asyncio.create_task(job())  # festhalten, sonst räumt Python die Aufgabe weg
    return True


async def last(conn) -> dict:
    """Zeit und Ergebnis des letzten Laufs für die Seite „Umfang“."""
    meta = {r.key: r.value for r in await conn.execute(
        text("SELECT key, value FROM meta WHERE key IN ('intake_at', 'intake_result')"))}
    return {"at": datetime.fromisoformat(meta["intake_at"]) if meta.get("intake_at") else None,
            **json.loads(meta.get("intake_result") or "{}")}


async def loop(app) -> None:
    """Im Hintergrund: regelmäßig übernehmen, was neu ist oder sich geändert hat."""
    await asyncio.sleep(45)
    while True:
        try:
            async with app.state.engine.connect() as conn:
                due = (await conn.execute(text("SELECT 1 FROM source_rules WHERE action = 'ablage' LIMIT 1"))).first()
            if due is not None and (await licensing.current(app)).valid:  # ohne Lizenz arbeitet auch im Hintergrund nichts
                await run(app)
        except Exception as exc:  # die Schleife darf nicht enden
            log.error("Übernahme in die Ablage fehlgeschlagen", exc_info=exc)
        await asyncio.sleep(INTERVAL_S)
