"""Sicherung und Wiederherstellung aus der Verwaltung.

Eine Sicherung ist eine ZIP-Datei mit dem Inhalt aller Tabellen (ein COPY-Abzug je Tabelle, aus einem einzigen
Schnappschuss der Datenbank), den hochgeladenen Dateien der Ablage und einer Beschreibung (manifest.json). Nicht
enthalten sind Anmeldesitzungen, die Datei .env (also auch SETTINGS_KEY) und die Dateien der Freigaben.

Beim Wiederherstellen ersetzt die Sicherung den gesamten Bestand. Stammt sie aus einer älteren Version, wird
zuerst das Schema dieser Version hergestellt, dann der Inhalt geladen und danach auf den aktuellen Stand
migriert; eine Sicherung aus einer neueren Version wird abgelehnt. Vorher entsteht immer eine Sicherung des
aktuellen Standes.

Alles hier blockiert (Datenbank, Dateien) und läuft deshalb in einem eigenen Thread.
"""

import json
import logging
import re
import shutil
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from psycopg import sql

from app.config import Settings

log = logging.getLogger("kc.backup")
FORMAT = 1
FOLDER = ".sicherungen"  # im Ordner der Ablage, solange BACKUP_DIR nichts anderes sagt
SKIP_TABLES = ("alembic_version", "sessions")
NAME = re.compile(r"kc-sicherung-\d{8}-\d{6}-(hand|auto|vorher|hochgeladen)\.zip")
KIND_LABELS = {"hand": "von Hand", "auto": "automatisch", "vorher": "vor dem Wiederherstellen", "hochgeladen": "hochgeladen"}
ALEMBIC_INI = Path(__file__).resolve().parent.parent / "alembic.ini"


class BackupError(RuntimeError):
    """Sicherung oder Wiederherstellung nicht möglich, mit einer Meldung für die Oberfläche."""


def directory(settings: Settings) -> Path:
    return Path(settings.backup_dir) if settings.backup_dir else Path(settings.upload_dir) / FOLDER


def _dsn(settings: Settings) -> str:
    return settings.database_url.replace("postgresql+psycopg://", "postgresql://", 1)


def _alembic() -> Config:
    return Config(str(ALEMBIC_INI))


def _upload_files(settings: Settings) -> list[Path]:
    """Dateien der Ablage, ohne den Ordner der Sicherungen und ohne versteckte Dateien."""
    base = Path(settings.upload_dir)
    skip = directory(settings).resolve()
    found = []
    for path in sorted(base.rglob("*")) if base.is_dir() else []:
        if path.is_file() and not path.resolve().is_relative_to(skip) and not any(
                part.startswith(".") for part in path.relative_to(base).parts):
            found.append(path)
    return found


def new_name(settings: Settings, kind: str) -> str:
    """Name für eine neue Sicherung; gibt es ihn in dieser Sekunde schon, zählt die Uhrzeit weiter. Sonst würde
    die Sicherung „von vorher“ eine gleich alte überschreiben, die gerade wiederhergestellt werden soll."""
    folder, stamp = directory(settings), datetime.now()
    while True:
        name = f"kc-sicherung-{stamp:%Y%m%d-%H%M%S}-{kind}.zip"
        if not any(folder.glob(f"kc-sicherung-{stamp:%Y%m%d-%H%M%S}-*")) and not (folder / f".{name}.teil").exists():
            return name
        stamp += timedelta(seconds=1)


def create(settings: Settings, app_version: str, kind: str = "hand") -> dict:
    """Sicherung anlegen. Liefert ihre Beschreibung (mit Dateiname und Größe)."""
    target_dir = directory(settings)
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise BackupError(f"Der Ordner für Sicherungen lässt sich nicht anlegen ({exc.strerror}).") from None
    name = new_name(settings, kind)
    part = target_dir / f".{name}.teil"
    manifest: dict = {"format": FORMAT, "app_version": app_version, "kind": kind,
                      "created_at": datetime.now(UTC).isoformat(), "tables": {}, "files": 0}
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=3, allowZip64=True) as archive, \
                psycopg.connect(_dsn(settings)) as pg:
            # ein Schnappschuss für alle Tabellen: Was während der Sicherung geschrieben wird, bleibt draußen
            pg.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            pg.read_only = True
            manifest["revision"] = pg.execute("SELECT version_num FROM alembic_version").fetchone()[0]
            tables = [r[0] for r in pg.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename") if r[0] not in SKIP_TABLES]
            for table in tables:
                columns = [r[0] for r in pg.execute(
                    "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s "
                    "AND is_generated = 'NEVER' ORDER BY ordinal_position", (table,))]
                rows = pg.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))).fetchone()[0]
                statement = sql.SQL("COPY {} ({}) TO STDOUT").format(
                    sql.Identifier(table), sql.SQL(", ").join(map(sql.Identifier, columns)))
                with archive.open(f"db/{table}.copy", "w", force_zip64=True) as out, pg.cursor().copy(statement) as copy:
                    for data in copy:
                        out.write(data)
                manifest["tables"][table] = {"columns": columns, "rows": rows}
            base = Path(settings.upload_dir)
            for path in _upload_files(settings):
                archive.write(path, f"uploads/{path.relative_to(base).as_posix()}")
                manifest["files"] += 1
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
        part.rename(target_dir / name)
    except OSError as exc:
        part.unlink(missing_ok=True)
        raise BackupError(f"Die Sicherung ließ sich nicht schreiben ({exc.strerror or type(exc).__name__}).") from None
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    size = (target_dir / name).stat().st_size
    log.info("Sicherung angelegt", extra={"datei": name, "bytes": size, "tabellen": len(manifest["tables"]),
                                          "dateien": manifest["files"]})
    return {**manifest, "name": name, "size": size}


def read_manifest(path: Path) -> dict:
    """Beschreibung einer Sicherung lesen und prüfen, dass die Datei eine ist und nichts aus dem Ordner herausführt."""
    try:
        with zipfile.ZipFile(path) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            names = archive.namelist()
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        raise BackupError("Die Datei ist keine Sicherung des KnowledgeCenter.") from None
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT or not isinstance(manifest.get("tables"), dict) \
            or not manifest.get("revision"):
        raise BackupError("Die Datei ist keine Sicherung des KnowledgeCenter oder hat ein unbekanntes Format.")
    for name in names:
        parts = Path(name).parts
        if name.startswith(("/", "\\")) or ".." in parts or not name.startswith(("db/", "uploads/", "manifest.json")):
            raise BackupError("Die Sicherung enthält unerwartete Einträge.")
    return manifest


def listing(settings: Settings) -> list[dict]:
    """Vorhandene Sicherungen, neueste zuerst."""
    found = []
    folder = directory(settings)
    for path in sorted(folder.glob("kc-sicherung-*.zip"), reverse=True) if folder.is_dir() else []:
        if not NAME.fullmatch(path.name):
            continue
        try:
            manifest = read_manifest(path)
        except BackupError:
            continue
        found.append({"name": path.name, "size": path.stat().st_size, "kind": NAME.fullmatch(path.name).group(1),
                      "created_at": datetime.fromisoformat(manifest["created_at"]),
                      "app_version": manifest.get("app_version", "?"), "revision": manifest["revision"],
                      "files": manifest.get("files", 0),
                      "rows": sum(t.get("rows", 0) for t in manifest["tables"].values())})
    return found


def path_of(settings: Settings, name: str) -> Path:
    """Pfad einer Sicherung aus der Liste; nur Namen in der festen Form, nichts mit Verzeichnisanteil."""
    path = directory(settings) / name
    if not NAME.fullmatch(name) or not path.is_file():
        raise BackupError("Diese Sicherung gibt es nicht.")
    return path


def prune(settings: Settings, keep: int) -> int:
    """Von den automatischen Sicherungen nur die neuesten `keep` behalten. Liefert die Zahl der gelöschten."""
    old = [b for b in listing(settings) if b["kind"] == "auto"][max(1, keep):]
    for backup in old:
        (directory(settings) / backup["name"]).unlink(missing_ok=True)
    return len(old)


# --- Wiederherstellen ---------------------------------------------------------------------------------

def _tables(pg) -> list[str]:
    return [r[0] for r in pg.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename")]


def _load(pg, archive: zipfile.ZipFile, manifest: dict) -> int:
    """Inhalt der Sicherung in das vorhandene Schema laden; ersetzt alles. Liefert die Zahl der Zeilen."""
    existing = set(_tables(pg))
    foreign_keys = pg.execute(
        "SELECT conrelid::regclass::text, conname FROM pg_constraint WHERE contype = 'f' "
        "AND connamespace = 'public'::regnamespace AND NOT condeferrable").fetchall()
    # Fremdschlüssel erst am Ende prüfen: Die Tabellen kommen in beliebiger Reihenfolge und verweisen im Kreis
    for table, name in foreign_keys:
        pg.execute(sql.SQL("ALTER TABLE {} ALTER CONSTRAINT {} DEFERRABLE").format(sql.SQL(table), sql.Identifier(name)))
    rows = 0
    try:
        with pg.transaction():
            pg.execute("SET CONSTRAINTS ALL DEFERRED")
            wipe = sorted(existing - {"alembic_version"})
            pg.execute(sql.SQL("TRUNCATE {} RESTART IDENTITY CASCADE").format(sql.SQL(", ").join(map(sql.Identifier, wipe))))
            for table, info in manifest["tables"].items():
                if table not in existing:
                    raise BackupError(f"Die Sicherung enthält die Tabelle „{table}“, die es in diesem Schema nicht gibt.")
                statement = sql.SQL("COPY {} ({}) FROM STDIN").format(
                    sql.Identifier(table), sql.SQL(", ").join(map(sql.Identifier, info["columns"])))
                with archive.open(f"db/{table}.copy") as source, pg.cursor().copy(statement) as copy:
                    while data := source.read(1 << 20):
                        copy.write(data)
                rows += info.get("rows", 0)
            # Zähler der Nummern hinter den höchsten geladenen Wert stellen
            for table, column, sequence in pg.execute(
                    "SELECT c.table_name, c.column_name, pg_get_serial_sequence(quote_ident(c.table_name), c.column_name) "
                    "FROM information_schema.columns c WHERE c.table_schema = 'public' "
                    "AND pg_get_serial_sequence(quote_ident(c.table_name), c.column_name) IS NOT NULL").fetchall():
                pg.execute(sql.SQL("SELECT setval({}, coalesce(max({}), 1), max({}) IS NOT NULL) FROM {}").format(
                    sql.Literal(sequence), sql.Identifier(column), sql.Identifier(column), sql.Identifier(table)))
            # was beim Sichern gerade lief, beginnt neu
            pg.execute("UPDATE jobs SET status = 'queued', started_at = NULL WHERE status = 'running'")
    finally:
        for table, name in foreign_keys:
            pg.execute(sql.SQL("ALTER TABLE {} ALTER CONSTRAINT {} NOT DEFERRABLE").format(sql.SQL(table), sql.Identifier(name)))
    return rows


def _apply(settings: Settings, path: Path, manifest: dict) -> tuple[int, int]:
    """Schema, Inhalt und Dateien einer Sicherung einspielen. Liefert (Zeilen, Dateien)."""
    head = ScriptDirectory.from_config(_alembic()).get_current_head()
    with zipfile.ZipFile(path) as archive, psycopg.connect(_dsn(settings), autocommit=True) as pg:
        has_version = pg.execute("SELECT to_regclass('public.alembic_version') IS NOT NULL").fetchone()[0]
        current = pg.execute("SELECT version_num FROM alembic_version").fetchone()[0] if has_version else None
        if manifest["revision"] != current:
            # Schema der Sicherung herstellen: Tabellen weg, Migrationen bis zu ihrem Stand
            for table in _tables(pg):
                pg.execute(sql.SQL("DROP TABLE IF EXISTS {} CASCADE").format(sql.Identifier(table)))
            command.upgrade(_alembic(), manifest["revision"])
        rows = _load(pg, archive, manifest)
        if manifest["revision"] != head:
            command.upgrade(_alembic(), "head")
        # Dateien der Ablage ersetzen
        base = Path(settings.upload_dir)
        keep = directory(settings).resolve()
        for old in _upload_files(settings):
            old.unlink(missing_ok=True)
        for folder in sorted((p for p in base.rglob("*") if p.is_dir()), reverse=True) if base.is_dir() else []:
            inside = folder.resolve()
            if not inside.is_relative_to(keep) and not keep.is_relative_to(inside) and not any(folder.iterdir()):
                folder.rmdir()
        files = 0
        for entry in archive.namelist():
            if entry.startswith("uploads/") and not entry.endswith("/"):
                target = (base / entry[len("uploads/"):]).resolve()
                if not target.is_relative_to(base.resolve()):
                    raise BackupError("Die Sicherung enthält unerwartete Einträge.")
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source, target.open("wb") as out:
                    shutil.copyfileobj(source, out)
                files += 1
    return rows, files


def restore(settings: Settings, name: str, app_version: str) -> dict:
    """Den Bestand durch eine Sicherung ersetzen. Vorher entsteht eine Sicherung des aktuellen Standes; schlägt das
    Einspielen fehl, wird sie zurückgespielt."""
    path = path_of(settings, name)
    manifest = read_manifest(path)
    try:
        ScriptDirectory.from_config(_alembic()).get_revision(manifest["revision"])
    except Exception:
        raise BackupError(f"Die Sicherung stammt aus einer neueren Version ({manifest.get('app_version', '?')}). "
                          "Bitte zuerst die Anwendung aktualisieren.") from None
    before = create(settings, app_version, "vorher")
    try:
        rows, files = _apply(settings, path, manifest)
    except Exception as exc:
        log.error("Wiederherstellen fehlgeschlagen, spiele den Stand von vorher zurück", exc_info=exc)
        before_path = directory(settings) / before["name"]
        try:
            _apply(settings, before_path, read_manifest(before_path))
        except Exception as second:
            log.error("Auch der Stand von vorher ließ sich nicht zurückspielen", exc_info=second)
            raise BackupError(f"Das Wiederherstellen ist fehlgeschlagen, und der Stand von vorher ließ sich nicht "
                              f"zurückspielen. Er liegt in der Sicherung {before['name']}.") from None
        reason = str(exc) if isinstance(exc, BackupError) else type(exc).__name__
        raise BackupError(f"Das Wiederherstellen ist fehlgeschlagen ({reason}). Der Stand von vorher ist wieder da.") from None
    log.info("Sicherung wiederhergestellt", extra={"datei": name, "zeilen": rows, "dateien": files,
                                                   "vorher": before["name"]})
    return {"rows": rows, "files": files, "before": before["name"], "app_version": manifest.get("app_version", "?")}
