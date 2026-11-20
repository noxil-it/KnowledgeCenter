"""Benutzer aus einem Verzeichnisdienst (OpenID Connect oder LDAP) anlegen und aktuell halten."""

import logging
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.auth.service import LAST_ADMIN_SQL, ROLES, User, user_from_row

log = logging.getLogger("kc.auth")


class LoginRefused(Exception):
    """Die Anmeldung am Verzeichnis war erfolgreich, aber der Benutzer darf die Anwendung nicht nutzen.
    Die Meldung ist für die Anmeldeseite bestimmt."""


@dataclass(frozen=True)
class ExternalIdentity:
    provider: str  # oidc | ldap
    external_id: str  # unveränderliche Kennung im Verzeichnis
    username: str
    display_name: str
    email: str | None
    groups: tuple[str, ...]  # klein geschrieben
    object_id: str | None = None  # Microsoft 365: Objekt-ID des Benutzers (oid)
    tenant_id: str | None = None  # Microsoft 365: Mandant (tid)
    m365_principals: tuple[str, ...] | None = None  # None: unverändert lassen
    sids: tuple[str, ...] | None = None  # Windows-Kennungen (shared.ntacl.account_sids); None: unverändert lassen


def split_values(value: str) -> set[str]:
    return {item.strip().lower() for item in value.split(",") if item.strip()}


def map_role(groups: tuple[str, ...], admin_groups: str, editor_groups: str, default_role: str) -> str | None:
    """Rolle aus den Gruppen des Benutzers; None heißt: keine Berechtigung für die Anwendung."""
    member = set(groups)
    if member & split_values(admin_groups):
        return "admin"
    if member & split_values(editor_groups):
        return "redakteur"
    default_role = default_role.strip().lower()
    return default_role if default_role in ROLES else None


def clean_username(value: str) -> str:
    """Benutzername für die Anwendung: klein, nur erlaubte Zeichen, höchstens 64 Zeichen."""
    name = "".join(ch if ch.isalnum() or ch in "._-@" else "_" for ch in value.strip().lower())[:64]
    return name if len(name) >= 2 else (name + "__")[:2]


RETURNING = ("RETURNING id, username, display_name, role, must_change_password, auth_provider, groups, "
             "m365_principals, active, sids")


async def provision(conn: AsyncConnection, identity: ExternalIdentity, role: str | None) -> User:
    """Benutzer zur Anmeldung aus dem Verzeichnis finden oder anlegen; Name und Gruppen folgen dem Verzeichnis bei
    jeder Anmeldung, die Rolle auch, solange die Verwaltung sie nicht fest vergeben hat (role_fixed). Hat der
    Abgleich das Konto gesperrt (dir_locked_at), gibt die Anmeldung es wieder frei: Das Verzeichnis hat es eben
    angenommen. Von Hand gesperrte Konten bleiben gesperrt.

    Gefunden wird der Benutzer über seine Kennung beim Anbieter; ein aus Microsoft 365 vorab übernommener Benutzer
    (noch ohne Kennung) über seine Objekt-ID. role None heißt: nach den Gruppen keine Berechtigung."""
    values = {"p": identity.provider, "x": identity.external_id, "n": identity.display_name or identity.username,
              "e": identity.email, "r": role, "g": list(identity.groups), "oid": identity.object_id,
              "mp": list(identity.m365_principals) if identity.m365_principals is not None else None,
              "sids": list(identity.sids) if identity.sids is not None else None}
    existing = (await conn.execute(
        text("SELECT id, role_fixed FROM users WHERE auth_provider = :p AND (external_id = :x OR (external_id IS NULL "
             "AND m365_oid IS NOT NULL AND m365_oid = CAST(:oid AS text))) ORDER BY external_id IS NULL LIMIT 1"),
        values)).one_or_none()
    if role is None and not (existing is not None and existing.role_fixed):
        raise LoginRefused("Ihr Konto ist für diese Anwendung nicht freigeschaltet. Bitte wenden Sie sich an die Verwaltung.")
    if existing is not None:
        row = (await conn.execute(
            # die Gruppen des Verzeichnisses nehmen dem letzten aktiven Administrator die Stufe nicht (C-44)
            text("UPDATE users u SET external_id = :x, display_name = :n, email = COALESCE(:e, email), "
                 f"role = CASE WHEN role_fixed OR {LAST_ADMIN_SQL} THEN role ELSE CAST(:r AS text) END, groups = :g, "
                 "m365_oid = COALESCE(:oid, m365_oid), m365_principals = COALESCE(CAST(:mp AS text[]), m365_principals), "
                 "m365_principals_at = CASE WHEN CAST(:mp AS text[]) IS NULL THEN m365_principals_at ELSE now() END, "
                 "sids = COALESCE(CAST(:sids AS text[]), sids), "
                 "active = active OR dir_locked_at IS NOT NULL, dir_locked_at = NULL, "
                 "last_login_at = now() WHERE u.id = :id " + RETURNING),
            {**values, "id": existing.id})).one()
    else:
        try:
            async with conn.begin_nested():
                row = (
                    await conn.execute(
                        text("INSERT INTO users (username, display_name, email, role, auth_provider, external_id, groups, "
                             "m365_oid, m365_principals, m365_principals_at, last_login_at, sids) VALUES (:u, :n, :e, :r, :p, "
                             ":x, :g, :oid, COALESCE(CAST(:mp AS text[]), '{}'), CASE WHEN CAST(:mp AS text[]) IS NULL "
                             "THEN NULL ELSE now() END, now(), COALESCE(CAST(:sids AS text[]), '{}')) " + RETURNING),
                        {**values, "u": clean_username(identity.username)},
                    )
                ).one()
        except IntegrityError:
            raise LoginRefused("Zu Ihrem Benutzernamen gibt es in der Anwendung schon ein anderes Konto. "
                               "Bitte wenden Sie sich an die Verwaltung.") from None
        log.info("Benutzer aus dem Verzeichnis angelegt", extra={"provider": identity.provider, "role": role})
    if not row.active:
        raise LoginRefused("Ihr Konto ist in dieser Anwendung gesperrt.")
    return user_from_row(row)
