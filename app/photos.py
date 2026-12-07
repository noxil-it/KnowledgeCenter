"""Profilbilder aus dem Verzeichnis: Telefonliste und Organigramm zeigen sie anstelle der Initialen.

Abgeschaltet in der Vorgabe (DIRECTORY_PHOTOS, Verwaltung › Anbindungen). Eingeschaltet holt jeder Abgleich von
Telefonliste und Organigramm die Bilder seiner Personen: aus Microsoft 365 über Graph (das Recht User.Read.All hat die
Anwendung schon), aus dem Active Directory das Feld thumbnailPhoto. Je Konto wird höchstens einmal in RECHECK
nachgesehen und je Abgleich höchstens BATCH Konten; der Rest folgt mit dem nächsten Abgleich. Ein Bild liegt in der
Datenbank (directory_photos) und hat eine Version in seiner Adresse, damit der Browser es lange behalten darf.

Bilder sind Beiwerk: Scheitert das Abrufen, gilt der Abgleich trotzdem als gelungen.
"""

import asyncio
import hashlib
import logging
from datetime import UTC, datetime, timedelta

import httpx
from fastapi import HTTPException
from fastapi.responses import Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.m365 import GRAPH, app_token

log = logging.getLogger("kc.photos")
SIZE = "120x120"  # Microsoft 365 hält feste Größen vor; gezeigt werden die Bilder mit höchstens 44 Pixeln Kante
MAX_BYTES = 512 * 1024
RECHECK = timedelta(hours=20)  # so lange gilt, was zuletzt gefunden wurde (auch „kein Bild“)
BATCH = 300  # Konten je Abgleich: begrenzt, wie lange der Knopf „Jetzt abgleichen“ auf die Bilder wartet
PARALLEL = 6
TYPES = ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"))
SKIP = object()  # nicht zu klären (Fehler, Zeitgrenze): beim nächsten Abgleich noch einmal
# Anfügen an eine Abfrage über Personen (p): Bild-Nummer und Version, leer ohne Bild
JOIN = ("LEFT JOIN directory_photos ph ON ph.source = {p}.source AND ph.external_key = {p}.external_key "
        "AND ph.image IS NOT NULL")


def image_type(data: bytes) -> str | None:
    """JPEG oder PNG, am Anfang der Datei erkannt; anderes wird nicht gespeichert."""
    return next((kind for magic, kind in TYPES if data.startswith(magic)), None)


def url(prefix: str, photo_id: int | None, version: int | None) -> str:
    """Adresse eines Bildes unter der Seite, die es zeigt (/telefonliste, /organigramm): Wer das Modul nicht sieht,
    bekommt auch das Bild nicht."""
    return f"{prefix}/bild/{photo_id}?v={version}" if photo_id else ""


async def of_accounts(conn: AsyncConnection) -> tuple[dict[str, tuple[int, int]], dict[str, tuple[int, int]]]:
    """Bilder für Benutzerkonten: (Kennung in Microsoft 365 -> Bild, E-Mail-Adresse klein geschrieben -> Bild), je
    (Nummer, Version). Ein Konto hat kein eigenes Bild; es zeigt das seines Eintrags in Telefonliste oder Organigramm."""
    by_key = {r.external_key: (r.id, r.version) for r in await conn.execute(text(
        "SELECT external_key, id, version FROM directory_photos WHERE source = 'm365' AND image IS NOT NULL"))}
    by_mail = {r.email: (r.id, r.version) for r in await conn.execute(text(
        "SELECT lower(e.email) AS email, d.id, d.version FROM directory_photos d JOIN ("
        "SELECT source, external_key, email FROM phone_entries UNION "
        "SELECT source, external_key, email FROM org_people WHERE NOT hidden) e "
        "ON e.source = d.source AND e.external_key = d.external_key "
        "WHERE d.image IS NOT NULL AND COALESCE(e.email, '') <> '' ORDER BY d.id DESC"))}
    return by_key, by_mail


async def response(conn: AsyncConnection, photo_id: int) -> Response:
    row = (await conn.execute(text("SELECT image, image_type FROM directory_photos WHERE id = :id AND image IS NOT NULL"),
                              {"id": photo_id})).one_or_none()
    if row is None:
        raise HTTPException(404, "Kein Bild")
    # die Adresse trägt die Version: ein neues Bild hat eine neue Adresse
    return Response(bytes(row.image), media_type=row.image_type,
                    headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})


async def _m365(app, keys: list[str]) -> dict:
    headers = {"Authorization": f"Bearer {await app_token(app)}"}
    gate = asyncio.Semaphore(PARALLEL)

    async def one(key: str):
        async with gate:
            try:
                answer = await app.state.http.get(f"{GRAPH}/users/{key}/photos/{SIZE}/$value", headers=headers, timeout=20)
            except httpx.HTTPError:
                return SKIP
        if answer.status_code == 200:
            return answer.content
        return None if answer.status_code == 404 else SKIP  # 404: Das Konto hat kein Bild

    return dict(zip(keys, await asyncio.gather(*(one(key) for key in keys)), strict=True))


def _ldap(authenticator, keys: list[str]) -> dict:
    """thumbnailPhoto je Konto (der Schlüssel ist sein DN). Blockiert (Netzwerk)."""
    from ldap3 import BASE
    from ldap3.core.exceptions import LDAPException

    s = authenticator.settings
    conn = authenticator._connect(s.ldap_bind_dn, s.ldap_bind_password)
    found = {}
    try:
        for key in keys:
            try:
                conn.search(key, "(objectClass=*)", search_scope=BASE, attributes=["thumbnailPhoto"])
            except LDAPException:
                found[key] = SKIP
                continue
            values = conn.entries[0].entry_attributes_as_dict.get("thumbnailPhoto") if conn.entries else None
            data = values[0] if values else None
            found[key] = bytes(data) if isinstance(data, bytes | bytearray) and data else None
    finally:
        conn.unbind()
    return found


async def clear(conn: AsyncConnection) -> int:
    """Alle Bilder löschen (der Schalter wurde ausgeschaltet)."""
    return (await conn.execute(text("DELETE FROM directory_photos"))).rowcount


async def after_sync(app, table: str) -> None:
    """Nach einem Abgleich von Telefonliste (phone_entries) oder Organigramm (org_people): die Bilder der Konten, die
    dort stehen. Wirft nicht."""
    try:
        hidden = " AND NOT hidden AND NOT vacant" if table == "org_people" else ""
        async with app.state.engine.connect() as conn:
            rows = (await conn.execute(text(
                f"SELECT source, external_key FROM {table} WHERE source IN ('m365', 'ldap') "
                f"AND external_key IS NOT NULL{hidden}"))).all()
        if not app.state.settings.directory_photos:
            await refresh(app, "", [])
            return
        for source in sorted({r.source for r in rows}):
            await refresh(app, source, [r.external_key for r in rows if r.source == source])
    except Exception as exc:
        log.error("Profilbilder: Abgleich fehlgeschlagen", exc_info=exc)


async def refresh(app, source: str, keys) -> dict[str, int]:
    """Die Bilder dieser Konten einer Quelle (m365, ldap) auf den Stand bringen. Liefert Zahlen."""
    engine = app.state.engine
    if not app.state.settings.directory_photos:
        async with engine.begin() as conn:
            await clear(conn)
        return {}
    wanted = sorted({key for key in keys if key})
    now = datetime.now(UTC)
    async with engine.connect() as conn:
        known = {r.external_key: r for r in await conn.execute(text(
            "SELECT external_key, sha256, checked_at FROM directory_photos WHERE source = :s"), {"s": source})}
    stale = sorted((key for key in wanted if key in known and known[key].checked_at < now - RECHECK),
                   key=lambda key: known[key].checked_at)
    due = ([key for key in wanted if key not in known] + stale)[:BATCH]
    found: dict = {}
    if due:
        try:
            found = await (_m365(app, due) if source == "m365" else asyncio.to_thread(_ldap, app.state.ldap, due))
        except Exception as exc:  # Verzeichnis nicht erreichbar, Recht fehlt: Die Bilder bleiben, wie sie sind
            log.warning("Profilbilder nicht gelesen", extra={"quelle": source, "grund": str(exc)[:200]})
    changed = 0
    async with engine.begin() as conn:
        for key, data in found.items():
            if data is SKIP:
                continue
            kind = image_type(data) if data and len(data) <= MAX_BYTES else None
            image = data if kind else None
            digest = hashlib.sha256(image).hexdigest() if image else ""
            if key in known and known[key].sha256 == digest:
                await conn.execute(text("UPDATE directory_photos SET checked_at = :now WHERE source = :s AND external_key = :k"),
                                   {"now": now, "s": source, "k": key})
                continue
            changed += 1
            await conn.execute(text(
                "INSERT INTO directory_photos (source, external_key, image, image_type, sha256, checked_at) "
                "VALUES (:s, :k, :i, :t, :h, :now) ON CONFLICT (source, external_key) DO UPDATE SET "
                "image = EXCLUDED.image, image_type = EXCLUDED.image_type, sha256 = EXCLUDED.sha256, "
                "version = directory_photos.version + 1, checked_at = EXCLUDED.checked_at"),
                {"s": source, "k": key, "i": image, "t": kind or "", "h": digest, "now": now})
        # wen weder Telefonliste noch Organigramm mehr zeigen, dessen Bild geht
        removed = (await conn.execute(text(
            "DELETE FROM directory_photos d WHERE NOT EXISTS (SELECT 1 FROM phone_entries e WHERE e.source = d.source "
            "AND e.external_key = d.external_key) AND NOT EXISTS (SELECT 1 FROM org_people p WHERE p.source = d.source "
            "AND p.external_key = d.external_key AND NOT p.hidden)"))).rowcount
    never = [key for key in wanted if key not in known]  # noch nie nachgesehen; was davon offen bleibt, folgt später
    counts = {"geprueft": sum(data is not SKIP for data in found.values()), "geaendert": changed, "entfernt": removed,
              "offen": sum(found.get(key, SKIP) is SKIP for key in never)}
    if counts["geprueft"] or removed:
        log.info("Profilbilder abgeglichen", extra={"quelle": source, **counts})
    return counts
