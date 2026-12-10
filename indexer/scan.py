"""Korpus durchlaufen und entscheiden, welche Dateien neu verarbeitet werden müssen."""

import hashlib
import os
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
    status: str


@dataclass
class Plan:
    """Ergebnis des Vergleichs. Gelesen wird beim Abgleich keine Datei: Ob sich der Inhalt wirklich geändert hat,
    stellt erst der Auftrag fest, der die Datei ohnehin liest (Prüfsumme)."""

    new: list[FileInfo] = field(default_factory=list)
    changed: list[FileInfo] = field(default_factory=list)  # Größe oder Änderungsdatum anders als beim letzten Lesen
    moved: list[tuple[str, FileInfo]] = field(default_factory=list)  # (bisheriger Pfad, Datei am neuen Ort)
    unchanged: int = 0
    deleted: list[str] = field(default_factory=list)


def _is_ignored(name: str) -> bool:
    # versteckte Dateien und Office-Sperrdateien
    return name.startswith(".") or name.startswith("~$")


def in_scope(path: str, only: tuple[str, ...]) -> bool:
    """Liegt der relative Pfad in einem der Teilbereiche? Ohne Teilbereiche gilt der ganze Korpus."""
    return not only or any(path == prefix or path.startswith(prefix + "/") for prefix in only)


def scan(
    root: Path, excluded_dirs: frozenset[str] = DEFAULT_EXCLUDED_DIRS, only: tuple[str, ...] = (), progress=None,
    denied: list[str] | None = None,
) -> tuple[list[FileInfo], int]:
    """Alle unterstützten Dateien unter root und die Anzahl der übersprungenen.

    only: relative Ordner, auf die der Lauf beschränkt wird (z. B. ("Einkauf", "IT/Handbücher")).
    progress(n): bekommt nach jedem Ordner die Zahl der bisher gefundenen Dateien.
    denied: Mit einer Liste kommen Unterordner ohne Leserecht hinein, und es geht mit den übrigen weiter. Jeder
    andere Fehler beim Lesen eines Ordners beendet den Durchlauf: Ein Ordner, der gerade nicht antwortet, darf
    nicht wie ein leerer aussehen. Ohne Liste gilt das bisherige Verhalten (Fehler werden übergangen).
    """
    files: list[FileInfo] = []
    skipped = 0
    starts = [root / prefix for prefix in only] if only else [root]

    def unreadable(exc: OSError) -> None:
        if denied is None or isinstance(exc, FileNotFoundError):  # FileNotFoundError: während des Durchlaufs gelöscht
            return
        folder = Path(exc.filename) if exc.filename else root
        if isinstance(exc, PermissionError) and folder != root and folder.is_relative_to(root):
            denied.append(folder.relative_to(root).as_posix())
            return
        raise exc

    for dirpath, dirnames, filenames in (step for start in starts for step in os.walk(start, onerror=unreadable)):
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
        if progress is not None:
            progress(len(files))
    files.sort(key=lambda f: f.path)
    return files, skipped


def scan_smb(target, excluded_dirs: frozenset[str] = DEFAULT_EXCLUDED_DIRS,
             only: tuple[str, ...] = (), progress=None, denied: list[str] | None = None) -> tuple[list[FileInfo], int]:
    """Wie scan(), aber direkt über SMB (shared.smb)."""
    from shared import smb

    remote, skipped = smb.walk(target, excluded_dirs, only, progress=progress, denied=denied,
                               accept=lambda name: not _is_ignored(name) and PurePosixPath(name).suffix.lower() in SUPPORTED_EXTS)
    return [FileInfo(f.path, PurePosixPath(f.path), f.size_bytes, f.mtime) for f in remote], skipped


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def outside(paths, folders: list[str]) -> list[str]:
    """Die Pfade, die in keinem der Ordner liegen."""
    prefixes = tuple(folder + "/" for folder in folders)
    return [path for path in paths if not path.startswith(prefixes)] if prefixes else list(paths)


def make_plan(files: list[FileInfo], known: dict[str, KnownDocument], retry_errors: bool = False,
              only: tuple[str, ...] = ()) -> Plan:
    """Größe und Änderungsdatum mit dem Stand beim letzten Lesen vergleichen.

    Ist der Lauf auf Teilbereiche beschränkt (only), gelten nur dort fehlende Dateien als gelöscht.
    """
    plan = Plan()
    seen = set()
    for info in files:
        seen.add(info.path)
        doc = known.get(info.path)
        if doc is None:
            plan.new.append(info)
        elif doc.size_bytes == info.size_bytes and doc.mtime == info.mtime \
                and not (retry_errors and doc.status == "error"):
            plan.unchanged += 1
        else:
            plan.changed.append(info)
    gone = {path: known[path] for path in set(known) - seen if in_scope(path, only)}
    plan.moved = match_moves(plan.new, gone)
    arrived = {info.path for _, info in plan.moved}
    plan.new = [info for info in plan.new if info.path not in arrived]
    plan.deleted = sorted(set(gone) - {old for old, _ in plan.moved})
    return plan


def _closeness(old: str, new: str) -> tuple[int, int]:
    """Wie viele Ordner zwei Pfade am Ende und am Anfang gemeinsam haben."""
    a, b = PurePosixPath(old).parts[:-1], PurePosixPath(new).parts[:-1]

    def common(left, right) -> int:
        count = 0
        for x, y in zip(left, right, strict=False):
            if x != y:
                break
            count += 1
        return count

    return common(reversed(a), reversed(b)), common(a, b)


def match_moves(new: list[FileInfo], gone: dict[str, KnownDocument]) -> list[tuple[str, FileInfo]]:
    """Verschobene und umbenannte Dateien erkennen: Ein bekanntes Dokument fehlt, und an anderer Stelle liegt eine
    neue Datei mit gleicher Größe und gleichem Änderungsdatum. Bei gleichem Namen gilt sie als verschoben (bei
    mehreren Möglichkeiten die mit dem ähnlichsten Pfad), bei anderem Namen nur, wenn die Zuordnung eindeutig ist.

    Das ist eine Vermutung, die nichts kaputt machen kann: Der Auftrag rechnet die Prüfsumme der Datei am neuen Ort
    und liest sie neu, wenn sie nicht zum Stand im Index passt.
    """
    waiting: dict[tuple[int, datetime], list[str]] = {}
    for path in sorted(gone):
        doc = gone[path]
        if doc.status in ("ok", "skipped", "titel") and doc.size_bytes > 0:
            waiting.setdefault((doc.size_bytes, doc.mtime), []).append(path)
    moved: list[tuple[str, FileInfo]] = []
    other_name: dict[tuple[int, datetime], list[FileInfo]] = {}
    for info in new:
        key = (info.size_bytes, info.mtime)
        name = PurePosixPath(info.path).name.lower()
        same_name = [path for path in waiting.get(key, ()) if PurePosixPath(path).name.lower() == name]
        if same_name:
            old = max(same_name, key=lambda path: _closeness(path, info.path))
            waiting[key].remove(old)
            moved.append((old, info))
        elif key in waiting:
            other_name.setdefault(key, []).append(info)
    for key, infos in other_name.items():
        if len(infos) == 1 and len(waiting[key]) == 1:  # umbenannt
            moved.append((waiting[key].pop(), infos[0]))
    return sorted(moved, key=lambda pair: pair[1].path)


def mass_delete_blocked(deleted: int, known: int, min_files: int = 20, max_share: float = 0.2) -> bool:
    """Schutz vor einem leeren Mount: Fehlen plötzlich viele bekannte Dateien, wird nichts gelöscht."""
    return deleted > min_files and deleted > known * max_share
