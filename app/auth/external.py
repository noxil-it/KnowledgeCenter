"""Benutzer aus einem Verzeichnisdienst (OpenID Connect oder LDAP) anlegen und aktuell halten."""

import logging
import re
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app import titles
from app.auth.service import LAST_ADMIN_SQL, ROLES, User, user_from_row
from shared.ntacl import AD_SIDS_SQL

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
    sid: str | None = None  # die eigene Windows-Kennung (objectSid), daran erkennt die Anmeldung dieselbe Person (C-144)
    group_dns: tuple[str, ...] = ()  # Active Directory: die Gruppen mit ihrem ganzen Eintrag (für map_role)


def normal_dn(dn: str) -> str:
    """Eintrag im Verzeichnis zum Vergleichen: klein, ohne Leerzeichen hinter den Kommas."""
    return re.sub(r"(?<!\\),\s+", ",", dn.strip().lower())


def split_values(value: str) -> set[str]:
    """Gruppen aus einer Einstellung: Namen (oder Objekt-IDs) kommagetrennt – oder ganze Einträge des Verzeichnisses
    („CN=KC-Admins,OU=Gruppen,DC=firma,DC=local“), mehrere davon durch Semikolon getrennt. Der Name allein sagt nicht,
    wo die Gruppe liegt: Wer in irgendeiner OU Gruppen anlegen darf, könnte eine gleichnamige anlegen (C-181)."""
    if ";" in value:
        items = value.split(";")
    else:
        items = [value] if "=" in value else value.split(",")
    return {normal_dn(item) if "=" in item else item.strip().lower() for item in items if item.strip()}


def map_role(groups: tuple[str, ...], admin_groups: str, editor_groups: str, default_role: str,
             dns: tuple[str, ...] = ()) -> str | None:
    """Rolle aus den Gruppen des Benutzers; None heißt: keine Berechtigung für die Anwendung. `dns`: die ganzen
    Einträge der Gruppen (Active Directory), für Einstellungen, die eine Gruppe mit ihrem Ort nennen."""
    member = set(groups) | {normal_dn(dn) for dn in dns}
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
    (noch ohne Kennung) über seine Objekt-ID; sonst das Konto derselben Person aus dem anderen Verzeichnis
    (`linked_account`). role None heißt: nach den Gruppen keine Berechtigung."""
    values = {"p": identity.provider, "x": identity.external_id, "n": identity.display_name or identity.username,
              "e": identity.email, "r": role, "g": list(identity.groups), "oid": identity.object_id,
              "mp": list(identity.m365_principals) if identity.m365_principals is not None else None,
              "sids": list(identity.sids) if identity.sids is not None else None}
    existing = (await conn.execute(
        text("SELECT id, role_fixed FROM users WHERE auth_provider = :p AND (external_id = :x OR (external_id IS NULL "
             "AND m365_oid IS NOT NULL AND m365_oid = CAST(:oid AS text))) ORDER BY external_id IS NULL LIMIT 1"),
        values)).one_or_none()
    if existing is None:
        # dieselbe Person hat schon ein Konto über den anderen Weg (C-144): Das gilt, mit seiner Rolle und seinen Gruppen
        # über die E-Mail-Adresse nur, wen die Gruppen ohnehin zulassen (B-69)
        linked = await linked_account(conn, identity, by_address=role is not None)
        if linked is not None:
            return await _sign_in_linked(conn, identity, linked)
    if role is None and not (existing is not None and existing.role_fixed):
        raise LoginRefused("Ihr Konto ist für diese Anwendung nicht freigeschaltet. Bitte wenden Sie sich an die Verwaltung.")
    if existing is not None:
        row = (await conn.execute(
            # die Gruppen des Verzeichnisses nehmen dem letzten aktiven Administrator die Stufe nicht (C-44)
            text("UPDATE users u SET external_id = :x, plain_name = :n, email = COALESCE(:e, email), "
                 "email_self = email_self AND CAST(:e AS text) IS NULL, "
                 f"role = CASE WHEN role_fixed OR {LAST_ADMIN_SQL} THEN role ELSE CAST(:r AS text) END, groups = :g, "
                 "m365_oid = COALESCE(:oid, m365_oid), m365_principals = COALESCE(CAST(:mp AS text[]), m365_principals), "
                 "m365_principals_at = CASE WHEN CAST(:mp AS text[]) IS NULL THEN m365_principals_at ELSE now() END, "
                 # ein Konto aus Microsoft 365, das auch über das Active Directory angemeldet wird, behält dessen
                 # Windows-Kennungen: Microsoft 365 kennt nur die dorthin abgeglichenen Gruppen (B-43)
                 f"sids = CASE WHEN :p = 'oidc' AND {AD_SIDS_SQL} THEN u.sids ELSE COALESCE(CAST(:sids AS text[]), "
                 "u.sids) END, active = active OR dir_locked_at IS NOT NULL, dir_locked_at = NULL, "
                 "last_login_at = now() WHERE u.id = :id " + RETURNING),
            {**values, "id": existing.id})).one()
    else:
        try:
            async with conn.begin_nested():
                row = (
                    await conn.execute(
                        text("INSERT INTO users (username, plain_name, email, role, auth_provider, external_id, groups, "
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
    if await titles.apply_titles(conn, row.id):  # neues Konto oder neue Adresse: Titel aus Telefonliste/Organigramm
        row = (await conn.execute(text(f"SELECT {RETURNING.removeprefix('RETURNING ')} FROM users WHERE id = :id"),
                                  {"id": row.id})).one()
    if not row.active:
        raise LoginRefused("Ihr Konto ist in dieser Anwendung gesperrt.")
    return user_from_row(row)


# --- Eine Person, ein Konto (C-144) ------------------------------------------------------------------

OTHER = {"oidc": "ldap", "ldap": "oidc"}


async def linked_account(conn: AsyncConnection, identity: ExternalIdentity, *, by_address: bool = True) -> int | None:
    """Konto derselben Person aus dem anderen Verzeichnis (Active Directory ↔ Microsoft 365), oder None.

    Schon verknüpft (user_links, bei Microsoft 365 auch über die Objekt-ID) gilt die Verknüpfung. Sonst zählt die
    eigene Windows-Kennung (SID): Microsoft 365 kennt sie bei Konten, die aus dem Active Directory abgeglichen
    werden, und unter den Kennungen eines Kontos aus dem Active Directory steht sie genau bei diesem. Fehlt sie auf
    einer Seite, zählt die E-Mail-Adresse (bei Microsoft 365 auch der Anmeldename), aber nur eine, die das
    Verzeichnis oder die Verwaltung eingetragen hat: Eine unter „Mein Konto“ selbst eingetragene Adresse
    (email_self) belegt nicht, wem das Konto gehört (B-41). Verknüpft wird nur bei genau
    einem Treffer, nie mit einem Konto, das schon an einer anderen Kennung desselben Wegs hängt, und bei Microsoft
    365 nur für Mitglieder des Mandanten (Gäste und ungeprüfte Anmeldungen nicht).

    Die Adresse ist ein schwächerer Beleg als die SID: Wer im Verzeichnis das Feld für die E-Mail-Adresse eines
    Kontos setzen darf, bestimmt sie. Deshalb führt sie nie in das Konto eines Administrators – dort entsteht ein
    zweites Konto, das die Verwaltung unter „Doppelte Konten“ bewusst zusammenführt – und nur, wenn die Gruppen
    des Verzeichnisses die Person ohnehin zulassen (`by_address`, B-69)."""
    other = OTHER.get(identity.provider)
    if other is None:
        return None
    values = {"p": identity.provider, "x": identity.external_id, "o": other, "oid": identity.object_id,
              "sid": identity.sid}
    found = (await conn.execute(text("SELECT user_id FROM user_links WHERE provider = :p AND external_id = :x"),
                                values)).scalar_one_or_none()
    if found is not None:
        return found
    if identity.provider == "oidc" and identity.object_id:
        found = (await conn.execute(text("SELECT id FROM users WHERE m365_oid = :oid AND auth_provider = :o"),
                                    values)).scalar_one_or_none()
        if found is not None:
            return await _link(conn, identity, found, "Objekt-ID")
    if identity.provider == "oidc" and "org" not in (identity.m365_principals or ()):
        return None
    # noch frei: nicht schon mit einer anderen Kennung desselben Wegs verknüpft; Gäste aus Microsoft 365 nie
    free = ("NOT EXISTS (SELECT 1 FROM user_links k WHERE k.user_id = u.id AND k.provider = :p)"
            + (" AND u.m365_oid IS NULL" if identity.provider == "oidc" else
               " AND (cardinality(u.m365_principals) = 0 OR 'org' = ANY(u.m365_principals))"))
    if identity.sid:
        rows = (await conn.execute(text(
            f"SELECT u.id, {free} AS free FROM users u WHERE u.auth_provider = :o AND :sid = ANY(u.sids)"),
            values)).all()
        if rows:  # die SID entscheidet: dieselbe Person, ob frei oder nicht
            return await _link(conn, identity, rows[0].id, "SID") if len(rows) == 1 and rows[0].free else None
    addresses = sorted({a.strip().lower() for a in (identity.email, identity.username if identity.provider == "oidc"
                                                     else None) if a and "@" in a})
    if not addresses or not by_address:
        return None
    match = "(lower(u.email) = ANY(:a) AND NOT u.email_self)" + (" OR u.username = ANY(:a)" if other == "oidc" else "")
    # mit SID nur Konten, die keine kennen: Kennt das Konto eine und ist es nicht diese, ist es ein anderes
    ids = (await conn.execute(text(
        f"SELECT u.id FROM users u WHERE u.auth_provider = :o AND u.role <> 'admin' AND ({match}) AND {free}"
        + (" AND cardinality(u.sids) = 0" if identity.sid else "")), {**values, "a": addresses})).scalars().all()
    return await _link(conn, identity, ids[0], "E-Mail-Adresse") if len(ids) == 1 else None


async def ad_names(conn: AsyncConnection, user_id: int) -> list[str]:
    """Namen, unter denen ein Konto im Active Directory zu suchen ist: sein Anmeldename, bei einem Namen oder einer
    Adresse mit @ auch der Teil davor. Leer, wenn das Konto weder von dort stammt noch damit verknüpft ist."""
    row = (await conn.execute(text(
        f"SELECT u.username, CASE WHEN u.email_self THEN NULL ELSE u.email END AS email FROM users u "
        f"WHERE u.id = :id AND {AD_SIDS_SQL}"), {"id": user_id})).one_or_none()
    if row is None:
        return []
    names = [row.username, row.username.partition("@")[0], (row.email or "").partition("@")[0]]
    return list(dict.fromkeys(name for name in names if name))


async def is_ad_entry_of(conn: AsyncConnection, user_id: int, identity: ExternalIdentity) -> bool:
    """Gehört der Eintrag aus dem Active Directory zu diesem Konto? Es zählt die Kennung des Eintrags, nicht der
    Name: Unter demselben Namen kann im Verzeichnis jemand anderes stehen."""
    return (await conn.execute(text(
        "SELECT 1 FROM users u WHERE u.id = :id AND ((u.auth_provider = 'ldap' AND u.external_id = :x) OR EXISTS "
        "(SELECT 1 FROM user_links k WHERE k.user_id = u.id AND k.provider = 'ldap' AND k.external_id = :x))"),
        {"id": user_id, "x": identity.external_id})).first() is not None


async def _link(conn: AsyncConnection, identity: ExternalIdentity, user_id: int, by: str) -> int:
    from app import audit

    await conn.execute(text("INSERT INTO user_links (provider, external_id, user_id) VALUES (:p, :x, :u) "
                            "ON CONFLICT DO NOTHING"),
                       {"p": identity.provider, "x": identity.external_id, "u": user_id})
    name = (await conn.execute(text("SELECT username FROM users WHERE id = :u"), {"u": user_id})).scalar_one()
    await audit.record(conn, "benutzer.verknuepft", None, name,
                       weg="Microsoft 365" if identity.provider == "oidc" else "Active Directory", ueber=by)
    log.info("Anmeldung mit vorhandenem Konto verknüpft", extra={"provider": identity.provider, "ueber": by})
    return user_id


async def _sign_in_linked(conn: AsyncConnection, identity: ExternalIdentity, user_id: int) -> User:
    """Anmeldung über den zweiten Weg: Rolle, Gruppen und Name bestimmt weiter das Verzeichnis, aus dem das Konto
    stammt. Microsoft 365 bringt die Rechte für Dateien aus Microsoft 365 mit, das Active Directory die
    Windows-Kennungen für Freigaben. Eine Sperre hebt der zweite Weg nicht auf."""
    values = {"id": user_id, "oid": identity.object_id,
              "mp": list(identity.m365_principals) if identity.m365_principals is not None else None,
              "sids": list(identity.sids) if identity.sids is not None else None}
    if identity.provider == "oidc":
        change = ("m365_oid = CASE WHEN u.m365_oid IS NULL AND NOT EXISTS (SELECT 1 FROM users o WHERE o.m365_oid = "
                  "CAST(:oid AS text)) THEN CAST(:oid AS text) ELSE u.m365_oid END, "
                  "m365_principals = COALESCE(CAST(:mp AS text[]), m365_principals), "
                  "m365_principals_at = CASE WHEN CAST(:mp AS text[]) IS NULL THEN m365_principals_at ELSE now() END")
    else:
        change = "sids = COALESCE(CAST(:sids AS text[]), sids)"
    row = (await conn.execute(text(f"UPDATE users u SET {change}, last_login_at = now() WHERE u.id = :id " + RETURNING),
                              values)).one()
    if not row.active:
        raise LoginRefused("Ihr Konto ist in dieser Anwendung gesperrt.")
    return user_from_row(row)
