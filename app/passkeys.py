"""Passkeys und FIDO2-Sicherheitsschlüssel für lokale Konten (WebAuthn, C-66).

Ein hinterlegter Schlüssel dient auf zwei Wegen:

- als zweiter Faktor nach dem Kennwort, statt des Codes der Authenticator-App (jeder Schlüssel, auch ältere ohne PIN);
- als Anmeldung ohne Kennwort („Mit Passkey anmelden“): Dafür muss der Schlüssel den Benutzer selbst prüfen (PIN,
  Fingerabdruck, Gesicht) und das Konto auf sich gespeichert haben. Besitz und Prüfung sind dann die zwei Faktoren.

Gespeichert wird je Schlüssel nur der öffentliche Teil (webauthn_credentials); der geheime verlässt das Gerät nie.
Ein Schlüssel gilt nur unter dem Namen der Anwendung, unter dem er hinterlegt wurde (`Party.rp_id`): Der Browser gibt
ihn keiner anderen Adresse heraus, das schützt vor nachgebauten Anmeldeseiten. Geprüft wird mit py_webauthn.
"""

import base64
import ipaddress
import json
import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import options_to_json_dict
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    AuthenticatorTransport,
    CredentialDeviceType,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

RP_NAME = "KnowledgeCenter"
CHALLENGE_SECONDS = 300
MAX_PER_USER = 10
_TRANSPORTS = {t.value: t for t in AuthenticatorTransport}


class PasskeyError(ValueError):
    """Hinterlegen oder Anmelden abgelehnt, mit einer Meldung für die Oberfläche."""


@dataclass(frozen=True)
class Party:
    """Unter welchem Namen die Anwendung Schlüssel hinterlegt und prüft."""
    rp_id: str  # Name des Servers ohne Port, etwa wissen.firma.de
    origins: tuple[str, ...]  # Adressen, von denen eine Antwort des Browsers kommen darf

    @property
    def usable(self) -> bool:
        """Der Browser verlangt einen Namen: Unter einer IP-Adresse gibt es keine Passkeys."""
        try:
            ipaddress.ip_address(self.rp_id.strip("[]"))
        except ValueError:
            return bool(self.rp_id)
        return False


def party(base_url: str, request_url: str) -> Party:
    """Aus der eingestellten Adresse der Anwendung, sonst aus der Adresse der Anfrage. Hinter einem Reverse-Proxy
    kennt die Anwendung ihren Namen nur aus der Einstellung."""
    url = urlsplit(base_url or request_url)
    host = url.hostname or ""
    # hinter einem Proxy, der TLS beendet, sieht die Anwendung http; der Browser meldet https
    return Party(host, tuple(dict.fromkeys((f"{url.scheme}://{url.netloc}", f"https://{url.netloc}"))))


class Challenges:
    """Aufgaben, die gerade an einen Browser gegangen sind, bis zur Antwort: im Arbeitsspeicher, wenige Minuten."""

    def __init__(self):
        self._items: dict[str, tuple[float, dict]] = {}

    def put(self, key: str, **data) -> None:
        now = time.monotonic()
        for old in [k for k, (until, _) in self._items.items() if until < now]:
            del self._items[old]
        if len(self._items) > 5000:
            self._items.clear()
        self._items[key] = (now + CHALLENGE_SECONDS, data)

    def pop(self, key: str) -> dict | None:
        until, data = self._items.pop(key, (0.0, None))
        return data if data is not None and until >= time.monotonic() else None


def _descriptor(row) -> PublicKeyCredentialDescriptor:
    transports = [_TRANSPORTS[t] for t in row.transports or () if t in _TRANSPORTS]
    return PublicKeyCredentialDescriptor(id=bytes(row.credential_id), transports=transports or None)


async def credentials(conn: AsyncConnection, user_id: int) -> list:
    return list((await conn.execute(text(
        "SELECT id, credential_id, name, transports, passkey, synced, created_at, last_used_at "
        "FROM webauthn_credentials WHERE user_id = :u ORDER BY created_at, id"), {"u": user_id})).all())


async def any_exist(conn: AsyncConnection) -> bool:
    return (await conn.execute(text("SELECT EXISTS (SELECT 1 FROM webauthn_credentials)"))).scalar_one()


# --- Hinterlegen ------------------------------------------------------------------------------------------

def registration_options(where: Party, user_id: int, username: str, display_name: str, existing: list) -> tuple[dict, bytes]:
    """Aufgabe für `navigator.credentials.create`: (Angaben als JSON, Zufallswert zum späteren Prüfen)."""
    options = generate_registration_options(
        rp_id=where.rp_id, rp_name=RP_NAME, user_id=str(user_id).encode(), user_name=username,
        user_display_name=display_name or username,
        # auf dem Gerät gespeichert, wenn es das kann (Passkey); ein älterer Schlüssel bleibt zweiter Faktor
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.PREFERRED, user_verification=UserVerificationRequirement.PREFERRED),
        exclude_credentials=[_descriptor(row) for row in existing])  # derselbe Schlüssel nicht zweimal
    data = options_to_json_dict(options)
    data["extensions"] = {"credProps": True}  # der Browser sagt dann, ob der Schlüssel das Konto gespeichert hat
    return data, options.challenge


def _parsed(credential: str) -> dict:
    try:
        data = json.loads(credential)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise PasskeyError("Die Antwort des Browsers war unvollständig. Bitte noch einmal versuchen.")
    return data


async def register(conn: AsyncConnection, where: Party, user_id: int, challenge: bytes, credential: str,
                   name: str) -> int:
    """Antwort des Browsers prüfen und den Schlüssel am Konto hinterlegen. Liefert seine Nummer."""
    data = _parsed(credential)
    try:
        verified = verify_registration_response(
            credential=data, expected_challenge=challenge, expected_rp_id=where.rp_id,
            expected_origin=list(where.origins))
    except Exception as exc:  # die Bibliothek meldet jede Abweichung als Ausnahme
        raise PasskeyError("Der Schlüssel ließ sich nicht prüfen. Bitte noch einmal versuchen.") from exc
    count = (await conn.execute(text("SELECT count(*) FROM webauthn_credentials WHERE user_id = :u"),
                                {"u": user_id})).scalar_one()
    if count >= MAX_PER_USER:
        raise PasskeyError(f"Mehr als {MAX_PER_USER} Schlüssel je Konto sind nicht möglich.")
    response = data.get("response") if isinstance(data.get("response"), dict) else {}
    transports = [t for t in response.get("transports") or [] if isinstance(t, str) and t in _TRANSPORTS]
    props = (data.get("clientExtensionResults") or {}).get("credProps") or {}
    wanders = verified.credential_device_type == CredentialDeviceType.MULTI_DEVICE
    # Passkey: prüft den Benutzer selbst und hat das Konto gespeichert. Sagt der Browser dazu nichts, zählt ein
    # Schlüssel, der zwischen Geräten wandert oder im Gerät steckt (beides gibt es nur gespeichert).
    stored = props.get("rk") if isinstance(props.get("rk"), bool) else (
        wanders or data.get("authenticatorAttachment") == "platform")
    name = " ".join(name.split())[:60] or ("Passkey" if stored and verified.user_verified else "Sicherheitsschlüssel")
    taken = (await conn.execute(text("SELECT 1 FROM webauthn_credentials WHERE credential_id = :c"),
                                {"c": verified.credential_id})).first()
    if taken:
        raise PasskeyError("Dieser Schlüssel ist schon hinterlegt.")
    return (await conn.execute(text(
        "INSERT INTO webauthn_credentials (user_id, credential_id, public_key, sign_count, name, transports, passkey, "
        "synced) VALUES (:u, :c, :k, :n, :name, :t, :p, :s) RETURNING id"),
        {"u": user_id, "c": verified.credential_id, "k": verified.credential_public_key, "n": verified.sign_count,
         "name": name, "t": transports, "p": bool(stored and verified.user_verified),
         "s": verified.credential_backed_up})).scalar_one()


# --- Anmelden ---------------------------------------------------------------------------------------------

def authentication_options(where: Party, allowed: list | None) -> tuple[dict, bytes]:
    """Aufgabe für `navigator.credentials.get`. Mit `allowed` (Schlüssel eines Kontos) als zweiter Faktor nach dem
    Kennwort; ohne als Anmeldung mit Passkey: Dann wählt der Benutzer das Konto am Schlüssel, und der Schlüssel muss
    ihn prüfen."""
    options = generate_authentication_options(
        rp_id=where.rp_id,
        allow_credentials=[_descriptor(row) for row in allowed] if allowed is not None else None,
        user_verification=UserVerificationRequirement.REQUIRED if allowed is None
        else UserVerificationRequirement.PREFERRED)
    return options_to_json_dict(options), options.challenge


async def authenticate(conn: AsyncConnection, where: Party, challenge: bytes, credential: str, *,
                       user_id: int | None) -> tuple[int, str] | None:
    """Antwort des Browsers prüfen. `user_id`: zweiter Faktor für dieses Konto; None: Anmeldung mit Passkey, der
    Schlüssel nennt das Konto und muss den Benutzer geprüft haben. Liefert (Konto, Name des Schlüssels), None: Der
    Schlüssel ist unbekannt, gehört zu einem anderen Konto oder die Antwort stimmt nicht."""
    try:
        data = _parsed(credential)
        raw_id = data.get("rawId") or data.get("id") or ""
        credential_id = _b64url(raw_id)
    except (PasskeyError, ValueError, TypeError):
        return None
    row = (await conn.execute(text(
        "SELECT id, user_id, public_key, sign_count, name FROM webauthn_credentials WHERE credential_id = :c "
        "FOR UPDATE"), {"c": credential_id})).one_or_none()
    if row is None or (user_id is not None and row.user_id != user_id):
        return None
    try:
        verified = verify_authentication_response(
            credential=data, expected_challenge=challenge, expected_rp_id=where.rp_id,
            expected_origin=list(where.origins), credential_public_key=bytes(row.public_key),
            credential_current_sign_count=row.sign_count, require_user_verification=user_id is None)
    except Exception:  # falsche Unterschrift, fremde Adresse, zurückgedrehter Zähler (Kopie des Schlüssels) …
        return None
    handle = (data.get("response") or {}).get("userHandle")
    if user_id is None and handle and _b64url(handle) != str(row.user_id).encode():
        return None
    await conn.execute(text(
        "UPDATE webauthn_credentials SET sign_count = :n, last_used_at = now(), synced = :s WHERE id = :id"),
        {"n": verified.new_sign_count, "s": verified.credential_backed_up, "id": row.id})
    return row.user_id, row.name


def _b64url(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


# --- Entfernen --------------------------------------------------------------------------------------------

async def remove(conn: AsyncConnection, user_id: int, credential: int) -> str | None:
    """Einen Schlüssel des Kontos entfernen. Liefert seinen Namen, None: Den gibt es an diesem Konto nicht."""
    return (await conn.execute(text("DELETE FROM webauthn_credentials WHERE id = :c AND user_id = :u RETURNING name"),
                               {"c": credential, "u": user_id})).scalar_one_or_none()


async def remove_all(conn: AsyncConnection, user_id: int) -> int:
    return len((await conn.execute(text("DELETE FROM webauthn_credentials WHERE user_id = :u RETURNING id"),
                                   {"u": user_id})).all())


def new_key() -> str:
    return secrets.token_urlsafe(32)
