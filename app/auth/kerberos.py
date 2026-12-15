"""Anmeldung ohne Eingabe über Kerberos (integrierte Windows-Authentifizierung, „Negotiate“).

Der Browser eines Rechners der Domäne holt beim Domänencontroller ein Ticket für den Dienst HTTP/<Name der
Anwendung> und schickt es mit. Geprüft wird es mit dem Schlüssel aus der Schlüsseltabelle (Keytab), ohne
Verbindung zum Domänencontroller. Wer der Benutzer in der Anwendung ist (Name, Gruppen, Kennungen), liefert danach
das Verzeichnis über LDAP (app.auth.ldap).

Die Prüfung macht die Kerberos-Bibliothek des Systems (MIT, libgssapi_krb5; im Image vorhanden), hier direkt über
ctypes angesprochen. Das Python-Paket gssapi gibt es für Linux nur zum Selbstübersetzen, und es würde nebenbei
die Anmeldung an SMB-Freigaben verändern (pyspnego nimmt Kerberos, sobald das Paket da ist).
"""

import base64
import ctypes
import logging
import os
import struct
import tempfile
from ctypes import POINTER, Structure, byref, c_char_p, c_int, c_size_t, c_uint32, c_void_p
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from app.config import Settings

log = logging.getLogger("kc.auth")

KEYTAB = Path("/data/kerberos/krb5.keytab")  # in .env: KERBEROS_DIR, der Ordner mit dieser Datei
KEYTAB_NAME = "data/kerberos/krb5.keytab"  # wie der Betreiber die Datei kennt
SCHEME = "Negotiate"
ENCTYPES = {1: "des", 3: "des", 17: "aes128", 18: "aes256", 19: "aes128-sha2", 20: "aes256-sha2", 23: "rc4"}
WEAK = {"des", "rc4"}

_COMPLETE = 0
_ACCEPT = 2  # GSS_C_ACCEPT
_GSS_CODE, _MECH_CODE = 1, 2


class KerberosError(Exception):
    """Das Ticket wurde nicht anerkannt. Die Meldung ist für Log und Protokoll, nicht für die Anmeldeseite."""


class NoTicket(KerberosError):
    """Der Browser hat kein Kerberos-Ticket geschickt, sondern NTLM: Der Rechner hat für die Anwendung keines
    bekommen (nicht in der Domäne, Dienstname nicht eingetragen, anderer Name aufgerufen)."""


@dataclass(frozen=True)
class Ticket:
    username: str  # Anmeldename in der Domäne (sAMAccountName)
    realm: str  # Domäne in der Schreibweise von Kerberos, z. B. FIRMA.LOCAL
    service: str  # Dienst, für den das Ticket galt, z. B. HTTP/wissen.firma.de@FIRMA.LOCAL
    reply: bytes  # Antwort an den Browser (er prüft damit die Anwendung); leer, wenn es keine gibt


@dataclass(frozen=True)
class KeytabEntry:
    principal: str
    kvno: int
    enctype: str


# --- Bibliothek des Systems ------------------------------------------------------------------------

class _Buffer(Structure):
    _fields_ = (("length", c_size_t), ("value", c_void_p))


class _KeyValue(Structure):
    _fields_ = (("key", c_char_p), ("value", c_char_p))


class _KeyValueSet(Structure):
    _fields_ = (("count", c_uint32), ("elements", POINTER(_KeyValue)))


@lru_cache(maxsize=1)
def _lib():
    """Die Bibliothek mit den Signaturen der gebrauchten Funktionen (RFC 2744). Ohne Signaturen schnitte ctypes
    Zeiger auf 32 Bit ab."""
    lib = ctypes.CDLL("libgssapi_krb5.so.2")
    minor, handle, buffer = POINTER(c_uint32), POINTER(c_void_p), POINTER(_Buffer)
    signatures = {
        "gss_acquire_cred_from": (minor, c_void_p, c_uint32, c_void_p, c_int, POINTER(_KeyValueSet), handle, c_void_p,
                                  c_void_p),
        "gss_accept_sec_context": (minor, handle, c_void_p, buffer, c_void_p, handle, c_void_p, buffer, c_void_p,
                                   c_void_p, c_void_p),
        "gss_inquire_context": (minor, c_void_p, handle, handle, c_void_p, c_void_p, c_void_p, c_void_p, c_void_p),
        "gss_display_name": (minor, c_void_p, buffer, c_void_p),
        "gss_display_status": (minor, c_uint32, c_int, c_void_p, POINTER(c_uint32), buffer),
        "gss_release_buffer": (minor, buffer),
        "gss_release_name": (minor, handle),
        "gss_release_cred": (minor, handle),
        "gss_delete_sec_context": (minor, handle, c_void_p),
    }
    for name, arguments in signatures.items():
        function = getattr(lib, name)
        function.argtypes, function.restype = arguments, c_uint32
    return lib


def _take(lib, buffer: _Buffer) -> bytes:
    """Inhalt eines Puffers der Bibliothek kopieren und den Puffer freigeben."""
    data = ctypes.string_at(buffer.value, buffer.length) if buffer.value else b""
    lib.gss_release_buffer(byref(c_uint32()), byref(buffer))
    return data


def _reason(lib, major: int, minor: int) -> str:
    """Meldung der Bibliothek zu einem Fehler: die allgemeine und die des Kerberos-Verfahrens."""
    parts = []
    for code, kind in ((major, _GSS_CODE), (minor, _MECH_CODE)):
        context, buffer = c_uint32(0), _Buffer()
        if code and lib.gss_display_status(byref(c_uint32()), code, kind, None, byref(context), byref(buffer)) == _COMPLETE:
            parts.append(_take(lib, buffer).decode("utf-8", "replace").strip())
    return "; ".join(dict.fromkeys(p for p in parts if p)) or f"Fehler {major}/{minor}"


def _name(lib, name: c_void_p) -> str:
    buffer, minor = _Buffer(), c_uint32()
    major = lib.gss_display_name(byref(minor), name, byref(buffer), None)
    if major != _COMPLETE:
        raise KerberosError(_reason(lib, major, minor.value))
    return _take(lib, buffer).decode("utf-8", "replace")


def _credential(lib, keytab: Path) -> c_void_p:
    """Die Schlüssel der Tabelle als Ausweis des Dienstes. Angenommen wird ein Ticket für jeden Dienst darin."""
    pair = _KeyValue(b"keytab", f"FILE:{keytab}".encode())
    store = _KeyValueSet(1, ctypes.pointer(pair))
    credential, minor = c_void_p(), c_uint32()
    major = lib.gss_acquire_cred_from(byref(minor), None, 0, None, _ACCEPT, byref(store), byref(credential), None, None)
    if major != _COMPLETE:
        raise KerberosError(_reason(lib, major, minor.value))
    return credential


def _split(principal: str) -> tuple[str, str]:
    """„anna@FIRMA.LOCAL“ -> („anna“, „FIRMA.LOCAL“). Namen mit Schrägstrich (Dienste, Rechner mit Zusatz) und mit
    maskierten Zeichen sind keine Benutzer."""
    name, _, realm = principal.rpartition("@")
    if not name or not realm or "/" in name or "\\" in name:
        raise KerberosError(f"kein Benutzername: {principal[:80]}")
    return name, realm


def _replay_folder() -> None:
    """Kerberos merkt sich benutzte Tickets in einer Datei, damit keines zweimal gilt; kann es sie nicht schreiben,
    lehnt es jedes Ticket ab. Seine Vorgabe /var/tmp ist im Container nur lesbar (C-183), deshalb der temporäre
    Ordner der Anwendung. Wer KRB5RCACHEDIR selbst setzt, behält seinen Ordner (B-54)."""
    os.environ.setdefault("KRB5RCACHEDIR", tempfile.gettempdir())


def accept_token(token: bytes, keytab: Path | None = None) -> Ticket:
    """Das Ticket aus der Kopfzeile des Browsers prüfen. Blockiert kurz (liest die Schlüsseltabelle, rechnet)."""
    keytab = keytab or KEYTAB
    _replay_folder()
    if b"NTLMSSP\x00" in token[:256]:
        raise NoTicket("NTLM statt Kerberos")
    lib = _lib()
    minor = c_uint32()
    credential = _credential(lib, keytab)
    context, source, target = c_void_p(), c_void_p(), c_void_p()
    try:
        data = ctypes.create_string_buffer(token, len(token))
        sent = _Buffer(len(token), ctypes.cast(data, c_void_p))
        answer = _Buffer()
        major = lib.gss_accept_sec_context(byref(minor), byref(context), credential, byref(sent), None, byref(source),
                                           None, byref(answer), None, None, None)
        reply = _take(lib, answer)
        if major != _COMPLETE:  # auch „weiter verhandeln“: Kerberos braucht nur diesen einen Schritt
            raise KerberosError(_reason(lib, major, minor.value))
        major = lib.gss_inquire_context(byref(minor), context, None, byref(target), None, None, None, None, None)
        if major != _COMPLETE:
            raise KerberosError(_reason(lib, major, minor.value))
        service = _name(lib, target)
        username, realm = _split(_name(lib, source))
        if realm != service.rpartition("@")[2]:
            # Konten vertrauter Domänen: Ihr Anmeldename könnte im eigenen Verzeichnis jemand anderem gehören
            raise KerberosError(f"Konto aus einer anderen Domäne ({realm})")
        return Ticket(username, realm, service, reply)
    finally:
        for release, handle in ((lib.gss_release_name, source), (lib.gss_release_name, target),
                                (lib.gss_release_cred, credential)):
            if handle:
                release(byref(minor), byref(handle))
        if context:
            lib.gss_delete_sec_context(byref(minor), byref(context), None)


def header_token(value: str | None) -> bytes | None:
    """Das Ticket aus „Authorization: Negotiate …“. None, wenn die Kopfzeile fehlt oder etwas anderes enthält."""
    scheme, _, data = (value or "").strip().partition(" ")
    if scheme.lower() != SCHEME.lower() or not data.strip():
        return None
    try:
        return base64.b64decode(data.strip(), validate=True)
    except ValueError:
        return None


# --- Schlüsseltabelle ------------------------------------------------------------------------------

def read_keytab(path: Path | None = None) -> list[KeytabEntry]:
    """Die Einträge der Tabelle (Format 0x0502 von MIT Kerberos, wie ktpass es schreibt), ohne die Schlüssel.
    ValueError, wenn die Datei keine Schlüsseltabelle ist; OSError, wenn sie sich nicht lesen lässt."""
    data = (path or KEYTAB).read_bytes()
    if data[:2] != b"\x05\x02":
        raise ValueError("keine Schlüsseltabelle")
    entries, position = [], 2
    try:
        while position + 4 <= len(data):
            (size,) = struct.unpack_from(">i", data, position)
            position += 4
            if size <= 0:  # gelöschter Eintrag: überspringen
                position += -size
                continue
            end, at = position + size, position

            def text() -> str:
                nonlocal at
                (length,) = struct.unpack_from(">H", data, at)
                value = data[at + 2:at + 2 + length].decode("utf-8", "replace")
                at += 2 + length
                return value

            (count,) = struct.unpack_from(">H", data, at)
            at += 2
            realm = text()
            name = "/".join(text() for _ in range(count))
            at += 8  # Art des Namens, Zeitpunkt
            kvno, enctype, key_length = struct.unpack_from(">BHH", data, at)
            at += 5 + key_length
            if end - at >= 4:  # Nummer des Schlüssels in voller Breite
                (kvno,) = struct.unpack_from(">I", data, at)
            entries.append(KeytabEntry(f"{name}@{realm}", kvno, ENCTYPES.get(enctype, f"Verfahren {enctype}")))
            position = end
    except struct.error:
        raise ValueError("Schlüsseltabelle beschädigt") from None
    return entries


class KerberosLogin:
    """Anmeldung ohne Eingabe: eingeschaltet, Schlüsseltabelle vorhanden und das Verzeichnis (LDAP) eingerichtet."""

    def __init__(self, settings: Settings, keytab: Path | None = None, accept=accept_token):
        self.settings = settings
        self.keytab = keytab or KEYTAB
        self._accept = accept

    @property
    def enabled(self) -> bool:
        s = self.settings
        if not (s.kerberos_enabled and s.ldap_url and s.ldap_base_dn):
            return False
        try:
            return self.keytab.is_file()
        except OSError:  # Ordner für die Anwendung gesperrt: Die Anmeldeseite muss trotzdem kommen
            return False

    def accept(self, token: bytes) -> Ticket:
        return self._accept(token, self.keytab)

    def check(self) -> str:
        """Für „Verbindung testen“: Tabelle lesen und der Bibliothek vorlegen. RuntimeError mit dem Grund."""
        s = self.settings
        if not (s.ldap_url and s.ldap_base_dn):
            raise RuntimeError("Zuerst die Anmeldung über Active Directory (LDAP) einrichten: Von dort kommen Name und "
                               "Gruppen.")
        try:
            entries = read_keytab(self.keytab)
        except FileNotFoundError:
            raise RuntimeError(f"Die Schlüsseltabelle fehlt: {KEYTAB_NAME}.") from None
        except OSError as exc:
            raise RuntimeError(f"Die Schlüsseltabelle {KEYTAB_NAME} ist für die Anwendung nicht lesbar "
                               f"({exc.strerror or type(exc).__name__}).") from None
        except ValueError:
            raise RuntimeError(f"{KEYTAB_NAME} ist keine Schlüsseltabelle.") from None
        services = [e for e in entries if e.principal.upper().startswith("HTTP/")]
        if not services:
            raise RuntimeError("In der Schlüsseltabelle steht kein Dienst HTTP/…")
        lib = _lib()
        try:
            credential = _credential(lib, self.keytab)
        except KerberosError as exc:
            raise RuntimeError(f"Die Schlüsseltabelle wird nicht angenommen: {exc}") from None
        lib.gss_release_cred(byref(c_uint32()), byref(credential))
        names = sorted({e.principal for e in services})
        kinds = sorted({e.enctype for e in services})
        message = f"Schlüsseltabelle gelesen: {', '.join(names)} ({', '.join(kinds)})."
        host = (urlsplit(s.app_base_url).hostname or "").lower()
        if host and not any(e.principal.lower().startswith(f"http/{host}@") for e in services):
            message += (f" Achtung: Die Adresse der Anwendung ({host}) steht nicht darin; Browser holen das Ticket für "
                        "diesen Namen.")
        if set(kinds) <= WEAK:
            message += " Achtung: nur veraltete Verschlüsselung, die Tabelle mit AES256 neu erzeugen."
        return message
