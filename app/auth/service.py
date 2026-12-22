"""Benutzer, Kennwörter und Sitzungen.

Kennwörter werden mit Argon2id gespeichert. Der Sitzungs-Cookie enthält einen Zufallswert; in der
Datenbank steht nur dessen SHA-256, ein Abzug der Tabelle reicht also nicht zum Anmelden.
"""

import asyncio
import hashlib
import logging
import secrets
import time
from dataclasses import dataclass, replace

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.access import HAS_REVIEWS_SQL, RIGHTS_SQL, closed_modules, module_states
from app.config import Settings
from app.news import UNREAD_SQL
from app.notify import single_address

log = logging.getLogger("kc.auth")

# Stufe am Konto (users.role), aufsteigend: jede darf, was die vorherige darf. In der Oberfläche sind das die
# Standardgruppen (app.access.STANDARD_GROUPS); ROLE_LABELS sind deren Namen, solange niemand sie umbenannt hat.
ROLES = ("leser", "redakteur", "admin")
ROLE_LABELS = {"leser": "Leser", "redakteur": "Redakteure", "admin": "Administratoren"}
# Es bleibt immer mindestens ein aktiver Administrator (C-44). SQL-Bedingung für eine Zeile `u` aus users: Sie ist der
# letzte, es gibt also keinen anderen aktiven. Zusätzlich sichert ein Auslöser in der Datenbank (Migration 0037).
LAST_ADMIN_SQL = ("(u.role = 'admin' AND u.active AND NOT EXISTS (SELECT 1 FROM users o WHERE o.role = 'admin' "
                  "AND o.active AND o.id <> u.id))")
LAST_ADMIN_MESSAGE = "Es muss immer mindestens einen aktiven Administrator geben."

_hasher = PasswordHasher()
# Gleicher Aufwand, wenn es den Benutzer nicht gibt: sonst verrät die Antwortzeit gültige Namen
_DUMMY_HASH = _hasher.hash("kein-benutzer")


@dataclass(frozen=True)
class User:
    id: int
    username: str
    display_name: str
    role: str
    must_change_password: bool = False
    auth_provider: str = "local"  # local | oidc | ldap
    groups: tuple[str, ...] = ()  # Gruppen aus dem Verzeichnis, klein geschrieben
    m365_principals: tuple[str, ...] = ()  # Kennungen für Dokumente aus Microsoft 365 (u:…, g:…, org)
    rights: frozenset[str] = frozenset()  # einzeln vergebene Rechte (app.access); Administratoren haben alle
    closed: frozenset[str] = frozenset()  # Module, die diese Person nicht sieht (aus oder im Testbetrieb)
    totp: bool = False  # Authenticator-App eingerichtet (nur lokale Konten)
    keys: bool = False  # Passkey oder Sicherheitsschlüssel hinterlegt (app/passkeys.py)
    totp_due: bool = False  # sie ist Pflicht und fehlt noch: bis dahin sind die anderen Seiten gesperrt
    sids: tuple[str, ...] = ()  # Windows-Kennungen (SID) für Freigaben mit Rechten je Datei
    lang: str = ""  # gewählte Sprache der Oberfläche: de, en; leer: die des Browsers
    theme: str = ""  # gewählter Farbmodus: system, light, dark; leer: noch nichts gewählt (gilt wie system)

    def has(self, role: str) -> bool:
        return ROLES.index(self.role) >= ROLES.index(role)

    @property
    def second_factor(self) -> bool:
        """Nach dem Kennwort folgt ein zweiter Schritt: Code der App oder ein hinterlegter Schlüssel."""
        return self.totp or self.keys

    def can(self, right: str) -> bool:
        return self.role == "admin" or right in self.rights

    def sees(self, module: str) -> bool:
        return module not in self.closed

    @property
    def roles(self) -> tuple[str, ...]:
        """Alle Rollen, die dieser Benutzer erfüllt (für die Sichtbarkeit von Quellen)."""
        return ROLES[: ROLES.index(self.role) + 1]


@dataclass(frozen=True)
class Session:
    user: User
    csrf_token: str
    token_hash: str
    unread: int = 0  # ungelesene Mitteilungen, für die Marke in der Seitenleiste
    news_unread: int = 0  # neue Nachrichten, ebenfalls für die Seitenleiste
    has_reviews: bool = False  # verantwortlich oder Prüfer bei mindestens einem Dokument


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def password_problem(password: str, settings: Settings) -> str | None:
    if len(password) < settings.password_min_length:
        return f"Das Kennwort braucht mindestens {settings.password_min_length} Zeichen."
    if len(password) > 200:
        return "Das Kennwort ist zu lang (höchstens 200 Zeichen)."
    return None


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class LoginThrottle:
    """Sperrt einen Benutzernamen nach mehreren Fehlversuchen für einige Minuten – und eine Adresse, von der in
    einer Minute zu viele Fehlversuche kommen (gleich, unter welchen Namen: sonst ließen sich viele Namen mit
    je wenigen Kennwörtern durchprobieren).

    Wer sich vor kurzem richtig angemeldet hat, kommt auch von einer gesperrten Adresse durch: Hinter einem
    Reverse-Proxy oder einem gemeinsamen Internetzugang teilen sich viele Personen eine Adresse, und ein Angriff von
    dort soll sie nicht aussperren. Für ihren Namen gilt weiter die Sperre je Name.

    Die Zähler liegen im Arbeitsspeicher des App-Prozesses; nach einem Neustart beginnen sie neu.
    """

    MAX_NAMES = 10_000
    KNOWN_SECONDS = 12 * 3600  # so lange gilt ein Name nach einer gelungenen Anmeldung als bekannt

    def __init__(self, max_failures: int, lock_minutes: int, address_failures: int = 0):
        self.max_failures = max_failures
        self.lock_seconds = lock_minutes * 60
        self.address_failures = address_failures  # je Minute und Adresse; 0: nicht zählen
        self._failures: dict[str, tuple[int, float]] = {}
        self._address: dict[str, tuple[int, float]] = {}  # Adresse → (Fehlversuche, Beginn der Minute)
        self._address_locked: dict[str, float] = {}  # Adresse → gesperrt bis
        self._known: dict[str, float] = {}  # Name → zuletzt richtig angemeldet

    def locked(self, username: str) -> bool:
        count, since = self._failures.get(username, (0, 0.0))
        if count >= self.max_failures and time.monotonic() - since < self.lock_seconds:
            return True
        if count and time.monotonic() - since >= self.lock_seconds:
            self._failures.pop(username, None)
        return False

    def address_locked(self, address: str, username: str) -> bool:
        until = self._address_locked.get(address)
        if until is None:
            return False
        now = time.monotonic()
        if now >= until:
            del self._address_locked[address]
            return False
        return now - self._known.get(username, -self.KNOWN_SECONDS) >= self.KNOWN_SECONDS

    def failed(self, username: str, address: str = "") -> bool:
        """Fehlversuch zählen. Liefert True, wenn die Adresse damit gesperrt wurde."""
        count, _ = self._failures.get(username, (0, 0.0))
        now = time.monotonic()
        self._failures[username] = (count + 1, now)
        if len(self._failures) > self.MAX_NAMES:
            # Begrenzt den Speicher bei massenhaft erfundenen Namen. Es gehen die ältesten Einträge, nicht alle:
            # Sonst ließe sich die Sperre eines Kontos mit einer Flut erfundener Namen aufheben.
            fresh = {name: entry for name, entry in self._failures.items() if now - entry[1] < self.lock_seconds}
            newest = sorted(fresh.items(), key=lambda item: item[1][1], reverse=True)[: self.MAX_NAMES // 2]
            self._failures = dict(newest)
        return self.address_failed(address)

    def address_failed(self, address: str) -> bool:
        """Fehlversuch nur für die Adresse zählen (ohne Namen: abgebrochener Rückruf, nicht anerkanntes Ticket).
        Liefert True, wenn die Adresse damit gesperrt wurde."""
        if not address or self.address_failures <= 0:
            return False
        now = time.monotonic()
        tries, since = self._address.get(address, (0, now))
        if now - since >= 60:
            tries, since = 0, now
        tries += 1
        if tries < self.address_failures:
            self._address[address] = (tries, since)
            if len(self._address) > self.MAX_NAMES:
                self._address.clear()
            return False
        self._address.pop(address, None)
        if len(self._address_locked) >= self.MAX_NAMES:
            self._address_locked.clear()
        self._address_locked[address] = now + self.lock_seconds
        return True

    def forgive(self, username: str) -> None:
        """Einen vorab gezählten Versuch zurücknehmen, weil er richtig war. Frühere Fehlversuche bleiben stehen."""
        count, since = self._failures.get(username, (0, 0.0))
        if count > 1:
            self._failures[username] = (count - 1, since)
        else:
            self._failures.pop(username, None)

    def succeeded(self, username: str) -> None:
        self._failures.pop(username, None)
        if len(self._known) >= self.MAX_NAMES:
            self._known.clear()
        self._known[username] = time.monotonic()


_USER_COLUMNS = ("u.id, u.username, u.display_name, u.role, u.must_change_password, u.auth_provider, u.groups, "
                 "u.m365_principals, u.theme, u.sids, u.totp_enabled_at IS NOT NULL AS totp, u.lang, "
                 "EXISTS (SELECT 1 FROM webauthn_credentials w WHERE w.user_id = u.id) AS has_keys")


def user_from_row(row) -> User:
    return User(row.id, row.username, row.display_name, row.role, row.must_change_password, row.auth_provider,
                tuple(row.groups or ()), tuple(getattr(row, "m365_principals", None) or ()),
                frozenset(getattr(row, "rights", None) or ()), theme=getattr(row, "theme", "") or "",
                sids=tuple(getattr(row, "sids", None) or ()), totp=bool(getattr(row, "totp", False)),
                keys=bool(getattr(row, "has_keys", False)), lang=getattr(row, "lang", "") or "")


async def load_user(conn: AsyncConnection, user_id: int) -> User | None:
    row = (await conn.execute(text(f"SELECT {_USER_COLUMNS} FROM users u WHERE u.id = :id AND u.active"),
                              {"id": user_id})).one_or_none()
    return user_from_row(row) if row else None


async def authenticate(conn: AsyncConnection, username: str, password: str) -> User | None:
    row = (
        await conn.execute(
            text(f"SELECT {_USER_COLUMNS}, u.password_hash FROM users u "
                 "WHERE u.username = :username AND u.active AND u.auth_provider = 'local'"),
            {"username": username.strip().lower()},
        )
    ).one_or_none()
    # Argon2 rechnet absichtlich lange: in einem eigenen Faden, damit währenddessen andere Anfragen laufen
    if not await asyncio.to_thread(verify_password, row.password_hash if row else None, password):
        return None
    if _hasher.check_needs_rehash(row.password_hash):
        await conn.execute(text("UPDATE users SET password_hash = :h WHERE id = :id"),
                           {"h": await asyncio.to_thread(hash_password, password), "id": row.id})
    await conn.execute(text("UPDATE users SET last_login_at = now() WHERE id = :id"), {"id": row.id})
    return user_from_row(row)


async def create_session(conn: AsyncConnection, user_id: int, hours: int) -> str:
    """Legt eine Sitzung an und liefert den Wert für den Cookie."""
    token = secrets.token_urlsafe(32)
    await conn.execute(
        text("INSERT INTO sessions (token_hash, user_id, csrf_token, expires_at) "
             "VALUES (:t, :u, :c, now() + make_interval(hours => :h))"),
        {"t": token_hash(token), "u": user_id, "c": secrets.token_urlsafe(32), "h": hours},
    )
    await conn.execute(text("DELETE FROM sessions WHERE expires_at < now()"))
    return token


async def load_session(conn: AsyncConnection, token: str) -> Session | None:
    """Die Sitzung zum Cookie. Sie endet session_hours nach der Anmeldung, wie ihr Cookie im Browser, und verlängert
    sich nicht mit der Nutzung: Ein kopierter Cookie ließ sich sonst durch regelmäßige Anfragen ohne Ende am Leben
    halten, während der Browser der Person längst abgemeldet war (C-188)."""
    hashed = token_hash(token)
    row = (
        await conn.execute(
            text(f"SELECT {_USER_COLUMNS}, s.csrf_token, s.last_seen_at < now() - interval '5 minutes' AS stale, "
                 "(SELECT count(*) FROM notifications n WHERE n.user_id = u.id AND n.read_at IS NULL) AS unread, "
                 f"{UNREAD_SQL} AS news_unread, {RIGHTS_SQL} AS rights, {HAS_REVIEWS_SQL} AS has_reviews "
                 "FROM sessions s JOIN users u ON u.id = s.user_id "
                 "WHERE s.token_hash = :t AND s.expires_at > now() AND u.active"),
            {"t": hashed},
        )
    ).one_or_none()
    if row is None:
        return None
    if row.stale:  # zuletzt genutzt; nicht bei jeder Anfrage schreiben
        await conn.execute(text("UPDATE sessions SET last_seen_at = now() WHERE token_hash = :t"), {"t": hashed})
    user = user_from_row(row)
    closed = closed_modules(await module_states(conn), user.role == "admin", user.rights)
    return Session(replace(user, closed=closed), row.csrf_token, hashed, row.unread, row.news_unread, row.has_reviews)


async def delete_session(conn: AsyncConnection, hashed: str) -> None:
    await conn.execute(text("DELETE FROM sessions WHERE token_hash = :t"), {"t": hashed})


async def delete_user_sessions(conn: AsyncConnection, user_id: int, keep: str | None = None) -> None:
    await conn.execute(text("DELETE FROM sessions WHERE user_id = :u AND token_hash IS DISTINCT FROM :keep"),
                       {"u": user_id, "keep": keep})


def username_problem(username: str) -> str | None:
    if not 2 <= len(username) <= 64:
        return "Der Benutzername braucht 2 bis 64 Zeichen."
    if not all(ch.isalnum() or ch in "._-@" for ch in username):
        return "Im Benutzernamen sind nur Buchstaben, Ziffern und . _ - @ erlaubt."
    return None


async def create_user(conn: AsyncConnection, *, username: str, display_name: str, email: str | None, role: str,
                      password: str, must_change_password: bool, settings: Settings) -> int:
    """Legt einen lokalen Benutzer an. Bei ungültigen Angaben ValueError mit einer Meldung für die Oberfläche."""
    username = username.strip().lower()
    problem = username_problem(username) or password_problem(password, settings)
    if role not in ROLES:
        problem = problem or "Unbekannte Gruppe."
    if (email or "").strip() and not single_address(email.strip()):
        problem = problem or "Das ist keine gültige E-Mail-Adresse."
    if problem:
        raise ValueError(problem)
    try:
        async with conn.begin_nested():
            return (
                await conn.execute(
                    text("INSERT INTO users (username, plain_name, email, role, password_hash, must_change_password) "
                         "VALUES (:username, :display_name, :email, :role, :hash, :must) RETURNING id"),
                    {"username": username, "display_name": display_name.strip() or username,
                     "email": (email or "").strip() or None, "role": role, "hash": hash_password(password),
                     "must": must_change_password},
                )
            ).scalar_one()
    except IntegrityError:
        raise ValueError("Diesen Benutzernamen gibt es schon.") from None


async def set_password(conn: AsyncConnection, user_id: int, password: str, must_change_password: bool) -> None:
    await conn.execute(
        text("UPDATE users SET password_hash = :h, must_change_password = :must WHERE id = :id"),
        {"h": hash_password(password), "must": must_change_password, "id": user_id},
    )


async def ensure_first_admin(engine: AsyncEngine, settings: Settings) -> bool:
    """Legt beim ersten Start den Administrator aus .env an. Liefert, ob es danach Benutzer gibt."""
    async with engine.begin() as conn:
        if (await conn.execute(text("SELECT count(*) FROM users"))).scalar_one():
            return True
        if not settings.admin_password:
            log.warning("Noch kein Benutzer angelegt: ADMIN_PASSWORD in .env setzen und die App neu starten")
            return False
        try:
            await create_user(conn, username=settings.admin_username, display_name="Administrator", email=None,
                              role="admin", password=settings.admin_password, must_change_password=True,
                              settings=settings)
        except ValueError as exc:
            log.error("Administrator aus .env nicht angelegt: %s", exc)
            return False
        log.info("Ersten Administrator angelegt", extra={"username": settings.admin_username.lower()})
        return True
