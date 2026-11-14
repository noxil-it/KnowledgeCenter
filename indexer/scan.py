"""Korpus durchlaufen und entscheiden, welche Dateien neu verarbeitet werden müssen."""

import hashlib
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePath, PurePosixPath

SUPPORTED_EXTS = {".pdf", ".docx", ".xlsx", ".pptx", ".txt", ".md", ".html", ".htm"}
# Papierkörbe und Verwaltungsordner von NAS-Systemen und Windows
DEFAULT_EXCLUDED_DIRS = frozenset({"#recycle", "@eaDir", "$RECYCLE.BIN", "System Volume Information"})


@dataclass(frozen=True)
class FileInfo:
    path: str  # relativ zum Korpus, mit "/"
    abs_path: PurePath  # eingehängter Ordner: Pfad auf der Platte; SMB: der relative Pfad
    size_bytes: int
    mtime: datetime

    @property
    def ext(self) -> str:
        return self.abs_path.suffix.lower()


@dataclass(frozen=True)
class KnownDocument:
    size_bytes: int
    mtime: datetime
    sha256: str
    status: str


@dataclass
class Plan:
    to_index: list[tuple[FileInfo, str]] = field(default_factory=list)  # (Datei, sha256)
    touched: list[tuple[FileInfo, str]] = field(default_factory=list)  # Inhalt gleich, nur Metadaten neu
    unchanged: int = 0
    deleted: list[str] = field(default_factory=list)


def _is_ignored(name: str) -> bool:
    # versteckte Dateien und Office-Sperrdateien
    return name.startswith(".") or name.startswith("~$")


def in_scope(path: str, only: tuple[str, ...]) -> bool:
    """Liegt der relative Pfad in einem der Teilbereiche? Ohne Teilbereiche gilt der ganze Korpus."""
    return not only or any(path == prefix or path.startswith(prefix + "/") for prefix in only)


def scan(
    root: Path, excluded_dirs: frozenset[str] = DEFAULT_EXCLUDED_DIRS, only: tuple[str, ...] = ()
) -> tuple[list[FileInfo], int]:
    """Alle unterstützten Dateien unter root und die Anzahl der übersprungenen.

    only: relative Ordner, auf die der Lauf beschränkt wird (z. B. ("NOXIL", "IT/Handbücher")).
    """
    files: list[FileInfo] = []
    skipped = 0
    starts = [root / prefix for prefix in only] if only else [root]
    for dirpath, dirnames, filenames in (step for start in starts for step in os.walk(start)):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d not in excluded_dirs)
        for name in sorted(filenames):
            abs_path = Path(dirpath) / name
            if _is_ignored(name) or abs_path.suffix.lower() not in SUPPORTED_EXTS or not abs_path.is_file():
                skipped += 1
                continue
            stat = abs_path.stat()
            files.append(
                FileInfo(
                    path=abs_path.relative_to(root).as_posix(),
                    abs_path=abs_path,
                    size_bytes=stat.st_size,
                    mtime=datetime.fromtimestamp(stat.st_mtime, UTC).replace(microsecond=0),
                )
            )
    files.sort(key=lambda f: f.path)
    return files, skipped


def scan_smb(target, excluded_dirs: frozenset[str] = DEFAULT_EXCLUDED_DIRS,
             only: tuple[str, ...] = ()) -> tuple[list[FileInfo], int]:
    """Wie scan(), aber direkt über SMB (shared.smb)."""
    from shared import smb

    remote, skipped = smb.walk(target, excluded_dirs, only,
                               accept=lambda name: not _is_ignored(name) and PurePosixPath(name).suffix.lower() in SUPPORTED_EXTS)
    return [FileInfo(f.path, PurePosixPath(f.path), f.size_bytes, f.mtime) for f in remote], skipped


def sha256_stream(handle) -> str:
    digest = hashlib.sha256()
    while chunk := handle.read(1 << 20):
        digest.update(chunk)
    return digest.hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def make_plan(
    files: list[FileInfo],
    known: dict[str, KnownDocument],
    hasher: Callable[[Path], str] = sha256_file,
    retry_errors: bool = False,
    only: tuple[str, ...] = (),
) -> Plan:
    """Größe und Änderungsdatum vergleichen; nur bei Abweichung die SHA-256 berechnen.

    Ist der Lauf auf Teilbereiche beschränkt (only), gelten nur dort fehlende Dateien als gelöscht.
    """
    plan = Plan()
    seen = set()
    for info in files:
        seen.add(info.path)
        doc = known.get(info.path)
        if doc is None:
            plan.to_index.append((info, hasher(info.abs_path)))
            continue
        same_stat = doc.size_bytes == info.size_bytes and doc.mtime == info.mtime
        if same_stat and not (retry_errors and doc.status == "error"):
            plan.unchanged += 1
            continue
        sha256 = doc.sha256 if same_stat else hasher(info.abs_path)
        if sha256 == doc.sha256 and doc.status != "error":
            plan.touched.append((info, sha256))
        else:
            plan.to_index.append((info, sha256))
    plan.deleted = sorted(path for path in set(known) - seen if in_scope(path, only))
    return plan


def mass_delete_blocked(deleted: int, known: int, min_files: int = 20, max_share: float = 0.2) -> bool:
    """Schutz vor einem leeren Mount: Fehlen plötzlich viele bekannte Dateien, wird nichts gelöscht."""
    return deleted > min_files and deleted > known * max_share
