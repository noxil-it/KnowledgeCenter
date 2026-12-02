"""Lizenz: Die Anwendung arbeitet nur mit einem gültigen Lizenzschlüssel.

Ein Lizenzschlüssel ist eine signierte Angabe (Nummer, Kunde, Ausstellung, Ablauf):

    NKC1.<Angaben, base64url>.<Signatur, base64url>

Signiert wird beim Hersteller mit einem privaten Schlüssel (Ed25519). Der liegt nicht im Produkt und in keinem
Repository; hier steht nur der öffentliche Teil. Mit ihm lässt sich ein Schlüssel prüfen, aber keiner ausstellen.

Bewusst nicht einstellbar: Es gibt keinen Schalter in .env oder in der Verwaltung, der die Prüfung abstellt, und
der öffentliche Schlüssel kommt weder aus der Umgebung noch aus der Datenbank. App und Indexer prüfen beide selbst.
"""

import base64
import binascii
import json
import re
from dataclasses import dataclass
from datetime import date, timedelta

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

PREFIX = "NKC1"
# geht in die Signatur ein: Eine Signatur desselben Schlüssels für etwas anderes gilt hier nicht
CONTEXT = b"NOXIL KnowledgeCenter Lizenz 1\n"
# Öffentliche Schlüssel des Herstellers (Ed25519, 32 Bytes, base64). Mehrere, damit ein neuer Schlüssel eingeführt
# werden kann, während ausgestellte Lizenzen weiter gelten.
PUBLIC_KEYS: tuple[str, ...] = (
    "4Lihx9dAUggc6GeSEf/T0yN+sZ/100Joye3W+99hU2w=",
)
MAX_LENGTH = 4096
TABLE_SQL = "SELECT key FROM license WHERE id = 1"
WARN_DAYS = 30  # so viele Tage vor dem Ablauf weist die Anwendung darauf hin


class LicenseError(ValueError):
    """Der Schlüssel ist kein gültiger Lizenzschlüssel. Der Text darf auf die Seite."""


@dataclass(frozen=True)
class License:
    number: str
    customer: str
    issued: date
    expires: date | None  # None: unbefristet

    def days_left(self, today: date) -> int | None:
        return None if self.expires is None else (self.expires - today).days


@dataclass(frozen=True)
class State:
    """Was die Prüfung ergeben hat. problem: leer (gültig), fehlt, ungueltig, abgelaufen, uhr, datenbank."""
    license: License | None = None
    problem: str = "fehlt"

    @property
    def valid(self) -> bool:
        return self.license is not None and not self.problem


MESSAGES = {
    "fehlt": "Es ist kein Lizenzschlüssel hinterlegt.",
    "ungueltig": "Der hinterlegte Lizenzschlüssel ist ungültig.",
    "abgelaufen": "Die Lizenz ist abgelaufen.",
    "uhr": "Das Datum des Servers liegt vor der Ausstellung der Lizenz. Bitte die Uhr des Servers prüfen.",
    "datenbank": "Die Datenbank ist nicht erreichbar. Die Lizenz ließ sich nicht prüfen.",
}


def _decode(part: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))
    except (binascii.Error, ValueError):
        raise LicenseError("Das ist kein Lizenzschlüssel.") from None


def normalize(key: str) -> str:
    """Schlüssel, wie er aus einer E-Mail kommt: Leerzeichen und Zeilenumbrüche gehören nicht dazu."""
    return re.sub(r"\s+", "", key or "")


def parse(key: str) -> License:
    """Schlüssel prüfen (Form, Signatur, Angaben) und die Lizenz liefern. Der Ablauf wird hier nicht geprüft."""
    key = normalize(key)
    if not key:
        raise LicenseError("Bitte den Lizenzschlüssel eingeben.")
    parts = key.split(".")
    if len(key) > MAX_LENGTH or len(parts) != 3 or parts[0] != PREFIX or not parts[1] or not parts[2]:
        raise LicenseError("Das ist kein Lizenzschlüssel.")
    payload, signature = _decode(parts[1]), _decode(parts[2])
    for public in PUBLIC_KEYS:
        try:
            Ed25519PublicKey.from_public_bytes(base64.b64decode(public)).verify(signature, CONTEXT + payload)
            break
        except (InvalidSignature, ValueError):
            continue
    else:
        raise LicenseError("Der Lizenzschlüssel ist ungültig.")
    try:
        data = json.loads(payload)
        expires = data.get("bis")
        found = License(number=str(data["nr"]), customer=str(data["kunde"]), issued=date.fromisoformat(data["seit"]),
                        expires=date.fromisoformat(expires) if expires else None)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise LicenseError("Der Lizenzschlüssel ist ungültig.") from None
    return found


def judge(found: License, today: date) -> State:
    """Stand einer geprüften Lizenz am Tag `today`."""
    if found.expires is not None and today > found.expires:
        return State(found, "abgelaufen")
    if today < found.issued - timedelta(days=1):  # Uhr zurückgestellt; ein Tag Spielraum für Zeitzonen
        return State(found, "uhr")
    return State(found, "")


def check(key: str | None, today: date) -> State:
    """Stand zu einem gespeicherten Schlüssel am Tag `today`."""
    if not normalize(key or ""):
        return State(None, "fehlt")
    try:
        return judge(parse(key), today)
    except LicenseError:
        return State(None, "ungueltig")
