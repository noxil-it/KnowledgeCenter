"""Zugriff auf Windows- und NAS-Freigaben über SMB, ohne sie auf dem Server einzuhängen.

App und Indexer melden sich selbst mit den in der Verwaltung hinterlegten Zugangsdaten an (smbprotocol, SMB 2/3,
NTLM). Dadurch braucht es weder Rechte zum Einhängen noch Zugangsdaten auf dem Server. Gelesen wird nur.
"""

import posixpath
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime

CONNECT_TIMEOUT_S = 10
# andere Programme dürfen die Datei gleichzeitig offen haben, auch zum Schreiben (z. B. Office)
SHARE_ACCESS = "rwd"


class SmbError(Exception):
    """Fehler beim Zugriff, mit einer Meldung für die Oberfläche."""


@dataclass(frozen=True)
class SmbTarget:
    server: str
    share: str
    path: str = ""  # Unterordner innerhalb der Freigabe, mit "/"
    username: str = ""
    password: str = ""
    domain: str = ""
    port: int = 445

    @classmethod
    def parse_location(cls, location: str) -> tuple[str, str, str]:
        r"""„\\server\freigabe\ordner“, „//server/freigabe/ordner“ oder „smb://server/freigabe“ -> (Server, Freigabe, Ordner)."""
        value = (location or "").strip().replace("\\", "/")
        value = re.sub(r"^smb:", "", value, flags=re.IGNORECASE)
        parts = [p for p in value.split("/") if p]
        if len(parts) < 2:
            raise SmbError(r"Bitte den Pfad als \\server\freigabe angeben (Unterordner sind erlaubt).")
        if any(p in (".", "..") for p in parts) or not re.fullmatch(r"[A-Za-z0-9.\-\[\]:]+", parts[0]):
            raise SmbError("Der Pfad enthält ungültige Bestandteile.")
        return parts[0], parts[1], "/".join(parts[2:])

    @property
    def location(self) -> str:
        """Anzeige wie im Windows-Explorer."""
        tail = "\\".join(p for p in [self.share, *self.path.split("/")] if p)
        return f"\\\\{self.server}\\{tail}"

    def unc(self, relative: str = "") -> str:
        parts = [p for p in self.path.split("/") if p] + safe_parts(relative)
        return "\\\\" + "\\".join([self.server, self.share, *parts])

    def _auth(self) -> dict:
        user = f"{self.domain}\\{self.username}" if self.domain and self.username else self.username
        return {"username": user or None, "password": self.password or None, "port": self.port,
                "connection_timeout": CONNECT_TIMEOUT_S}

    def as_dict(self, encrypted_password: str) -> dict:
        """Für die Spalte sources.smb; das Kennwort kommt verschlüsselt hinein."""
        return {"server": self.server, "share": self.share, "path": self.path, "username": self.username,
                "domain": self.domain, "port": self.port, "password": encrypted_password}


def unc_of_stored(raw: dict | None, relative: str) -> str | None:
    """Pfad wie im Windows-Explorer für eine Datei einer Freigabe aus sources.smb, ohne das Kennwort zu lesen."""
    if not raw or not raw.get("server") or not raw.get("share"):
        return None
    try:
        return SmbTarget(raw["server"], raw["share"], raw.get("path") or "").unc(relative)
    except Exception:
        return None


def target_from_stored(raw: dict, box) -> SmbTarget:
    """Zugang einer Freigabe aus der Spalte sources.smb; das Kennwort ist dort verschlüsselt (shared.secretbox)."""
    from shared.secretbox import SecretError

    try:
        password = box.decrypt(raw["password"]) if raw.get("password") else ""
    except SecretError as exc:
        raise SmbError(f"Das gespeicherte Kennwort der Freigabe ist nicht lesbar. {exc}") from None
    return SmbTarget(server=raw["server"], share=raw["share"], path=raw.get("path") or "",
                     username=raw.get("username") or "", password=password, domain=raw.get("domain") or "",
                     port=int(raw.get("port") or 445))


def safe_parts(relative: str) -> list[str]:
    """Relativer Pfad mit "/" in Bestandteile; nichts darf aus der Freigabe herausführen."""
    parts = [p for p in (relative or "").replace("\\", "/").split("/") if p]
    if any(p in (".", "..") for p in parts) or posixpath.isabs(relative or ""):
        raise SmbError("Pfad führt aus der Freigabe heraus")
    return parts


def describe(exc: Exception) -> str:
    """Fehler von smbprotocol in eine verständliche Meldung übersetzen."""
    if isinstance(exc, SmbError):
        return str(exc)
    text = f"{type(exc).__name__}: {exc}"
    checks = [
        (("STATUS_LOGON_FAILURE", "STATUS_ACCOUNT_", "STATUS_WRONG_PASSWORD", "SpnegoError", "authentication"),
         "Anmeldung abgelehnt: Benutzer oder Kennwort stimmen nicht."),
        (("STATUS_BAD_NETWORK_NAME",), "Diese Freigabe gibt es auf dem Server nicht."),
        (("STATUS_OBJECT_NAME_NOT_FOUND", "STATUS_OBJECT_PATH_NOT_FOUND", "No such file"),
         "Den Ordner oder die Datei gibt es nicht."),
        (("STATUS_ACCESS_DENIED", "Permission denied"), "Kein Zugriff: Das Konto darf hier nicht lesen."),
        (("Failed to connect", "timed out", "Connection refused", "Name or service not known", "No route to host",
          "Temporary failure in name resolution"), "Der Server ist nicht erreichbar."),
    ]
    for needles, message in checks:
        if any(n.lower() in text.lower() for n in needles):
            return message
    return f"Zugriff fehlgeschlagen ({type(exc).__name__})."


def _client():
    import smbclient

    return smbclient


@dataclass(frozen=True)
class RemoteFile:
    path: str  # relativ zum Ordner der Freigabe, mit "/"
    size_bytes: int
    mtime: datetime


def access_denied(exc: Exception) -> bool:
    """Der Server hat den Zugriff auf genau diesen Ordner oder diese Datei verweigert (nicht: Anmeldung, Netz)."""
    return isinstance(exc, PermissionError) or "STATUS_ACCESS_DENIED" in f"{type(exc).__name__}: {exc}"


REPARSE_POINT, MOUNT_POINT = 0x400, 0xA0000003  # FILE_ATTRIBUTE_REPARSE_POINT, IO_REPARSE_TAG_MOUNT_POINT


def is_junction(entry) -> bool:
    """Ordner-Verknüpfung (Junction, eingehängtes Laufwerk): Sie zeigt an eine andere Stelle des Servers, auch
    außerhalb der Freigabe. Der Server folgt ihr selbst, deshalb sieht sie wie ein gewöhnlicher Ordner aus; zu
    erkennen ist sie nur an ihrer Markierung (bei Verzeichniseinträgen steht sie im Feld ea_size)."""
    info = getattr(entry, "smb_info", None)
    try:
        return bool(info.file_attributes & REPARSE_POINT) and info.ea_size == MOUNT_POINT
    except (AttributeError, TypeError):
        return False


def walk(target: SmbTarget, excluded_dirs: frozenset[str], only: tuple[str, ...] = (),
         accept=lambda name: True, progress=None, denied: list[str] | None = None) -> tuple[list[RemoteFile], int]:
    """Alle Dateien, die accept(name) annimmt, und die Zahl der übrigen. Versteckte Ordner, Verknüpfungen und
    excluded_dirs werden nicht betreten. progress(n) bekommt nach jedem Ordner die Zahl der bisher gefundenen.

    denied: Mit einer Liste beendet ein Unterordner, den das Konto nicht lesen darf, den Durchlauf nicht mehr. Sein
    Pfad kommt in die Liste, und es geht mit den übrigen weiter. Der oberste Ordner muss immer lesbar sein."""
    smb = _client()
    auth = target._auth()
    files: list[RemoteFile] = []
    skipped = 0
    stack = [list(safe_parts(prefix)) for prefix in only] if only else [[]]
    while stack:
        parts = stack.pop()
        try:
            entries = sorted(smb.scandir(target.unc("/".join(parts)), **auth), key=lambda e: e.name)
        except Exception as exc:
            if parts and denied is not None and access_denied(exc):
                denied.append("/".join(parts))
                continue
            raise
        subdirs = []
        for entry in entries:
            if entry.is_symlink() or is_junction(entry):
                continue
            if entry.is_dir():
                if not entry.name.startswith(".") and entry.name not in excluded_dirs:
                    subdirs.append([*parts, entry.name])
                continue
            if not accept(entry.name):
                skipped += 1
                continue
            info = entry.stat()
            files.append(RemoteFile("/".join([*parts, entry.name]), info.st_size,
                                    datetime.fromtimestamp(info.st_mtime, UTC).replace(microsecond=0)))
        stack.extend(reversed(subdirs))
        if progress is not None:
            progress(len(files))
    files.sort(key=lambda f: f.path)
    return files, skipped


def open_read(target: SmbTarget, relative: str):
    """Datei zum Lesen öffnen (Dateiobjekt, mit with verwenden)."""
    return _client().open_file(target.unc(relative), mode="rb", share_access=SHARE_ACCESS, **target._auth())


def _raw_security(unc: str, auth: dict) -> bytes:
    """Sicherheitsbeschreiber (nur die Zugriffsliste) einer Datei, wie der Server ihn liefert."""
    from smbprotocol.file_info import InfoType
    from smbprotocol.open import FilePipePrinterAccessMask, SMB2QueryInfoRequest, SMB2QueryInfoResponse

    with _client().open_file(unc, mode="rb", buffering=0, share_access=SHARE_ACCESS,
                             desired_access=FilePipePrinterAccessMask.READ_CONTROL, **auth) as handle:
        fd = handle.fd
        request = SMB2QueryInfoRequest()
        request["info_type"] = InfoType.SMB2_0_INFO_SECURITY
        request["output_buffer_length"] = 65535
        request["additional_information"] = 0x00000004  # DACL_SECURITY_INFORMATION
        request["file_id"] = fd.file_id
        sent = fd.connection.send(request, sid=fd.tree_connect.session.session_id,
                                  tid=fd.tree_connect.tree_connect_id)
        reply = SMB2QueryInfoResponse()
        reply.unpack(fd.connection.receive(sent)["data"].get_value())
        return reply["buffer"].get_value()


def read_security(target: SmbTarget, relative: str) -> bytes:
    """Rechte einer Datei auf dem Server (für shared.ntacl.readers). Das Konto braucht „Berechtigungen lesen“,
    das im gewöhnlichen Leserecht enthalten ist."""
    return _raw_security(target.unc(relative), target._auth())


def is_file(target: SmbTarget, relative: str) -> bool:
    """Gibt es die Datei? Nur „nicht gefunden“ heißt nein; Verbindungs- und Anmeldefehler gehen an den Aufrufer."""
    import errno
    import stat

    try:
        return stat.S_ISREG(_client().stat(target.unc(relative), **target._auth()).st_mode)
    except OSError as exc:
        if exc.errno in (errno.ENOENT, errno.ENOTDIR):
            return False
        raise


def stat_file(target: SmbTarget, relative: str) -> tuple[int, datetime] | None:
    """Größe und Änderungsdatum der Datei, wie walk() sie liefert; None, wenn es sie nicht gibt."""
    import errno
    import stat

    try:
        info = _client().stat(target.unc(relative), **target._auth())
    except OSError as exc:
        if exc.errno in (errno.ENOENT, errno.ENOTDIR):
            return None
        raise
    if not stat.S_ISREG(info.st_mode):
        return None
    return info.st_size, datetime.fromtimestamp(info.st_mtime, UTC).replace(microsecond=0)


def iter_chunks(target: SmbTarget, relative: str, size: int = 1 << 20) -> Iterator[bytes]:
    with open_read(target, relative) as handle:
        while chunk := handle.read(size):
            yield chunk


def check(target: SmbTarget) -> str:
    """Verbindung prüfen: anmelden und den Ordner auflisten. Liefert eine Meldung; SmbError bei Fehlern."""
    try:
        entries = list(_client().scandir(target.unc(), **target._auth()))
    except Exception as exc:
        raise SmbError(describe(exc)) from exc
    folders = sum(1 for e in entries if e.is_dir())
    return f"Verbindung in Ordnung: {folders} Ordner und {len(entries) - folders} Dateien auf der obersten Ebene."
