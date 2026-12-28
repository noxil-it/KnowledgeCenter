"""Zwei-Faktor-Anmeldung für lokale Konten: Einmalcodes aus einer Authenticator-App (TOTP, RFC 6238) und
Ersatzcodes (C-57). Die Ersatzcodes gelten auch für Konten, die statt der App einen Passkey oder
Sicherheitsschlüssel hinterlegt haben (app/passkeys.py, C-66).

Der geheime Schlüssel liegt in users.totp_secret, mit SETTINGS_KEY verschlüsselt, wenn einer gesetzt ist
(Vorsatz „enc:“). Ein Code gilt 30 Sekunden, angenommen wird auch der davor und der danach (Uhren gehen nicht
gleich); derselbe Code gilt kein zweites Mal (users.totp_last_step). Ersatzcodes stehen nur als SHA-256 in der
Datenbank und gelten je einmal.
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.digits import is_number
from shared.secretbox import SecretBox

PERIOD_S = 30
DIGITS = 6
WINDOW = 1  # so viele Schritte davor und danach gelten mit
RECOVERY_CODES = 10
ISSUER = "KnowledgeCenter"


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code_at(secret: str, step: int) -> str:
    digest = hmac.new(base64.b32decode(secret, casefold=True), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10 ** DIGITS).zfill(DIGITS)


def matching_step(secret: str, code: str, last_step: int = 0, now: float | None = None) -> int | None:
    """Der Zeitschritt, zu dem der Code passt; None, wenn er falsch, abgelaufen oder schon verbraucht ist."""
    code = "".join(ch for ch in code if is_number(ch))
    if len(code) != DIGITS:
        return None
    current = int((time.time() if now is None else now) // PERIOD_S)
    found = None
    for step in range(current - WINDOW, current + WINDOW + 1):
        if hmac.compare_digest(code_at(secret, step), code) and step > last_step:
            found = step
    return found


def uri(secret: str, username: str) -> str:
    """Adresse für den QR-Code der Authenticator-App."""
    label = quote(f"{ISSUER}:{username}", safe="")
    return (f"otpauth://totp/{label}?secret={secret}&issuer={quote(ISSUER)}&algorithm=SHA1&digits={DIGITS}"
            f"&period={PERIOD_S}")


def qr_svg(secret: str, username: str) -> str:
    import segno

    return segno.make(uri(secret, username), error="m").svg_inline(scale=5, border=2, dark="#000", light="#fff")


def seal(secret: str, box: SecretBox) -> str:
    return "enc:" + box.encrypt(secret) if box.enabled else secret


def unseal(stored: str, box: SecretBox) -> str:
    return box.decrypt(stored[4:]) if stored.startswith("enc:") else stored


def _hash(code: str) -> str:
    return hashlib.sha256("".join(ch for ch in code.lower() if ch.isalnum()).encode()).hexdigest()


def new_recovery_codes() -> tuple[list[str], list[str]]:
    """Neue Ersatzcodes: (zum Anzeigen, zum Speichern)."""
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    codes = ["-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(2)) for _ in range(RECOVERY_CODES)]
    return codes, [_hash(c) for c in codes]


async def begin(conn: AsyncConnection, user_id: int, box: SecretBox) -> str:
    """Einrichtung beginnen: neuen Schlüssel hinterlegen, noch nicht eingeschaltet. Liefert ihn für den QR-Code."""
    secret = new_secret()
    await conn.execute(text("UPDATE users SET totp_secret = :s, totp_last_step = 0 WHERE id = :id AND "
                            "auth_provider = 'local' AND totp_enabled_at IS NULL"), {"s": seal(secret, box), "id": user_id})
    return secret


async def pending_secret(conn: AsyncConnection, user_id: int, box: SecretBox) -> str | None:
    stored = (await conn.execute(text("SELECT totp_secret FROM users WHERE id = :id AND totp_enabled_at IS NULL"),
                                 {"id": user_id})).scalar_one_or_none()
    return unseal(stored, box) if stored else None


async def confirm(conn: AsyncConnection, user_id: int, code: str, box: SecretBox) -> list[str] | None:
    """Einrichtung abschließen, wenn der Code zum hinterlegten Schlüssel passt. Liefert die Ersatzcodes."""
    secret = await pending_secret(conn, user_id, box)
    step = matching_step(secret, code) if secret else None
    if step is None:
        return None
    shown, stored = new_recovery_codes()
    await conn.execute(text("UPDATE users SET totp_enabled_at = now(), totp_last_step = :step, totp_recovery = :r "
                            "WHERE id = :id"), {"step": step, "r": stored, "id": user_id})
    return shown


async def verify(conn: AsyncConnection, user_id: int, code: str, box: SecretBox) -> str | None:
    """Code der App oder Ersatzcode prüfen und verbrauchen. Liefert „code“ oder „ersatzcode“, sonst None. Ersatzcodes
    gelten auch ohne App (Konto mit Passkey oder Sicherheitsschlüssel)."""
    row = (await conn.execute(text("SELECT totp_secret, totp_last_step, totp_recovery, totp_enabled_at FROM users "
                                   "WHERE id = :id FOR UPDATE"), {"id": user_id})).one_or_none()
    if row is None:
        return None
    if row.totp_enabled_at is not None and row.totp_secret:
        step = matching_step(unseal(row.totp_secret, box), code, row.totp_last_step or 0)
        if step is not None:
            await conn.execute(text("UPDATE users SET totp_last_step = :s WHERE id = :id"), {"s": step, "id": user_id})
            return "code"
    hashed = _hash(code)
    if any(hmac.compare_digest(hashed, known) for known in row.totp_recovery or []):
        await conn.execute(text("UPDATE users SET totp_recovery = array_remove(totp_recovery, :h) WHERE id = :id"),
                           {"h": hashed, "id": user_id})
        return "ersatzcode"
    return None


async def renew_recovery(conn: AsyncConnection, user_id: int) -> list[str]:
    """Neue Ersatzcodes; die alten gelten nicht mehr. Der Aufrufer stellt sicher, dass ein zweiter Faktor besteht."""
    shown, stored = new_recovery_codes()
    await conn.execute(text("UPDATE users SET totp_recovery = :r WHERE id = :id"), {"r": stored, "id": user_id})
    return shown


async def first_recovery(conn: AsyncConnection, user_id: int) -> list[str] | None:
    """Ersatzcodes für ein Konto, das noch keine hat (erster Schlüssel ohne App); None: Es hat schon welche."""
    left = (await conn.execute(text("SELECT cardinality(totp_recovery) FROM users WHERE id = :id FOR UPDATE"),
                               {"id": user_id})).scalar_one()
    return None if left else await renew_recovery(conn, user_id)


async def disable(conn: AsyncConnection, user_id: int) -> bool:
    """App abschalten. Die Ersatzcodes bleiben, solange noch ein Schlüssel hinterlegt ist."""
    return (await conn.execute(text(
        "UPDATE users u SET totp_secret = NULL, totp_enabled_at = NULL, totp_last_step = 0, totp_recovery = CASE WHEN "
        "EXISTS (SELECT 1 FROM webauthn_credentials w WHERE w.user_id = u.id) THEN totp_recovery ELSE '{}' END "
        "WHERE id = :id AND (totp_enabled_at IS NOT NULL OR totp_secret IS NOT NULL) RETURNING id"),
        {"id": user_id})).first() is not None


async def drop_unused_recovery(conn: AsyncConnection, user_id: int) -> None:
    """Ersatzcodes entfernen, wenn kein zweiter Faktor mehr besteht (letzter Schlüssel entfernt, keine App)."""
    await conn.execute(text(
        "UPDATE users u SET totp_recovery = '{}' WHERE u.id = :id AND u.totp_enabled_at IS NULL AND NOT EXISTS "
        "(SELECT 1 FROM webauthn_credentials w WHERE w.user_id = u.id)"), {"id": user_id})
