"""Hochgeladene Dateien auf der Platte: unter UPLOAD_DIR, jede Version in einem eigenen Ordner."""

import hashlib
import unicodedata
import uuid
from pathlib import Path, PurePosixPath

from fastapi import UploadFile


class UploadError(ValueError):
    """Upload abgelehnt; die Meldung ist für die Oberfläche bestimmt."""


def safe_filename(name: str) -> str:
    """Dateiname ohne Ordneranteile und Steuerzeichen. Lehnt leere und versteckte Namen ab."""
    name = unicodedata.normalize("NFC", name or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if ch.isprintable()).strip().strip(".")
    if not name:
        raise UploadError("Die Datei hat keinen gültigen Namen.")
    if len(name) > 180:
        stem, dot, ext = name.rpartition(".")
        name = (stem[: 180 - len(ext) - 1] + dot + ext) if dot else name[:180]
    return name


def extension(filename: str) -> str:
    return PurePosixPath(filename).suffix.lower().lstrip(".")


def resolve(base: Path, key: str) -> Path:
    """Pfad zu einem Speicherort; lehnt alles ab, was aus dem Basisordner herausführt."""
    target = (base / key).resolve()
    if not target.is_relative_to(base.resolve()):
        raise UploadError("Ungültiger Speicherort.")
    return target


async def save_upload(upload: UploadFile, base: Path, max_bytes: int, allowed_exts: frozenset[str]) -> tuple[str, str, int, str]:
    """Schreibt die Datei unter einen neuen Speicherort. Liefert (Speicherort, Dateiname, Größe, SHA-256)."""
    filename = safe_filename(upload.filename or "")
    if extension(filename) not in allowed_exts:
        raise UploadError(f"„{filename}“: Dieser Dateityp ist nicht zugelassen ({', '.join(sorted(allowed_exts))}).")
    token = uuid.uuid4().hex
    key = f"{token[:2]}/{token}/{filename}"
    target = resolve(base, key)
    target.parent.mkdir(parents=True, exist_ok=True)
    digest, size = hashlib.sha256(), 0
    try:
        with target.open("wb") as handle:
            while chunk := await upload.read(1 << 20):
                size += len(chunk)
                if size > max_bytes:
                    raise UploadError(f"„{filename}“ ist größer als {max_bytes // (1 << 20)} MB.")
                digest.update(chunk)
                handle.write(chunk)
        if size == 0:
            raise UploadError(f"„{filename}“ ist leer.")
    except BaseException:
        remove(base, key)
        raise
    return key, filename, size, digest.hexdigest()


def store_stream(chunks, base: Path, filename: str, max_bytes: int, allowed_exts: frozenset[str]) -> tuple[str, str, int, str]:
    """Wie save_upload, aber aus einer Folge von Datenblöcken (Übernahme aus einer Freigabe); läuft in einem Thread."""
    filename = safe_filename(filename)
    if extension(filename) not in allowed_exts:
        raise UploadError(f"„{filename}“: Dieser Dateityp ist nicht zugelassen ({', '.join(sorted(allowed_exts))}).")
    token = uuid.uuid4().hex
    key = f"{token[:2]}/{token}/{filename}"
    target = resolve(base, key)
    target.parent.mkdir(parents=True, exist_ok=True)
    digest, size = hashlib.sha256(), 0
    try:
        with target.open("wb") as handle:
            for chunk in chunks:
                size += len(chunk)
                if size > max_bytes:
                    raise UploadError(f"„{filename}“ ist größer als {max_bytes // (1 << 20)} MB.")
                digest.update(chunk)
                handle.write(chunk)
        if size == 0:
            raise UploadError(f"„{filename}“ ist leer.")
    except BaseException:
        remove(base, key)
        raise
    return key, filename, size, digest.hexdigest()


def remove(base: Path, key: str) -> None:
    """Datei löschen und leer gewordene Ordner darüber entfernen."""
    try:
        target = resolve(base, key)
    except UploadError:
        return
    target.unlink(missing_ok=True)
    for parent in (target.parent, target.parent.parent):
        if parent == base.resolve() or not parent.is_relative_to(base.resolve()):
            break
        try:
            parent.rmdir()
        except OSError:
            break
