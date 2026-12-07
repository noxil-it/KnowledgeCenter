"""Sicherung zusätzlich an ein zweites Ziel übertragen: SMB-Freigabe, SFTP-Server oder S3-Speicher (C-56).

Die Sicherung im eigenen Ordner bleibt, wie sie ist; hier geht eine Kopie nach draußen, auf Wunsch verschlüsselt.

Verschlüsselung: AES-256-GCM in Blöcken von 1 MiB, Schlüssel aus dem Kennwort über scrypt. Aufbau der Datei:
Kennzeichen, Salz (16), Anfang der Zählnummer (7), danach je Block Länge (4) und Chiffrat. Zählnummer des Blocks
und ein Zeichen für den letzten Block stecken in der Nonce: Vertauschte, fehlende oder abgeschnittene Blöcke
fallen beim Entschlüsseln auf.
"""

import base64
import hashlib
import hmac
import html
import logging
import os
import re
import struct
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from app.config import Settings
from shared import smb, tls

log = logging.getLogger("kc.maintenance")

MAGIC = b"KC-SICHERUNG-1\n"
BLOCK = 1 << 20
SUFFIX = ".enc"
KINDS = (("", "aus"), ("smb", "SMB-Freigabe"), ("sftp", "SFTP-Server"), ("s3", "S3-Speicher"))
REMOTE_NAME = re.compile(r"kc-sicherung-\d{8}-\d{6}-(hand|auto)\.zip(\.enc)?")
TIMEOUT_S = 30
# S3 nimmt in einer Anfrage höchstens 5 GB und je Datei höchstens 10.000 Teile: Größere Sicherungen gehen in Teilen.
S3_PART = 64 << 20
S3_MAX_PARTS = 10_000
S3_ATTEMPTS = 3  # so oft wird ein Teil gesendet, bevor die Übertragung als fehlgeschlagen gilt


class OffsiteError(RuntimeError):
    """Übertragung oder Verschlüsselung nicht möglich; der Text darf auf die Seite."""


class OffsiteUnavailable(OffsiteError):
    """Das Ziel antwortet gerade nicht oder mit einer Störung: Ein neuer Versuch kann gelingen."""


# --- Verschlüsselung -------------------------------------------------------------------------------

def _key(passphrase: str, salt: bytes) -> bytes:
    return Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=1).derive(passphrase.encode())


def _nonce(prefix: bytes, counter: int, last: bool) -> bytes:
    return prefix + struct.pack(">I", counter) + (b"\x01" if last else b"\x00")


def is_encrypted(path: Path) -> bool:
    with path.open("rb") as handle:
        return handle.read(len(MAGIC)) == MAGIC


def encrypt_file(source: Path, target: Path, passphrase: str) -> None:
    salt, prefix = os.urandom(16), os.urandom(7)
    cipher = AESGCM(_key(passphrase, salt))
    with source.open("rb") as plain, target.open("wb") as out:
        out.write(MAGIC + salt + prefix)
        block, counter = plain.read(BLOCK), 0
        while True:
            following = plain.read(BLOCK)
            sealed = cipher.encrypt(_nonce(prefix, counter, not following), block, None)
            out.write(struct.pack(">I", len(sealed)) + sealed)
            if not following:
                break
            block, counter = following, counter + 1


def decrypt_file(source: Path, target: Path, passphrase: str) -> None:
    """Entschlüsseln; OffsiteError bei falschem Kennwort oder beschädigter Datei (target wird dann entfernt)."""
    try:
        with source.open("rb") as sealed, target.open("wb") as out:
            if sealed.read(len(MAGIC)) != MAGIC:
                raise OffsiteError("Das ist keine verschlüsselte Sicherung.")
            salt, prefix = sealed.read(16), sealed.read(7)
            cipher = AESGCM(_key(passphrase, salt))
            counter, done = 0, False
            while head := sealed.read(4):
                if done or len(head) != 4:
                    raise OffsiteError("Die verschlüsselte Sicherung ist beschädigt.")
                size, = struct.unpack(">I", head)
                block = sealed.read(size) if size <= BLOCK + 64 else b""
                if len(block) != size or not size:
                    raise OffsiteError("Die verschlüsselte Sicherung ist beschädigt.")
                try:
                    out.write(cipher.decrypt(_nonce(prefix, counter, False), block, None))
                except InvalidTag:
                    try:
                        out.write(cipher.decrypt(_nonce(prefix, counter, True), block, None))
                    except InvalidTag:
                        raise OffsiteError("Das Kennwort der Sicherung stimmt nicht, oder die Datei ist "
                                           "beschädigt.") from None
                    done = True
                counter += 1
            if not done:
                raise OffsiteError("Die verschlüsselte Sicherung ist unvollständig.")
    except OffsiteError:
        target.unlink(missing_ok=True)
        raise


# --- Ziele -----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Target:
    kind: str  # smb | sftp | s3
    location: str
    user: str
    password: str
    region: str = ""
    hostkey: str = ""

    @classmethod
    def of(cls, settings: Settings) -> "Target | None":
        if not settings.backup_target or not settings.backup_target_location:
            return None
        return cls(settings.backup_target, settings.backup_target_location.strip(), settings.backup_target_user,
                   settings.backup_target_password, settings.backup_target_region or "us-east-1",
                   settings.backup_target_hostkey.strip())


class SmbStore:
    r"""Ordner einer Freigabe: \\server\freigabe\ordner. Benutzer als „DOMÄNE\name“ oder „name“."""

    def __init__(self, target: Target):
        try:
            server, share, path = smb.SmbTarget.parse_location(target.location)
        except smb.SmbError as exc:
            raise OffsiteError(str(exc)) from None
        domain, _, name = target.user.rpartition("\\")
        self.target = smb.SmbTarget(server, share, path, name, target.password, domain)

    def _run(self, action):
        try:
            return action(smb._client(), self.target._auth())
        except Exception as exc:
            raise OffsiteError(smb.describe(exc)) from exc

    def names(self) -> list[str]:
        return self._run(lambda c, auth: [e.name for e in c.scandir(self.target.unc(), **auth) if not e.is_dir()])

    def put(self, source: Path, name: str) -> None:
        def action(c, auth):
            # erst unter anderem Namen, dann umbenennen: Eine abgebrochene Übertragung sieht nie vollständig aus
            part = self.target.unc(name + ".teil")
            with source.open("rb") as plain, c.open_file(part, mode="wb", **auth) as out:
                while block := plain.read(BLOCK):
                    out.write(block)
            c.replace(part, self.target.unc(name), **auth)
        self._run(action)

    def delete(self, name: str) -> None:
        self._run(lambda c, auth: c.remove(self.target.unc(name), **auth))

    def close(self) -> None:
        pass


def fingerprint(key) -> str:
    """Fingerabdruck eines SSH-Schlüssels in der Schreibweise von OpenSSH (SHA256:…)."""
    return "SHA256:" + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")


class SftpStore:
    """Ordner auf einem SFTP-Server: sftp://server[:port]/ordner. Der Server muss sich mit dem gemerkten
    Fingerabdruck ausweisen, bevor das Kennwort gesendet wird."""

    def __init__(self, target: Target, connect=None):
        parts = urlsplit(target.location if "://" in target.location else f"sftp://{target.location}")
        if parts.scheme != "sftp" or not parts.hostname:
            raise OffsiteError("Bitte die Adresse als sftp://server/ordner angeben.")
        self.host, self.port, self.folder = parts.hostname, parts.port or 22, parts.path.rstrip("/") or "."
        self.target, self._connect = target, connect or self._transport
        self._session = self._sftp = None
        self.seen = ""

    def _transport(self):
        import paramiko

        transport = paramiko.Transport((self.host, self.port))
        transport.banner_timeout = transport.auth_timeout = TIMEOUT_S
        return transport

    def _open(self):
        if self._sftp is not None:
            return self._sftp
        try:
            session = self._connect()
            session.start_client(timeout=TIMEOUT_S)
            self._session = session
            self.seen = fingerprint(session.get_remote_server_key())
            if self.target.hostkey and not hmac.compare_digest(self.seen, self.target.hostkey):
                raise OffsiteError(f"Der SFTP-Server weist sich mit einem anderen Schlüssel aus ({self.seen}) als "
                                   "gemerkt. Es wurde nichts gesendet.")
            if not self.target.hostkey:
                raise OffsiteError("Der Fingerabdruck des SFTP-Servers ist noch nicht bestätigt. Bitte einmal "
                                   "„Verbindung testen“ wählen.")
            session.auth_password(self.target.user, self.target.password)
            import paramiko

            self._sftp = paramiko.SFTPClient.from_transport(session)
            return self._sftp
        except OffsiteError:
            self.close()
            raise
        except Exception as exc:
            self.close()
            raise OffsiteError(_sftp_reason(exc)) from exc

    def probe(self) -> str:
        """Nur den Schlüssel des Servers lesen (für die erste Bestätigung), ohne sich anzumelden."""
        try:
            session = self._connect()
            try:
                session.start_client(timeout=TIMEOUT_S)
                return fingerprint(session.get_remote_server_key())
            finally:
                session.close()
        except Exception as exc:
            raise OffsiteError(_sftp_reason(exc)) from exc

    def _path(self, name: str) -> str:
        return f"{self.folder}/{name}"

    def _run(self, action):
        sftp = self._open()
        try:
            return action(sftp)
        except Exception as exc:
            raise OffsiteError(_sftp_reason(exc)) from exc

    def names(self) -> list[str]:
        return self._run(lambda s: list(s.listdir(self.folder)))

    def put(self, source: Path, name: str) -> None:
        def action(s):
            s.put(str(source), self._path(name) + ".teil")
            s.posix_rename(self._path(name) + ".teil", self._path(name))
        self._run(action)

    def delete(self, name: str) -> None:
        self._run(lambda s: s.remove(self._path(name)))

    def close(self) -> None:
        for item in (self._sftp, self._session):
            try:
                if item is not None:
                    item.close()
            except Exception:  # noqa: S110 - beim Schließen ist nichts mehr zu retten
                pass
        self._sftp = self._session = None


def _sftp_reason(exc: Exception) -> str:
    name = type(exc).__name__
    if name in ("AuthenticationException", "BadAuthenticationType"):
        return "Anmeldung am SFTP-Server abgelehnt: Benutzer oder Kennwort stimmen nicht."
    if isinstance(exc, FileNotFoundError) or "No such file" in str(exc):
        return "Den Ordner gibt es auf dem SFTP-Server nicht."
    if isinstance(exc, PermissionError):
        return "Kein Zugriff: Das Konto darf in diesem Ordner nicht schreiben."
    if isinstance(exc, OSError | EOFError) or name == "SSHException":
        return "Der SFTP-Server ist nicht erreichbar oder antwortet nicht wie erwartet."
    return f"Übertragung über SFTP fehlgeschlagen ({name})."


class S3Store:
    """S3-Speicher: https://endpunkt/bucket/ordner (Pfad-Schreibweise, auch für S3-kompatible Dienste).
    Benutzer = Zugriffsschlüssel, Kennwort = geheimer Schlüssel. Signiert mit AWS Signature Version 4."""

    def __init__(self, target: Target, transport=None):
        parts = urlsplit(target.location)
        segments = [p for p in parts.path.split("/") if p]
        if parts.scheme != "https" or not parts.netloc or not segments:
            raise OffsiteError("Bitte die Adresse als https://endpunkt/bucket/ordner angeben.")
        self.base, self.host, self.bucket = f"https://{parts.netloc}", parts.netloc, segments[0]
        self.prefix = "/".join(segments[1:])
        self.target = target
        self.part_size = S3_PART
        self._http = httpx.Client(transport=transport, verify=tls.context(),
                                  timeout=httpx.Timeout(TIMEOUT_S, write=600, read=600))

    def _key(self, name: str) -> str:
        return f"{self.prefix}/{name}" if self.prefix else name

    def _signed(self, method: str, key: str, query: dict[str, str] | None = None, now: datetime | None = None) -> tuple[str, dict]:
        now = now or datetime.now(UTC)
        stamp, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
        path = "/" + quote(f"{self.bucket}/{key}" if key else self.bucket, safe="/-_.~")
        canonical_query = "&".join(f"{quote(k, safe='-_.~')}={quote(v, safe='-_.~')}" for k, v in sorted((query or {}).items()))
        headers = {"host": self.host, "x-amz-content-sha256": "UNSIGNED-PAYLOAD", "x-amz-date": stamp}
        signed = ";".join(headers)
        request = "\n".join([method, path, canonical_query, *(f"{k}:{v}" for k, v in headers.items()), "", signed,
                             "UNSIGNED-PAYLOAD"])
        scope = f"{day}/{self.target.region}/s3/aws4_request"
        to_sign = "\n".join(["AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(request.encode()).hexdigest()])
        key_bytes = f"AWS4{self.target.password}".encode()
        for part in (day, self.target.region, "s3", "aws4_request"):
            key_bytes = hmac.new(key_bytes, part.encode(), hashlib.sha256).digest()
        signature = hmac.new(key_bytes, to_sign.encode(), hashlib.sha256).hexdigest()
        headers["authorization"] = (f"AWS4-HMAC-SHA256 Credential={self.target.user}/{scope}, SignedHeaders={signed}, "
                                    f"Signature={signature}")
        del headers["host"]
        return f"{self.base}{path}" + (f"?{canonical_query}" if canonical_query else ""), headers

    def _send(self, method: str, key: str, query: dict[str, str] | None = None, **kwargs) -> httpx.Response:
        url, headers = self._signed(method, key, query)
        try:
            response = self._http.request(method, url, headers={**headers, **kwargs.pop("headers", {})}, **kwargs)
        except httpx.HTTPError as exc:
            raise OffsiteUnavailable("Der S3-Speicher ist nicht erreichbar.") from exc
        if response.status_code in (401, 403):
            raise OffsiteError("Der S3-Speicher lehnt den Zugriff ab: Schlüssel, Region oder Rechte stimmen nicht.")
        if response.status_code == 404:
            raise OffsiteError("Den Bucket gibt es nicht.")
        if response.status_code >= 300:
            problem = OffsiteUnavailable if response.status_code >= 500 else OffsiteError
            raise problem(f"Der S3-Speicher antwortet mit einem Fehler ({response.status_code}).")
        return response

    def names(self) -> list[str]:
        prefix = f"{self.prefix}/" if self.prefix else ""
        found, token = [], ""
        for _ in range(100):
            query = {"list-type": "2", "prefix": prefix, **({"continuation-token": token} if token else {})}
            body = self._send("GET", "", query).text
            found += [html.unescape(k)[len(prefix):] for k in re.findall(r"<Key>([^<]+)</Key>", body)]
            more = re.search(r"<NextContinuationToken>([^<]+)</NextContinuationToken>", body)
            if not more:
                break
            token = html.unescape(more.group(1))
        return [name for name in found if name and "/" not in name]

    @staticmethod
    def _blocks(source: Path, start: int, length: int):
        with source.open("rb") as plain:
            plain.seek(start)
            while length > 0 and (block := plain.read(min(BLOCK, length))):
                length -= len(block)
                yield block

    def put(self, source: Path, name: str) -> None:
        """Bis zur Größe eines Teils in einer Anfrage, sonst in Teilen (Multipart Upload): Die Datei erscheint am Ziel
        erst, wenn alle Teile angekommen sind; ein einzelner Teil, der scheitert, wird erneut gesendet."""
        size, key = source.stat().st_size, self._key(name)
        if size <= self.part_size:
            self._send("PUT", key, content=self._blocks(source, 0, size), headers={"content-length": str(size)})
            return
        part = max(self.part_size, -(-size // S3_MAX_PARTS))
        started = re.search(r"<UploadId>([^<]+)</UploadId>", self._send("POST", key, {"uploads": ""}).text)
        if not started:
            raise OffsiteError("Der S3-Speicher nimmt keine Übertragung in Teilen an.")
        upload = html.unescape(started.group(1))
        try:
            tags = [self._put_part(source, key, upload, number, start, min(part, size - start))
                    for number, start in enumerate(range(0, size, part), 1)]
            body = "".join(f"<Part><PartNumber>{number}</PartNumber><ETag>{html.escape(tag)}</ETag></Part>"
                           for number, tag in enumerate(tags, 1))
            done = self._send("POST", key, {"uploadId": upload}, content=f"<CompleteMultipartUpload>{body}"
                              "</CompleteMultipartUpload>".encode(), headers={"content-type": "application/xml"})
            if "<Error>" in done.text:  # S3 meldet einen Fehler beim Zusammensetzen mit dem Status 200
                raise OffsiteError("Der S3-Speicher konnte die Teile der Sicherung nicht zusammensetzen.")
        except BaseException:
            try:  # angefangene Teile nicht liegen lassen: Sie belegen Platz, ohne in der Liste zu erscheinen
                self._send("DELETE", key, {"uploadId": upload})
            except OffsiteError:
                log.warning("Angefangene Übertragung in Teilen ließ sich am S3-Speicher nicht abbrechen",
                            extra={"datei": name})
            raise

    def _put_part(self, source: Path, key: str, upload: str, number: int, start: int, length: int) -> str:
        for attempt in range(1, S3_ATTEMPTS + 1):
            try:
                response = self._send("PUT", key, {"partNumber": str(number), "uploadId": upload},
                                      content=self._blocks(source, start, length),
                                      headers={"content-length": str(length)})
            except OffsiteUnavailable:
                if attempt == S3_ATTEMPTS:
                    raise
                log.warning("Teil einer Sicherung nicht angekommen, neuer Versuch", extra={"teil": number})
                continue
            tag = response.headers.get("etag")
            if not tag:
                raise OffsiteError("Der S3-Speicher hat einen Teil der Sicherung nicht bestätigt.")
            return tag
        raise AssertionError("unerreichbar")

    def delete(self, name: str) -> None:
        self._send("DELETE", self._key(name))

    def close(self) -> None:
        self._http.close()


def open_store(target: Target):
    if target.kind == "smb":
        return SmbStore(target)
    if target.kind == "sftp":
        return SftpStore(target)
    if target.kind == "s3":
        return S3Store(target)
    raise OffsiteError("Unbekannte Art des Ziels.")


# --- Übertragen ------------------------------------------------------------------------------------

def check(settings: Settings, store=None) -> str:
    """Verbindung prüfen: anmelden und den Ordner auflisten. Blockiert (Netzwerk)."""
    target = Target.of(settings)
    if target is None:
        raise OffsiteError("Es ist kein Ziel eingestellt.")
    store = store or open_store(target)
    try:
        names = store.names()
    finally:
        store.close()
    count = sum(1 for name in names if REMOTE_NAME.fullmatch(name))
    return f"Verbindung in Ordnung: {count} {'Sicherung' if count == 1 else 'Sicherungen'} am Ziel."


def transfer(settings: Settings, path: Path, store=None) -> dict:
    """Eine Sicherung ans Ziel übertragen, vorher verschlüsseln, wenn ein Kennwort gesetzt ist, und am Ziel die
    ältesten automatischen löschen. Blockiert (Netzwerk). Liefert Name am Ziel und Zahl der gelöschten."""
    target = Target.of(settings)
    if target is None:
        raise OffsiteError("Es ist kein Ziel eingestellt.")
    store = store or open_store(target)
    sealed: Path | None = None
    try:
        source, name = path, path.name
        if settings.backup_passphrase:
            sealed = path.with_name(f".{path.name}{SUFFIX}.teil")
            encrypt_file(path, sealed, settings.backup_passphrase)
            source, name = sealed, path.name + SUFFIX
        store.put(source, name)
        removed = 0
        if settings.backup_target_keep > 0:
            old = sorted(n for n in store.names() if REMOTE_NAME.fullmatch(n) and "-auto.zip" in n)
            for stale in old[:-settings.backup_target_keep]:
                store.delete(stale)
                removed += 1
        return {"name": name, "removed": removed, "encrypted": sealed is not None}
    finally:
        store.close()
        if sealed is not None:
            sealed.unlink(missing_ok=True)
