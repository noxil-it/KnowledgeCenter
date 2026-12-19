"""Indexer als Dienst: arbeitet die Auftragsliste in der Datenbank ab.

Zwei Arten von Aufträgen:
- index: ein Dokument lesen, in Abschnitte teilen und speichern (nach einem Upload oder einem Abgleich)
- scan:  eine Freigabe mit dem Bestand vergleichen und für neue oder geänderte Dateien index-Aufträge anlegen

Aufträge laufen nach Priorität. Hochgeladene Dateien haben außerdem eine eigene Spur (ein zweiter Faden, der nur
sie abarbeitet): Sie warten nicht, bis ein laufender Abgleich oder eine große Datei aus einer Freigabe fertig ist.

Der Dienst besteht aus einem Leitprozess und INDEXER_WORKERS Leseprozessen:
- Leitprozess: Zeitplan der Abgleiche, Vektoren rechnen, Aufsicht über die Leseprozesse. Er liest keine Dateien
  und bleibt deshalb klein und am Leben, auch wenn eine Datei einen Leseprozess abstürzen lässt.
- Leseprozesse: nehmen sich Aufträge aus der Liste (Abgleiche und Dateien). Jeder hat seinen eigenen Konverter.

Start im Container:  python -m indexer.service
"""

import hashlib
import json
import logging
import multiprocessing
import shutil
import signal
import sys
import tempfile
import threading
import time
from collections.abc import Iterable
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from itertools import batched
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine

from indexer import m365, render
from indexer.chunk import Chunk, iter_chunks
from indexer.config import IndexerSettings
from indexer.parse import PLAIN_TEXT_EXTS, DoclingParser, blocks_from_lines, read_text_lines
from indexer.scan import KnownDocument, make_plan, mass_delete_blocked, outside, scan, scan_smb, sha256_file
from shared import license as lic
from shared import ntacl, smb, tls
from shared.depth import AI, TITLE, Matcher, Rule
from shared.overrides import apply, decode_rows
from shared.passage import EMBED_INPUT_VERSION, LOCATION_SQL, passage_input
from shared.secretbox import SecretBox

log = logging.getLogger("kc.indexer")

PRIORITY_SCAN = 5
PRIORITY_UPLOAD = 10  # wie app/files.py: ab hier nimmt die eigene Spur für Uploads den Auftrag
PRIORITY_RETRY = -1  # erneute Versuche nach einem Fehler warten hinter allem, was neu oder geändert ist
VECTOR_TIER = 200  # Vektoren rechnen: erst so viele Abschnitte jedes Dokuments, dann die nächsten (Migration 0074)
RETRY_CHECK_S = 60.0  # so oft sieht der Leitprozess nach Dokumenten, deren Wartezeit um ist
RETRY_MAX_MINUTES = 1440  # der Abstand der Versuche verdoppelt sich bis höchstens einen Tag
RESTART_PAUSE_S = 5.0  # ein Leseprozess, der gleich wieder endet, wird nicht im Kreis neu gestartet
STUCK_CHECK_S = 30.0
STORE_BATCH = 500  # so viele Abschnitte schreibt ein Leseprozess auf einmal; eine sehr große Datei kommt in Teilen
DEPTH_BATCH = 500  # so viele Dokumente stuft ein Abgleich in einer Transaktion um
PROGRESS_NOTE_S = 30.0  # so oft vermerkt er dabei, dass er vorankommt (die Aufsicht beendet nur, wer stillsteht)
SCRATCH = ("kc-smb-", "kc-m365-")  # Ordner der Zwischenablage, je Leseprozess mit seiner Nummer dahinter
SPACE_CHECK_BYTES = 64 << 20  # so oft wird beim Holen einer Datei der freie Platz geprüft
PROGRESS_EVERY_S = 30.0  # und so oft der Fortschritt vermerkt
ORPHAN_CHECK_S = 60.0  # so oft sieht ein Leseprozess nach Aufträgen, deren Abschluss er nicht speichern konnte
STEP_NOTE_S = 2.0  # so oft schreibt ein laufender Abgleich höchstens seinen Stand
LICENSE_CHECK_S = 30.0  # so oft liest der Indexer den Lizenzschlüssel neu
# Einstellungen, die der Indexer aus der Verwaltung übernimmt (Tabelle settings)
EMBED_KEYS = frozenset({"embed_base_url", "embed_api", "embed_model", "embed_api_key"})
M365_KEYS = frozenset({"oidc_issuer", "oidc_client_id", "oidc_client_secret", "m365_tenant_id", "m365_exclude_sites",
                       "m365_exclude_users", "m365_max_file_mb", "m365_sync_minutes"})
SETTINGS_KEYS = EMBED_KEYS | M365_KEYS
# Dateien aus Freigaben und Microsoft 365: Schnelles zuerst, damit früh viel zu finden ist. Textdateien vor
# Office-Dateien vor PDF (Seitenaufbau, Tabellen, Texterkennung), PDF nach Größe. Bleibt unter PRIORITY_SCAN.
INDEX_PRIORITY_SQL = ("CASE WHEN d.ext IN ('txt', 'md', 'html', 'htm') THEN 4 WHEN d.ext IN ('docx', 'pptx', 'xlsx') THEN 3 "
                      "WHEN d.size_bytes <= 1048576 THEN 2 WHEN d.size_bytes <= 10485760 THEN 1 ELSE 0 END")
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
    mass_delete_limit: int = 0  # Abgleich: so viele fehlende Dateien hat jemand bestätigt


@dataclass(frozen=True)
class Seen:
    """Stand einer Datei aus einer Freigabe, wie der Auftrag sie gelesen hat."""
    sha256: str
    size_bytes: int
    mtime: datetime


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
        self._http = httpx.Client(headers=headers, verify=tls.context(), timeout=settings.embed_timeout_s)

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
    def __init__(self, settings: IndexerSettings, engine: Engine, count_tokens, parser=None, embedder=None,
                 worker: int = 0, vectors: bool = True):
        self.worker = worker  # Nummer des Leseprozesses; steht an den Aufträgen, die er ausführt
        self.vectors = vectors  # False: Leseprozess, die Vektoren rechnet der Leitprozess
        self.base_settings = settings  # aus .env
        self.settings = settings  # mit den Einstellungen aus der Verwaltung
        self.box = SecretBox(settings.settings_key)
        self._settings_seen: tuple | None = None
        self._settings_checked = 0.0
        self.graph_transport = None  # Tests setzen ein nachgestelltes Microsoft ein
        self.graph_sleep = time.sleep
        self._graph: m365.GraphClient | None = None
        self._graph_key: tuple = ()
        self.engine = engine
        self.count_tokens = count_tokens
        self.embedder = embedder  # None: keine KI verbunden, Abschnitte bleiben ohne Vektor
        self._parser = parser  # Tests geben einen eigenen Parser mit; sonst Docling beim ersten Bedarf
        self._docling: DoclingParser | None = None
        self._docling_lock = threading.Lock()  # ein Konverter für beide Spuren, eine Datei zur Zeit
        self._last_schedule = 0.0
        self._last_retry = float("-inf")
        self._active: set[int] = set()  # Aufträge, an denen dieser Prozess gerade arbeitet (zwei Spuren)
        self._claim_lock = threading.Lock()  # Übernehmen und Vermerken in _active gehören zusammen
        self._last_release = time.monotonic()
        self._licensed: bool | None = None
        self._license_checked = 0.0

    # --- Lizenz -----------------------------------------------------------------------------------
    def licensed(self) -> bool:
        """Ohne gültige Lizenz nimmt der Indexer keinen Auftrag an, plant keinen Abgleich und rechnet keine
        Vektoren. Er prüft den Schlüssel selbst (shared/license.py) und verlässt sich nicht auf die App."""
        if self._licensed is not None and time.monotonic() - self._license_checked < LICENSE_CHECK_S:
            return self._licensed
        try:
            with self.engine.connect() as conn:
                key = conn.execute(text(lic.TABLE_SQL)).scalar_one_or_none()
            state = lic.check(key, date.today())
        except Exception as exc:  # Datenbank kurz nicht erreichbar: beim letzten Stand bleiben
            log.warning("Lizenz nicht lesbar", extra={"error_type": type(exc).__name__})
            self._license_checked = time.monotonic()
            self._licensed = bool(self._licensed)
            return self._licensed
        if state.valid != self._licensed:
            if state.valid:
                log.info("Lizenz gültig", extra={"nummer": state.license.number})
            else:
                log.warning("Keine gültige Lizenz, der Indexer wartet", extra={"grund": lic.MESSAGES[state.problem]})
        self._licensed, self._license_checked = state.valid, time.monotonic()
        return self._licensed

    # --- Einstellungen aus der Verwaltung ----------------------------------------------------------
    def refresh_settings(self, force: bool = False) -> bool:
        """Geänderte Embedding-Einstellungen übernehmen, ohne Neustart. True, wenn sich etwas geändert hat."""
        if not force and time.monotonic() - self._settings_checked < self.base_settings.settings_check_seconds:
            return False
        self._settings_checked = time.monotonic()
        with self.engine.connect() as conn:
            rows = [tuple(r) for r in conn.execute(
                text("SELECT key, value, secret FROM settings WHERE key = ANY(:k) ORDER BY key"),
                {"k": sorted(SETTINGS_KEYS)}).all()]
        if rows == self._settings_seen:
            return False
        self._settings_seen = rows
        settings = apply(self.base_settings, decode_rows(rows, self.box, SETTINGS_KEYS))
        changed = [k for k in sorted(EMBED_KEYS) if getattr(settings, k) != getattr(self.settings, k)]
        self.settings = settings
        if not changed or not self.vectors:
            return False
        self.embedder = Embedder(settings) if settings.embed_base_url else None
        log.info("Einstellungen aus der Verwaltung übernommen", extra={"keys": changed, "embedding": bool(self.embedder)})
        self.check_embedding_model()
        return True

    # --- Auftragsliste ------------------------------------------------------------------------------
    def recover(self, worker: int | None = None, job_ids: list[int] | None = None) -> None:
        """Begonnene Aufträge noch einmal versuchen oder als fehlgeschlagen vermerken: nach einem Neustart des
        Dienstes alle, nach dem Ende eines Leseprozesses (worker) nur seine, mit job_ids nur diese."""
        mine = "" if worker is None else " AND worker = :w"
        params: dict = {} if worker is None else {"w": worker}
        if job_ids is not None:
            mine += " AND id = ANY(:ids)"
            params["ids"] = job_ids
        with self.engine.begin() as conn:
            scans = "" if not mine else (" AND source_id IN (SELECT source_id FROM jobs WHERE status = 'running' "
                                         f"AND kind = 'scan'{mine})")
            conn.execute(text("UPDATE index_runs SET status = 'error', error = :e, finished_at = now() "
                              f"WHERE status = 'running'{scans}"), {"e": "Abgleich unterbrochen", **params})
            failed = conn.execute(
                text("UPDATE jobs SET status = 'error', error = :e, finished_at = now() "
                     f"WHERE status = 'running' AND attempts >= :max{mine} RETURNING document_id"),
                {"e": UNFINISHED, "max": self.settings.max_attempts, **params},
            ).all()
            for row in failed:
                if row.document_id is not None:
                    conn.execute(
                        text("UPDATE documents SET status = 'error', error = :e, indexed_at = now(), retry_at = NULL "
                             "WHERE id = :id"),  # woran ein Leseprozess abstürzt, das versucht er nicht von selbst wieder
                        {"e": UNFINISHED, "id": row.document_id},
                    )
            conn.execute(text(f"UPDATE jobs SET status = 'queued' WHERE status = 'running'{mine}"), params)

    def release_orphans(self) -> None:
        """Aufträge dieses Leseprozesses, die als laufend vermerkt sind, an denen er aber nicht mehr arbeitet: Der
        Abschluss ließ sich nicht speichern, etwa weil die Datenbank kurz weg war. Ohne das bliebe ein Abgleich für
        immer „laufend“, und für die Freigabe käme kein neuer mehr zustande."""
        if self.worker is None or time.monotonic() - self._last_release < ORPHAN_CHECK_S:
            return
        self._last_release = time.monotonic()
        with self._claim_lock, self.engine.connect() as conn:  # nicht, während die andere Spur gerade übernimmt
            running = list(conn.execute(text("SELECT id FROM jobs WHERE status = 'running' AND worker = :w"),
                                        {"w": self.worker}).scalars())
            orphans = [job_id for job_id in running if job_id not in self._active]
        if orphans:
            log.warning("Aufträge ohne Abschluss werden wieder aufgenommen", extra={"leser": self.worker, "jobs": orphans})
            self.recover(worker=self.worker, job_ids=orphans)

    def stuck_workers(self) -> list[int]:
        """Leseprozesse, die seit job_timeout_s an einer Datei nicht vorankommen. Wer eine sehr große Datei liest und
        dabei Abschnitte schreibt, vermerkt das laufend (_note_progress) und darf so lange brauchen, wie es dauert."""
        with self.engine.connect() as conn:
            return list(conn.execute(
                text("SELECT DISTINCT worker FROM jobs WHERE status = 'running' AND kind = 'index' AND worker IS NOT NULL "
                     "AND GREATEST(started_at, progress_at) < now() - make_interval(secs => :t)"),
                {"t": self.settings.job_timeout_s}).scalars())

    def _note_progress(self, document_id: int) -> None:
        with self.engine.begin() as conn:
            conn.execute(text("UPDATE jobs SET progress_at = now() WHERE status = 'running' AND kind = 'index' "
                              "AND document_id = :id"), {"id": document_id})

    def claim(self, uploads_only: bool = False) -> Job | None:
        """Den nächsten wartenden Auftrag übernehmen. uploads_only: nur hochgeladene Dateien (eigene Spur).
        Mehrere Prozesse greifen gleichzeitig zu: Jeder Auftrag geht an genau einen (SKIP LOCKED), und an einem
        Dokument arbeitet immer nur einer."""
        if not self.licensed():
            return None
        only = "AND j.kind = 'index' AND j.priority >= :min " if uploads_only else ""
        with self.engine.begin() as conn:
            row = conn.execute(
                text("UPDATE jobs SET status = 'running', attempts = attempts + 1, started_at = now(), worker = :w "
                     f"WHERE id = (SELECT j.id FROM jobs j WHERE j.status = 'queued' {only}"
                     "AND NOT EXISTS (SELECT 1 FROM jobs r WHERE r.status = 'running' AND r.document_id = j.document_id) "
                     "ORDER BY j.priority DESC, j.id LIMIT 1 FOR UPDATE OF j SKIP LOCKED) "
                     "RETURNING id, kind, document_id, source_id, attempts, mass_delete_limit"),
                {"w": self.worker, **({"min": PRIORITY_UPLOAD} if uploads_only else {})},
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
        """Freigaben und Microsoft 365 nach Zeitplan zum Abgleich vormerken."""
        if time.monotonic() - self._last_schedule < 60 or not self.licensed():
            return
        self._last_schedule = time.monotonic()
        for kind, minutes in (("share", self.settings.scan_interval_minutes), ("m365", self.settings.m365_sync_minutes)):
            if minutes > 0:
                self._schedule(kind, minutes)

    def _schedule(self, kind: str, minutes: int) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO jobs (kind, source_id, priority) SELECT 'scan', s.id, :p FROM sources s "
                    "WHERE s.kind = :kind AND s.enabled "
                    "AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.kind = 'scan' AND j.source_id = s.id "
                    "                AND j.status IN ('queued', 'running')) "
                    "AND NOT EXISTS (SELECT 1 FROM index_runs r WHERE r.source_id = s.id "
                    "                AND r.started_at > now() - make_interval(mins => :m))"
                ),
                {"p": PRIORITY_SCAN, "m": minutes, "kind": kind},
            )

    def schedule_retries(self) -> int:
        """Dokumente mit Fehler, deren Wartezeit um ist, erneut zum Lesen vormerken. Sie behalten bis zum Ergebnis
        ihren Fehler in der Übersicht. Liefert die Zahl der vorgemerkten."""
        if (self.settings.error_retry_minutes <= 0 or time.monotonic() - self._last_retry < RETRY_CHECK_S
                or not self.licensed()):
            return 0
        self._last_retry = time.monotonic()
        with self.engine.begin() as conn:
            ids = list(conn.execute(text(
                "UPDATE documents d SET retry_at = NULL, retries = d.retries + 1 FROM sources s "
                "WHERE s.id = d.source_id AND s.enabled AND d.status = 'error' AND d.retry_at <= now() "
                "AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.kind = 'index' AND j.document_id = d.id "
                "                AND j.status IN ('queued', 'running')) RETURNING d.id")).scalars())
            if ids:
                conn.execute(text("INSERT INTO jobs (kind, document_id, priority) "
                                  "SELECT 'index', d, :p FROM unnest(CAST(:ids AS bigint[])) AS d"),
                             {"ids": ids, "p": PRIORITY_RETRY})
        if ids:
            log.info("Dokumente mit Fehler erneut vorgemerkt", extra={"anzahl": len(ids)})
        return len(ids)

    def run_one(self, uploads_only: bool = False) -> bool:
        """Einen Auftrag abarbeiten. Liefert False, wenn keiner wartet."""
        self.release_orphans()
        with self._claim_lock:
            job = self.claim(uploads_only)
            if job is None:
                return False
            self._active.add(job.id)
        try:
            self._run(job, uploads_only)
        finally:
            self._active.discard(job.id)
        return True

    def _run(self, job: Job, uploads_only: bool) -> None:
        started = time.monotonic()
        try:
            if job.kind == "index":
                result = self.index_document(job.document_id)
            else:
                result = self.scan_source(job.source_id, job.mass_delete_limit)
            self.finish(job)
            log.info("Auftrag erledigt", extra={"job": job.id, "kind": job.kind, "document_id": job.document_id,
                                               "source_id": job.source_id, "sekunden": round(time.monotonic() - started, 1),
                                               **({"spur": "uploads"} if uploads_only else {}),
                                               **({"leser": self.worker} if self.worker else {}), **result})
        except Exception as exc:  # ein Auftrag darf den Dienst nicht beenden
            log.error("Auftrag fehlgeschlagen", extra={"job": job.id, "kind": job.kind}, exc_info=exc)
            self.finish(job, f"{type(exc).__name__}: {exc}"[:2000])

    # --- Ein Dokument -------------------------------------------------------------------------------
    def _file_path(self, kind: str, root: str, path: str) -> Path:
        base = Path(self.settings.upload_dir) if kind == "upload" else Path(self.settings.shares_dir) / root
        target = (base / path).resolve()
        if not target.is_relative_to(base.resolve()):
            raise ValueError("Pfad führt aus der Quelle heraus")
        return target

    def _scratch(self, stack: ExitStack, prefix: str, document_id: int, size: int):
        """Ordner der Zwischenablage für eine Datei dieser Größe; mit dem Verlassen von stack wird er gelöscht.
        Liefert den Ordner und eine Funktion, die nach jedem geschriebenen Stück mit dessen Länge aufzurufen ist.

        Eine Grenze für die Größe gibt es nicht. Geprüft wird der freie Platz: vor dem Holen gegen die Größe, die
        der Server nennt, und währenddessen laufend, denn die Datei kann wachsen und andere Leseprozesse holen
        gleichzeitig. So füllt eine sehr große Datei die Platte nicht (B-61). Der Fortschritt wird vermerkt: Wer
        lange an einer großen Datei holt, gilt nicht als hängend; wer nicht mehr vorankommt, schon."""
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix=f"{prefix}{self.worker or 0}-")))
        reserve = self.settings.temp_reserve_mb << 20

        def need(extra: int) -> None:
            free = shutil.disk_usage(folder).free
            if free - extra < reserve:
                raise NoSpace(f"In der Zwischenablage fehlt Platz: Die Datei hat {_size(max(size, extra))}, frei sind "
                              f"{_size(free)} (davon bleiben {_size(reserve)} frei).")

        need(size)
        state = {"bytes": 0, "noted": time.monotonic()}

        def written(count: int) -> None:
            state["bytes"] += count
            if state["bytes"] < SPACE_CHECK_BYTES:
                return
            state["bytes"] = 0
            need(0)
            if time.monotonic() - state["noted"] >= PROGRESS_EVERY_S:
                state["noted"] = time.monotonic()
                self._note_progress(document_id)

        return folder, written

    def _fetch_m365(self, stack: ExitStack, path: str, filename: str, document_id: int = 0, size: int = 0) -> Path:
        """Datei aus Microsoft 365 in die Zwischenablage laden; mit dem Verlassen von stack wird sie gelöscht."""
        drive_id, item_id = path.split("/", 1)
        folder, written = self._scratch(stack, "kc-m365-", document_id, size)
        local = folder / ("datei" + PurePosixPath(filename).suffix.lower())
        self.graph().download(drive_id, item_id, local, written)
        return local

    def _fetch_share(self, stack: ExitStack, doc, document_id: int = 0) -> tuple[Path, Seen]:
        """Datei einer Freigabe bereitstellen und dabei die Prüfsumme rechnen. Über SMB wird sie dafür einmal in
        die Zwischenablage geholt (mit dem Verlassen von stack gelöscht), sonst an ihrem Ort gelesen."""
        if doc.access == "smb":
            target = smb.target_from_stored(doc.smb, self.box)
            stat = smb.stat_file(target, doc.path)
            if stat is None:
                raise FileNotFoundError("Datei auf dem Dateiserver nicht gefunden")
            folder, written = self._scratch(stack, "kc-smb-", document_id, stat[0])
            local = folder / ("datei" + Path(doc.path).suffix.lower())
            digest = hashlib.sha256()
            with smb.open_read(target, doc.path) as source, local.open("wb") as copy:
                while block := source.read(1 << 20):
                    digest.update(block)
                    copy.write(block)
                    written(len(block))
            return local, Seen(digest.hexdigest(), *stat)
        local = self._file_path(doc.kind, doc.root, doc.path)
        if not local.is_file():
            raise FileNotFoundError("Datei am Speicherort nicht gefunden")
        stat = local.stat()
        mtime = datetime.fromtimestamp(stat.st_mtime, UTC).replace(microsecond=0)
        return local, Seen(sha256_file(local), stat.st_size, mtime)

    def parse(self, path: Path):
        if self._parser is not None:
            return self._parser(path)
        if path.suffix.lower() in PLAIN_TEXT_EXTS:
            return blocks_from_lines(read_text_lines(path))  # Zeile für Zeile, erst beim Zerteilen und Speichern
        with self._docling_lock:
            if self._docling is None:
                s = self.settings
                self._docling = DoclingParser(
                    s.docling_artifacts_path, s.indexer_threads, s.parse_timeout_s, s.ocr_enabled,
                    tuple(lang.strip() for lang in s.ocr_langs.split(",") if lang.strip()), s.ocr_jobs,
                )
            return self._docling.parse(path)

    def _store(self, conn: Connection, document_id: int, chunks: Iterable[Chunk], seen: Seen | None = None,
               error: str | None = None, unreachable: bool = False) -> int | None:
        """Alte Abschnitte löschen, neue schreiben. Die Spalte für den Vektor bleibt leer (backfill_embeddings).
        Liefert die Zahl der Abschnitte; None, wenn es das Dokument nicht mehr gibt (ein Abgleich hat es inzwischen
        entfernt). error: Das Lesen ist gescheitert, das Dokument bleibt ohne Abschnitte.

        chunks darf ein Erzeuger sein: Eine Datei mit hunderten Megabyte Text wird gelesen, zerteilt und geschrieben,
        ohne je ganz im Speicher zu liegen. Sichtbar wird sie erst mit dem Abschluss, als Ganzes."""
        depth = conn.execute(text("SELECT depth FROM documents WHERE id = :id FOR UPDATE"), {"id": document_id}).scalar()
        if depth is None:
            return None
        conn.execute(text("DELETE FROM chunks WHERE document_id = :id"), {"id": document_id})
        if depth == TITLE:  # während des Lesens auf „nur Titel“ gestuft: nichts ablegen, der Abgleich hat es vermerkt
            return None
        stored, noted = 0, time.monotonic()
        for batch in batched(chunks, STORE_BATCH):
            conn.execute(
                text("INSERT INTO chunks (document_id, ord, heading_path, page, text, token_count, vec) "
                     "VALUES (:document_id, :ord, :heading_path, :page, :text, :token_count, :vec)"),
                # NUL-Zeichen (Dateien mit Binärresten) nimmt die Datenbank nicht an; der übrige Text bleibt findbar
                [{"document_id": document_id, "ord": c.ord, "page": c.page, "text": c.text.replace("\x00", ""),
                  "heading_path": c.heading_path.replace("\x00", "") if c.heading_path else c.heading_path,
                  "token_count": c.token_count, "vec": depth == AI} for c in batch],  # Vektoren nur für die Stufe „ki“
            )
            stored += len(batch)
            if time.monotonic() - noted >= PROGRESS_NOTE_S:
                self._note_progress(document_id)
                noted = time.monotonic()
        if error is not None:
            self._mark(conn, document_id, "error", error, seen, unreachable)
        elif stored:
            self._mark(conn, document_id, "ok", None, seen)
        else:
            self._mark(conn, document_id, "skipped", "kein Text gefunden", seen)
        return stored

    @contextmanager
    def _one_reader(self, sha256: str, filename: str):
        """Dieselbe Datei an mehreren Orten liest nur ein Prozess: Die anderen warten hier und übernehmen danach
        ihre Abschnitte (_reuse_twin). Ohne das läsen mehrere Leseprozesse Kopien gleichzeitig, denn gleich große
        Dateien stehen in der Auftragsliste nebeneinander."""
        if not sha256 or not self.settings.reuse_identical_files:
            yield
            return
        key = {"k": f"{sha256}/{filename}"}
        with self.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.execute(text("SELECT pg_advisory_lock(hashtextextended(:k, 0))"), key)
            try:
                yield
            finally:
                try:
                    conn.execute(text("SELECT pg_advisory_unlock(hashtextextended(:k, 0))"), key)
                except Exception:  # Verbindung weg: Die Sperre ist mit ihr gefallen; nicht in den Vorrat zurück
                    conn.invalidate()

    def _mark(self, conn: Connection, document_id: int, status: str, error: str | None, seen: Seen | None,
              unreachable: bool = False) -> None:
        """Ergebnis am Dokument vermerken, in derselben Transaktion wie die Abschnitte. seen: der Stand der Datei,
        zu dem sie gehören; der nächste Abgleich vergleicht damit. Bei einem Fehler steht danach fest, wann der
        Indexer es von selbst wieder versucht (schedule_retries): nach error_retry_minutes, dann jeweils doppelt so
        spät, höchstens täglich. unreachable: Die Datei ließ sich gar nicht erst holen (Dateiserver, Microsoft 365);
        das wird ohne Grenze wiederholt, ein Fehler am Inhalt höchstens error_retry_max-mal."""
        conn.execute(
            text("UPDATE documents SET status = :s, error = :e, indexed_at = now(), sha256 = COALESCE(:sha, sha256), "
                 "size_bytes = COALESCE(:size, size_bytes), mtime = COALESCE(CAST(:mtime AS timestamptz), mtime), "
                 "retries = CASE WHEN :s = 'error' THEN retries ELSE 0 END, "
                 "retry_at = CASE WHEN :s = 'error' AND :base > 0 AND (:unreachable OR retries < :max) "
                 "THEN now() + make_interval(mins => LEAST(:base * CAST(power(2, LEAST(retries, 12)) AS int), :cap)) END "
                 "WHERE id = :id"),
            {"s": status, "e": error, "id": document_id, "sha": seen.sha256 if seen else None,
             "size": seen.size_bytes if seen else None, "mtime": seen.mtime if seen else None,
             "base": self.settings.error_retry_minutes, "max": self.settings.error_retry_max,
             "unreachable": unreachable, "cap": RETRY_MAX_MINUTES},
        )

    def _reuse_twin(self, conn: Connection, document_id: int, sha256: str, filename: str,
                    seen: Seen | None = None) -> int:
        """Liegt dieselbe Datei schon fertig im Index (gleiche Prüfsumme, gleicher Name), deren Abschnitte
        übernehmen. Liefert die Zahl der Abschnitte; 0 heißt: selbst lesen. Rechte hängen an der Quelle
        und am Dokument und werden nicht mitkopiert. Die Vektoren kommen vorläufig mit (embed_v bleibt 0): Sie
        gehören zum anderen Ordner, der Indexer rechnet sie für diesen Ort nach."""
        if not self.settings.reuse_identical_files:
            return 0
        twin = conn.execute(
            text("SELECT d.id FROM documents d WHERE d.sha256 = :sha AND d.filename = :name AND d.status = 'ok' "
                 "AND d.id <> :id AND EXISTS (SELECT 1 FROM chunks c WHERE c.document_id = d.id) ORDER BY d.id LIMIT 1"),
            {"sha": sha256, "name": filename, "id": document_id},
        ).scalar_one_or_none()
        if twin is None:
            return 0
        depth = conn.execute(text("SELECT depth FROM documents WHERE id = :id FOR UPDATE"), {"id": document_id}).scalar()
        if depth is None or depth == TITLE:
            return 0  # inzwischen gelöscht oder auf „nur Titel“ gestuft
        conn.execute(text("DELETE FROM chunks WHERE document_id = :id"), {"id": document_id})
        copied = conn.execute(  # Vektoren nur für die Stufe „ki“
            text("INSERT INTO chunks (document_id, ord, heading_path, page, text, token_count, embedding, vec) "
                 "SELECT :id, ord, heading_path, page, text, token_count, CASE WHEN :ki THEN embedding END, :ki "
                 "FROM chunks WHERE document_id = :twin ORDER BY ord"),
            {"id": document_id, "twin": twin, "ki": depth == AI},
        ).rowcount
        self._mark(conn, document_id, "ok", None, seen)
        return copied

    def index_document(self, document_id: int) -> dict:
        """Fehler an der Datei bleiben auf das Dokument begrenzt und stehen danach in documents.error."""
        with self.engine.connect() as conn:
            doc = conn.execute(
                text("SELECT d.path, d.filename, d.sha256, d.status, d.depth, d.size_bytes, "
                     "s.kind, s.root, s.enabled, s.access, s.smb "
                     "FROM documents d JOIN sources s ON s.id = d.source_id WHERE d.id = :id"),
                {"id": document_id},
            ).one_or_none()
        if doc is None:  # inzwischen gelöscht
            return {"status": "entfällt", "chunks": 0}
        if not doc.enabled:
            return {"status": "quelle aus", "chunks": 0}
        if doc.depth == TITLE:  # nach dem Vormerken auf „nur Titel“ gestuft
            return {"status": "nur titel", "chunks": 0}
        seen: Seen | None = None
        fetched = False  # bis dahin liegt ein Fehler am Weg zur Datei, nicht an ihrem Inhalt
        try:
            with ExitStack() as stack:
                local = None
                if doc.kind == "share":
                    # Die Prüfsumme rechnet erst dieser Auftrag, beim einzigen Lesen der Datei, nicht der Abgleich.
                    local, seen = self._fetch_share(stack, doc, document_id)
                    if seen.sha256 == doc.sha256 and doc.status in ("ok", "skipped"):
                        with self.engine.begin() as conn:  # nur das Änderungsdatum war neu
                            self._mark(conn, document_id, doc.status,
                                       "kein Text gefunden" if doc.status == "skipped" else None, seen)
                        return {"status": "unverändert", "chunks": 0}
                elif doc.kind != "m365":  # Microsoft 365 wird unten geladen; gelöschte Dateien meldet der Abgleich
                    local = self._file_path(doc.kind, doc.root, doc.path)
                    if not local.is_file():
                        raise FileNotFoundError("Datei am Speicherort nicht gefunden")
                fetched = doc.kind != "m365"
                sha256 = seen.sha256 if seen else doc.sha256
                stack.enter_context(self._one_reader(sha256, doc.filename))
                with self.engine.begin() as conn:
                    copied = self._reuse_twin(conn, document_id, sha256, doc.filename, seen)
                if copied:
                    return {"status": "ok", "chunks": copied, "uebernommen": True}
                if doc.kind == "m365":
                    local = self._fetch_m365(stack, doc.path, doc.filename, document_id, doc.size_bytes or 0)
                    fetched = True
                blocks = self.parse(local)
                s = self.settings
                chunks = iter_chunks(blocks, self.count_tokens, s.chunk_max_tokens, s.chunk_min_tokens,
                                     s.chunk_overlap_tokens)
                # Ohne Vektoren speichern: Das Dokument ist sofort über den Volltext zu finden, und das Lesen der
                # nächsten Datei wartet nicht auf den Embedding-Dienst. Die Vektoren rechnet der Leitprozess.
                with self.engine.begin() as conn:
                    stored = self._store(conn, document_id, chunks, seen)
            if stored is None:
                return {"status": "entfällt", "chunks": 0}
            return {"status": "ok" if stored else "skipped", "chunks": stored}
        except Exception as exc:
            log.error("Dokument fehlgeschlagen", extra={"document_id": document_id, "error_type": type(exc).__name__},
                      exc_info=exc)
            with self.engine.begin() as conn:
                # seen: Der Abgleich merkt eine Datei mit Fehler erst wieder vor, wenn sie sich ändert; bis dahin
                # versucht der Indexer sie in wachsenden Abständen von selbst (siehe _mark).
                self._store(conn, document_id, [], seen, error=f"{type(exc).__name__}: {exc}"[:2000],
                            unreachable=not fetched)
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

    def _chunks_to_embed(self, limit: int) -> list:
        """Die nächsten Abschnitte, die einen Vektor brauchen: zuerst die gerade hochgeladener Dokumente, dann die
        übrigen ohne Vektor. Zuletzt die, deren Vektor zu einem älteren Eingabetext oder einem anderen Ort gehört –
        sie bleiben bis dahin mit dem alten Vektor findbar.

        Abschnitte ohne Vektor kommen stufenweise dran: erst die ersten VECTOR_TIER Abschnitte jedes Dokuments in
        der Reihenfolge, in der sie gelesen wurden, dann die nächsten VECTOR_TIER und so weiter. Wenige sehr große
        Dateien (Exporte, Protokolle, lange Tabellen) stellen oft den größten Teil der Abschnitte; ohne die Stufen
        warteten alle später gelesenen Dokumente stundenlang hinter ihnen."""
        sql = (f"SELECT c.id, c.heading_path, c.text, d.filename, {LOCATION_SQL} AS location "
               "FROM chunks c JOIN documents d ON d.id = c.document_id JOIN sources s ON s.id = d.source_id "
               "LEFT JOIN folders f ON f.id = d.folder_id WHERE {which} AND d.status = 'ok' {only}"
               "ORDER BY {tier}c.id LIMIT :n")
        uploads = (f"AND c.document_id IN (SELECT j.document_id FROM jobs j WHERE j.status = 'done' "
                   f"AND j.priority >= {PRIORITY_UPLOAD} AND j.finished_at > now() - interval '6 hours') ")
        missing = "c.embedding IS NULL AND c.vec"  # wörtlich wie im Index chunks_no_embedding_idx (Migration 0076)
        stale = f"c.embedding IS NOT NULL AND c.embed_v < {EMBED_INPUT_VERSION}"  # wörtlich wie im Index (0072)
        tier = f"c.ord / {VECTOR_TIER}, "  # wörtlich wie im Index chunks_no_embedding_idx
        with self.engine.connect() as conn:
            return (conn.execute(text(sql.format(which=missing, only=uploads, tier=tier)), {"n": limit}).all()
                    or conn.execute(text(sql.format(which=missing, only="", tier=tier)), {"n": limit}).all()
                    or conn.execute(text(sql.format(which=stale, only="", tier="")), {"n": limit}).all())

    def backfill_embeddings(self, limit: int = 32) -> int:
        """Für Abschnitte ohne Vektor oder mit veraltetem Vektor einen rechnen. Liefert die Zahl; 0 heißt: nichts
        zu tun."""
        embedder = self.embedder  # der Faden der Aufträge kann ihn austauschen (refresh_settings)
        if embedder is None or not self.licensed():
            return 0
        rows = self._chunks_to_embed(limit)
        if not rows:
            return 0
        vectors = embedder.embed([passage_input(r.location, r.filename, r.heading_path, r.text) for r in rows])
        with self.engine.begin() as conn:
            conn.execute(
                text(f"UPDATE chunks SET embedding = CAST(:v AS vector), embed_v = {EMBED_INPUT_VERSION} "
                     f"WHERE id = :id AND (embedding IS NULL OR embed_v < {EMBED_INPUT_VERSION})"),
                [{"v": vector_literal(v), "id": r.id} for r, v in zip(rows, vectors, strict=True)],
            )
        return len(rows)

    # --- Eine Freigabe ------------------------------------------------------------------------------
    def _step_notes(self, run_id: int):
        """Vermerkt für die Übersicht, woran ein laufender Abgleich arbeitet und wie weit er ist: sofort bei einem
        neuen Schritt, sonst höchstens alle STEP_NOTE_S Sekunden."""
        last = {"step": None, "at": 0.0}

        def note(step: str, done: int | None = None, total: int | None = None) -> None:
            now = time.monotonic()
            if step == last["step"] and now - last["at"] < STEP_NOTE_S:
                return
            last.update(step=step, at=now)
            with self.engine.begin() as conn:
                conn.execute(text("UPDATE index_runs SET step = :s, step_done = :d, step_total = :t WHERE id = :id"),
                             {"s": step, "d": done, "t": total, "id": run_id})

        return note

    def scan_source(self, source_id: int, mass_delete_limit: int = 0) -> dict:
        """Freigabe mit dem Index abgleichen. mass_delete_limit: So viele fehlende Dateien darf der Abgleich löschen,
        auch wenn die Sperre gegen einen leeren Mount greift (in der Verwaltung bestätigt, „Trotzdem abgleichen“)."""
        with self.engine.begin() as conn:
            source = conn.execute(
                text("SELECT id, kind, root, enabled, access, smb, acl, depth FROM sources "
                     "WHERE id = :id AND kind IN ('share', 'm365')"),
                {"id": source_id}
            ).one_or_none()
            if source is None or not source.enabled:
                return {"status": "entfällt"}
            run_id = conn.execute(
                text("INSERT INTO index_runs (source_id) VALUES (:s) RETURNING id"), {"s": source_id}
            ).scalar_one()
            rules = [Rule(r.kind, r.folder, r.pattern, r.depth) for r in conn.execute(
                text("SELECT kind, folder, pattern, depth FROM source_rules WHERE source_id = :s AND action = 'stufe'"), {"s": source_id})]
        summary = {"files_found": 0, "files_skipped": 0, "files_unchanged": 0, "files_queued": 0, "files_deleted": 0,
                   "files_moved": 0}
        status, error = "error", None
        missing = None  # Zahl der fehlenden Dateien, wenn der Abgleich ihretwegen nichts gelöscht hat
        note = self._step_notes(run_id)
        try:
            if source.kind == "m365":
                summary.update(self.sync_m365(source, Matcher(source.depth, rules)))
                status = "ok"
                return summary
            excluded = frozenset(n.strip() for n in self.settings.scan_exclude_dirs.split(",") if n.strip())
            note("ordner", 0)
            denied: list[str] = []  # Unterordner, die das Konto nicht lesen darf
            if source.access == "smb":
                target = smb.target_from_stored(source.smb, self.box)
                try:
                    files, summary["files_skipped"] = scan_smb(target, excluded, progress=lambda n: note("ordner", n),
                                                               denied=denied)
                except Exception as exc:
                    raise RuntimeError(smb.describe(exc)) from exc
            else:
                root = Path(self.settings.shares_dir) / source.root
                if not root.is_dir():
                    raise RuntimeError("Der Ordner der Freigabe ist nicht erreichbar")
                try:
                    files, summary["files_skipped"] = scan(root, excluded, progress=lambda n: note("ordner", n),
                                                           denied=denied)
                except OSError as exc:
                    raise RuntimeError(f"Ein Ordner der Freigabe ließ sich nicht lesen ({type(exc).__name__}). "
                                       "Es wurde nichts geändert.") from exc
            if denied:
                log.warning("Ordner ohne Leserecht übersprungen",
                            extra={"source_id": source_id, "ordner": len(denied), "beispiele": denied[:3]})
            summary["files_found"] = len(files)
            note("vergleich")
            with self.engine.connect() as conn:
                rows = conn.execute(
                    text("SELECT path, size_bytes, mtime, status FROM documents WHERE source_id = :s"),
                    {"s": source_id},
                ).all()
            # Was unter einem Ordner ohne Leserecht liegt, gilt nicht als gelöscht: Es bleibt, wie es ist, bis der
            # Ordner wieder lesbar ist.
            visible = set(outside([r.path for r in rows], denied))
            # Bei Rechten je Datei sind ihre Rechte aber nicht mehr lesbar: Bis dahin sieht sie niemand (B-44)
            locked = [r.path for r in rows if r.path not in visible]
            known = {r.path: KnownDocument(r.size_bytes, r.mtime, r.status) for r in rows if r.path in visible}
            # Der Abgleich liest keine Datei: Er vergleicht Größe und Änderungsdatum und merkt vor. Die Prüfsumme
            # rechnet der Auftrag, der die Datei ohnehin liest. So stehen die Aufträge nach dem Durchlaufen der
            # Ordner bereit, und jede Datei geht nur einmal über das Netz.
            plan = make_plan(files, known)
            if mass_delete_blocked(len(plan.deleted), len(known)):
                if len(plan.deleted) <= mass_delete_limit:
                    log.warning("Abgleich löscht viele Dateien, in der Verwaltung bestätigt",
                                extra={"source_id": source_id, "fehlend": len(plan.deleted), "bekannt": len(known)})
                else:
                    missing = len(plan.deleted)
            if missing is not None:
                if source.acl == "datei" and source.access == "smb":
                    # angehalten wird das Löschen, nicht das Lesen der Rechte: Was noch da ist, bekommt den Stand
                    # des Servers, sonst gälten die alten Rechte, bis jemand den Abgleich bestätigt (B-44).
                    # Was der Server nicht mehr zeigt, sieht bis dahin niemand: Es bleibt im Index, aber seine
                    # Rechte sind nicht mehr lesbar. Ein Ordner, den der Server dem Lesekonto gar nicht erst
                    # auflistet (zugriffsbasierte Aufzählung), fehlt und gilt nicht als gesperrt (B-58)
                    present = {info.path for info in files}
                    gone = [path for path in known if path not in present]
                    try:
                        self.sync_file_rights(source_id, target, [info.path for info in files],
                                              locked=[*locked, *gone],
                                              progress=lambda n: note("rechte", n, len(files)))
                    except Exception as exc:
                        log.warning("Rechte nicht aufgefrischt", extra={"source_id": source_id,
                                                                        "error_type": type(exc).__name__})
                raise RuntimeError(f"{len(plan.deleted)} von {len(known)} bekannten Dateien fehlen. Ist die Freigabe "
                                   "eingehängt? Es wurde nichts gelöscht.")
            summary["files_unchanged"] = plan.unchanged
            # Stufe jeder Datei aus der Stufe der Quelle und ihren Regeln (shared/depth.py)
            matcher = Matcher(source.depth, rules)
            wanted = {info.path: matcher.depth(info.path) for info in files}
            with self.engine.begin() as conn:
                if plan.deleted:
                    conn.execute(text("DELETE FROM documents WHERE source_id = :s AND path = ANY(:paths)"),
                                 {"s": source_id, "paths": plan.deleted})
                if plan.moved:
                    # Verschoben oder umbenannt: Das Dokument behält Kennung, Abschnitte und Verknüpfungen, nur der
                    # Ort ändert sich. Der Auftrag unten prüft die Vermutung an der Prüfsumme.
                    conn.execute(
                        text("UPDATE documents SET path = :new, filename = :name, ext = :ext "
                             "WHERE source_id = :s AND path = :old"),
                        [{"s": source_id, "old": old, "new": info.path, "name": info.abs_path.name,
                          "ext": info.ext.lstrip(".")} for old, info in plan.moved],
                    )
                    # Ordner und Dateiname stehen im Vektor: neu rechnen, aber nicht neu lesen. Bis dahin gilt der alte.
                    conn.execute(
                        text("UPDATE chunks SET embed_v = 0 WHERE embed_v <> 0 AND document_id IN "
                             "(SELECT id FROM documents WHERE source_id = :s AND path = ANY(:paths))"),
                        {"s": source_id, "paths": [info.path for _, info in plan.moved]})
                if plan.new:  # Prüfsumme leer: noch nicht gelesen. „Nur Titel“ wird nie gelesen.
                    conn.execute(
                        text("INSERT INTO documents (source_id, path, filename, ext, size_bytes, mtime, sha256, status, "
                             "depth) VALUES (:s, :path, :name, :ext, :size, :mtime, '', :status, :depth) "
                             "ON CONFLICT (source_id, path) DO NOTHING"),
                        [{"s": source_id, "path": info.path, "name": info.abs_path.name, "ext": info.ext.lstrip("."),
                          "size": info.size_bytes, "mtime": info.mtime, "depth": wanted[info.path],
                          "status": "titel" if wanted[info.path] == TITLE else "pending"} for info in plan.new],
                    )
            # Bekannte Dokumente, deren Stufe nicht mehr zu Quelle und Regeln passt (in eigenen Transaktionen)
            raised = self._apply_depth(source_id, wanted)
            touched = plan.changed + [info for _, info in plan.moved]
            with self.engine.begin() as conn:
                titles = [info for info in touched if wanted[info.path] == TITLE]
                if titles:  # nur der Stand der Datei; gelesen wird sie nicht
                    conn.execute(text("UPDATE documents SET size_bytes = :size, mtime = :mtime "
                                      "WHERE source_id = :s AND path = :path AND depth = 'titel'"),
                                 [{"s": source_id, "path": info.path, "size": info.size_bytes, "mtime": info.mtime}
                                  for info in titles])
                # Aufträge für neue und geänderte Dateien und für Dokumente, die noch auf das Lesen warten, aber
                # keinen Auftrag mehr haben. Geänderte bleiben bis dahin mit dem alten Stand im Index. Läuft für ein
                # Dokument gerade ein Auftrag (andere Leseprozesse arbeiten während des Abgleichs weiter), kommt
                # trotzdem einer dazu: Er hat womöglich noch den Stand von vorher gelesen. Der neue wartet, bis der
                # laufende fertig ist, und rechnet meist nur die Prüfsumme.
                # Innerhalb einer Stufe die kleinen Dateien zuerst (die Aufträge laufen in der Reihenfolge der Anlage).
                conn.execute(
                    text(f"INSERT INTO jobs (kind, document_id, priority) SELECT 'index', d.id, {INDEX_PRIORITY_SQL} "
                         "FROM documents d "
                         "WHERE d.source_id = :s AND d.depth <> 'titel' "
                         "AND (d.status = 'pending' OR d.path = ANY(:changed)) AND NOT EXISTS "
                         "(SELECT 1 FROM jobs j WHERE j.kind = 'index' AND j.document_id = d.id AND j.status = 'queued') "
                         "ORDER BY d.size_bytes, d.path"),
                    {"s": source_id, "changed": [info.path for info in touched]},
                )
                # Eine geänderte Datei ist ein neuer Anlauf: Die erneuten Versuche nach einem Fehler zählen von vorn.
                conn.execute(text("UPDATE documents SET retries = 0, retry_at = NULL "
                                  "WHERE source_id = :s AND path = ANY(:changed) AND (retries > 0 OR retry_at IS NOT NULL)"),
                             {"s": source_id, "changed": [info.path for info in plan.changed]})
            summary["files_queued"] = raised + sum(1 for info in plan.new + plan.changed if wanted[info.path] != TITLE)
            summary["files_deleted"] = len(plan.deleted)
            summary["files_moved"] = len(plan.moved)
            if source.acl == "datei":
                if source.access != "smb":
                    raise RuntimeError("Rechte je Datei lassen sich nur lesen, wenn die Freigabe direkt über SMB "
                                       "angebunden ist.")
                unreadable = self.sync_file_rights(source_id, target, [info.path for info in files], locked=locked,
                                                   progress=lambda n: note("rechte", n, len(files)))
                if unreadable:
                    log.warning("Rechte nicht lesbar", extra={"source_id": source_id, "dateien": unreadable})
                self._refresh_directory_users()
            status = "ok"
        except Exception as exc:
            error = f"{exc}"[:500]
            raise
        finally:
            with self.engine.begin() as conn:
                conn.execute(
                    text("UPDATE index_runs SET finished_at = now(), status = :status, error = :error, "
                         "files_found = :files_found, files_skipped = :files_skipped, files_unchanged = :files_unchanged, "
                         "files_queued = :files_queued, files_deleted = :files_deleted, files_moved = :files_moved, "
                         "files_missing = :missing, step = NULL, step_done = NULL, step_total = NULL WHERE id = :id"),
                    {**summary, "status": status, "error": error, "missing": missing, "id": run_id},
                )
        return summary


    def _apply_depth(self, source_id: int, wanted: dict[str, str]) -> int:
        """Die Stufe der bekannten Dokumente an Quelle und Regeln angleichen (wanted: Stufe je Pfad). Liefert, wie
        viele bisher nur mit Titel bekannte Dokumente jetzt gelesen werden.

        Herunter auf „nur Titel“ entfernt die Abschnitte, herunter auf „volltext“ die Vektoren. Hinauf von „nur
        Titel“ merkt das Lesen vor, hinauf auf „ki“ rechnet der Leitprozess die Vektoren nach, ohne neu zu lesen.
        Das Dokument wird zuerst geändert und ist damit gesperrt: Ein Leseprozess, der es gerade schreibt, ist
        vorher fertig oder sieht danach die neue Stufe (_store)."""
        with self.engine.connect() as conn:
            rows = conn.execute(text("SELECT id, path, depth FROM documents WHERE source_id = :s"), {"s": source_id}).all()
        moves: dict[tuple[str, str], list[int]] = {}
        for row in rows:
            target = wanted.get(row.path)
            if target is not None and target != row.depth:
                moves.setdefault((row.depth, target), []).append(row.id)
        for (old, new), ids in sorted(moves.items()):
            for part in batched(ids, DEPTH_BATCH):
                with self.engine.begin() as conn:
                    params = {"ids": list(part), "d": new, "ki": new == AI}
                    if new == TITLE:
                        conn.execute(text("UPDATE documents SET depth = 'titel', status = 'titel', sha256 = '', error = NULL, "
                                          "retries = 0, retry_at = NULL WHERE id = ANY(:ids)"), params)
                        conn.execute(text("DELETE FROM jobs WHERE kind = 'index' AND status = 'queued' "
                                          "AND document_id = ANY(:ids)"), params)
                        conn.execute(text("DELETE FROM chunks WHERE document_id = ANY(:ids)"), params)
                    elif old == TITLE:
                        conn.execute(text("UPDATE documents SET depth = :d, status = 'pending' WHERE id = ANY(:ids)"), params)
                    else:
                        conn.execute(text("UPDATE documents SET depth = :d WHERE id = ANY(:ids)"), params)
                        conn.execute(text("UPDATE chunks SET vec = :ki, embedding = CASE WHEN :ki THEN embedding END "
                                          "WHERE document_id = ANY(:ids) AND (vec <> :ki OR (NOT :ki AND embedding IS NOT NULL))"),
                                     params)
            log.info("Stufe geändert", extra={"source_id": source_id, "von": old, "auf": new, "dokumente": len(ids)})
        return sum(len(ids) for (old, _), ids in moves.items() if old == TITLE)

    # --- Rechte je Datei (Freigaben über SMB) -------------------------------------------------------
    def sync_file_rights(self, source_id: int, target: smb.SmbTarget, paths: list[str], progress=None,
                         locked: Iterable[str] = ()) -> int:
        """Je Datei lesen, wer sie auf dem Server lesen darf, und nach document_access schreiben (s:<SID> darf,
        x:<SID> darf nicht). Rechte ändern sich, ohne dass sich die Datei ändert: Deshalb liest jeder Abgleich sie
        für alle Dateien neu; geschrieben wird nur, was sich geändert hat (documents.acl_key). Eine Datei, deren
        Rechte nicht lesbar sind, sieht niemand. Liefert deren Zahl.

        locked: bekannte Dateien in Ordnern, die das Lesekonto nicht mehr lesen darf. Sie bleiben im Index, aber
        ohne Rechte: Wer den Ordner gesperrt hat, hat ihn auch für die Suche gesperrt."""
        with self.engine.connect() as conn:
            known = {r.path: (r.id, r.acl_key) for r in conn.execute(
                text("SELECT id, path, acl_key FROM documents WHERE source_id = :s"), {"s": source_id})}
        unreadable = 0
        changes: list[tuple[int, str, list[str], int]] = []

        def flush() -> None:
            if not changes:
                return
            with self.engine.begin() as conn:
                conn.execute(text("DELETE FROM document_access WHERE document_id = ANY(:ids)"),
                             {"ids": [c[0] for c in changes]})
                rows = [{"d": doc, "p": principal} for doc, _, principals, _ in changes for principal in principals]
                if rows:
                    conn.execute(text("INSERT INTO document_access (document_id, principal) VALUES (:d, :p)"), rows)
                conn.execute(text("UPDATE documents SET acl_key = :k, access_unresolved = :u WHERE id = :d"),
                             [{"d": doc, "k": key, "u": bad} for doc, key, _, bad in changes])
            changes.clear()

        for path in locked:
            if path in known and known[path][1] != "unlesbar":
                changes.append((known[path][0], "unlesbar", [], 1))
            unreadable += path in known
        flush()
        for position, path in enumerate(paths):
            if progress is not None:
                progress(position)
            if path not in known:
                continue
            document_id, old_key = known[path]
            try:
                principals = ntacl.readers(smb.read_security(target, path)).principals()
                bad = 0
            except Exception as exc:
                log.debug("Rechte einer Datei nicht lesbar", extra={"error_type": type(exc).__name__})
                principals, bad = [], 1
                unreadable += 1
            key = "unlesbar" if bad else hashlib.sha1("\n".join(principals).encode(), usedforsecurity=False).hexdigest()
            if key != old_key:
                changes.append((document_id, key, principals, bad))
                if len(changes) >= 500:
                    flush()
        flush()
        return unreadable

    def _refresh_directory_users(self) -> None:
        """Nach dem Lesen der Rechte: Kennungen der Benutzer aus Microsoft 365 auffrischen, falls eingerichtet
        (Gruppen ändern sich ohne Anmeldung). Konten aus dem Active Directory bringen sie bei der Anmeldung mit."""
        try:
            self.graph()
        except RuntimeError:
            return
        try:
            self.refresh_m365_principals(fresh_minutes=60)
        except Exception as exc:
            log.warning("Kennungen der Benutzer nicht aufgefrischt", extra={"error_type": type(exc).__name__})

    # --- Microsoft 365 ------------------------------------------------------------------------------
    def graph(self) -> m365.GraphClient:
        s = self.settings
        tenant = s.m365_tenant_id.lower()
        if not tenant and "login.microsoftonline.com/" in s.oidc_issuer:
            tenant = s.oidc_issuer.split("login.microsoftonline.com/", 1)[1].split("/", 1)[0].lower()
        if not (tenant and s.oidc_client_id and s.oidc_client_secret):
            raise RuntimeError("Microsoft 365 ist nicht eingerichtet (Verwaltung › Anbindungen › Microsoft 365).")
        key = (tenant, s.oidc_client_id, s.oidc_client_secret)
        if self._graph is None or self._graph_key != key:
            if self._graph is not None:
                self._graph.close()
            self._graph = m365.GraphClient(*key, transport=self.graph_transport, sleep=self.graph_sleep)
            self._graph_key = key
        return self._graph

    def sync_m365(self, source, matcher: Matcher | None = None) -> dict:
        """Eine Quelle aus Microsoft 365 abgleichen (SharePoint und Teams oder OneDrive). Liefert die Zahlen für
        index_runs. matcher: Stufe je Datei aus der Stufe der Quelle und ihren Regeln (shared/depth.py); der Pfad
        einer Datei ist dafür „Seite/Bibliothek/Ordner/Datei“ (m365_rule_path)."""
        matcher = matcher or Matcher(AI, [])
        graph = self.graph()
        if source.root == "sharepoint":
            try:  # zum Zuordnen von SharePoint-Benutzern ohne Objekt-ID; ohne Leserecht für Benutzer bleiben sie zu
                logins = m365.login_map(m365.tenant_users(graph))
            except m365.GraphError as exc:
                if exc.status != 403:
                    raise
                log.warning("Benutzer des Mandanten nicht lesbar; SharePoint-Benutzer ohne Objekt-ID bleiben zu")
                logins = {}
            drives = m365.sharepoint_drives(graph, _patterns(self.settings.m365_exclude_sites))
            what = "Bibliotheken"
        elif source.root == "onedrive":
            users = m365.tenant_users(graph)
            logins = m365.login_map(users)
            drives = m365.onedrive_drives(graph, users, _patterns(self.settings.m365_exclude_users))
            what = "OneDrive-Speicher"
        else:
            raise RuntimeError(f"Unbekannte Quelle aus Microsoft 365: {source.root}")
        summary = {"files_found": 0, "files_skipped": 0, "files_unchanged": 0, "files_queued": 0, "files_deleted": 0}
        failures = []
        for drive in drives:
            with self.engine.begin() as conn:
                conn.execute(
                    text("INSERT INTO m365_drives (drive_id, source_id, site_id, name, location, web_url, seen_at) "
                         "VALUES (:d, :s, :site, :n, :l, :w, now()) ON CONFLICT (drive_id) DO UPDATE SET "
                         "source_id = EXCLUDED.source_id, site_id = EXCLUDED.site_id, name = EXCLUDED.name, "
                         "location = EXCLUDED.location, web_url = EXCLUDED.web_url, seen_at = now()"),
                    {"d": drive.drive_id, "s": source.id, "site": drive.site_id, "n": drive.name, "l": drive.location,
                     "w": drive.web_url})
            try:
                self._sync_drive(graph, source.id, drive, summary, logins, matcher)
            except m365.GraphError as exc:
                failures.append(str(exc))
                with self.engine.begin() as conn:
                    # 410: Microsoft kennt den gemerkten Stand nicht mehr. Ohne ihn liest der nächste Abgleich das
                    # Laufwerk ganz; mit ihm scheiterte jeder weitere bis zum nächsten vollen Abgleich.
                    conn.execute(text("UPDATE m365_drives SET last_error = :e, "
                                      "delta_link = CASE WHEN :gone THEN NULL ELSE delta_link END WHERE drive_id = :d"),
                                 {"e": str(exc)[:500], "d": drive.drive_id, "gone": exc.status == 410})
                if exc.status in (401, 403):  # fehlende Rechte gelten für alle Laufwerke: abbrechen
                    raise RuntimeError(str(exc)) from exc
            except Exception as exc:  # z. B. Zeitüberschreitung: Die übrigen Laufwerke werden trotzdem abgeglichen
                log.warning("Laufwerk nicht abgeglichen", extra={"source_id": source.id, "error_type": type(exc).__name__})
                failures.append(f"{drive.name}: {type(exc).__name__}")
                with self.engine.begin() as conn:
                    conn.execute(text("UPDATE m365_drives SET last_error = :e WHERE drive_id = :d"),
                                 {"e": f"{type(exc).__name__}: {exc}"[:500], "d": drive.drive_id})
        # Laufwerke, die es nicht mehr gibt oder die jetzt ausgenommen sind: Dokumente entfernen
        current = [d.drive_id for d in drives]
        with self.engine.begin() as conn:
            gone = conn.execute(text("SELECT drive_id FROM m365_drives WHERE source_id = :s AND NOT drive_id = ANY(:c)"),
                                {"s": source.id, "c": current}).scalars().all()
            for drive_id in gone:
                summary["files_deleted"] += conn.execute(
                    text("DELETE FROM documents WHERE source_id = :s AND starts_with(path, :prefix)"),
                    {"s": source.id, "prefix": drive_id + "/"}).rowcount
                conn.execute(text("DELETE FROM m365_drives WHERE drive_id = :d"), {"d": drive_id})
        summary["files_queued"] += self._level_m365(source.id, matcher)
        self.refresh_m365_principals()
        if failures:
            raise RuntimeError(f"{len(failures)} von {len(drives)} {what} nicht abgeglichen: {failures[0]}")
        return summary

    def _level_m365(self, source_id: int, matcher: Matcher) -> int:
        """Bekannte Dokumente an Stufe und Regeln der Quelle angleichen. Der Abgleich mit Microsoft 365 nennt nur,
        was sich dort geändert hat; eine neue Stufe oder Regel betrifft aber alle Dateien. Ihr Ort steht schon in
        der Datenbank, gefragt wird Microsoft dafür nicht. Liefert, wie viele Dokumente jetzt gelesen werden."""
        with self.engine.connect() as conn:
            plain = matcher.base == AI and not conn.execute(text(
                "SELECT EXISTS (SELECT 1 FROM documents WHERE source_id = :s AND depth <> 'ki')"), {"s": source_id}).scalar_one()
            if plain and not matcher.lifts:  # die Vorgabe: alles „Volltext und KI“, nichts umzustufen
                return 0
            wanted = {r.path: matcher.depth(m365_rule_path(r.location, r.filename)) for r in conn.execute(text(
                "SELECT path, location, filename FROM documents WHERE source_id = :s"), {"s": source_id})}
        raised = self._apply_depth(source_id, wanted)
        if raised:
            with self.engine.begin() as conn:  # bisher nur mit Titel bekannt: jetzt lesen
                conn.execute(
                    text(f"INSERT INTO jobs (kind, document_id, priority) SELECT 'index', d.id, {INDEX_PRIORITY_SQL} "
                         "FROM documents d WHERE d.source_id = :s AND d.depth <> 'titel' AND d.status = 'pending' "
                         "AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.kind = 'index' AND j.document_id = d.id "
                         "AND j.status = 'queued') ORDER BY d.size_bytes, d.path"), {"s": source_id})
        return raised

    def _sync_drive(self, graph: m365.GraphClient, source_id: int, drive: m365.Drive, summary: dict,
                    logins: dict[str, str], matcher: Matcher) -> None:
        s = self.settings
        with self.engine.connect() as conn:
            state = conn.execute(text("SELECT delta_link, full_sync_at FROM m365_drives WHERE drive_id = :d"),
                                 {"d": drive.drive_id}).one()
            due = conn.execute(text("SELECT CAST(:t AS timestamptz) IS NULL OR :t < now() - make_interval(days => :n)"),
                               {"t": state.full_sync_at, "n": s.m365_permission_refresh_days}).scalar_one()
        full = not state.delta_link or bool(due)
        url = f"/drives/{quote(drive.drive_id)}/root/delta" if full else state.delta_link
        max_bytes = max(1, s.m365_max_file_mb) * 1024 * 1024
        seen: set[str] = set()
        delta_link = None
        refresh_all_next_time = False
        for page in graph.pages(url, {"Prefer": m365.DELTA_PREFER}):
            for item in page.get("value", []):
                path = f"{drive.drive_id}/{item['id']}"
                if "deleted" in item:
                    with self.engine.begin() as conn:
                        summary["files_deleted"] += conn.execute(
                            text("DELETE FROM documents WHERE source_id = :s AND path = :p"),
                            {"s": source_id, "p": path}).rowcount
                    continue
                if "folder" in item or "root" in item:
                    # geänderte Freigabe eines Ordners betrifft alles darunter: beim nächsten Mal alle Rechte lesen
                    refresh_all_next_time |= bool(item.get("@microsoft.graph.sharedChanged")) and not full
                    continue
                if "file" not in item:
                    continue
                if not m365.supported(item, max_bytes):
                    summary["files_skipped"] += 1
                    with self.engine.begin() as conn:  # z. B. umbenannt in einen anderen Dateityp oder zu groß
                        summary["files_deleted"] += conn.execute(
                            text("DELETE FROM documents WHERE source_id = :s AND path = :p"),
                            {"s": source_id, "p": path}).rowcount
                    continue
                seen.add(path)
                summary["files_found"] += 1
                queued = self._upsert_m365_item(graph, source_id, drive, item, path, logins, matcher,
                                                force_rights=full or bool(item.get("@microsoft.graph.sharedChanged")))
                summary["files_queued" if queued else "files_unchanged"] += 1
            delta_link = page.get("@odata.deltaLink") or delta_link
        with self.engine.begin() as conn:
            if full:  # was bei einem vollständigen Durchlauf fehlt, gibt es nicht mehr
                stale = conn.execute(
                    text("SELECT path FROM documents WHERE source_id = :s AND starts_with(path, :prefix)"),
                    {"s": source_id, "prefix": drive.drive_id + "/"}).scalars().all()
                missing = [p for p in stale if p not in seen]
                if missing:
                    summary["files_deleted"] += conn.execute(
                        text("DELETE FROM documents WHERE source_id = :s AND path = ANY(:p)"),
                        {"s": source_id, "p": missing}).rowcount
            conn.execute(
                text("UPDATE m365_drives SET delta_link = :link, last_sync_at = now(), last_error = NULL, "
                     "full_sync_at = CASE WHEN :refresh THEN NULL WHEN :full THEN now() ELSE full_sync_at END "
                     "WHERE drive_id = :d"),
                {"link": delta_link, "refresh": refresh_all_next_time, "full": full, "d": drive.drive_id})

    def _upsert_m365_item(self, graph: m365.GraphClient, source_id: int, drive: m365.Drive, item: dict, path: str,
                          logins: dict[str, str], matcher: Matcher, force_rights: bool) -> bool:
        """Dokument anlegen oder nachziehen; liefert True, wenn der Inhalt neu gelesen werden muss.

        Ein neues Dokument bekommt die Stufe aus Quelle und Regeln. Ein bekanntes behält seine hier: Umgestuft wird
        nach dem Abgleich für alle auf einmal (_level_m365), samt Aufräumen der Abschnitte. „Nur Titel“ wird nie
        gelesen; die Prüfsumme bleibt leer, damit ein späteres Hochstufen das Lesen auslöst."""
        marker = m365.content_marker(item)
        name, location = item["name"], m365.item_location(drive, item)
        with self.engine.connect() as conn:
            existing = conn.execute(
                text("SELECT id, sha256, filename, location, depth FROM documents WHERE source_id = :s AND path = :p"),
                {"s": source_id, "p": path}).one_or_none()
        depth = existing.depth if existing is not None else matcher.depth(m365_rule_path(location, name))
        title = depth == TITLE
        changed = not title and (existing is None or existing.sha256 != marker)
        principals, unresolved = None, 0
        if changed or force_rights or title or existing is None:  # „nur Titel“: jede Meldung von Microsoft zählt
            principals = {f"u:{drive.owner}"} if drive.owner else set()  # OneDrive: der Besitzer sieht alles
            for permission in graph.items(f"/drives/{quote(drive.drive_id)}/items/{quote(item['id'])}/permissions"):
                found, missing = m365.map_permission(permission, drive.site_group, logins,
                                                     links_for_everyone=drive.owner is None)
                principals |= found
                unresolved += missing
        values = {"s": source_id, "p": path, "name": name, "ext": PurePosixPath(name).suffix.lower().lstrip("."),
                  "size": int(item.get("size") or 0), "mtime": m365.parse_time(item.get("lastModifiedDateTime")),
                  "sha": "" if title else marker, "loc": location, "url": item.get("webUrl"),
                  "changed": changed, "depth": depth, "status": "titel" if title else "pending"}
        with self.engine.begin() as conn:
            document_id = conn.execute(
                text("INSERT INTO documents (source_id, path, filename, ext, size_bytes, mtime, sha256, status, location, "
                     "web_url, depth) VALUES (:s, :p, :name, :ext, :size, :mtime, :sha, :status, :loc, :url, :depth) "
                     "ON CONFLICT (source_id, path) DO UPDATE SET filename = EXCLUDED.filename, ext = EXCLUDED.ext, "
                     "size_bytes = EXCLUDED.size_bytes, mtime = EXCLUDED.mtime, sha256 = EXCLUDED.sha256, "
                     "location = EXCLUDED.location, web_url = EXCLUDED.web_url, "
                     "status = CASE WHEN :changed THEN 'pending' ELSE documents.status END, "
                     "error = CASE WHEN :changed THEN NULL ELSE documents.error END RETURNING id"),
                values).scalar_one()
            if existing is not None and (existing.filename, existing.location) != (name, values["loc"]):
                # verschoben oder umbenannt: Ordner und Dateiname stehen im Vektor, der Indexer rechnet ihn neu
                conn.execute(text("UPDATE chunks SET embed_v = 0 WHERE embed_v <> 0 AND document_id = :d"),
                             {"d": document_id})
            if principals is not None:
                conn.execute(text("DELETE FROM document_access WHERE document_id = :d"), {"d": document_id})
                if principals:
                    conn.execute(text("INSERT INTO document_access (document_id, principal) VALUES (:d, :p)"),
                                 [{"d": document_id, "p": p} for p in sorted(principals)])
                conn.execute(text("UPDATE documents SET access_unresolved = :u WHERE id = :d"),
                             {"u": unresolved, "d": document_id})
            if changed:
                conn.execute(
                    text(f"INSERT INTO jobs (kind, document_id, priority) SELECT 'index', d.id, {INDEX_PRIORITY_SQL} "
                         "FROM documents d WHERE d.id = :d AND NOT EXISTS "
                         "(SELECT 1 FROM jobs WHERE kind = 'index' AND document_id = :d AND status = 'queued')"),
                    {"d": document_id})
        return changed

    def refresh_m365_principals(self, fresh_minutes: int = 10) -> int:
        """Gruppenmitgliedschaften der Benutzer aus Microsoft 365 auffrischen (sie ändern sich ohne Anmeldung).
        Wer in den letzten fresh_minutes aufgefrischt wurde (Anmeldung, anderer Abgleich), bleibt, wie er ist."""
        graph = self.graph()
        with self.engine.connect() as conn:
            users = conn.execute(text(
                "SELECT id, m365_oid FROM users WHERE m365_oid IS NOT NULL AND active AND (m365_principals_at IS NULL "
                "OR m365_principals_at < now() - make_interval(mins => :m))"), {"m": fresh_minutes}).all()
        updated = 0
        for user in users:
            try:
                me = graph.get(f"/users/{quote(user.m365_oid)}?$select=id,userType,onPremisesSecurityIdentifier")
                member = me.get("userType") != "Guest"
                found = list(graph.items(f"/users/{quote(user.m365_oid)}/transitiveMemberOf/microsoft.graph.group"
                                         "?$select=id,onPremisesSecurityIdentifier&$top=999"))
                groups = {g["id"].lower() for g in found}
                owned = m365.owned_groups(graph, user.m365_oid)
                sids = list(ntacl.account_sids(me.get("onPremisesSecurityIdentifier"),
                                               [g.get("onPremisesSecurityIdentifier") or "" for g in found]))
            except m365.GraphError as exc:
                if exc.status == 404:  # im Mandanten gelöscht: sieht nichts mehr aus Microsoft 365
                    principals, sids = [], []
                else:
                    log.warning("Gruppen eines Benutzers nicht abrufbar", extra={"user_id": user.id, "status": exc.status})
                    continue
            else:
                # Gäste ohne org: Freigaben für die ganze Organisation gelten in Microsoft 365 nicht für sie
                principals = sorted({*(["org"] if member else []), f"u:{user.m365_oid.lower()}",
                                     *(f"g:{g}" for g in groups), *(f"go:{g}" for g in owned)})
            with self.engine.begin() as conn:
                # Windows-Kennungen aus Microsoft 365 nur für Konten ohne Active Directory: Dessen Anmeldung kennt
                # alle Gruppen, Microsoft 365 nur die dorthin abgeglichenen. Ein Verbot für eine Gruppe, die
                # Microsoft 365 nicht kennt, griffe sonst nicht mehr (B-43)
                conn.execute(text(
                    "UPDATE users u SET m365_principals = :p, m365_principals_at = now(), "
                    f"sids = CASE WHEN {ntacl.AD_SIDS_SQL} THEN u.sids ELSE CAST(:s AS text[]) END WHERE u.id = :id"),
                    {"p": principals, "s": sids, "id": user.id})
            updated += 1
        return updated


def m365_rule_path(location: str | None, filename: str) -> str:
    """Pfad einer Datei aus Microsoft 365 für die Regeln: „Seite/Bibliothek/Ordner/Datei“ aus dem Ort, wie ihn die
    Trefferliste zeigt („Seite / Bibliothek / Ordner“)."""
    parts = [part.strip() for part in (location or "").split(" / ")]
    return "/".join([*[part for part in parts if part], filename])


def _patterns(value: str) -> list[str]:
    """Kommagetrennte Ausnahmen, klein geschrieben."""
    return [p.strip().lower() for p in value.split(",") if p.strip()]


def load_token_counter(tokenizer_file: str):
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(tokenizer_file)
    return lambda value: len(tokenizer.encode(value, add_special_tokens=False).ids)


def wait_for_schema(engine: Engine) -> None:
    """Das Schema legt die App beim Start an; bis dahin warten (auch auf den Stand, den dieser Indexer braucht)."""
    while True:
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT worker, progress_at FROM jobs LIMIT 1"))
                conn.execute(text("SELECT key FROM license LIMIT 1"))
                conn.execute(text("SELECT action FROM source_rules LIMIT 1"))  # Migration 0077
            return
        except Exception:
            log.info("Warte auf die Datenbank und das Schema der App")
            time.sleep(5)


def setup_logging(settings: IndexerSettings) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter())
    logging.basicConfig(level=settings.log_level.upper(), handlers=[handler], force=True)
    # httpx protokolliert sonst jede Anfrage an den Embedding-Dienst: eine Zeile je Abschnitt
    logging.getLogger("httpx").setLevel(logging.WARNING)


class Stop:
    """Merkt sich die Bitte, den Prozess zu beenden (docker stop, Strg+C)."""

    def __init__(self):
        self.requested = False
        signal.signal(signal.SIGTERM, self._request)
        signal.signal(signal.SIGINT, self._request)

    def _request(self, signum, frame) -> None:
        self.requested = True

    def wait(self, seconds: float) -> None:
        """Warten, aber das Beenden nicht aufhalten."""
        until = time.monotonic() + seconds
        while not self.requested and time.monotonic() < until:
            time.sleep(min(1.0, seconds))


class NoSpace(OSError):
    """Für eine Datei ist in der Zwischenablage kein Platz."""


def _size(count: int) -> str:
    return f"{count / (1 << 30):.1f} GB".replace(".", ",") if count >= 1 << 30 else f"{max(count, 0) >> 20} MB"


def clear_scratch(worker: int | None = None, folder: str | None = None) -> int:
    """Reste der Zwischenablage löschen: Wird ein Leseprozess mitten im Holen einer Datei beendet (hängt, zu wenig
    Arbeitsspeicher, Neustart), bleibt ihr Ordner liegen. worker: nur die Ordner dieses Leseprozesses, beim Start
    des Leseprozesses; ohne Angabe alle, beim Start des Indexers, bevor ein Leseprozess läuft. Liefert die Zahl."""
    count = 0
    for prefix in SCRATCH:
        for path in Path(folder or tempfile.gettempdir()).glob(f"{prefix}{'*' if worker is None else worker}-*"):
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path, ignore_errors=True)
                count += 1
    if count:
        log.warning("Reste der Zwischenablage gelöscht", extra={"ordner": count, **({"leser": worker} if worker else {})})
    return count


def reader_main(number: int) -> None:
    """Ein Leseprozess: arbeitet Aufträge ab, bis er beendet wird. Der erste hat zusätzlich die Spur für Uploads."""
    settings = IndexerSettings()
    setup_logging(settings)
    stop = Stop()
    clear_scratch(number)
    engine = create_engine(settings.database_url, pool_pre_ping=True, hide_parameters=True)
    indexer = Indexer(settings, engine, load_token_counter(settings.tokenizer_file), worker=number, vectors=False)
    indexer.refresh_settings(force=True)  # in der Verwaltung gespeicherte Einstellungen gelten statt .env

    def upload_lane() -> None:
        """Eigene Spur für hochgeladene Dateien, neben der Schleife unten."""
        while not stop.requested:
            try:
                if not indexer.run_one(uploads_only=True):
                    time.sleep(min(settings.poll_seconds, 1.0))
            except Exception as exc:  # z. B. Datenbank kurz nicht erreichbar
                log.error("Fehler in der Spur für Uploads", exc_info=exc)
                stop.wait(10)

    lane = threading.Thread(target=upload_lane, name="uploads", daemon=True) if number == 1 else None
    if lane:
        lane.start()
    while not stop.requested:
        try:
            indexer.refresh_settings()
            if not indexer.run_one():
                time.sleep(settings.poll_seconds)
        except Exception as exc:  # z. B. Datenbank kurz nicht erreichbar
            log.error("Fehler im Leseprozess", extra={"leser": number}, exc_info=exc)
            stop.wait(10)
    if lane:
        lane.join(timeout=5)  # ein begonnener Upload wird sonst beim nächsten Start noch einmal versucht


def start_reader(number: int):
    """Leseprozess als eigenes Programm starten (spawn: kein Abbild des Leitprozesses mit seinen Fäden)."""
    process = multiprocessing.get_context("spawn").Process(target=reader_main, args=(number,), name=f"leser-{number}")
    process.start()
    return process


class Readers:
    """Aufsicht über die Leseprozesse: starten, beendete neu starten, hängende beenden."""

    def __init__(self, indexer: Indexer, count: int, start=start_reader, clock=time.monotonic):
        self.indexer, self.count, self._start, self._clock = indexer, max(1, count), start, clock
        self.processes: dict[int, object] = {}
        self._started: dict[int, float] = {}
        self._stuck_checked = 0.0

    def start(self) -> None:
        for number in range(1, self.count + 1):
            self._launch(number)

    def _launch(self, number: int) -> None:
        self.processes[number] = self._start(number)
        self._started[number] = self._clock()

    def check(self) -> None:
        if self._clock() - self._stuck_checked >= STUCK_CHECK_S:
            self._stuck_checked = self._clock()
            for number in self.indexer.stuck_workers():
                process = self.processes.get(number)
                if process is not None and process.is_alive():
                    log.error("Leseprozess hängt an einer Datei und wird beendet",
                              extra={"leser": number, "grenze_sekunden": self.indexer.settings.job_timeout_s})
                    process.kill()
                    process.join(10)
        for number, process in list(self.processes.items()):
            if process.is_alive() or self._clock() - self._started[number] < RESTART_PAUSE_S:
                continue
            log.warning("Leseprozess beendet, wird neu gestartet", extra={"leser": number, "exitcode": process.exitcode})
            self.indexer.recover(worker=number)  # seine Aufträge: noch einmal versuchen oder als Fehler vermerken
            self._launch(number)

    def stop(self) -> None:
        for process in self.processes.values():
            if process.is_alive():
                process.terminate()
        for process in self.processes.values():
            process.join(5)
            if process.is_alive():  # mitten in einer Datei: Der Auftrag wird beim nächsten Start wieder aufgenommen
                process.kill()
                process.join(5)


def main() -> None:
    settings = IndexerSettings()
    setup_logging(settings)
    stop = Stop()
    engine = create_engine(settings.database_url, pool_pre_ping=True, hide_parameters=True)
    wait_for_schema(engine)
    embedder = Embedder(settings) if settings.embed_base_url else None
    indexer = Indexer(settings, engine, None, embedder=embedder)  # der Leitprozess liest keine Dateien
    clear_scratch()
    indexer.recover()
    indexer.refresh_settings(force=True)  # in der Verwaltung gespeicherte Einstellungen gelten statt .env
    indexer.check_embedding_model()
    readers = Readers(indexer, settings.indexer_workers)
    log.info("Indexer bereit", extra={"ocr": settings.ocr_enabled, "threads": settings.indexer_threads,
                                      "leseprozesse": readers.count, "abgleich_minuten": settings.scan_interval_minutes,
                                      "embedding": bool(indexer.embedder)})

    def vector_lane() -> None:
        """Vektoren rechnen, neben dem Lesen der Dateien: Beides läuft gleichzeitig statt abwechselnd."""
        done, since = 0, 0.0
        while not stop.requested:
            started = time.monotonic()
            try:
                count = indexer.backfill_embeddings()
            except Exception as exc:  # Embedding-Dienst oder Datenbank nicht erreichbar
                log.warning("Embedding nicht verfügbar, Nachrechnen pausiert", extra={"error_type": type(exc).__name__})
                count = 0
                stop.wait(60)
            if count:
                since = since or started
                done += count
                continue
            if done:
                log.info("Vektoren gerechnet", extra={"abschnitte": done, "sekunden": round(time.monotonic() - since, 1)})
                done, since = 0, 0.0
            time.sleep(settings.poll_seconds)

    threading.Thread(target=vector_lane, name="vektoren", daemon=True).start()
    # Dateien des Schwarzen Bretts in Seitenbilder umwandeln: eigene Spur, unabhängig vom Lesen der Dokumente
    threading.Thread(target=render.lane, args=(engine, settings.upload_dir, stop, settings.poll_seconds),
                     name="brett", daemon=True).start()
    readers.start()
    try:
        while not stop.requested:
            try:
                indexer.refresh_settings()
                indexer.schedule_scans()
                indexer.schedule_retries()
                readers.check()
            except Exception as exc:  # z. B. Datenbank kurz nicht erreichbar
                log.error("Fehler in der Schleife des Indexers", exc_info=exc)
                stop.wait(10)
            time.sleep(settings.poll_seconds)
    finally:
        readers.stop()
    log.info("Indexer beendet")


if __name__ == "__main__":
    main()
