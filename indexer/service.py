"""Indexer als Dienst: arbeitet die Auftragsliste in der Datenbank ab.

Zwei Arten von Aufträgen:
- index: ein Dokument lesen, in Abschnitte teilen und speichern (nach einem Upload oder einem Abgleich)
- scan:  eine Freigabe mit dem Bestand vergleichen und für neue oder geänderte Dateien index-Aufträge anlegen

Start im Container:  python -m indexer.service
"""

import json
import logging
import shutil
import signal
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine

from indexer.chunk import Chunk, chunk_blocks
from indexer.config import IndexerSettings
from indexer.parse import PLAIN_TEXT_EXTS, DoclingParser, markdown_to_blocks, read_text_file
from indexer.scan import KnownDocument, make_plan, mass_delete_blocked, scan, scan_smb, sha256_file, sha256_stream
from shared import smb
from shared.overrides import apply, decode_rows
from shared.secretbox import SecretBox

log = logging.getLogger("kc.indexer")

PRIORITY_SHARE_INDEX = 0
PRIORITY_SCAN = 5
# Einstellungen, die der Indexer aus der Verwaltung übernimmt (Tabelle settings)
EMBED_KEYS = frozenset({"embed_base_url", "embed_api", "embed_model", "embed_api_key"})
UNFINISHED = "Verarbeitung nicht abgeschlossen (der Indexer ist an dieser Datei abgestürzt oder wurde beendet)"


class JsonLogFormatter(logging.Formatter):
    _standard = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}

    def format(self, record: logging.LogRecord) -> str:
        entry = {"ts": self.formatTime(record), "level": record.levelname, "logger": record.name, "msg": record.getMessage()}
        entry.update({k: v for k, v in record.__dict__.items() if k not in self._standard})
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


@dataclass(frozen=True)
class Job:
    id: int
    kind: str
    document_id: int | None
    source_id: int | None
    attempts: int


def embedding_input(filename: str, chunk: Chunk) -> str:
    """Dateiname und Überschriftenpfad stehen vor dem Text: Gescannte Formulare und Schreiben nennen im
    Text oft nicht, was sie sind."""
    head = filename if not chunk.heading_path else f"{filename}\n{chunk.heading_path}"
    return f"{head}\n\n{chunk.text}"


def vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{x:.7g}" for x in vector) + "]"


class Embedder:
    """Vektoren für Abschnitte über einen Embedding-Dienst (Text Embeddings Inference oder OpenAI-kompatibel)."""

    def __init__(self, settings: IndexerSettings):
        import httpx

        self.settings = settings
        base = settings.embed_base_url.rstrip("/")
        if settings.embed_api == "openai":
            self._url = (base if base.endswith("/v1") else base + "/v1") + "/embeddings"
        else:
            self._url = base + "/embed"
        headers = {"Authorization": f"Bearer {settings.embed_api_key}"} if settings.embed_api_key else {}
        self._http = httpx.Client(headers=headers, timeout=settings.embed_timeout_s)

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        size = max(1, self.settings.embed_batch_size)
        for start in range(0, len(texts), size):
            batch = texts[start : start + size]
            if self.settings.embed_api == "openai":
                response = self._http.post(self._url, json={"input": batch, "model": self.settings.embed_model})
                response.raise_for_status()
                vectors.extend(item["embedding"] for item in sorted(response.json()["data"], key=lambda i: i["index"]))
            else:
                response = self._http.post(self._url, json={"inputs": batch, "normalize": True, "truncate": True})
                response.raise_for_status()
                vectors.extend(response.json())
        return vectors


class Indexer:
    def __init__(self, settings: IndexerSettings, engine: Engine, count_tokens, parser=None, embedder=None):
        self.base_settings = settings  # aus .env
        self.settings = settings  # mit den Einstellungen aus der Verwaltung
        self.box = SecretBox(settings.settings_key)
        self._settings_seen: tuple | None = None
        self._settings_checked = 0.0
        self.engine = engine
        self.count_tokens = count_tokens
        self.embedder = embedder  # None: keine KI verbunden, Abschnitte bleiben ohne Vektor
        self._parser = parser  # Tests geben einen eigenen Parser mit; sonst Docling beim ersten Bedarf
        self._docling: DoclingParser | None = None
        self._last_schedule = 0.0

    # --- Einstellungen aus der Verwaltung ----------------------------------------------------------
    def refresh_settings(self, force: bool = False) -> bool:
        """Geänderte Embedding-Einstellungen übernehmen, ohne Neustart. True, wenn sich etwas geändert hat."""
        if not force and time.monotonic() - self._settings_checked < self.base_settings.settings_check_seconds:
            return False
        self._settings_checked = time.monotonic()
        with self.engine.connect() as conn:
            rows = [tuple(r) for r in conn.execute(
                text("SELECT key, value, secret FROM settings WHERE key = ANY(:k) ORDER BY key"),
                {"k": sorted(EMBED_KEYS)}).all()]
        if rows == self._settings_seen:
            return False
        self._settings_seen = rows
        settings = apply(self.base_settings, decode_rows(rows, self.box, EMBED_KEYS))
        changed = [k for k in sorted(EMBED_KEYS) if getattr(settings, k) != getattr(self.settings, k)]
        self.settings = settings
        if not changed:
            return False
        self.embedder = Embedder(settings) if settings.embed_base_url else None
        log.info("Einstellungen aus der Verwaltung übernommen", extra={"keys": changed, "embedding": bool(self.embedder)})
        self.check_embedding_model()
        return True

    # --- Auftragsliste ------------------------------------------------------------------------------
    def recover(self) -> None:
        """Nach einem Neustart: begonnene Aufträge noch einmal versuchen oder als fehlgeschlagen vermerken."""
        with self.engine.begin() as conn:
            failed = conn.execute(
                text("UPDATE jobs SET status = 'error', error = :e, finished_at = now() "
                     "WHERE status = 'running' AND attempts >= :max RETURNING document_id"),
                {"e": UNFINISHED, "max": self.settings.max_attempts},
            ).all()
            for row in failed:
                if row.document_id is not None:
                    conn.execute(
                        text("UPDATE documents SET status = 'error', error = :e, indexed_at = now() WHERE id = :id"),
                        {"e": UNFINISHED, "id": row.document_id},
                    )
            conn.execute(text("UPDATE jobs SET status = 'queued' WHERE status = 'running'"))
            conn.execute(text("UPDATE index_runs SET status = 'error', error = :e, finished_at = now() "
                              "WHERE status = 'running'"), {"e": "Abgleich unterbrochen"})

    def claim(self) -> Job | None:
        with self.engine.begin() as conn:
            row = conn.execute(
                text("UPDATE jobs SET status = 'running', attempts = attempts + 1, started_at = now() "
                     "WHERE id = (SELECT id FROM jobs WHERE status = 'queued' ORDER BY priority DESC, id "
                     "LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING id, kind, document_id, source_id, attempts")
            ).one_or_none()
        return Job(*row) if row else None

    def finish(self, job: Job, error: str | None = None) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text("UPDATE jobs SET status = :s, error = :e, finished_at = now() WHERE id = :id"),
                {"s": "error" if error else "done", "e": error, "id": job.id},
            )
            # erledigte Aufträge nicht ewig aufheben
            conn.execute(text("DELETE FROM jobs WHERE status = 'done' AND finished_at < now() - interval '7 days'"))

    def schedule_scans(self) -> None:
        """Freigaben nach Zeitplan zum Abgleich vormerken."""
        minutes = self.settings.scan_interval_minutes
        if minutes <= 0 or time.monotonic() - self._last_schedule < 60:
            return
        self._last_schedule = time.monotonic()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO jobs (kind, source_id, priority) SELECT 'scan', s.id, :p FROM sources s "
                    "WHERE s.kind = 'share' AND s.enabled "
                    "AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.kind = 'scan' AND j.source_id = s.id "
                    "                AND j.status IN ('queued', 'running')) "
                    "AND NOT EXISTS (SELECT 1 FROM index_runs r WHERE r.source_id = s.id "
                    "                AND r.started_at > now() - make_interval(mins => :m))"
                ),
                {"p": PRIORITY_SCAN, "m": minutes},
            )

    def run_one(self) -> bool:
        """Einen Auftrag abarbeiten. Liefert False, wenn keiner wartet."""
        job = self.claim()
        if job is None:
            return False
        started = time.monotonic()
        try:
            if job.kind == "index":
                result = self.index_document(job.document_id)
            else:
                result = self.scan_source(job.source_id)
            self.finish(job)
            log.info("Auftrag erledigt", extra={"job": job.id, "kind": job.kind, "document_id": job.document_id,
                                               "source_id": job.source_id, "sekunden": round(time.monotonic() - started, 1),
                                               **result})
        except Exception as exc:  # ein Auftrag darf den Dienst nicht beenden
            log.error("Auftrag fehlgeschlagen", extra={"job": job.id, "kind": job.kind}, exc_info=exc)
            self.finish(job, f"{type(exc).__name__}: {exc}"[:2000])
        return True

    # --- Ein Dokument -------------------------------------------------------------------------------
    def _file_path(self, kind: str, root: str, path: str) -> Path:
        base = Path(self.settings.upload_dir) if kind == "upload" else Path(self.settings.shares_dir) / root
        target = (base / path).resolve()
        if not target.is_relative_to(base.resolve()):
            raise ValueError("Pfad führt aus der Quelle heraus")
        return target

    def _parse_remote(self, target: smb.SmbTarget, relative: str):
        """Datei vom Dateiserver in einen temporären Ordner holen und dort lesen; danach wird sie gelöscht."""
        with tempfile.TemporaryDirectory(prefix="kc-smb-") as folder:
            local = Path(folder) / ("datei" + Path(relative).suffix.lower())
            with smb.open_read(target, relative) as source, local.open("wb") as copy:
                shutil.copyfileobj(source, copy, 1 << 20)
            return self.parse(local)

    def parse(self, path: Path):
        if self._parser is not None:
            return self._parser(path)
        if path.suffix.lower() in PLAIN_TEXT_EXTS:
            return markdown_to_blocks(read_text_file(path))
        if self._docling is None:
            s = self.settings
            self._docling = DoclingParser(
                s.docling_artifacts_path, s.indexer_threads, s.parse_timeout_s, s.ocr_enabled,
                tuple(lang.strip() for lang in s.ocr_langs.split(",") if lang.strip()),
            )
        return self._docling.parse(path)

    def _store(self, conn: Connection, document_id: int, chunks: list[Chunk], status: str, error: str | None,
               vectors: list[list[float]] | None = None) -> None:
        """Alte Abschnitte löschen, neue schreiben. Ohne Vektoren bleibt die Spalte leer; sie werden
        nachgerechnet, sobald ein Embedding-Dienst verbunden ist."""
        conn.execute(text("DELETE FROM chunks WHERE document_id = :id"), {"id": document_id})
        if chunks:
            conn.execute(
                text("INSERT INTO chunks (document_id, ord, heading_path, page, text, token_count, embedding) "
                     "VALUES (:document_id, :ord, :heading_path, :page, :text, :token_count, CAST(:embedding AS vector))"),
                [{"document_id": document_id, "ord": c.ord, "heading_path": c.heading_path, "page": c.page,
                  "text": c.text, "token_count": c.token_count,
                  "embedding": vector_literal(vectors[i]) if vectors else None} for i, c in enumerate(chunks)],
            )
        conn.execute(
            text("UPDATE documents SET status = :s, error = :e, indexed_at = now() WHERE id = :id"),
            {"s": status, "e": error, "id": document_id},
        )

    def _reuse_twin(self, conn: Connection, document_id: int, sha256: str, filename: str) -> int:
        """Liegt dieselbe Datei schon fertig im Index (gleiche Prüfsumme, gleicher Name), deren Abschnitte
        übernehmen. Liefert die Zahl der Abschnitte; 0 heißt: selbst lesen. Rechte hängen an der Quelle
        und am Dokument und werden nicht mitkopiert."""
        if not self.settings.reuse_identical_files:
            return 0
        twin = conn.execute(
            text("SELECT d.id FROM documents d WHERE d.sha256 = :sha AND d.filename = :name AND d.status = 'ok' "
                 "AND d.id <> :id AND EXISTS (SELECT 1 FROM chunks c WHERE c.document_id = d.id) ORDER BY d.id LIMIT 1"),
            {"sha": sha256, "name": filename, "id": document_id},
        ).scalar_one_or_none()
        if twin is None:
            return 0
        conn.execute(text("DELETE FROM chunks WHERE document_id = :id"), {"id": document_id})
        copied = conn.execute(
            text("INSERT INTO chunks (document_id, ord, heading_path, page, text, token_count, embedding) "
                 "SELECT :id, ord, heading_path, page, text, token_count, embedding FROM chunks "
                 "WHERE document_id = :twin ORDER BY ord"),
            {"id": document_id, "twin": twin},
        ).rowcount
        conn.execute(text("UPDATE documents SET status = 'ok', error = NULL, indexed_at = now() WHERE id = :id"),
                     {"id": document_id})
        return copied

    def index_document(self, document_id: int) -> dict:
        """Fehler an der Datei bleiben auf das Dokument begrenzt und stehen danach in documents.error."""
        with self.engine.connect() as conn:
            doc = conn.execute(
                text("SELECT d.path, d.filename, d.sha256, s.kind, s.root, s.enabled, s.access, s.smb FROM documents d "
                     "JOIN sources s ON s.id = d.source_id WHERE d.id = :id"),
                {"id": document_id},
            ).one_or_none()
        if doc is None:  # inzwischen gelöscht
            return {"status": "entfällt", "chunks": 0}
        if not doc.enabled:
            return {"status": "quelle aus", "chunks": 0}
        try:
            remote = smb.target_from_stored(doc.smb, self.box) if doc.kind == "share" and doc.access == "smb" else None
            if remote is not None:
                if not smb.is_file(remote, doc.path):
                    raise FileNotFoundError("Datei auf dem Dateiserver nicht gefunden")
            else:
                path = self._file_path(doc.kind, doc.root, doc.path)
                if not path.is_file():
                    raise FileNotFoundError("Datei am Speicherort nicht gefunden")
            with self.engine.begin() as conn:
                copied = self._reuse_twin(conn, document_id, doc.sha256, doc.filename)
            if copied:
                return {"status": "ok", "chunks": copied, "uebernommen": True}
            s = self.settings
            if remote is not None:
                blocks = self._parse_remote(remote, doc.path)
            else:
                blocks = self.parse(path)
            chunks = chunk_blocks(blocks, self.count_tokens, s.chunk_max_tokens, s.chunk_min_tokens,
                                  s.chunk_overlap_tokens)
            vectors = None
            if chunks and self.embedder is not None:
                try:
                    vectors = self.embedder.embed([embedding_input(doc.filename, c) for c in chunks])
                except Exception as exc:  # das Dokument soll trotzdem durchsuchbar werden; Vektoren kommen später
                    log.warning("Embedding nicht verfügbar, Dokument vorerst ohne Vektoren",
                                extra={"document_id": document_id, "error_type": type(exc).__name__})
            with self.engine.begin() as conn:
                if chunks:
                    self._store(conn, document_id, chunks, "ok", None, vectors)
                else:
                    self._store(conn, document_id, [], "skipped", "kein Text gefunden")
            return {"status": "ok" if chunks else "skipped", "chunks": len(chunks), "vektoren": bool(vectors)}
        except Exception as exc:
            log.error("Dokument fehlgeschlagen", extra={"document_id": document_id, "error_type": type(exc).__name__},
                      exc_info=exc)
            with self.engine.begin() as conn:
                self._store(conn, document_id, [], "error", f"{type(exc).__name__}: {exc}"[:2000])
            return {"status": "error", "chunks": 0}

    # --- Vektoren nachrechnen -----------------------------------------------------------------------
    def check_embedding_model(self) -> None:
        """Vektoren passen nur zu dem Modell, das sie gerechnet hat. Wechselt das eingetragene Modell,
        werden alle Vektoren verworfen und danach im Hintergrund neu gerechnet."""
        if self.embedder is None:
            return
        model = self.settings.embed_model
        with self.engine.begin() as conn:
            stored = conn.execute(text("SELECT value FROM meta WHERE key = 'embed_model'")).scalar_one_or_none()
            if stored == model:
                return
            if stored is not None:
                dropped = conn.execute(text("UPDATE chunks SET embedding = NULL WHERE embedding IS NOT NULL")).rowcount
                log.warning("Embedding-Modell gewechselt, Vektoren werden neu gerechnet",
                            extra={"vorher": stored, "jetzt": model, "abschnitte": dropped})
            conn.execute(text("INSERT INTO meta (key, value) VALUES ('embed_model', :m) "
                              "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"), {"m": model})

    def backfill_embeddings(self, limit: int = 32) -> int:
        """Für Abschnitte ohne Vektor einen rechnen. Liefert die Zahl; 0 heißt: nichts zu tun."""
        if self.embedder is None:
            return 0
        with self.engine.connect() as conn:
            rows = conn.execute(
                text("SELECT c.id, c.heading_path, c.text, d.filename FROM chunks c JOIN documents d ON d.id = c.document_id "
                     "WHERE c.embedding IS NULL AND d.status = 'ok' ORDER BY c.id LIMIT :n"),
                {"n": limit},
            ).all()
        if not rows:
            return 0
        inputs = [f"{r.filename}\n{r.heading_path}\n\n{r.text}" if r.heading_path else f"{r.filename}\n\n{r.text}"
                  for r in rows]
        vectors = self.embedder.embed(inputs)
        with self.engine.begin() as conn:
            conn.execute(
                text("UPDATE chunks SET embedding = CAST(:v AS vector) WHERE id = :id AND embedding IS NULL"),
                [{"v": vector_literal(v), "id": r.id} for r, v in zip(rows, vectors, strict=True)],
            )
        return len(rows)

    # --- Eine Freigabe ------------------------------------------------------------------------------
    def scan_source(self, source_id: int, allow_mass_delete: bool = False) -> dict:
        with self.engine.begin() as conn:
            source = conn.execute(
                text("SELECT id, root, enabled, access, smb FROM sources WHERE id = :id AND kind = 'share'"), {"id": source_id}
            ).one_or_none()
            if source is None or not source.enabled:
                return {"status": "entfällt"}
            run_id = conn.execute(
                text("INSERT INTO index_runs (source_id) VALUES (:s) RETURNING id"), {"s": source_id}
            ).scalar_one()
        summary = {"files_found": 0, "files_skipped": 0, "files_unchanged": 0, "files_queued": 0, "files_deleted": 0}
        status, error = "error", None
        try:
            excluded = frozenset(n.strip() for n in self.settings.scan_exclude_dirs.split(",") if n.strip())
            if source.access == "smb":
                target = smb.target_from_stored(source.smb, self.box)
                try:
                    files, summary["files_skipped"] = scan_smb(target, excluded)
                except Exception as exc:
                    raise RuntimeError(smb.describe(exc)) from exc

                def hasher(relative):
                    with smb.open_read(target, str(relative)) as handle:
                        return sha256_stream(handle)
            else:
                root = Path(self.settings.shares_dir) / source.root
                if not root.is_dir():
                    raise RuntimeError("Der Ordner der Freigabe ist nicht erreichbar")
                files, summary["files_skipped"] = scan(root, excluded)
                hasher = sha256_file
            summary["files_found"] = len(files)
            with self.engine.connect() as conn:
                rows = conn.execute(
                    text("SELECT path, size_bytes, mtime, sha256, status FROM documents WHERE source_id = :s"),
                    {"s": source_id},
                ).all()
            known = {r.path: KnownDocument(r.size_bytes, r.mtime, r.sha256, r.status) for r in rows}
            plan = make_plan(files, known, hasher=hasher)
            if mass_delete_blocked(len(plan.deleted), len(known)) and not allow_mass_delete:
                raise RuntimeError(f"{len(plan.deleted)} von {len(known)} bekannten Dateien fehlen. Ist die Freigabe "
                                   "eingehängt? Es wurde nichts gelöscht.")
            summary["files_unchanged"] = plan.unchanged + len(plan.touched)
            with self.engine.begin() as conn:
                if plan.deleted:
                    conn.execute(text("DELETE FROM documents WHERE source_id = :s AND path = ANY(:paths)"),
                                 {"s": source_id, "paths": plan.deleted})
                for info, _ in plan.touched:
                    conn.execute(
                        text("UPDATE documents SET size_bytes = :size, mtime = :mtime WHERE source_id = :s AND path = :path"),
                        {"size": info.size_bytes, "mtime": info.mtime, "s": source_id, "path": info.path},
                    )
                for info, sha256 in plan.to_index:
                    document_id = conn.execute(
                        text(
                            "INSERT INTO documents (source_id, path, filename, ext, size_bytes, mtime, sha256, status) "
                            "VALUES (:s, :path, :name, :ext, :size, :mtime, :sha, 'pending') "
                            "ON CONFLICT (source_id, path) DO UPDATE SET filename = EXCLUDED.filename, ext = EXCLUDED.ext, "
                            "size_bytes = EXCLUDED.size_bytes, mtime = EXCLUDED.mtime, sha256 = EXCLUDED.sha256, "
                            "status = 'pending', error = NULL RETURNING id"
                        ),
                        {"s": source_id, "path": info.path, "name": info.abs_path.name, "ext": info.ext.lstrip("."),
                         "size": info.size_bytes, "mtime": info.mtime, "sha": sha256},
                    ).scalar_one()
                    conn.execute(
                        text("INSERT INTO jobs (kind, document_id, priority) SELECT 'index', :d, :p WHERE NOT EXISTS "
                             "(SELECT 1 FROM jobs WHERE kind = 'index' AND document_id = :d AND status = 'queued')"),
                        {"d": document_id, "p": PRIORITY_SHARE_INDEX},
                    )
                # Dokumente, die noch auf das Indexieren warten, aber keinen Auftrag mehr haben
                conn.execute(
                    text("INSERT INTO jobs (kind, document_id, priority) SELECT 'index', d.id, :p FROM documents d "
                         "WHERE d.source_id = :s AND d.status = 'pending' AND NOT EXISTS "
                         "(SELECT 1 FROM jobs j WHERE j.kind = 'index' AND j.document_id = d.id "
                         " AND j.status IN ('queued', 'running'))"),
                    {"s": source_id, "p": PRIORITY_SHARE_INDEX},
                )
            summary["files_queued"] = len(plan.to_index)
            summary["files_deleted"] = len(plan.deleted)
            status = "ok"
        except Exception as exc:
            error = f"{exc}"[:500]
            raise
        finally:
            with self.engine.begin() as conn:
                conn.execute(
                    text("UPDATE index_runs SET finished_at = now(), status = :status, error = :error, "
                         "files_found = :files_found, files_skipped = :files_skipped, files_unchanged = :files_unchanged, "
                         "files_queued = :files_queued, files_deleted = :files_deleted WHERE id = :id"),
                    {**summary, "status": status, "error": error, "id": run_id},
                )
        return summary


def load_token_counter(tokenizer_file: str):
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(tokenizer_file)
    return lambda value: len(tokenizer.encode(value, add_special_tokens=False).ids)


def wait_for_schema(engine: Engine) -> None:
    """Das Schema legt die App beim Start an; bis dahin warten."""
    while True:
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1 FROM jobs LIMIT 1"))
            return
        except Exception:
            log.info("Warte auf die Datenbank und das Schema der App")
            time.sleep(5)


def main() -> None:
    settings = IndexerSettings()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter())
    logging.basicConfig(level=settings.log_level.upper(), handlers=[handler], force=True)

    stop = False

    def request_stop(signum, frame):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    engine = create_engine(settings.database_url, pool_pre_ping=True)
    wait_for_schema(engine)
    embedder = Embedder(settings) if settings.embed_base_url else None
    indexer = Indexer(settings, engine, load_token_counter(settings.tokenizer_file), embedder=embedder)
    indexer.recover()
    indexer.refresh_settings(force=True)  # in der Verwaltung gespeicherte Einstellungen gelten statt .env
    indexer.check_embedding_model()
    log.info("Indexer bereit", extra={"ocr": settings.ocr_enabled, "threads": settings.indexer_threads,
                                      "abgleich_minuten": settings.scan_interval_minutes,
                                      "embedding": bool(indexer.embedder)})
    backfill_pause_until = 0.0
    while not stop:
        try:
            indexer.refresh_settings()
            indexer.schedule_scans()
            if indexer.run_one():
                continue
            # keine Aufträge: fehlende Vektoren nachrechnen
            if time.monotonic() >= backfill_pause_until:
                try:
                    if indexer.backfill_embeddings():
                        continue
                except Exception as exc:
                    log.warning("Embedding nicht verfügbar, Nachrechnen pausiert",
                                extra={"error_type": type(exc).__name__})
                    backfill_pause_until = time.monotonic() + 60
            time.sleep(settings.poll_seconds)
        except Exception as exc:  # z. B. Datenbank kurz nicht erreichbar
            log.error("Fehler in der Schleife des Indexers", exc_info=exc)
            time.sleep(10)
    log.info("Indexer beendet")


if __name__ == "__main__":
    main()
