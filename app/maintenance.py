"""Wartung: Datenbank optimieren, verwaiste Einträge entfernen, beides auch regelmäßig; dazu die automatische
Sicherung.

**Optimieren** räumt Abgelaufenes weg (Sitzungen, erledigte Aufträge älter als 30 Tage, Abgleichsprotokolle älter als
90 Tage) und lässt PostgreSQL danach alle Tabellen aufräumen und die Statistik erneuern (VACUUM ANALYZE). Das sperrt
weder Suche noch Schreiben.

**Verwaist** ist, was auf etwas zeigt, das es nicht mehr gibt:

- Dokumente der Ablage ohne Datei und Dateien der Ablage ohne Dokument,
- Suchtreffer zu Prozessen und Seiten, die gelöscht sind,
- Verknüpfungen aus Bereichen zu gelöschten Dokumenten, Prozessen und Formularen,
- Rechte für gelöschte Gruppen und Benutzer.

Dateien der Freigaben gleicht der Indexer ab; sie gehören nicht hierher. Fehlen plötzlich mehr als 20 % der
Dateien der Ablage (und mehr als 20), wird dort nichts gelöscht: Dann ist eher der Ordner nicht eingehängt.
"""

import asyncio
import json
import logging
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app import audit, backup, board, flows, licensing, offsite, permreq, processes, productindex, spaces
from app.access import HUMAN
from app.config import Settings
from app.notify import add_notification

log = logging.getLogger("kc.maintenance")
MIN_FILE_AGE_S = 3600  # jüngere Dateien ohne Dokument sind vielleicht ein laufender Upload
GUARD_SHARE, GUARD_COUNT = 0.2, 20


async def _set_meta(conn, key: str, value: str) -> None:
    await conn.execute(text("INSERT INTO meta (key, value) VALUES (:k, :v) "
                            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"), {"k": key, "v": value})


async def state(engine: AsyncEngine) -> dict:
    """Letzte Läufe und Größe der Datenbank für die Seite."""
    async with engine.connect() as conn:
        meta = {r.key: r.value for r in await conn.execute(text(
            "SELECT key, value FROM meta WHERE key IN ('optimize_at', 'optimize_result', 'orphans_at', 'orphans_result', 'compact_at', 'compact_result', "
            "'backup_at', 'offsite_at', 'offsite_error', 'backup_error', 'backup_error_at')"))}
        size = (await conn.execute(text("SELECT pg_database_size(current_database())"))).scalar_one()
        tables = (await conn.execute(text(
            "SELECT c.relname AS name, pg_total_relation_size(c.oid) AS bytes, s.n_live_tup AS rows, s.n_dead_tup AS dead "
            "FROM pg_class c JOIN pg_stat_user_tables s ON s.relid = c.oid WHERE c.relkind = 'r' "
            "ORDER BY pg_total_relation_size(c.oid) DESC LIMIT 6"))).mappings().all()

    def moment(key: str) -> datetime | None:
        return datetime.fromisoformat(meta[key]) if meta.get(key) else None

    return {"size": size, "tables": tables, "optimize_at": moment("optimize_at"), "orphans_at": moment("orphans_at"),
            "backup_at": moment("backup_at"), "offsite_at": moment("offsite_at"),
            "offsite_error": meta.get("offsite_error") or "", "backup_error": meta.get("backup_error") or "",
            "backup_error_at": moment("backup_error_at"), "optimize": json.loads(meta.get("optimize_result") or "{}"),
            "orphans": json.loads(meta.get("orphans_result") or "{}"), "compact_at": moment("compact_at"),
            "compact": json.loads(meta.get("compact_result") or "{}")}


async def optimize(engine: AsyncEngine, audit_days: int = 0, permreq_months: int = 0) -> dict:
    """Abgelaufenes löschen (auch Protokolleinträge älter als audit_days, abgeschlossene Berechtigungsanträge
    älter als permreq_months und abgeschlossene Anträge nach der Frist ihres Formulars), dann VACUUM ANALYZE über
    alle Tabellen. Liefert, was geschah."""
    started = time.monotonic()
    async with engine.begin() as conn:
        before = (await conn.execute(text("SELECT pg_database_size(current_database())"))).scalar_one()
        sessions = (await conn.execute(text("DELETE FROM sessions WHERE expires_at < now()"))).rowcount
        jobs = (await conn.execute(text(
            "DELETE FROM jobs WHERE status IN ('done', 'error') AND finished_at < now() - interval '30 days'"))).rowcount
        runs = (await conn.execute(text(
            "DELETE FROM index_runs WHERE finished_at < now() - interval '90 days'"))).rowcount
        logged = await audit.prune(conn, audit_days)
        requests = await permreq.purge(conn, permreq_months)
        filed = await flows.purge(conn)
        await board.purge(conn)  # Dateien des Schwarzen Bretts, die zu keinem Fenster mehr gehören
    async with engine.connect() as conn:
        conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
        await conn.execute(text("VACUUM (ANALYZE)"))
        after = (await conn.execute(text("SELECT pg_database_size(current_database())"))).scalar_one()
    result = {"sitzungen": sessions, "auftraege": jobs, "abgleiche": runs, "protokoll": logged,
              "berechtigungsantraege": requests, "antraege": filed, "vorher": before,
              "nachher": after,
              "sekunden": round(time.monotonic() - started, 1)}
    async with engine.begin() as conn:
        await _set_meta(conn, "optimize_at", datetime.now(UTC).isoformat())
        await _set_meta(conn, "optimize_result", json.dumps(result))
    log.info("Datenbank optimiert", extra=result)
    return result


# Tabellen, in denen das Entfernen oder Herunterstufen einer Freigabe sehr viele Zeilen löscht
COMPACT_TABLES = ("chunks", "document_access", "jobs")


async def compact(engine: AsyncEngine) -> dict:
    """Den Platz gelöschter Zeilen an das Betriebssystem zurückgeben (VACUUM FULL): Die Tabellen des Suchindex und
    ihre Indexe werden neu geschrieben, nur mit dem, was noch da ist. Anders als das Optimieren sperrt das die
    Tabelle; Suche und Indexer warten so lange. Die Dauer hängt von dem ab, was bleibt, nicht von dem, was weg ist."""
    started = time.monotonic()
    async with engine.connect() as conn:
        conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
        before = (await conn.execute(text("SELECT pg_database_size(current_database())"))).scalar_one()
        for table in COMPACT_TABLES:
            await conn.execute(text(f"VACUUM (FULL, ANALYZE) {table}"))
        after = (await conn.execute(text("SELECT pg_database_size(current_database())"))).scalar_one()
    result = {"vorher": before, "nachher": after, "sekunden": round(time.monotonic() - started, 1)}
    async with engine.begin() as conn:
        await _set_meta(conn, "compact_at", datetime.now(UTC).isoformat())
        await _set_meta(conn, "compact_result", json.dumps(result))
    log.info("Platz der Datenbank freigegeben", extra=result)
    return result


def _orphan_files(settings: Settings, known: set[str]) -> list[Path]:
    """Dateien der Ablage, zu denen es weder ein Dokument noch eine Version gibt (ohne ganz junge)."""
    base = Path(settings.upload_dir)
    now = time.time()
    return [p for p in backup._upload_files(settings)
            if p.relative_to(base).as_posix() not in known and now - p.stat().st_mtime > MIN_FILE_AGE_S]


async def remove_orphans(engine: AsyncEngine, settings: Settings) -> dict:
    """Verwaiste Einträge entfernen (siehe Modulkommentar). Liefert die Zahlen je Art."""
    base = Path(settings.upload_dir)
    result = {"dokumente": 0, "dateien": 0, "treffer": 0, "verknuepfungen": 0, "rechte": 0, "uebersprungen": ""}
    async with engine.begin() as conn:
        uploads = (await conn.execute(text(
            "SELECT d.id, d.path FROM documents d JOIN sources s ON s.id = d.source_id WHERE s.kind = 'upload'"))).all()
        versions = (await conn.execute(text(
            "SELECT v.document_id, v.path FROM document_versions v JOIN documents d ON d.id = v.document_id "
            "JOIN sources s ON s.id = d.source_id WHERE s.kind = 'upload'"))).all()
        missing = await asyncio.to_thread(lambda: [d.id for d in uploads if not (base / d.path).is_file()])
        if len(missing) > GUARD_COUNT and len(missing) > GUARD_SHARE * len(uploads):
            result["uebersprungen"] = (f"{len(missing)} von {len(uploads)} Dateien der Ablage fehlen; "
                                       "es wurde dort nichts gelöscht. Ist der Ordner eingehängt?")
        else:
            if missing:
                await conn.execute(text("DELETE FROM documents WHERE id = ANY(:ids)"), {"ids": missing})
            result["dokumente"] = len(missing)
            gone = set(missing)  # ihre älteren Fassungen liegen noch auf der Platte und gehen gleich mit
            known = {d.path for d in uploads if d.id not in gone} | {v.path for v in versions if v.document_id not in gone}
            # Dateien, aus denen Seiten der Bereiche bestehen, liegen im selben Ordner (C-45)
            known |= set((await conn.execute(text("SELECT storage_key FROM page_files"))).scalars())
            known |= set((await conn.execute(text("SELECT storage_key FROM board_files"))).scalars())
            stray = await asyncio.to_thread(_orphan_files, settings, known)
            for path in stray:
                await asyncio.to_thread(path.unlink, True)
            result["dateien"] = len(stray)
        result["treffer"] = (await conn.execute(text(
            "DELETE FROM documents d USING sources s WHERE s.id = d.source_id AND ((s.kind = 'prozess' AND NOT EXISTS "
            "(SELECT 1 FROM processes p WHERE CAST(p.id AS text) = d.path)) OR (s.kind = 'seite' AND NOT EXISTS "
            "(SELECT 1 FROM pages p WHERE CAST(p.id AS text) = d.path)))"))).rowcount
        result["verknuepfungen"] = (await conn.execute(text(
            "DELETE FROM page_links l WHERE (l.kind = 'dokument' AND NOT EXISTS (SELECT 1 FROM documents d WHERE d.id = l.target_id)) "
            "OR (l.kind = 'prozess' AND NOT EXISTS (SELECT 1 FROM processes p WHERE p.id = l.target_id)) "
            "OR (l.kind = 'formular' AND NOT EXISTS (SELECT 1 FROM forms f WHERE f.id = l.target_id))"))).rowcount
        result["rechte"] = (await conn.execute(text(
            "DELETE FROM right_grants r WHERE (r.kind = 'gruppe' AND NOT EXISTS (SELECT 1 FROM user_groups g "
            "WHERE CAST(g.id AS text) = r.value)) OR (r.kind = 'benutzer' AND NOT EXISTS (SELECT 1 FROM users u "
            "WHERE CAST(u.id AS text) = r.value))"))).rowcount
        await _set_meta(conn, "orphans_at", datetime.now(UTC).isoformat())
        await _set_meta(conn, "orphans_result", json.dumps(result))
    log.info("Verwaiste Einträge entfernt", extra=result)
    return result


async def make_backup(app, kind: str = "hand", user=None) -> dict:
    """Sicherung anlegen (im Thread); bei automatischen danach die ältesten löschen. user: wer sie angestoßen hat
    (fürs Protokoll), None bei automatischen."""
    settings: Settings = app.state.settings
    manifest = await asyncio.to_thread(backup.create, settings, app.state.version, kind)
    if kind == "auto":
        await asyncio.to_thread(backup.prune, settings, settings.backup_keep)
    async with app.state.engine.begin() as conn:
        await _set_meta(conn, "backup_at", datetime.now(UTC).isoformat())
        await _set_meta(conn, "backup_error", "")
        await audit.record(conn, "sicherung.erstellt", user, manifest["name"], art=kind)
    manifest["offsite"] = await send_offsite(app, manifest["name"], user, notify=kind == "auto")
    return manifest


async def send_offsite(app, name: str, user=None, notify: bool = False) -> dict | None:
    """Kopie der Sicherung an das externe Ziel (im Thread). None: kein Ziel eingestellt. Ein Fehlschlag bricht
    nichts ab: Die Sicherung selbst liegt vor; er steht im Stand der Seite und geht, bei automatischen Sicherungen,
    als Mitteilung an die Administratoren."""
    settings: Settings = app.state.settings
    if offsite.Target.of(settings) is None:
        return None
    try:
        sent = await asyncio.to_thread(offsite.transfer, settings, backup.path_of(settings, name))
        error = ""
    except offsite.OffsiteError as exc:
        sent, error = {}, str(exc)
    except Exception as exc:
        log.error("Übertragung der Sicherung fehlgeschlagen", exc_info=exc)
        sent, error = {}, f"Übertragung fehlgeschlagen ({type(exc).__name__})."
    async with app.state.engine.begin() as conn:
        await _set_meta(conn, "offsite_error", error)
        if not error:
            await _set_meta(conn, "offsite_at", datetime.now(UTC).isoformat())
            await audit.record(conn, "sicherung.uebertragen", user, sent["name"],
                               verschluesselt=sent["encrypted"], am_ziel_geloescht=sent["removed"])
        elif notify:
            await tell_admins(conn, "Sicherung nicht ans externe Ziel übertragen",
                              f"{name}: {error} Die Sicherung selbst liegt auf dem Server.")
    return {**sent, "error": error}


async def tell_admins(conn, title: str, body: str) -> None:
    admins = (await conn.execute(text(f"SELECT u.id FROM users u WHERE u.role = 'admin' AND u.active AND {HUMAN}")
                                 )).scalars().all()
    for admin in admins:
        await add_notification(conn, admin, "sicherung", title, body, "/verwaltung/wartung")


INDEXED = {"dokumente", "prozesse", "bereiche"}  # Teile, an denen die Suche hängt


async def restore_backup(app, name: str, parts: list[str] | None = None, user=None) -> dict:
    """Sicherung einspielen (im Thread), ganz oder nur die genannten Teile, und den Rest daran angleichen.
    Liefert, was geschah."""
    settings: Settings = app.state.settings
    engine = app.state.engine
    try:
        outcome = await asyncio.to_thread(backup.restore, settings, name, app.state.version, parts)
    finally:
        await licensing.keep(app)  # die Lizenz dieser Installation bleibt, auch wenn das Einspielen abbricht
    if parts is not None:
        if INDEXED & set(outcome["parts"]):  # Prozesse und Seiten stehen als Abschnitte in der Suche
            async with engine.begin() as conn:
                await processes.reindex(conn)
                await spaces.reindex(conn)
        # Verweise ohne Fremdschlüssel (Verknüpfungen der Seiten, Rechte) und Dateien ohne Eintrag
        outcome["orphans"] = await remove_orphans(engine, settings)
    app.state.group_labels = None  # Namen der Standardgruppen neu lesen
    app.state.status_cache = None
    productindex.kick(app)  # Nachrichten, Telefonliste und Organigramm im Index an den eingespielten Stand angleichen
    # erst danach: Die vollständige Wiederherstellung ersetzt auch das Protokoll
    await audit.record_now(engine, "sicherung.wiederhergestellt", user, name, stand_vorher=outcome["before"],
                           **({"teile": ", ".join(outcome["labels"])} if parts is not None else {}))
    return outcome


async def run_if_due(app) -> None:
    """Für die Hintergrundschleife: automatische Sicherung und Wartung, wenn ihr Abstand um ist."""
    settings: Settings = app.state.settings
    if getattr(app.state, "maintenance_job", None) and not app.state.maintenance_job.done():
        return  # gerade läuft etwas von Hand
    now = datetime.now(UTC)
    current = await state(app.state.engine)

    def due(last: datetime | None, hours: int) -> bool:
        return hours > 0 and (last is None or last <= now - timedelta(hours=hours))

    try:
        # nach einem Fehlschlag frühestens in einer Stunde wieder, damit die Schleife nicht dauernd anläuft
        retry = current["backup_error_at"] is None or current["backup_error_at"] <= now - timedelta(hours=1)
        if due(current["backup_at"], settings.backup_hours) and retry:
            try:
                await make_backup(app, "auto")
            except Exception as exc:
                reason = str(exc) if isinstance(exc, backup.BackupError) else f"Fehler ({type(exc).__name__})."
                async with app.state.engine.begin() as conn:
                    await _set_meta(conn, "backup_error_at", now.isoformat())
                    if not current["backup_error"]:  # eine Mitteilung je Störung, nicht je Versuch
                        await tell_admins(conn, "Automatische Sicherung fehlgeschlagen", reason)
                    await _set_meta(conn, "backup_error", reason[:300])
                raise
        if due(current["optimize_at"], settings.maintenance_hours):
            await remove_orphans(app.state.engine, settings)
            await optimize(app.state.engine, settings.audit_retention_days, settings.permreq_keep_months)
    except Exception as exc:
        log.warning("Wartung fehlgeschlagen", extra={"grund": str(exc)[:200], "error_type": type(exc).__name__})
