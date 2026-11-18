"""Konten mit dem Verzeichnis abgleichen: Wer in Microsoft 365 (Entra ID) oder im Active Directory gesperrt oder
gelöscht ist, wird auch hier gesperrt und abgemeldet (B-12).

Die Anmeldung allein reicht dafür nicht: Ein gesperrtes Konto kann sich zwar nicht neu anmelden, eine laufende
Sitzung verlängert sich aber bei jedem Aufruf. Deshalb prüft ein Hintergrund-Abgleich (app/syncjobs.py) alle
Konten aus den Verzeichnissen:

- Microsoft 365: Konten mit Objekt-ID (m365_oid) über Microsoft Graph (accountEnabled), braucht die App-Registrierung.
- Active Directory: Konten aus der LDAP-Anmeldung über das Dienstkonto (userAccountControl, Bit 2 = gesperrt).

Gesperrt wird mit Vermerk (users.dir_locked_at); nur so gesperrte Konten gibt der Abgleich wieder frei, sobald das
Verzeichnis sie wieder freigibt. Von Hand gesperrte Konten und lokale Konten fasst er nicht an. Antwortet ein
Verzeichnis nicht, liefert es niemanden oder würde auf einmal ein großer Teil gesperrt, bricht der Abgleich ab und
ändert nichts: Eine Störung oder ein falscher Filter darf nicht alle aussperren.
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from app import audit, syncjobs
from app.config import Settings
from app.m365 import GRAPH, M365Error, app_token, tenant_of

log = logging.getLogger("kc.auth")

LDAP_DISABLED = 0x2  # userAccountControl: Konto deaktiviert
MASS_LOCK_MIN = 5  # ab so vielen Sperren auf einmal …
MASS_LOCK_SHARE = 0.5  # … und mehr als diesem Anteil der aktiven Konten einer Quelle bricht der Abgleich ab


class AccountsError(Exception):
    """Abgleich nicht möglich; der Text darf auf die Seite."""


def m365_ready(settings: Settings) -> bool:
    return bool(tenant_of(settings) and settings.oidc_client_id and settings.oidc_client_secret)


def ldap_ready(settings: Settings) -> bool:
    return bool(settings.ldap_url and settings.ldap_base_dn)


# --- Aus den Verzeichnissen lesen ---------------------------------------------------------------------

async def enabled_m365(app) -> set[str]:
    """Objekt-IDs aller Konten des Mandanten, die nicht gesperrt sind (klein geschrieben)."""
    headers = {"Authorization": f"Bearer {await app_token(app)}"}
    url = f"{GRAPH}/users?$select=id,accountEnabled&$top=999"
    seen, enabled = 0, set()
    for _ in range(100):  # höchstens 99.900 Konten
        response = await app.state.http.get(url, headers=headers, timeout=20)
        if response.status_code == 403:
            raise M365Error("Microsoft verweigert das Lesen der Benutzer: unter Anbindungen › Microsoft 365 "
                            "„Schlüssel erneuern“ wählen, das trägt das Recht nach.")
        response.raise_for_status()
        data = response.json()
        for u in data.get("value", []):
            seen += 1
            if u.get("id") and u.get("accountEnabled") is not False:
                enabled.add(u["id"].lower())
        url = data.get("@odata.nextLink")
        if not url:
            break
    else:
        raise AccountsError("Microsoft 365 liefert mehr Konten als erwartet; es wurde niemand gesperrt.")
    if not seen:
        raise AccountsError("Microsoft 365 lieferte keine Konten; es wurde niemand gesperrt.")
    return enabled


def enabled_ldap(authenticator) -> set[str]:
    """Kennungen aller nicht gesperrten Konten unter der Suchbasis, wie die Anmeldung sie speichert (objectGUID,
    sonst der Eintrag klein geschrieben). Seitenweise. Blockiert (Netzwerk)."""
    s = authenticator.settings
    query = s.ldap_user_filter.replace("{username}", "*")
    conn = authenticator._connect(s.ldap_bind_dn, s.ldap_bind_password)
    seen, enabled = 0, set()
    try:
        if not conn.bind():
            raise AccountsError("Das Dienstkonto wurde vom Active Directory abgelehnt; es wurde niemand gesperrt.")
        cookie = None
        for _ in range(1000):
            if not conn.search(s.ldap_base_dn, query, attributes=["objectGUID", "userAccountControl"],
                               paged_size=500, paged_cookie=cookie) and (conn.result or {}).get("result") not in (0, None):
                raise AccountsError("Die Suche im Active Directory ist fehlgeschlagen; es wurde niemand gesperrt.")
            for entry in conn.entries:
                seen += 1
                a = entry.entry_attributes_as_dict
                flags = (a.get("userAccountControl") or [0])[0]
                try:
                    disabled = int(str(flags)) & LDAP_DISABLED
                except ValueError:
                    disabled = 0
                if disabled:
                    continue
                guid = (a.get("objectGUID") or [None])[0]
                enabled.add(entry.entry_dn.lower())
                if guid:
                    enabled.add(str(guid))
            controls = (conn.result or {}).get("controls") or {}
            cookie = ((controls.get("1.2.840.113556.1.4.319") or {}).get("value") or {}).get("cookie")
            if not cookie:
                break
    finally:
        conn.unbind()
    if not seen:
        raise AccountsError("Das Active Directory lieferte keine Konten; es wurde niemand gesperrt.")
    return enabled


# --- Abgleichen ---------------------------------------------------------------------------------------

def _plan(rows, enabled: set[str], label: str) -> tuple[list[int], list[int]]:
    """Wen sperren, wen wieder freigeben. rows: id, key (Kennung im Verzeichnis), active, dir_locked."""
    lock = [r.id for r in rows if r.active and r.key not in enabled]
    unlock = [r.id for r in rows if r.dir_locked and not r.active and r.key in enabled]
    active = sum(1 for r in rows if r.active)
    if len(lock) >= MASS_LOCK_MIN and len(lock) > active * MASS_LOCK_SHARE:
        raise AccountsError(f"Der Abgleich mit {label} würde {len(lock)} von {active} Konten auf einmal sperren. Das "
                            "sieht nach einer Störung oder einer falschen Einstellung aus; es wurde niemand gesperrt. "
                            "Einzelne Konten lassen sich unter Benutzer von Hand sperren.")
    return lock, unlock


async def sync(app) -> dict[str, int]:
    s: Settings = app.state.settings
    async with app.state.engine.connect() as conn:
        m365_rows = (await conn.execute(text(
            "SELECT id, m365_oid AS key, active, dir_locked_at IS NOT NULL AS dir_locked FROM users "
            "WHERE auth_provider = 'oidc' AND m365_oid IS NOT NULL"))).all() if m365_ready(s) else []
        ldap_rows = (await conn.execute(text(
            "SELECT id, external_id AS key, active, dir_locked_at IS NOT NULL AS dir_locked FROM users "
            "WHERE auth_provider = 'ldap' AND external_id IS NOT NULL"))).all() if ldap_ready(s) else []
    # erst alles lesen und prüfen, dann schreiben: Scheitert eine Quelle, ändert sich nichts
    lock, unlock = [], []
    if m365_rows:
        more = _plan(m365_rows, await enabled_m365(app), "Microsoft 365")
        lock, unlock = lock + more[0], unlock + more[1]
    if ldap_rows:
        more = _plan(ldap_rows, await asyncio.to_thread(enabled_ldap, app.state.ldap), "dem Active Directory")
        lock, unlock = lock + more[0], unlock + more[1]
    async with app.state.engine.begin() as conn:
        if lock:
            # nie den letzten aktiven Administrator: Bliebe sonst keiner, lässt der Abgleich die Administratoren unter
            # den zu sperrenden Konten aktiv (C-44)
            locked = (await conn.execute(text(
                "UPDATE users u SET active = false, dir_locked_at = now() WHERE u.id = ANY(:ids) AND u.active "
                "AND (u.role <> 'admin' OR EXISTS (SELECT 1 FROM users o WHERE o.role = 'admin' AND o.active "
                "AND o.id <> ALL(:ids))) RETURNING u.id, u.username"), {"ids": lock})).all()
            if len(locked) < len(lock):
                kept = (await conn.execute(text("SELECT username FROM users WHERE id = ANY(:ids) AND active "
                                                "AND role = 'admin'"), {"ids": lock})).scalars().all()
                if kept:
                    log.warning("Letzter Administrator im Verzeichnis gesperrt; hier bleibt das Konto aktiv",
                                extra={"konten": list(kept)})
            lock = [r.id for r in locked]
            await conn.execute(text("DELETE FROM sessions WHERE user_id = ANY(:ids)"), {"ids": lock})
            for r in locked:
                await audit.record(conn, "benutzer.gesperrt", None, r.username)
        if unlock:
            names = (await conn.execute(text("UPDATE users SET active = true, dir_locked_at = NULL "
                                             "WHERE id = ANY(:ids) AND dir_locked_at IS NOT NULL RETURNING username"),
                                        {"ids": unlock})).scalars().all()
            for name in names:
                await audit.record(conn, "benutzer.freigegeben", None, name)
        await conn.execute(text("INSERT INTO meta (key, value) VALUES ('accounts_synced_at', :v) "
                                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"),
                           {"v": datetime.now(UTC).isoformat()})
    counts = {"geprueft": len(m365_rows) + len(ldap_rows), "gesperrt": len(lock), "freigegeben": len(unlock)}
    if lock or unlock:
        log.info("Konten mit dem Verzeichnis abgeglichen", extra=counts)
    return counts


def next_due(settings: Settings, last: syncjobs.State, now: datetime) -> datetime | None:
    """Alle account_sync_minutes Minuten ab dem letzten Versuch, solange ein Verzeichnis angebunden ist."""
    if not (m365_ready(settings) or ldap_ready(settings)) or settings.account_sync_minutes <= 0:
        return None
    done = [t for t in (last.synced_at, last.tried_at) if t]
    return max(done) + timedelta(minutes=settings.account_sync_minutes) if done else now


JOB = syncjobs.Job("accounts", "Konten", sync, next_due, known_errors=(AccountsError, M365Error))
