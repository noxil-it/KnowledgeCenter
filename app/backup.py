"""Sicherung und Wiederherstellung aus der Verwaltung.

Eine Sicherung ist eine ZIP-Datei mit dem Inhalt aller Tabellen (ein COPY-Abzug je Tabelle, aus einem einzigen
Schnappschuss der Datenbank), den hochgeladenen Dateien der Ablage und einer Beschreibung (manifest.json). Nicht
enthalten sind Anmeldesitzungen, die Datei .env (also auch SETTINGS_KEY) und die Dateien der Freigaben.

Wiederherstellen lässt sich alles oder eine Auswahl von Teilen (PARTS: Prozesse, Organigramm, Dokumente …).

**Alles**: Die Sicherung ersetzt den gesamten Bestand. Stammt sie aus einer älteren Version, wird zuerst das Schema
dieser Version hergestellt, dann der Inhalt geladen und danach auf den aktuellen Stand migriert.

**Einzelne Teile**: Nur die Tabellen (und Dateien) der gewählten Teile kommen aus der Sicherung, alles andere bleibt,
wie es ist. Was über die Grenze hinweg auf etwas zeigt, das es danach nicht mehr gibt, wird gelöst (Verweis geleert)
oder entfernt (abhängiger Eintrag), so wie es die Datenbank beim Löschen täte. Nummern werden nicht neu vergeben:
Die Zähler laufen hinter dem höchsten je vergebenen Wert weiter. Eine ältere Sicherung wird dazu in eine
Zwischendatenbank geladen und dort auf den aktuellen Stand migriert; das Datenbankkonto muss dafür Datenbanken
anlegen dürfen (in der mitgelieferten Compose-Datei darf es das).

Eine Sicherung aus einer neueren Version wird abgelehnt. Vorher entsteht immer eine Sicherung des aktuellen Standes.

Alles hier blockiert (Datenbank, Dateien) und läuft deshalb in einem eigenen Thread.
"""

import json
import logging
import re
import shutil
import zipfile
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from psycopg import sql
from psycopg.conninfo import make_conninfo
from sqlalchemy.engine import make_url

from app.config import Settings

log = logging.getLogger("kc.backup")
FORMAT = 1
FOLDER = ".sicherungen"  # im Ordner der Ablage, solange BACKUP_DIR nichts anderes sagt
# license: Der Lizenzschlüssel gehört zur Installation, nicht zum Bestand; er übersteht das Wiederherstellen
SKIP_TABLES = ("alembic_version", "sessions", "license")
NAME = re.compile(r"kc-sicherung-\d{8}-\d{6}-(hand|auto|vorher|hochgeladen)\.zip")
KIND_LABELS = {"hand": "von Hand", "auto": "automatisch", "vorher": "vor dem Wiederherstellen", "hochgeladen": "hochgeladen"}
ALEMBIC_INI = Path(__file__).resolve().parent.parent / "alembic.ini"
STAGE = "wiederherstellung"  # Namenszusatz der Zwischendatenbank für ältere Sicherungen, aus denen nur Teile kommen


@dataclass(frozen=True)
class Part:
    """Ein Teil des Bestands, der sich einzeln wiederherstellen lässt."""
    key: str
    label: str
    hint: str
    tables: tuple[str, ...]
    files: str = ""  # Abfrage: Dateien im Ordner der Ablage, die zu diesem Teil gehören
    meta: tuple[str, ...] = ()  # Schlüssel aus `meta`, die mit dem Teil kommen


UPLOAD_FILES = ("SELECT d.path FROM documents d JOIN sources s ON s.id = d.source_id WHERE s.kind = 'upload' "
                "UNION SELECT v.path FROM document_versions v JOIN documents d ON d.id = v.document_id "
                "JOIN sources s ON s.id = d.source_id WHERE s.kind = 'upload'")
# Jede Tabelle gehört zu genau einem Teil oder steht in FULL_ONLY (Test). Tabellen, die fest aneinander hängen,
# stehen im selben Teil: Dokumente und Abschnitte teilen sich Ablage, Freigaben und die Suche.
PARTS = (
    Part("konten", "Benutzer und Rechte", "Konten, Gruppen, Rechte, Module, API-Schlüssel",
         ("users", "user_groups", "user_group_members", "user_group_directory", "user_group_departments",
          "right_grants", "modules", "api_keys",
          "webauthn_credentials", "user_links")),
    Part("einstellungen", "Einstellungen", "Anbindungen, Design, Startseite, Zeitplan",
         ("settings", "teams_channels", "mail_templates")),
    Part("dokumente", "Dokumente und Suche", "Ablage mit Dateien, Quellen, Suchindex",
         ("sources", "source_rules", "folders", "folder_access", "documents", "document_versions", "document_origins",
          "document_access", "chunks", "m365_drives", "jobs", "index_runs"), files=UPLOAD_FILES, meta=("embed_model",)),
    Part("ueberpruefungen", "Überprüfungen", "Fristen, Prüfende, Verlauf",
         ("reviews", "review_log", "review_reviewers", "review_groups", "folder_reviews", "folder_review_users",
          "folder_review_groups")),
    Part("organigramm", "Organigramm", "Gesellschaften, Abteilungen, Stellen, Personen",
         ("org_companies", "org_company_leads", "org_units", "org_people", "org_positions", "org_assignments", "org_matrix", "org_links",
          "directory_photos", "person_topics")),
    Part("prozesse", "Prozesse", "Prozesse mit Fassungen, Kategorien, Gruppen",
         ("process_areas", "process_groups", "process_systems", "processes", "process_steps", "process_flow",
          "process_versions", "process_reviews", "process_documents", "process_companies", "process_units")),
    Part("bereiche", "Bereiche", "Seiten mit Dateien, Kommentare, Aufgaben",
         ("spaces", "space_access", "pages", "page_versions", "page_watchers", "page_reads", "page_tasks",
          "page_comments", "page_links", "page_files"), files="SELECT storage_key FROM page_files"),
    Part("nachrichten", "Nachrichten", "mit Bildern und Vorlagen", ("news", "news_images", "news_reads", "news_seen", "news_likes", "news_comments")),
    Part("brett", "Schwarzes Brett", "Seiten, Fenster, Dateien mit ihren Seitenbildern",
         ("board_slides", "board_files", "board_file_pages", "board_windows", "board_displays"),
         files="SELECT storage_key FROM board_files"),
    Part("formulare", "Umfragen und Anträge", "mit Antworten",
         ("forms", "form_questions", "form_recipients", "form_viewers", "form_responses", "form_answers", "form_done", "form_steps",
          "form_step_parties", "form_approvers", "catalogs", "catalog_fields", "catalog_images", "catalog_entries", "form_response_people", "form_items", "form_item_assignees", "form_response_events")),
    Part("telefonliste", "Telefonliste", "Einträge, Favoriten", ("phone_entries", "phone_favorites")),
    Part("dateneigentuemer", "Dateneigentümer", "Orte, Eigentümer, Berechtigungsgruppen",
         ("data_locations", "data_owners", "data_recerts", "permission_groups", "permission_people")),
    Part("berechtigungsantraege", "Berechtigungsanträge", "Anträge mit ihren Gruppen und Entscheidungen",
         ("permission_requests", "permission_request_items")),
    Part("anwendungen", "Anwendungen", "Kacheln der Startseite", ("app_tiles",)),
    Part("it", "IT-Infrastruktur", "Systeme, Störungen, Wartungen", ("it_systems", "it_incidents", "it_reports")),
    Part("kenntnisnahme", "Kenntnisnahme", "Anforderungen, Bestätigungen",
         ("ack_requests", "ack_audience", "ack_confirms")),
    Part("massnahmen", "Maßnahmen", "mit Verantwortlichen, Fristen, Stand", ("actions",)),
)
PART_KEYS = {part.key: part for part in PARTS}
# Verlauf und Betriebszustand: kommen nur beim Wiederherstellen des gesamten Bestands zurück
FULL_ONLY = ("audit_log", "meta", "notifications", "query_log", "teams_outbox")


class BackupError(RuntimeError):
    """Sicherung oder Wiederherstellung nicht möglich, mit einer Meldung für die Oberfläche."""


def directory(settings: Settings) -> Path:
    return Path(settings.backup_dir) if settings.backup_dir else Path(settings.upload_dir) / FOLDER


def _dsn(settings: Settings) -> str:
    return settings.database_url.replace("postgresql+psycopg://", "postgresql://", 1)


def _alembic(database_url: str = "") -> Config:
    """database_url: Migrationen laufen in dieser Datenbank statt in der der Anwendung (app/db/migrations/env.py)."""
    config = Config(str(ALEMBIC_INI))
    if database_url:
        config.attributes["database_url"] = database_url
    return config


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


def describe(settings: Settings, name: str) -> dict:
    """Eine Sicherung mit ihren Teilen, für die Auswahl beim Wiederherstellen."""
    path = path_of(settings, name)
    manifest = read_manifest(path)
    tables = manifest["tables"]
    parts = [{"key": part.key, "label": part.label, "hint": part.hint,
              "included": any(t in tables for t in part.tables),  # ältere Versionen kannten nicht jeden Teil
              "rows": sum(tables.get(t, {}).get("rows", 0) for t in part.tables)} for part in PARTS]
    return {"name": name, "size": path.stat().st_size, "kind": NAME.fullmatch(name).group(1),
            "created_at": datetime.fromisoformat(manifest["created_at"]), "app_version": manifest.get("app_version", "?"),
            "files": manifest.get("files", 0), "rows": sum(t.get("rows", 0) for t in tables.values()), "parts": parts}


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
    return [r[0] for r in pg.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = current_schema() ORDER BY tablename")]


def _quiet(pg, local: bool = False) -> None:
    """Hinweise der Datenbank beim Laden nicht schicken lassen. PostgreSQL meldet je überlangem Wort eines Abschnitts
    „word is too long to be indexed“; die Verbindung liest nichts, solange sie Zeilen schickt. Laufen die Puffer
    damit voll, warten beide Seiten aufeinander, und das Laden bleibt stehen (B-15)."""
    pg.execute("SET LOCAL client_min_messages = warning" if local else "SET client_min_messages = warning")


def _copy_in(pg, archive: zipfile.ZipFile, table: str, columns: list[str], target: sql.Composable | None = None) -> int:
    """Zeilen einer Tabelle aus dem Archiv laden. Liefert ihre Zahl."""
    statement = sql.SQL("COPY {} ({}) FROM STDIN").format(
        target or sql.Identifier(table), sql.SQL(", ").join(map(sql.Identifier, columns)))
    with pg.cursor() as cursor:
        with archive.open(f"db/{table}.copy") as source, cursor.copy(statement) as copy:
            while data := source.read(1 << 20):
                copy.write(data)
        return max(cursor.rowcount, 0)


def _load(pg, archive: zipfile.ZipFile, manifest: dict) -> int:
    """Inhalt der Sicherung in das vorhandene Schema laden; ersetzt alles. Liefert die Zahl der Zeilen."""
    _quiet(pg)
    existing = set(_tables(pg))
    foreign_keys = pg.execute(
        "SELECT conrelid::regclass::text, conname FROM pg_constraint WHERE contype = 'f' "
        "AND connamespace = current_schema()::regnamespace AND NOT condeferrable").fetchall()
    # Fremdschlüssel erst am Ende prüfen: Die Tabellen kommen in beliebiger Reihenfolge und verweisen im Kreis
    for table, name in foreign_keys:
        pg.execute(sql.SQL("ALTER TABLE {} ALTER CONSTRAINT {} DEFERRABLE").format(sql.SQL(table), sql.Identifier(name)))
    rows = 0
    try:
        with pg.transaction():
            pg.execute("SET CONSTRAINTS ALL DEFERRED")
            wipe = sorted(existing - {"alembic_version", "license"})
            pg.execute(sql.SQL("TRUNCATE {} RESTART IDENTITY CASCADE").format(sql.SQL(", ").join(map(sql.Identifier, wipe))))
            for table, info in manifest["tables"].items():
                if table not in existing:
                    raise BackupError(f"Die Sicherung enthält die Tabelle „{table}“, die es in diesem Schema nicht gibt.")
                _copy_in(pg, archive, table, info["columns"])
                rows += info.get("rows", 0)
            # Zähler der Nummern hinter den höchsten geladenen Wert stellen (Tabelle mit Schema nennen: Die Funktion
            # wird mitunter auch für Zeilen anderer Schemata ausgewertet, bevor der Filter greift)
            for table, column, sequence in pg.execute(
                    "SELECT c.table_name, c.column_name, pg_get_serial_sequence(quote_ident(c.table_schema) || '.' || quote_ident(c.table_name), c.column_name) "
                    "FROM information_schema.columns c WHERE c.table_schema = current_schema() "
                    "AND pg_get_serial_sequence(quote_ident(c.table_schema) || '.' || quote_ident(c.table_name), c.column_name) IS NOT NULL").fetchall():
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


# --- Einzelne Teile ---------------------------------------------------------------------------------------

def _foreign_keys(pg) -> list[dict]:
    """Alle Fremdschlüssel im Schema der Verbindung, mit allem, was zum Entfernen und Wiederanlegen nötig ist."""
    keys = ("table", "name", "ref", "definition", "action", "deferrable", "columns", "ref_columns", "not_null")
    return [dict(zip(keys, row, strict=True)) for row in pg.execute(
        "SELECT r.relname::text, c.conname::text, f.relname::text, pg_get_constraintdef(c.oid), c.confdeltype::text, "
        "c.condeferrable, "
        "(SELECT array_agg(a.attname::text ORDER BY k.n) FROM unnest(c.conkey) WITH ORDINALITY AS k(num, n) "
        " JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.num), "
        "(SELECT array_agg(a.attname::text ORDER BY k.n) FROM unnest(c.confkey) WITH ORDINALITY AS k(num, n) "
        " JOIN pg_attribute a ON a.attrelid = c.confrelid AND a.attnum = k.num), "
        "(SELECT bool_or(a.attnotnull) FROM pg_attribute a WHERE a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)) "
        "FROM pg_constraint c JOIN pg_class r ON r.oid = c.conrelid JOIN pg_class f ON f.oid = c.confrelid "
        "WHERE c.contype = 'f' AND c.connamespace = current_schema()::regnamespace ORDER BY 1, 2")]


def _settle(pg, crossing: list[dict]) -> tuple[int, int]:
    """Verweise zwischen wiederhergestellten und übrigen Tabellen in Ordnung bringen: Zeigt eine Zeile auf etwas, das
    es nicht (mehr) gibt, wird der Verweis geleert oder die Zeile entfernt, je nachdem, was der Fremdschlüssel beim
    Löschen des Ziels täte. Liefert (geleerte Verweise, entfernte Zeilen)."""
    cleared = removed = 0
    while True:  # eine entfernte Zeile kann weitere Verweise ins Leere schicken
        changed = 0
        for key in crossing:
            pairs = list(zip(key["columns"], key["ref_columns"], strict=True))
            dangling = sql.SQL("{} AND NOT EXISTS (SELECT 1 FROM {} f WHERE {})").format(
                sql.SQL(" AND ").join(sql.SQL("t.{} IS NOT NULL").format(sql.Identifier(c)) for c, _ in pairs),
                sql.Identifier(key["ref"]),
                sql.SQL(" AND ").join(sql.SQL("f.{} = t.{}").format(sql.Identifier(r), sql.Identifier(c)) for c, r in pairs))
            if key["action"] == "n" or (key["action"] != "c" and not key["not_null"]):
                count = pg.execute(sql.SQL("UPDATE {} t SET {} WHERE {}").format(
                    sql.Identifier(key["table"]),
                    sql.SQL(", ").join(sql.SQL("{} = NULL").format(sql.Identifier(c)) for c, _ in pairs), dangling)).rowcount
                cleared += count
            else:
                count = pg.execute(sql.SQL("DELETE FROM {} t WHERE {}").format(
                    sql.Identifier(key["table"]), dangling)).rowcount
                removed += count
            changed += count
        if not changed:
            return cleared, removed


@contextmanager
def _staged(settings: Settings, archive: zipfile.ZipFile, manifest: dict) -> Iterator[psycopg.Connection]:
    """Eine ältere Sicherung in eine Zwischendatenbank laden und dort auf den aktuellen Stand migrieren; liefert die
    Verbindung dorthin. Eine eigene Datenbank, kein Schema: So kann keine Migration den Bestand berühren."""
    with psycopg.connect(_dsn(settings), autocommit=True) as admin:
        name = f"{admin.execute('SELECT current_database()').fetchone()[0]}_{STAGE}"[:63]
        drop = sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
        try:
            admin.execute(drop)
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        except psycopg.errors.InsufficientPrivilege:
            raise BackupError("Einzelne Teile aus einer älteren Version lassen sich nur zurückholen, wenn das "
                              "Datenbankkonto Datenbanken anlegen darf.") from None
        try:
            url = make_url(settings.database_url).set(database=name).render_as_string(hide_password=False)
            command.upgrade(_alembic(url), manifest["revision"])
            with psycopg.connect(make_conninfo(_dsn(settings), dbname=name), autocommit=True) as pg:
                _load(pg, archive, manifest)
                command.upgrade(_alembic(url), "head")
                yield pg
        finally:
            try:
                admin.execute(drop)
            except psycopg.Error as exc:  # bleibt sie liegen, räumt der nächste Lauf sie weg
                log.warning("Zwischendatenbank ließ sich nicht entfernen", extra={"grund": str(exc)[:200]})


def _file_keys(pg, parts: list[Part]) -> set[str]:
    """Dateien im Ordner der Ablage, die zu den Teilen gehören (Pfad unterhalb des Ordners)."""
    return {row[0] for part in parts if part.files for row in pg.execute(part.files)}


def _load_parts(pg, archive: zipfile.ZipFile, manifest: dict, parts: list[Part], stage=None) -> dict:
    """Die Tabellen der Teile durch die der Sicherung ersetzen; läuft in der Transaktion des Aufrufers.
    stage: Verbindung zur Zwischendatenbank, in der eine ältere Sicherung schon migriert liegt; sonst kommen die
    Zeilen aus dem Archiv."""
    _quiet(pg, local=True)
    # hält gerade etwas anderes eine Tabelle fest (ein langer Auftrag des Indexers), nicht endlos mit eigenen
    # Sperren darauf warten: Solange stünden alle Anfragen
    pg.execute("SET LOCAL lock_timeout = '120s'")
    tables = [table for part in parts for table in part.tables]
    chosen, existing = set(tables), set(_tables(pg))
    if missing := sorted(chosen - existing):
        raise BackupError(f"Die Tabelle „{missing[0]}“ gibt es in diesem Schema nicht.")
    if stage is None and (missing := sorted(chosen - set(manifest["tables"]))):
        raise BackupError(f"Die Sicherung enthält die Tabelle „{missing[0]}“ nicht.")
    keys = _foreign_keys(pg)
    crossing = [k for k in keys if (k["table"] in chosen) != (k["ref"] in chosen)]
    inside = [k for k in keys if k["table"] in chosen and k["ref"] in chosen and not k["deferrable"]]

    def alter(key: dict, change: sql.Composable) -> None:
        pg.execute(sql.SQL("ALTER TABLE {} {}").format(sql.Identifier(key["table"]), change))

    # Verweise über die Grenze der Teile gelten erst wieder, wenn sie am Ende bereinigt sind
    for key in crossing:
        alter(key, sql.SQL("DROP CONSTRAINT {}").format(sql.Identifier(key["name"])))
    # die innerhalb der Teile erst am Ende prüfen: Die Tabellen kommen in beliebiger Reihenfolge
    for key in inside:
        alter(key, sql.SQL("ALTER CONSTRAINT {} DEFERRABLE").format(sql.Identifier(key["name"])))
    pg.execute("SET CONSTRAINTS ALL DEFERRED")
    # ohne CASCADE: Hinge noch etwas anderes daran, bricht es hier ab, statt fremde Tabellen zu leeren
    pg.execute(sql.SQL("TRUNCATE {}").format(sql.SQL(", ").join(map(sql.Identifier, tables))))
    rows = 0
    for table in tables:
        if stage is not None:
            columns = [r[0] for r in pg.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() "
                "AND table_name = %s AND is_generated = 'NEVER' ORDER BY ordinal_position", (table,))]
            copy = sql.SQL("COPY {} ({}) ").format(sql.Identifier(table), sql.SQL(", ").join(map(sql.Identifier, columns)))
            with pg.cursor() as cursor:
                with stage.cursor().copy(copy + sql.SQL("TO STDOUT")) as source, \
                        cursor.copy(copy + sql.SQL("FROM STDIN")) as target:
                    for data in source:
                        target.write(data)
                rows += max(cursor.rowcount, 0)
        else:
            rows += _copy_in(pg, archive, table, manifest["tables"][table]["columns"])
    pg.execute("SET CONSTRAINTS ALL IMMEDIATE")
    for key in inside:
        alter(key, sql.SQL("ALTER CONSTRAINT {} NOT DEFERRABLE").format(sql.Identifier(key["name"])))
    # Zähler nie zurückstellen: Eine Nummer, die es schon einmal gab, bekommt kein anderer Eintrag
    for table, column, sequence in pg.execute(
            "SELECT c.table_name, c.column_name, pg_get_serial_sequence(quote_ident(c.table_schema) || '.' || quote_ident(c.table_name), c.column_name) "
            "FROM information_schema.columns c WHERE c.table_schema = current_schema() AND c.table_name = ANY(%s) "
            "AND pg_get_serial_sequence(quote_ident(c.table_schema) || '.' || quote_ident(c.table_name), c.column_name) IS NOT NULL", (tables,)).fetchall():
        pg.execute(sql.SQL(
            "SELECT setval({}, m.top, true) FROM (SELECT max({}) AS top FROM {}) m, {} s "
            "WHERE m.top > s.last_value OR (m.top IS NOT NULL AND NOT s.is_called)").format(
            sql.Literal(sequence), sql.Identifier(column), sql.Identifier(table), sql.SQL(sequence)))
    # einzelne Angaben aus `meta`, die zu einem Teil gehören (zu welchem Modell die Vektoren passen)
    if meta_keys := [key for part in parts for key in part.meta]:
        if stage is not None:
            kept = stage.execute("SELECT key, value FROM meta WHERE key = ANY(%s)", (meta_keys,)).fetchall()
        elif "meta" in manifest["tables"]:
            aside = sql.Identifier("kc_meta_sicherung")
            pg.execute(sql.SQL("CREATE TEMP TABLE {} (LIKE meta) ON COMMIT DROP").format(aside))
            _copy_in(pg, archive, "meta", manifest["tables"]["meta"]["columns"], aside)
            kept = pg.execute(sql.SQL("SELECT key, value FROM {} WHERE key = ANY(%s)").format(aside), (meta_keys,)).fetchall()
        else:
            kept = []
        pg.execute("DELETE FROM meta WHERE key = ANY(%s)", (meta_keys,))
        for key, value in kept:
            pg.execute("INSERT INTO meta (key, value) VALUES (%s, %s)", (key, value))
    if "jobs" in chosen:  # was beim Sichern gerade lief, beginnt neu
        pg.execute("UPDATE jobs SET status = 'queued', started_at = NULL WHERE status = 'running'")
    if "users" in chosen:
        # Die Nummer eines Kontos kann jetzt zu einer anderen Person gehören (Sicherung einer anderen Installation,
        # älterer Stand): Eine bestehende Sitzung gälte dann für ein fremdes Konto. Alle melden sich neu an.
        pg.execute("DELETE FROM sessions")
    cleared, removed = _settle(pg, crossing)
    for key in crossing:
        alter(key, sql.SQL("ADD CONSTRAINT {} {}").format(sql.Identifier(key["name"]), sql.SQL(key["definition"])))
    return {"rows": rows, "cleared": cleared, "removed": removed}


def _swap_files(settings: Settings, archive: zipfile.ZipFile, before: set[str], after: set[str]) -> tuple[int, int]:
    """Dateien der Teile austauschen: Was nur der alte Stand kannte, geht; was der neue kennt, kommt aus dem Archiv.
    Liefert (geholte Dateien, Dateien, die im Archiv fehlen)."""
    base = Path(settings.upload_dir).resolve()
    keep = directory(settings).resolve()

    def place(key: str) -> Path:
        target = (base / key).resolve()
        if target == base or not target.is_relative_to(base) or target.is_relative_to(keep):
            raise BackupError("Die Sicherung enthält unerwartete Einträge.")
        return target

    for key in before - after:
        old = place(key)
        old.unlink(missing_ok=True)
        for folder in old.parents:  # leer gewordene Ordner mitnehmen
            if folder == base or keep.is_relative_to(folder) or not folder.is_dir() or any(folder.iterdir()):
                break
            folder.rmdir()
    entries = set(archive.namelist())
    files = absent = 0
    for key in sorted(after):
        target = place(key)
        if f"uploads/{key}" not in entries:
            absent += 1
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(f"uploads/{key}") as source, target.open("wb") as out:
            shutil.copyfileobj(source, out)
        files += 1
    return files, absent


def _apply_parts(settings: Settings, path: Path, manifest: dict, parts: list[Part], state: dict) -> dict:
    """Teile einer Sicherung einspielen. state["changed"] sagt dem Aufrufer, ob der Bestand schon verändert ist."""
    head = ScriptDirectory.from_config(_alembic()).get_current_head()
    tables = [table for part in parts for table in part.tables]
    with zipfile.ZipFile(path) as archive, psycopg.connect(_dsn(settings), autocommit=True) as pg:
        if pg.execute("SELECT version_num FROM alembic_version").fetchone()[0] != head:
            raise BackupError("Die Datenbank ist nicht auf dem Stand der Anwendung. Bitte die Anwendung neu starten.")
        before = _file_keys(pg, parts)
        if manifest["revision"] == head:
            with pg.transaction():
                outcome = _load_parts(pg, archive, manifest, parts)
        else:
            with _staged(settings, archive, manifest) as stage, pg.transaction():
                outcome = _load_parts(pg, archive, manifest, parts, stage)
        state["changed"] = True
        outcome["files"], outcome["absent"] = _swap_files(settings, archive, before, _file_keys(pg, parts))
        pg.execute(sql.SQL("ANALYZE {}").format(sql.SQL(", ").join(map(sql.Identifier, tables))))
    return outcome


# --- Einstieg ---------------------------------------------------------------------------------------------

def restore(settings: Settings, name: str, app_version: str, parts: Iterable[str] | None = None) -> dict:
    """Den Bestand durch eine Sicherung ersetzen, ganz (parts None) oder nur die genannten Teile. Vorher entsteht
    eine Sicherung des aktuellen Standes; schlägt das Einspielen fehl, wird sie zurückgespielt."""
    path = path_of(settings, name)
    manifest = read_manifest(path)
    chosen = None
    if parts is not None:
        wanted = set(parts)
        if unknown := sorted(wanted - set(PART_KEYS)):
            raise BackupError(f"Den Teil „{unknown[0]}“ gibt es nicht.")
        chosen = [part for part in PARTS if part.key in wanted]  # feste Reihenfolge
        if not chosen:
            raise BackupError("Bitte mindestens einen Teil wählen.")
        if absent := [p.label for p in chosen if not any(t in manifest["tables"] for t in p.tables)]:
            raise BackupError(f"Die Sicherung enthält den Teil „{absent[0]}“ nicht.")
    try:
        ScriptDirectory.from_config(_alembic()).get_revision(manifest["revision"])
    except Exception:
        raise BackupError(f"Die Sicherung stammt aus einer neueren Version ({manifest.get('app_version', '?')}). "
                          "Bitte zuerst die Anwendung aktualisieren.") from None
    before = create(settings, app_version, "vorher")
    state = {"changed": chosen is None}
    try:
        if chosen is None:
            rows, files = _apply(settings, path, manifest)
            outcome = {"rows": rows, "files": files}
        else:
            outcome = _apply_parts(settings, path, manifest, chosen, state)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, BackupError) else type(exc).__name__
        if isinstance(exc, psycopg.errors.LockNotAvailable):
            reason = "die Datenbank ist gerade beschäftigt, bitte später erneut versuchen"
        if not state["changed"]:  # Teile laufen in einer Transaktion: Bis zu ihrem Ende ist nichts geschehen
            log.error("Wiederherstellen fehlgeschlagen, der Bestand ist unverändert", exc_info=exc)
            raise BackupError(f"Das Wiederherstellen ist fehlgeschlagen ({reason}). Es wurde nichts geändert.") from None
        log.error("Wiederherstellen fehlgeschlagen, spiele den Stand von vorher zurück", exc_info=exc)
        before_path = directory(settings) / before["name"]
        try:
            _apply(settings, before_path, read_manifest(before_path))
        except Exception as second:
            log.error("Auch der Stand von vorher ließ sich nicht zurückspielen", exc_info=second)
            raise BackupError(f"Das Wiederherstellen ist fehlgeschlagen, und der Stand von vorher ließ sich nicht "
                              f"zurückspielen. Er liegt in der Sicherung {before['name']}.") from None
        raise BackupError(f"Das Wiederherstellen ist fehlgeschlagen ({reason}). Der Stand von vorher ist wieder da.") from None
    log.info("Sicherung wiederhergestellt", extra={"datei": name, "zeilen": outcome["rows"], "dateien": outcome["files"],
                                                   "vorher": before["name"], "teile": [p.key for p in chosen or []]})
    return {**outcome, "before": before["name"], "app_version": manifest.get("app_version", "?"),
            "parts": [p.key for p in chosen or []], "labels": [p.label for p in chosen or []]}
