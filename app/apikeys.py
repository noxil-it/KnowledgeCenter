"""API-Schlüssel: Zugang anderer Programme zur Schnittstelle /api/v1.

Ein Schlüssel handelt als ein Konto. Das ist ein vorhandener Benutzer oder ein Dienstkonto, das nur für die
Schnittstelle besteht (`users.auth_provider = 'api'`: ohne Kennwort, meldet sich nie an der Oberfläche an). Was ein
Schlüssel darf, bestimmt deshalb dasselbe wie bei jedem Benutzer: Standardgruppe, Gruppen, einzeln vergebene Rechte,
Module, Rechte in Bereichen (app/access.py). Dazu kann ein Schlüssel auf Lesen beschränkt sein und ablaufen.

Der Schlüssel selbst ist ein Zufallswert und wird nur einmal gezeigt, direkt nach dem Anlegen. In der Datenbank
steht sein SHA-256; ein Abzug der Tabelle reicht also nicht für den Zugang.
"""

import hashlib
import re
import secrets
from dataclasses import dataclass, replace
from datetime import date

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.access import RIGHTS_SQL, SERVICE_PROVIDER, closed_modules, module_states
from app.auth.service import _USER_COLUMNS, Session, user_from_row
from app.digits import is_number
from app.logsetup import client_ip_var

API_PREFIX = "/api/v1"
TOKEN_PREFIX = "kc_"  # daran erkennt man einen Schlüssel dieser Anwendung, etwa in einer Konfigurationsdatei
SERVICE = SERVICE_PROVIDER  # users.auth_provider eines Dienstkontos
SERVICE_ROLES = ("leser", "redakteur")  # Dienstkonten werden nie Administratoren


class ApiKeyError(ValueError):
    """Ungültige Angabe beim Anlegen, mit einer Meldung für die Oberfläche."""


@dataclass(frozen=True)
class Access:
    """Was eine Anfrage mit einem gültigen Schlüssel mitbringt. Die Grenzen sind die eigenen des Schlüssels
    (Anfragen je Minute; None: die Vorgabe der Verwaltung, 0: unbegrenzt)."""
    session: Session
    read_only: bool
    key_id: int
    rate_limit: int | None
    search_limit: int | None


def limit_from(raw: str, what: str) -> int | None:
    """Eigene Grenze aus einem Formularfeld: leer heißt Vorgabe."""
    raw = (raw or "").strip()
    if not raw:
        return None
    if not is_number(raw) or int(raw) > 100_000:
        raise ApiKeyError(f"{what}: Bitte eine Zahl von 0 bis 100000 oder leer lassen.")
    return int(raw)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def token_from(headers) -> str | None:
    """Der Schlüssel aus der Anfrage: `Authorization: Bearer <Schlüssel>` oder `X-API-Key: <Schlüssel>`."""
    scheme, _, value = headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and value.strip():
        return value.strip()
    return headers.get("x-api-key", "").strip() or None


# Ein Konto aus dem Verzeichnis bekommt Gruppen, Rolle und Windows-Kennungen bei der Anmeldung der Person. Ein
# Schlüssel für ein solches Konto meldet sich nie an: Er arbeitete sonst ohne Ende mit dem Stand von damals, auch
# nachdem die Person eine Gruppe verloren hat. Deshalb ruht er, wenn die letzte Anmeldung zu lange her ist (C-180).
DORMANT_SQL = ("(:login_days > 0 AND u.auth_provider IN ('ldap', 'oidc') AND (u.last_login_at IS NULL "
               "OR u.last_login_at < now() - make_interval(days => :login_days)))")


async def session_for(conn: AsyncConnection, token: str, login_days: int = 0) -> Access | None:
    """Sitzung für eine Anfrage mit diesem Schlüssel, ob er nur lesen darf, und seine Grenzen. None: Den Schlüssel
    gibt es nicht, er ist gesperrt oder abgelaufen, sein Konto ist gesperrt, oder er ruht (DORMANT_SQL;
    login_days: Einstellung api_key_login_days)."""
    hashed = hash_token(token)
    row = (await conn.execute(text(
        f"SELECT {_USER_COLUMNS}, {RIGHTS_SQL} AS rights, k.id AS key_id, k.read_only, k.rate_limit, "
        "k.search_limit, (k.last_used_at IS NULL OR k.last_used_at < now() - interval '1 minute') AS stale "
        "FROM api_keys k JOIN users u ON u.id = k.user_id WHERE k.token_hash = :t AND k.active AND u.active "
        f"AND (k.expires_on IS NULL OR k.expires_on >= current_date) AND NOT {DORMANT_SQL}"),
        {"t": hashed, "login_days": login_days})).one_or_none()
    if row is None:
        return None
    if row.stale:  # nicht bei jeder Anfrage schreiben
        await conn.execute(text("UPDATE api_keys SET last_used_at = now(), last_used_ip = :ip WHERE id = :k"),
                           {"ip": client_ip_var.get()[:64], "k": row.key_id})
    user = user_from_row(row)
    closed = closed_modules(await module_states(conn), user.role == "admin", user.rights)
    return Access(Session(replace(user, closed=closed), "", f"api:{row.key_id}"), row.read_only, row.key_id,
                  row.rate_limit, row.search_limit)


async def _service_account(conn: AsyncConnection, name: str, role: str) -> int:
    """Dienstkonto für einen Schlüssel anlegen: ein Konto ohne Kennwort, das nur über die Schnittstelle handelt."""
    if role not in SERVICE_ROLES:
        raise ApiKeyError("Ein Dienstkonto gehört zu den Lesern oder den Redakteuren.")
    plain = name.lower().translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}))
    slug = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:40] or "schluessel"
    username, number = f"api-{slug}", 1
    while (await conn.execute(text("SELECT 1 FROM users WHERE username = :u"), {"u": username})).first():
        number += 1
        username = f"api-{slug}-{number}"
    return (await conn.execute(text(
        "INSERT INTO users (username, plain_name, role, auth_provider) VALUES (:u, :n, :r, :p) RETURNING id"),
        {"u": username, "n": name, "r": role, "p": SERVICE})).scalar_one()


async def create(conn: AsyncConnection, *, name: str, user_id: int | None, role: str = "leser", read_only: bool = False,
                 expires_on: date | None = None, created_by: int | None = None, rate_limit: int | None = None,
                 search_limit: int | None = None) -> tuple[int, str]:
    """Schlüssel anlegen. Ohne `user_id` entsteht ein Dienstkonto mit dem Namen des Schlüssels in der Standardgruppe
    `role`. Liefert die Nummer und den Schlüssel im Klartext; er lässt sich danach nicht mehr auslesen."""
    name = " ".join(name.split())[:80]
    if not name:
        raise ApiKeyError("Bitte einen Namen für den Schlüssel angeben.")
    if expires_on is not None and expires_on < date.today():
        raise ApiKeyError("Das Ablaufdatum liegt in der Vergangenheit.")
    if user_id is None:
        user_id = await _service_account(conn, name, role)
    elif not (await conn.execute(text("SELECT 1 FROM users WHERE id = :u AND active"), {"u": user_id})).first():
        raise ApiKeyError("Dieses Konto gibt es nicht oder es ist gesperrt.")
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    key_id = (await conn.execute(text(
        "INSERT INTO api_keys (name, prefix, token_hash, user_id, read_only, expires_on, created_by, rate_limit, "
        "search_limit) VALUES (:n, :p, :h, :u, :ro, :x, :by, :rl, :sl) RETURNING id"),
        {"n": name, "p": token[:len(TOKEN_PREFIX) + 5], "h": hash_token(token), "u": user_id, "ro": read_only,
         "x": expires_on, "by": created_by, "rl": rate_limit, "sl": search_limit})).scalar_one()
    return key_id, token


async def list_keys(conn: AsyncConnection, login_days: int = 0) -> list[dict]:
    rows = (await conn.execute(text(
        "SELECT k.id, k.name, k.prefix, k.read_only, k.active, k.expires_on, k.created_at, k.last_used_at, "
        "k.rate_limit, k.search_limit, k.last_used_ip, k.user_id, u.username, u.display_name, u.role, u.active AS user_active, "
        f"u.auth_provider = '{SERVICE}' AS service, c.display_name AS created_name, "
        f"k.expires_on IS NOT NULL AND k.expires_on < current_date AS expired, {DORMANT_SQL} AS dormant "
        "FROM api_keys k JOIN users u ON u.id = k.user_id LEFT JOIN users c ON c.id = k.created_by "
        "ORDER BY lower(k.name), k.id"), {"login_days": login_days})).mappings().all()
    return [dict(r) for r in rows]


async def accounts(conn: AsyncConnection) -> list[dict]:
    """Aktive Konten, als die ein Schlüssel handeln kann: Benutzer und vorhandene Dienstkonten (für einen zweiten
    Schlüssel, etwa zum Wechseln)."""
    rows = (await conn.execute(text(
        f"SELECT id, username, display_name, auth_provider = '{SERVICE}' AS service FROM users WHERE active "
        "ORDER BY service DESC, lower(plain_name), id"))).mappings().all()
    return [dict(r) for r in rows]


async def set_active(conn: AsyncConnection, key_id: int, active: bool) -> str | None:
    """Schlüssel sperren oder wieder freigeben. Liefert seinen Namen, None: Den Schlüssel gibt es nicht."""
    return (await conn.execute(text("UPDATE api_keys SET active = :a WHERE id = :k RETURNING name"),
                               {"a": active, "k": key_id})).scalar_one_or_none()


async def set_limits(conn: AsyncConnection, key_id: int, rate_limit: int | None, search_limit: int | None) -> str | None:
    """Eigene Grenzen eines Schlüssels setzen (None: Vorgabe). Liefert seinen Namen, None: Den Schlüssel gibt es nicht."""
    return (await conn.execute(text(
        "UPDATE api_keys SET rate_limit = :rl, search_limit = :sl WHERE id = :k RETURNING name"),
        {"rl": rate_limit, "sl": search_limit, "k": key_id})).scalar_one_or_none()


async def delete(conn: AsyncConnection, key_id: int) -> str | None:
    """Schlüssel löschen. Ein Dienstkonto ohne weiteren Schlüssel wird gesperrt; es bleibt als Verfasser dessen
    stehen, was über die Schnittstelle angelegt wurde, bis es jemand löscht (delete_account). Liefert den Namen,
    None: Den Schlüssel gibt es nicht."""
    row = (await conn.execute(text("DELETE FROM api_keys WHERE id = :k RETURNING name, user_id"),
                              {"k": key_id})).one_or_none()
    if row is None:
        return None
    await conn.execute(text(
        f"UPDATE users u SET active = false WHERE u.id = :u AND u.auth_provider = '{SERVICE}' "
        "AND NOT EXISTS (SELECT 1 FROM api_keys k WHERE k.user_id = u.id)"), {"u": row.user_id})
    return row.name


# Wo ein Konto ohne Fremdschlüssel eingetragen ist: als einzelner Benutzer in Rechten und Zielgruppen
_BY_NAME = ("right_grants", "space_access", "ack_audience", "form_recipients")


async def delete_account(conn: AsyncConnection, user_id: int) -> str:
    """Dienstkonto löschen, das keinen Schlüssel mehr hat. Was es über die Schnittstelle angelegt hat, bleibt und
    steht danach ohne Verfasser da; seine Rechte und Einträge in Zielgruppen entfallen. Liefert den Benutzernamen."""
    row = (await conn.execute(text(
        "SELECT u.username, u.auth_provider, EXISTS (SELECT 1 FROM api_keys k WHERE k.user_id = u.id) AS has_keys "
        "FROM users u WHERE u.id = :u FOR UPDATE OF u"), {"u": user_id})).one_or_none()
    if row is None or row.auth_provider != SERVICE:
        raise ApiKeyError("Dieses Dienstkonto gibt es nicht.")
    if row.has_keys:
        raise ApiKeyError("Zuerst die API-Schlüssel dieses Dienstkontos löschen.")
    for table in _BY_NAME:
        await conn.execute(text(f"DELETE FROM {table} WHERE kind = 'benutzer' AND value = :v"), {"v": str(user_id)})
    await conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": user_id})
    return row.username

