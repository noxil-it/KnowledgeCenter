"""Vertrauen für ausgehende TLS-Verbindungen (HTTPS, LDAPS, SMTP) von App und Indexer.

Zu den bekannten Zertifizierungsstellen (certifi) kommen die eigenen: jede Datei *.pem, *.crt oder *.cer im Ordner
CA_FOLDER (in .env: CA_DIR), als PEM (Base-64) oder DER (binär), auch mehrere Zertifikate in einer Datei.
Gelesen wird einmal je Prozess: Nach einer neuen Datei App und Indexer neu starten.
"""

import logging
import re
import ssl
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

import certifi

log = logging.getLogger(__name__)

CA_FOLDER = Path("/data/ca")
SERVER_CERT = Path("/data/tls/cert.pem")  # nur mit compose.https.yml eingebunden
SUFFIXES = (".pem", ".crt", ".cer")
EXPIRY_NOTICE_DAYS = 30
_PEM_BLOCK = re.compile(rb"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", re.S)


@dataclass(frozen=True)
class CaFile:
    name: str
    pem: str = ""  # leer, wenn die Datei nicht zu lesen ist
    error: str = ""


@dataclass(frozen=True)
class CaCertificate:
    file: str
    subject: str
    not_after: datetime


def _blocks(data: bytes) -> str:
    return "".join(block.decode("ascii") + "\n" for block in _PEM_BLOCK.findall(data))


def read_folder(folder: Path = CA_FOLDER) -> tuple[CaFile, ...]:
    """Die Dateien des Ordners in fester Reihenfolge. Eine Datei, die sich nicht lesen lässt, hält die anderen nicht auf."""
    if not folder.is_dir():
        return ()
    try:
        paths = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in SUFFIXES)
    except OSError as exc:  # der Ordner selbst ist nicht lesbar: melden; die bekannten Stellen gelten weiter
        error = f"Ordner nicht lesbar ({exc.strerror or type(exc).__name__})"
        log.warning("Eigene Zertifizierungsstellen (CA_DIR): %s", error)
        return (CaFile("CA_DIR", error=error),)
    files = []
    for path in paths:
        try:
            data = path.read_bytes()
            pem = _blocks(data) if b"-----BEGIN CERTIFICATE-----" in data else ssl.DER_cert_to_PEM_cert(data)
            ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_verify_locations(cadata=pem)
        except (ValueError, ssl.SSLError):  # ssl.SSLError ist ein OSError, deshalb zuerst
            files.append(CaFile(path.name, error="kein Zertifikat (erwartet: PEM oder DER)"))
        except OSError as exc:
            files.append(CaFile(path.name, error=f"nicht lesbar ({exc.strerror or type(exc).__name__})"))
        else:
            files.append(CaFile(path.name, pem))
            continue
        log.warning("Eigene Zertifizierungsstelle %s: %s", path.name, files[-1].error)
    return tuple(files)


def _own(files: tuple[CaFile, ...]) -> str:
    return "".join(f.pem for f in files)


def _context(files: tuple[CaFile, ...]) -> ssl.SSLContext:
    context = ssl.create_default_context(cafile=certifi.where())
    if _own(files):
        context.load_verify_locations(cadata=_own(files))
    return context


def _bundle(files: tuple[CaFile, ...]) -> str | None:
    return _blocks(Path(certifi.where()).read_bytes()) + _own(files) if _own(files) else None


def build_context(folder: Path = CA_FOLDER) -> ssl.SSLContext:
    """Bekannte Zertifizierungsstellen und die eigenen aus dem Ordner."""
    return _context(read_folder(folder))


def bundle(folder: Path = CA_FOLDER) -> str | None:
    """Bekannte und eigene Stellen als ein PEM-Text, für Bibliotheken ohne eigenen Kontext (ldap3).
    None, wenn es keine eigenen gibt: Dann bleibt es beim Vorrat des Systems."""
    return _bundle(read_folder(folder))


def describe(files: tuple[CaFile, ...]) -> list[CaCertificate]:
    """Name und Ablauf jedes geladenen Zertifikats."""
    from cryptography import x509
    from cryptography.x509.oid import NameOID

    found = []
    for file in files:
        for cert in x509.load_pem_x509_certificates(file.pem.encode()) if file.pem else ():
            names = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
            subject = str(names[0].value) if names else cert.subject.rfc4514_string()
            found.append(CaCertificate(file.name, subject, cert.not_valid_after_utc))
    return found


def _validity(subject: str, not_after: datetime, now: datetime) -> tuple[str, str]:
    if not_after <= now:
        return "fehler", f"{subject}: abgelaufen am {not_after:%d.%m.%Y}"
    if (not_after - now).days < EXPIRY_NOTICE_DAYS:
        return "hinweis", f"{subject}: läuft am {not_after:%d.%m.%Y} ab"
    return "ok", f"{subject} (gültig bis {not_after:%d.%m.%Y})"


def _worst(states: list[str]) -> str:
    return next((s for s in ("fehler", "hinweis") if s in states), "ok")


def summary(files: tuple[CaFile, ...], now: datetime | None = None) -> tuple[str, str] | None:
    """(Zustand, Text) für die Übersicht der Verwaltung: ok, hinweis oder fehler. None ohne eigene Dateien."""
    if not files:
        return None
    now = now or datetime.now(UTC)
    found = [("fehler", f"{file.name}: {file.error}") for file in files if file.error]
    found += [_validity(cert.subject, cert.not_after, now) for cert in describe(files)]
    return _worst([state for state, _ in found]), "; ".join(text for _, text in found)


def server_summary(path: Path | None = None, now: datetime | None = None) -> tuple[str, str] | None:
    """(Zustand, Text) zum Zertifikat, das der Proxy vorzeigt (compose.https.yml). None ohne Datei."""
    from cryptography import x509
    from cryptography.x509.oid import NameOID

    path = path or SERVER_CERT
    if not path.is_file():
        return None
    try:
        cert = x509.load_pem_x509_certificates(path.read_bytes())[0]
    except (OSError, ValueError, IndexError):
        return "fehler", f"{path.name}: kein Zertifikat im PEM-Format"
    try:
        names = [str(n.value) for n in cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value]
    except x509.ExtensionNotFound:
        names = [str(a.value) for a in cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)]
    subject = ", ".join(names[:3]) + (" …" if len(names) > 3 else "") or cert.subject.rfc4514_string()
    return _validity(subject, cert.not_valid_after_utc, now or datetime.now(UTC))


@lru_cache(maxsize=1)
def loaded() -> tuple[CaFile, ...]:
    """Was dieser Prozess beim ersten Zugriff geladen hat."""
    return read_folder()


@lru_cache(maxsize=1)
def context() -> ssl.SSLContext:
    """Der Kontext für alle ausgehenden Verbindungen dieses Prozesses."""
    return _context(loaded())


@lru_cache(maxsize=1)
def ldap_bundle() -> str | None:
    return _bundle(loaded())
