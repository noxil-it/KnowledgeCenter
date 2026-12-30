"""Doppelte Konten zusammenführen (C-144): dieselbe Person mit einem Konto aus dem Active Directory und einem aus
Microsoft 365, entstanden, bevor die Anmeldung beide Wege einem Konto zuordnete (app.auth.external.linked_account).

Das ältere Konto bleibt. Alles, was am anderen hängt (Favoriten, Gruppen, Lesestände, Aufgaben, Verantwortung …),
geht darauf über; steht dasselbe schon am bleibenden Konto (beide hatten denselben Favoriten), fällt die Kopie weg.
Danach führt die Anmeldung über beide Wege in das bleibende Konto (user_links, Objekt-ID).
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.auth.service import LAST_ADMIN_MESSAGE

UNIQUE_VIOLATION = "23505"


class MergeError(RuntimeError):
    """Zusammenführen nicht möglich, mit einer Meldung für die Oberfläche."""


@dataclass(frozen=True)
class Account:
    id: int
    username: str
    display_name: str  # mit Titel
    plain_name: str  # ohne Titel (Sortierung)
    email: str | None
    auth_provider: str
    created_at: datetime
    last_login_at: datetime | None
    role: str = "leser"


@dataclass(frozen=True)
class Pair:
    keep: Account  # das ältere Konto, es bleibt
    drop: Account


COLUMNS = "id, username, display_name, plain_name, email, auth_provider, created_at, last_login_at, role"


async def duplicate_pairs(conn: AsyncConnection) -> list[Pair]:
    """Konten aus Active Directory und Microsoft 365 mit derselben E-Mail-Adresse (bei Microsoft 365 auch als
    Anmeldename). Nur eindeutige Paare: Steht ein Konto in mehreren, entscheidet niemand für die Verwaltung.
    Selbst eingetragene Adressen zählen nicht (B-41)."""
    found = (await conn.execute(text(
        "SELECT o.id AS oidc, l.id AS ldap FROM users o JOIN users l ON o.auth_provider = 'oidc' "
        "AND l.auth_provider = 'ldap' AND l.email IS NOT NULL AND l.email <> '' AND NOT l.email_self "
        "AND ((lower(l.email) = lower(o.email) AND NOT o.email_self) OR lower(l.email) = o.username)"))).all()
    oidc = [r.oidc for r in found]
    ldap = [r.ldap for r in found]
    unique = [r for r in found if oidc.count(r.oidc) == 1 and ldap.count(r.ldap) == 1]
    if not unique:
        return []
    rows = (await conn.execute(text(f"SELECT {COLUMNS} FROM users WHERE id = ANY(:ids)"),
                               {"ids": [i for r in unique for i in (r.oidc, r.ldap)]})).mappings()
    accounts = {r["id"]: Account(**r) for r in rows}
    pairs = []
    for r in unique:
        a, b = sorted((accounts[r.oidc], accounts[r.ldap]), key=lambda x: (x.created_at, x.id))
        pairs.append(Pair(keep=a, drop=b))
    return sorted(pairs, key=lambda p: p.keep.plain_name.lower())


async def _references(conn: AsyncConnection) -> list[tuple[str, str]]:
    """Alle Spalten, die auf users.id verweisen (Tabelle, Spalte), aus dem Katalog: so auch künftige Tabellen."""
    return [(r.tbl, r.col) for r in await conn.execute(text(
        "SELECT c.conrelid::regclass::text AS tbl, a.attname AS col FROM pg_constraint c "
        "JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1] "
        "WHERE c.contype = 'f' AND c.confrelid = 'users'::regclass AND cardinality(c.conkey) = 1 "
        "ORDER BY 1, 2"))]


def _unique_violation(exc: IntegrityError) -> bool:
    return getattr(exc.orig, "sqlstate", None) == UNIQUE_VIOLATION


async def _move(conn: AsyncConnection, table: str, column: str, keep: int, drop: int) -> None:
    """Verweise einer Spalte vom einen Konto aufs andere. Gibt es denselben Eintrag schon am bleibenden Konto
    (eindeutiger Schlüssel), fällt der des anderen weg."""
    col = '"' + column.replace('"', '""') + '"'
    values = {"keep": keep, "drop": drop}
    try:
        async with conn.begin_nested():
            await conn.execute(text(f"UPDATE {table} SET {col} = :keep WHERE {col} = :drop"), values)
        return
    except IntegrityError as exc:
        if not _unique_violation(exc):
            raise
    for ctid in (await conn.execute(text(f"SELECT ctid::text FROM {table} WHERE {col} = :drop"), values)).scalars():
        try:
            async with conn.begin_nested():
                await conn.execute(text(f"UPDATE {table} SET {col} = :keep WHERE ctid = CAST(:c AS tid)"),
                                   {**values, "c": ctid})
        except IntegrityError as exc:
            if not _unique_violation(exc):
                raise
            await conn.execute(text(f"DELETE FROM {table} WHERE ctid = CAST(:c AS tid)"), {"c": ctid})


async def merge(conn: AsyncConnection, pair: Pair) -> None:
    """Das jüngere Konto ins ältere überführen (in der Transaktion des Aufrufers)."""
    keep, drop = pair.keep.id, pair.drop.id
    rows = {r.id: r for r in await conn.execute(text(
        "SELECT id, auth_provider, external_id, role, role_fixed, active, m365_oid, m365_principals, "
        "m365_principals_at, sids, email FROM users WHERE id IN (:keep, :drop) ORDER BY id FOR UPDATE"),
        {"keep": keep, "drop": drop})}
    if len(rows) != 2:
        raise MergeError("Eines der Konten gibt es nicht mehr.")
    old, new = rows[keep], rows[drop]
    # von Hand fest vergebene Gruppe geht mit, wenn das bleibende Konto keine hat
    role, fixed = (new.role, True) if new.role_fixed and not old.role_fixed else (old.role, old.role_fixed)
    if new.role == "admin" and new.active and not (role == "admin" and old.active) and not (await conn.execute(text(
            "SELECT 1 FROM users WHERE role = 'admin' AND active AND id NOT IN (:keep, :drop)"),
            {"keep": keep, "drop": drop})).first():
        raise MergeError(LAST_ADMIN_MESSAGE)
    await conn.execute(text("DELETE FROM sessions WHERE user_id = :drop"), {"drop": drop})
    for table, column in await _references(conn):
        await _move(conn, table, column, keep, drop)
    # Anträge führen zwei Verweise ohne Fremdschlüssel: bei wem ein Antrag lag, und wer in einer „Auswahl mit
    # Zuständigen“ über einen Eintrag der eigenen Liste entscheidet
    await conn.execute(text(
        "UPDATE form_responses SET held_by = ARRAY(SELECT DISTINCT x FROM unnest(array_replace(held_by, "
        "CAST(:drop AS integer), CAST(:keep AS integer))) x ORDER BY 1) WHERE CAST(:drop AS integer) = ANY(held_by)"),
        {"keep": keep, "drop": drop})
    await conn.execute(text(
        "UPDATE form_questions SET config = jsonb_set(config, '{owners}', (SELECT jsonb_object_agg(o.key, CASE WHEN "
        "o.value = to_jsonb(CAST(:drop AS integer)) THEN to_jsonb(CAST(:keep AS integer)) ELSE o.value END) "
        "FROM jsonb_each(config -> 'owners') o)) WHERE jsonb_typeof(config -> 'owners') = 'object' "
        "AND config -> 'owners' <> '{}'"), {"keep": keep, "drop": drop})
    # der Weg des anderen Kontos führt künftig ins bleibende
    if new.external_id:
        await conn.execute(text("INSERT INTO user_links (provider, external_id, user_id) VALUES (:p, :x, :keep) "
                                "ON CONFLICT (provider, external_id) DO UPDATE SET user_id = EXCLUDED.user_id"),
                           {"p": new.auth_provider, "x": new.external_id, "keep": keep})
    await conn.execute(text("UPDATE users SET m365_oid = NULL WHERE id = :drop"), {"drop": drop})
    # erst das bleibende Konto (auch seine Gruppe), dann das andere löschen: Der Auslöser für den letzten
    # Administrator prüft nach jeder Anweisung
    await conn.execute(text(
        "UPDATE users SET role = :r, role_fixed = :f, m365_oid = COALESCE(m365_oid, CAST(:oid AS text)), "
        "m365_principals = CASE WHEN cardinality(m365_principals) = 0 THEN CAST(:mp AS text[]) ELSE m365_principals END, "
        "m365_principals_at = COALESCE(m365_principals_at, :mpat), "
        "sids = CASE WHEN cardinality(sids) = 0 THEN CAST(:sids AS text[]) ELSE sids END, "
        "email = COALESCE(NULLIF(email, ''), :e) WHERE id = :keep"),
        {"keep": keep, "r": role, "f": fixed, "oid": new.m365_oid, "mp": list(new.m365_principals),
         "mpat": new.m365_principals_at, "sids": list(new.sids), "e": new.email})
    await conn.execute(text("DELETE FROM users WHERE id = :drop"), {"drop": drop})
