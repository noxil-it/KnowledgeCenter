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

Derselbe Abgleich legt neue Konten an (C-103, abschaltbar: account_import): Wer im Verzeichnis aktiv ist und sich
nach den Gruppen anmelden dürfte, steht schon vor seiner ersten Anmeldung in der Benutzerliste, damit man bei der
Einrichtung auf ihn verweisen kann. Die erste Anmeldung findet das Konto über die Kennung des Verzeichnisses.
"""

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from app import audit, syncjobs, titles
from app.auth.external import clean_username, map_role
from app.auth.ldap import group_name
from app.config import Settings
from app.m365 import GRAPH, M365Error, app_token, import_users, tenant_of
from app.notify import single_address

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


# --- Gruppen zur Auswahl ------------------------------------------------------------------------------

GROUPS_CACHE_S = 300


async def ldap_groups(app) -> list[tuple[str, str]] | None:
    """Gruppen aus dem Active Directory (Schlüssel, Name) zur Auswahl, fünf Minuten gemerkt. None: nicht angebunden,
    kein Dienstkonto oder gerade nicht lesbar; dann stehen nur die Gruppen zur Wahl, die Benutzer mitgebracht haben."""
    s: Settings = app.state.settings
    if not (ldap_ready(s) and app.state.ldap.enabled and s.ldap_bind_dn):
        return None
    cached = getattr(app.state, "ldap_groups", None)
    stamp = (s.ldap_url, s.ldap_base_dn, s.ldap_bind_dn)
    if cached and cached[0] == stamp and time.monotonic() - cached[1] < GROUPS_CACHE_S:
        return cached[2]
    try:
        groups = await asyncio.to_thread(app.state.ldap.groups)
    except Exception as exc:
        log.warning("Gruppen aus dem Active Directory nicht abrufbar", extra={"error_type": type(exc).__name__})
        return None
    app.state.ldap_groups = (stamp, time.monotonic(), groups)
    return groups


# --- Aus den Verzeichnissen lesen ---------------------------------------------------------------------

async def enabled_m365(app, mails: dict[str, str] | None = None) -> set[str]:
    """Objekt-IDs aller Konten des Mandanten, die nicht gesperrt sind (klein geschrieben). mails: bekommt dabei
    zu jeder Objekt-ID die E-Mail-Adresse, die das Verzeichnis führt (C-191)."""
    headers = {"Authorization": f"Bearer {await app_token(app)}"}
    url = f"{GRAPH}/users?$select=id,accountEnabled,mail&$top=999"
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
                if mails is not None and u.get("mail"):
                    mails[u["id"].lower()] = str(u["mail"]).strip()
        url = data.get("@odata.nextLink")
        if not url:
            break
    else:
        raise AccountsError("Microsoft 365 liefert mehr Konten als erwartet; es wurde niemand gesperrt.")
    if not seen:
        raise AccountsError("Microsoft 365 lieferte keine Konten; es wurde niemand gesperrt.")
    return enabled


def enabled_ldap(authenticator, mails: dict[str, str] | None = None) -> set[str]:
    """Kennungen aller nicht gesperrten Konten unter der Suchbasis, wie die Anmeldung sie speichert (objectGUID,
    sonst der Eintrag klein geschrieben). Seitenweise. Blockiert (Netzwerk). mails: bekommt dabei zu jeder Kennung
    die E-Mail-Adresse, die das Verzeichnis führt (C-191)."""
    s = authenticator.settings
    query = s.ldap_user_filter.replace("{username}", "*")
    conn = authenticator._connect(s.ldap_bind_dn, s.ldap_bind_password)
    seen, enabled = 0, set()
    try:
        if not conn.bind():
            raise AccountsError("Das Dienstkonto wurde vom Active Directory abgelehnt; es wurde niemand gesperrt.")
        cookie = None
        for _ in range(1000):
            if not conn.search(s.ldap_base_dn, query, attributes=["objectGUID", "userAccountControl", "mail"],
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
                mail = (a.get("mail") or [None])[0]
                if mails is not None and mail not in (None, "", b""):
                    for key in (entry.entry_dn.lower(), str(guid) if guid else None):
                        if key:
                            mails[key] = str(mail).strip()
            controls = (conn.result or {}).get("controls") or {}
            cookie = ((controls.get("1.2.840.113556.1.4.319") or {}).get("value") or {}).get("cookie")
            if not cookie:
                break
    finally:
        conn.unbind()
    if not seen:
        raise AccountsError("Das Active Directory lieferte keine Konten; es wurde niemand gesperrt.")
    return enabled


# --- Neue Konten anlegen ------------------------------------------------------------------------------

LDAP_PEOPLE = ["objectGUID", "userAccountControl", "sAMAccountName", "userPrincipalName", "cn", "displayName", "mail",
               "memberOf"]


def ldap_people(authenticator) -> list[dict]:
    """Nicht gesperrte Personen unter der Suchbasis, wie die Anmeldung sie fände: Kennung (objectGUID, sonst der
    Eintrag klein geschrieben), Anmeldename, Name, E-Mail, Gruppen. Gesucht wird mit dem Filter für Benutzer;
    Computerkonten zählen nicht. Seitenweise. Blockiert (Netzwerk)."""
    s = authenticator.settings
    query = f"(&(objectCategory=person){s.ldap_user_filter.replace('{username}', '*')})"
    conn = authenticator._connect(s.ldap_bind_dn, s.ldap_bind_password)
    people = []
    try:
        if not conn.bind():
            raise AccountsError("Das Dienstkonto wurde vom Active Directory abgelehnt; es wurde niemand angelegt.")
        cookie = None
        for _ in range(1000):
            if not conn.search(s.ldap_base_dn, query, attributes=LDAP_PEOPLE, paged_size=500,
                               paged_cookie=cookie) and (conn.result or {}).get("result") not in (0, None):
                raise AccountsError("Die Suche im Active Directory ist fehlgeschlagen; es wurde niemand angelegt.")
            for entry in conn.entries:
                a = entry.entry_attributes_as_dict

                def first(name: str, a: dict = a) -> str:
                    value = a.get(name) or []
                    return str(value[0]).strip() if value and value[0] not in (None, b"") else ""

                try:
                    disabled = int(first("userAccountControl") or 0) & LDAP_DISABLED
                except ValueError:
                    disabled = 0
                username = first("sAMAccountName") or first("userPrincipalName") or first("cn")
                if disabled or not username or username.endswith("$"):
                    continue
                people.append({"key": first("objectGUID") or entry.entry_dn.lower(), "dn": entry.entry_dn.lower(),
                               "username": username, "name": first("displayName") or first("cn") or username,
                               "email": first("mail") or None,
                               "groups": sorted({group_name(str(g)) for g in a.get("memberOf") or []}),
                               "dns": sorted({str(g).lower() for g in a.get("memberOf") or []})})
            controls = (conn.result or {}).get("controls") or {}
            cookie = ((controls.get("1.2.840.113556.1.4.319") or {}).get("value") or {}).get("cookie")
            if not cookie:
                break
    finally:
        conn.unbind()
    return people


async def import_ldap(app) -> dict[str, int]:
    """Personen aus dem Active Directory als Benutzer anlegen, mit der Kennung, die auch die Anmeldung speichert.
    Wer sich nach den Gruppen nicht anmelden dürfte, bleibt draußen; wen es mit derselben E-Mail-Adresse schon aus
    Microsoft 365 gibt, auch (dieselbe Person, nicht zweimal in der Liste). Vorhandene Konten bleiben, wie sie sind."""
    s: Settings = app.state.settings
    people = await asyncio.to_thread(ldap_people, app.state.ldap)
    counts = {"neu": 0, "vorhanden": 0, "belegt": 0}
    async with app.state.engine.begin() as conn:
        known = set((await conn.execute(text(
            "SELECT external_id FROM users WHERE auth_provider = 'ldap' AND external_id IS NOT NULL"))).scalars())
        # ohne Anmeldung über Microsoft 365 sind dessen Konten keine Anmeldung mehr wert (C-143)
        elsewhere = set((await conn.execute(text(
            "SELECT lower(email) FROM users WHERE auth_provider = 'oidc' AND email IS NOT NULL AND NOT email_self"))).scalars()) \
            if app.state.oidc.enabled else set()
        for p in people:
            if p["key"] in known or p["dn"] in known or (p["email"] or "").lower() in elsewhere:
                counts["vorhanden"] += 1
                continue
            role = map_role(tuple(p["groups"]), s.ldap_admin_groups, s.ldap_editor_groups, s.ldap_default_role,
                            tuple(p.get("dns", ())))
            if role is None:
                continue
            created = (await conn.execute(text(
                "INSERT INTO users (username, plain_name, email, role, auth_provider, external_id, groups) "
                "VALUES (:u, :n, :e, :r, 'ldap', :x, :g) ON CONFLICT (username) DO NOTHING RETURNING id"),
                {"u": clean_username(p["username"]), "n": p["name"], "e": p["email"], "r": role, "x": p["key"],
                 "g": p["groups"]})).first()
            counts["neu" if created else "belegt"] += 1
        await titles.apply_titles(conn)  # neue Konten tragen gleich den Titel aus Telefonliste/Organigramm
    return counts


async def import_new(app) -> dict[str, int]:
    """Neue Konten aus den angebundenen Verzeichnissen anlegen. Sind beide angebunden, kommt zuerst das, über das
    die Anmeldung von selbst läuft (mit Kerberos das Active Directory, sonst Microsoft 365); das andere ergänzt
    nur, wen es dort nicht gibt."""
    s: Settings = app.state.settings
    sources = []
    if m365_ready(s) and app.state.oidc.enabled:
        sources.append(("Microsoft 365", lambda: import_users(app, automatic=True)))
    if ldap_ready(s) and app.state.ldap.enabled and s.ldap_bind_dn:
        sources.append(("Active Directory", lambda: import_ldap(app)))
    if app.state.kerberos.enabled:
        sources.reverse()
    total = {"neu": 0, "belegt": 0}
    for label, run in sources:
        counts = await run()
        total = {key: total[key] + counts[key] for key in total}
        if counts["neu"] or counts["belegt"]:
            await audit.record_now(app.state.engine, "benutzer.uebernommen", None, label, neu=counts["neu"],
                                   belegt=counts["belegt"])
            log.info("Neue Konten aus dem Verzeichnis angelegt", extra={"quelle": label, **counts})
    return total


# --- Abgleichen ---------------------------------------------------------------------------------------

async def take_mails(conn, provider: str, mails: dict[str, str]) -> int:
    """E-Mail-Adressen aus dem Verzeichnis an die vorhandenen Konten schreiben (C-191). Die Adresse eines Kontos aus
    Active Directory oder Microsoft 365 führt allein das Verzeichnis; in der Anwendung lässt sie sich nicht ändern.
    Bekommt eine Person dort erst später eine Adresse, steht sie mit dem nächsten Abgleich an ihrem Konto, nicht
    erst mit ihrer nächsten Anmeldung: An der Adresse erkennen Anmeldung und Übernahme dieselbe Person im anderen
    Verzeichnis, und ohne sie bekäme die Person dort ein zweites Konto.

    Das Konto wird über die Kennung des Verzeichnisses gefunden (objectGUID oder Eintrag, Objekt-ID), nie über die
    Adresse. Active Directory: Die Adresse des Verzeichnisses gilt, auch eine geänderte. Microsoft 365: Der
    Abgleich trägt nur eine fehlende oder selbst eingetragene Adresse nach; eine geänderte bringt die Anmeldung mit
    (sie liest die Adresse aus der Anmeldung selbst, und die soll nicht mit diesem Abgleich hin- und herwechseln).
    Nennt das Verzeichnis keine Adresse, bleibt die vorhandene. Liefert die Zahl der geänderten Konten."""
    usable = {key: mail for key, mail in mails.items() if single_address(mail)}
    if not usable:
        return 0
    column, differs = (("m365_oid", "u.email IS NULL") if provider == "oidc" else
                       ("external_id", "lower(coalesce(u.email, '')) <> lower(d.mail)"))
    changed = (await conn.execute(text(
        "UPDATE users u SET email = d.mail, email_self = false "
        "FROM unnest(CAST(:keys AS text[]), CAST(:mails AS text[])) AS d(key, mail) "
        f"WHERE u.auth_provider = :p AND u.{column} = d.key AND (u.email_self OR {differs}) RETURNING u.username, u.email"),
        {"p": provider, "keys": list(usable), "mails": list(usable.values())})).all()
    for row in changed:
        await audit.record(conn, "benutzer.geaendert", None, row.username, email=row.email, quelle="Verzeichnis")
    return len(changed)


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
    m365_mails: dict[str, str] = {}
    ldap_mails: dict[str, str] = {}
    if m365_rows:
        more = _plan(m365_rows, await enabled_m365(app, m365_mails), "Microsoft 365")
        lock, unlock = lock + more[0], unlock + more[1]
    if ldap_rows:
        more = _plan(ldap_rows, await asyncio.to_thread(enabled_ldap, app.state.ldap, ldap_mails),
                     "dem Active Directory")
        lock, unlock = lock + more[0], unlock + more[1]
    async with app.state.engine.begin() as conn:
        # vor dem Anlegen neuer Konten: Die Übernahme erkennt dieselbe Person im anderen Verzeichnis an der Adresse
        addresses = await take_mails(conn, "oidc", m365_mails) + await take_mails(conn, "ldap", ldap_mails)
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
    counts = {"geprueft": len(m365_rows) + len(ldap_rows), "gesperrt": len(lock), "freigegeben": len(unlock),
              "adressen": addresses}
    if lock or unlock or addresses:
        log.info("Konten mit dem Verzeichnis abgeglichen", extra=counts)
    if s.account_import:  # erst nach dem Sperren: Scheitert das Anlegen, gelten die Sperren trotzdem
        counts.update(await import_new(app))
    return counts


def next_due(settings: Settings, last: syncjobs.State, now: datetime) -> datetime | None:
    """Alle account_sync_minutes Minuten ab dem letzten Versuch, solange ein Verzeichnis angebunden ist."""
    if not (m365_ready(settings) or ldap_ready(settings)) or settings.account_sync_minutes <= 0:
        return None
    done = [t for t in (last.synced_at, last.tried_at) if t]
    return max(done) + timedelta(minutes=settings.account_sync_minutes) if done else now


JOB = syncjobs.Job("accounts", "Konten", sync, next_due, known_errors=(AccountsError, M365Error))
