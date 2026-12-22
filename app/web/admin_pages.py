"""Verwaltung: Benutzer, Freigaben und Stand der Indexierung (nur Administratoren)."""

import asyncio
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import accounts, apikeys, audit, mailtemplates, merge, photos, productindex, syncjobs
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import (
    LAST_ADMIN_MESSAGE,
    LAST_ADMIN_SQL,
    ROLE_LABELS,
    ROLES,
    Session,
    User,
    create_user,
    delete_user_sessions,
    password_problem,
    set_password,
)
from app.connections import connection_url
from app.files import enqueue_index
from app.m365 import M365Error, import_users, tenant_of
from app.notify import add_notification, single_address, smtp_reason
from app.status import cached_status, current_status, forget_status
from app.web.common import IntOrZero, checks_response, redirect, render, templates_for
from shared import smb
from shared.passage import EMBED_INPUT_VERSION

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.admin")
ADMIN = Depends(require("admin"))
JOB_PRIORITY_SCAN = 5
SOURCES = connection_url("freigaben")


def _group_name(request: Request, role: str) -> str:
    """Name der Standardgruppe zu einer Stufe am Konto (für Protokoll und Meldungen)."""
    return (getattr(request.app.state, "group_labels", None) or ROLE_LABELS).get(role, role)


def _source_view(row) -> dict:
    """Quelle für die Seite; vom SMB-Zugang nur, was angezeigt werden darf (nie das Kennwort)."""
    view = {k: v for k, v in dict(row).items() if k != "smb"}
    raw = row["smb"] or {}
    view["smb_set"] = bool(raw)
    view["location"] = smb.SmbTarget(raw["server"], raw["share"], raw.get("path") or "").location if raw else ""
    view["smb_user"] = raw.get("username") or ""
    view["smb_domain"] = raw.get("domain") or ""
    view["smb_has_password"] = bool(raw.get("password"))
    return view


def _share_dirs(shares_dir: str) -> list[str]:
    """Ordner unterhalb von SHARES_DIR, die als Freigabe aufgenommen werden können."""
    base = Path(shares_dir)
    try:
        return sorted(p.name for p in base.iterdir() if p.is_dir() and not p.name.startswith("."))
    except OSError:
        return []


async def load_sources(conn) -> list[dict]:
    """Quellen mit Zahlen für die Seite Anbindungen."""
    rows = (await conn.execute(text(
        "SELECT s.id, s.kind, s.name, s.root, s.min_role, s.enabled, s.allowed_groups, s.access, s.smb, s.acl, "
        "count(d.id) FILTER (WHERE s.acl = 'datei' AND d.access_unresolved > 0) AS unreadable, "
        "s.acl = 'datei' AND NOT EXISTS (SELECT 1 FROM users u WHERE u.active AND u.sids <> '{}') AS no_sids, "
        "count(d.id) AS documents, count(d.id) FILTER (WHERE d.status = 'ok') AS ok, "
        "count(d.id) FILTER (WHERE d.status = 'pending') AS pending, "
        "count(d.id) FILTER (WHERE d.status = 'error') AS errors, "
        "count(d.id) FILTER (WHERE d.status = 'skipped') AS empty, "
        "count(d.id) FILTER (WHERE d.status = 'titel') AS titles, s.depth, "
        "(SELECT count(*) FROM source_rules sr WHERE sr.source_id = s.id) AS rules, "
        "(SELECT max(r.finished_at) FROM index_runs r WHERE r.source_id = s.id AND r.status = 'ok') AS last_scan, "
        # der letzte Abgleich hat nichts gelöscht, weil so viele Dateien fehlten („Trotzdem abgleichen“)
        "(SELECT r.files_missing FROM index_runs r WHERE r.source_id = s.id AND r.status <> 'running' "
        " ORDER BY r.id DESC LIMIT 1) AS missing, "
        "EXISTS (SELECT 1 FROM jobs j WHERE j.kind = 'scan' AND j.source_id = s.id AND j.status IN ('queued', 'running')) AS scanning "
        "FROM sources s LEFT JOIN documents d ON d.source_id = s.id GROUP BY s.id ORDER BY s.kind DESC, lower(s.name)"
    ))).mappings().all()
    return [_source_view(row) for row in rows]


def new_share_dirs(settings, sources: list[dict]) -> list[str]:
    known_roots = {s["root"] for s in sources if s["kind"] == "share"}
    return [d for d in _share_dirs(settings.shares_dir) if d not in known_roots]


@router.get("/verwaltung")
async def admin_page(request: Request, user: User = ADMIN, session: Session = Depends(current_session)):
    """Übersicht: Stand der verbundenen Dienste und der Indexierung."""
    async with request.app.state.engine.connect() as conn:
        totals = (await conn.execute(text(
            "SELECT (SELECT count(*) FROM documents) AS documents, (SELECT count(*) FROM chunks) AS chunks, "
            "(SELECT count(*) FROM jobs WHERE status = 'queued') AS queued, "
            "(SELECT count(*) FROM jobs WHERE status = 'running') AS running, "
            "(SELECT count(*) FROM users WHERE active) AS users, "
            "(SELECT count(*) FROM documents WHERE status = 'error') AS errors"))).mappings().one()
        errors = (await conn.execute(text(
            "SELECT d.id, d.filename, d.error, d.indexed_at, s.name AS source_name FROM documents d "
            "JOIN sources s ON s.id = d.source_id WHERE d.status = 'error' ORDER BY d.indexed_at DESC NULLS LAST LIMIT 25"
        ))).mappings().all()
        runs = (await conn.execute(text(
            "SELECT r.started_at, r.finished_at, r.status, r.error, r.files_found, r.files_unchanged, r.files_queued, "
            "r.files_deleted, r.files_moved, r.step, r.step_done, r.step_total, s.name AS source_name "
            "FROM index_runs r JOIN sources s ON s.id = r.source_id "
            "ORDER BY r.id DESC LIMIT 10"))).mappings().all()
        vectors = (await conn.execute(text(
            "SELECT count(*) FILTER (WHERE vec) AS chunks, count(embedding) AS embedded, count(*) FILTER "
            f"(WHERE embedding IS NOT NULL AND embed_v < {EMBED_INPUT_VERSION}) AS stale FROM chunks"))).mappings().one()
    # Die Dienste prüft die Seite nicht selbst: Liegt ein frischer Stand vor, steht er gleich da, sonst holt der
    # Browser ihn nach (/verwaltung/dienste). So lädt die Übersicht auch dann sofort, wenn ein Dienst nicht antwortet.
    return render(
        request, "admin.html",
        {"totals": totals, "errors": errors, "runs": runs, "vectors": vectors, **_services(cached_status(request.app)),
         "embed_enabled": bool(request.app.state.settings.embed_base_url)},
        session=session, active="admin",
    )


def _services(found) -> dict:
    """Stand der Dienste für die Vorlage _services.html: je Bereich eine Kachel, in der Reihenfolge der Prüfung."""
    if found is None:
        return {"service_groups": None}
    services, checked_at = found
    groups: dict[str, list] = {}
    for service in services:
        groups.setdefault(service.group, []).append(service)
    return {"service_groups": list(groups.items()), "problems": sum(1 for s in services if s.state == "fehler"),
            "checked_at": checked_at}


@router.get("/verwaltung/dienste")
async def services_fragment(request: Request, neu: IntOrZero = 0, user: User = ADMIN):
    """Die Kacheln „Verbundene Dienste“ als HTML-Stück für die Übersicht. neu=1 prüft auch dann, wenn der letzte
    Stand noch gilt („Neu prüfen“)."""
    found = await current_status(request.app, fresh=bool(neu))
    response = templates_for(request, await current_session(request)).TemplateResponse(
        request, "_services.html", _services(found))
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/verwaltung/benutzer/bild/{photo_id}")
async def user_photo(request: Request, photo_id: int, user: User = ADMIN):
    """Profilbild aus dem Verzeichnis für die Benutzerliste (app/photos.py)."""
    async with request.app.state.engine.connect() as conn:
        return await photos.response(conn, photo_id)


USERS = "/verwaltung/benutzer"
# Filter der Benutzerliste: Schlüssel in der Adresse, Anmeldeweg (users.auth_provider), Beschriftung
USER_SOURCES = (("ad", "ldap", "Active Directory"), ("m365", "oidc", "Microsoft 365"), ("lokal", "local", "Lokal"),
                ("api", "api", "Dienstkonten"))


def _users_back(request: Request) -> str:
    """Nach dem Speichern zurück in die Liste, wie sie gefiltert war: Die Seite hält Suche und Quelle in der Adresse,
    der Browser schickt sie als Referer mit (Referrer-Policy same-origin). Übernommen werden nur diese beiden."""
    ref = urlsplit(request.headers.get("referer", ""))
    keep = [(k, v) for k, v in parse_qsl(ref.query) if k in ("q", "quelle")] if ref.path == USERS else []
    return f"{USERS}?{urlencode(keep)}" if keep else USERS


@router.get(USERS)
async def users_page(request: Request, q: str = "", quelle: str = "", user: User = ADMIN,
                     session: Session = Depends(current_session)):
    settings = request.app.state.settings
    async with request.app.state.engine.connect() as conn:
        users = (await conn.execute(text(
            "SELECT id, username, display_name, email, email_self, role, role_fixed, active, must_change_password, "
            "auth_provider, groups, last_login_at, dir_locked_at, (external_id IS NULL AND m365_oid IS NOT NULL) "
            "OR (auth_provider = 'ldap' AND last_login_at IS NULL) AS waiting, "
            "totp_enabled_at IS NOT NULL OR EXISTS (SELECT 1 FROM webauthn_credentials w WHERE w.user_id = users.id) "
            "AS totp, EXISTS (SELECT 1 FROM api_keys k WHERE k.user_id = users.id) AS has_keys "
            "FROM users ORDER BY lower(username)"))).mappings().all()
        if settings.directory_photos:  # das Bild des Eintrags in Telefonliste oder Organigramm, sonst die Initialen
            by_key, by_mail = await photos.of_accounts(conn)
            oids = dict((await conn.execute(text("SELECT id, m365_oid FROM users WHERE m365_oid IS NOT NULL"))).all())
            users = [{**row, "photo": photos.url("/verwaltung/benutzer", *(
                by_key.get(oids.get(row["id"])) or by_mail.get((row["email"] or "").lower()) or (None, None)))}
                for row in users]
        account_sync = await syncjobs.state(conn, accounts.JOB)
        duplicates = await merge.duplicate_pairs(conn)
    account_sync_on = accounts.next_due(settings, account_sync, datetime.now(UTC)) is not None
    keys = {provider: key for key, provider, _ in USER_SOURCES}
    users = [{**row, "source": keys.get(row["auth_provider"], "")} for row in users]
    counts = {key: sum(1 for row in users if row["source"] == key) for key, _, _ in USER_SOURCES}
    sources = [(key, label, counts[key]) for key, _, label in USER_SOURCES if counts[key]]
    return render(
        request, "users.html",
        {"users": users, "sources": sources, "q": q.strip(), "quelle": quelle if counts.get(quelle) else "", "photos_on": settings.directory_photos, "min_length": settings.password_min_length, "service_roles": apikeys.SERVICE_ROLES,
         "signin": {"oidc": request.app.state.oidc.enabled,
                    "oidc_off": request.app.state.oidc.configured and not request.app.state.oidc.enabled, "ldap": request.app.state.ldap.enabled,
                    "kerberos": request.app.state.kerberos.enabled,
                    "oidc_label": settings.oidc_label,
                    # von Hand nur, solange der Abgleich nicht selbst anlegt
                    "m365_import": bool(tenant_of(settings) and settings.oidc_client_id and settings.oidc_client_secret
                                        and settings.oidc_login)
                                   and not (settings.account_import and account_sync_on)},
         "account_sync": account_sync, "account_sync_on": account_sync_on, "duplicates": duplicates,
         "account_sync_running": syncjobs.running(request.app, accounts.JOB)},
        session=session, active="admin-users",
    )


# --- Benutzer ---------------------------------------------------------------------------------------

@router.post("/verwaltung/benutzer", dependencies=[Depends(csrf_protect)])
async def add_user(request: Request, username: str = Form(""), display_name: str = Form(""), email: str = Form(""),
                   role: str = Form("leser"), password: str = Form(""), user: User = ADMIN):
    try:
        async with request.app.state.engine.begin() as conn:
            new_id = await create_user(conn, username=username, display_name=display_name, email=email, role=role,
                                       password=password, must_change_password=True, settings=request.app.state.settings)
            await audit.record(conn, "benutzer.angelegt", user, username.strip().lower(), gruppe=_group_name(request, role))
    except ValueError as exc:
        return redirect(_users_back(request), error=str(exc))
    log.info("Benutzer angelegt", extra={"by": user.id, "role": role})
    return redirect(_users_back(request), ok="Benutzer angelegt. Beim ersten Anmelden muss das Kennwort geändert werden.",
                    new_id=new_id)


@router.post("/verwaltung/m365-benutzer", dependencies=[Depends(csrf_protect)])
async def import_m365_users(request: Request, user: User = ADMIN):
    if not request.app.state.settings.oidc_login:  # Konten, mit denen niemand sich anmelden kann (C-143)
        return redirect(_users_back(request), error="Die Anmeldung über Microsoft 365 ist abgeschaltet.")
    try:
        counts = await import_users(request.app)
    except M365Error as exc:
        return redirect(_users_back(request), error=str(exc))
    except Exception as exc:
        log.warning("Benutzer aus Microsoft 365 nicht abrufbar", extra={"error_type": type(exc).__name__})
        return redirect(_users_back(request), error=f"Microsoft 365 antwortet nicht wie erwartet ({type(exc).__name__}).")
    await audit.record_now(request.app.state.engine, "benutzer.uebernommen", user, "Microsoft 365", neu=counts["neu"],
                           vorhanden=counts["vorhanden"], belegt=counts["belegt"])
    message = f"Aus Microsoft 365: {counts['neu']} neu, {counts['vorhanden']} schon vorhanden."
    if counts["belegt"]:
        message += (f" {counts['belegt']} nicht übernommen, weil es den Benutzernamen schon als lokales Konto oder aus "
                    "Active Directory gibt.")
    return redirect(_users_back(request), ok=message)


@router.post("/verwaltung/benutzer/abgleich", dependencies=[Depends(csrf_protect)])
async def sync_accounts(request: Request, user: User = ADMIN):
    """Gesperrte Konten jetzt mit dem Verzeichnis abgleichen (B-12)."""
    done = await syncjobs.run(request.app, accounts.JOB)
    if done.status == "failed":
        return redirect(_users_back(request), error=done.error)
    c = done.counts
    message = (f"Abgeglichen: {c.get('geprueft', 0)} Konten geprüft, {c.get('gesperrt', 0)} gesperrt, "
               f"{c.get('freigegeben', 0)} freigegeben")
    if "neu" in c:
        message += f", {c['neu']} neu angelegt"
    if c.get("belegt"):
        message += (f". {c['belegt']} nicht angelegt, weil es den Benutzernamen schon als anderes Konto gibt")
    return redirect(_users_back(request), ok=message + ".")


@router.post("/verwaltung/benutzer/zusammenfuehren", dependencies=[Depends(csrf_protect)])
async def merge_accounts(request: Request, konto: int | None = Form(None), user: User = ADMIN):
    """Doppelte Konten zusammenführen (C-144): das Paar mit diesem Konto, ohne Angabe alle gefundenen Paare – außer
    denen mit einem Administrator: Ein Paar entsteht aus der E-Mail-Adresse im Verzeichnis, und wer diese setzen
    darf, soll nicht mit einem Sammelklick in das Konto eines Administrators gelangen (B-69)."""
    done, held = [], 0
    async with request.app.state.engine.begin() as conn:
        pairs = [p for p in await merge.duplicate_pairs(conn) if konto is None or konto in (p.keep.id, p.drop.id)]
        if konto is None:
            held = sum("admin" in (p.keep.role, p.drop.role) for p in pairs)
            pairs = [p for p in pairs if "admin" not in (p.keep.role, p.drop.role)]
            if held and not pairs:
                return redirect(_users_back(request), error="Paare mit einem Administrator bitte einzeln zusammenführen.")
        if not pairs:
            return redirect(_users_back(request), error="Dieses Paar gibt es nicht mehr.")
        for pair in pairs:
            if pair.drop.id == user.id:
                return redirect(_users_back(request), error=f"Ihr eigenes Konto würde dabei aufgelöst. Bitte "
                                                              f"zuerst als „{pair.keep.username}“ anmelden.")
            try:
                await merge.merge(conn, pair)
            except merge.MergeError as exc:
                return redirect(_users_back(request), error=str(exc))
            await audit.record(conn, "benutzer.zusammengefuehrt", user, pair.keep.username, aufgeloest=pair.drop.username)
            done.append(pair)
    log.info("Konten zusammengeführt", extra={"by": user.id, "paare": len(done)})
    return redirect(_users_back(request), ok=(
        f"Zusammengeführt: {len(done)}. Paare mit einem Administrator bitte einzeln zusammenführen." if held
        else f"Zusammengeführt: {len(done)}."))


@router.post("/verwaltung/benutzer/{user_id}", dependencies=[Depends(csrf_protect)])
async def update_user(request: Request, user_id: int, role: str = Form(""), active: str = Form(""),
                      email: str = Form(""), email_ok: str = Form(""), user: User = ADMIN):
    """role leer: bei Benutzern aus einem Verzeichnis folgt die Rolle wieder den Gruppen; sonst ist sie fest.
    email_ok: Die Verwaltung bestätigt eine vom Benutzer selbst eingetragene Adresse, ohne sie zu ändern.
    Die Adresse eines Kontos aus Active Directory oder Microsoft 365 führt das Verzeichnis: email und email_ok
    gelten nur für lokale Konten und Dienstkonten (C-191)."""
    if role not in ROLES and role != "":
        return redirect(_users_back(request), error="Unbekannte Gruppe.")
    if email.strip() and not single_address(email.strip()):
        return redirect(_users_back(request), error="Das ist keine gültige E-Mail-Adresse.")
    is_active = active == "on"
    async with request.app.state.engine.begin() as conn:
        if user_id == user.id and (role != "admin" or not is_active):
            return redirect(_users_back(request), error="Das eigene Konto lässt sich nicht herabstufen oder sperren.")
        provider = (await conn.execute(text("SELECT auth_provider FROM users WHERE id = :id"),
                                       {"id": user_id})).scalar_one_or_none()
        if provider == "local" and role == "":
            return redirect(_users_back(request), error="Lokale Benutzer brauchen eine feste Gruppe.")
        if provider == apikeys.SERVICE and role not in apikeys.SERVICE_ROLES:
            return redirect(_users_back(request), error="Ein Dienstkonto gehört zu den Lesern oder den Redakteuren.")
        if role != "admin" or not is_active:  # der letzte aktive Administrator bleibt es (C-44)
            last = (await conn.execute(text(f"SELECT 1 FROM users u WHERE u.id = :id AND {LAST_ADMIN_SQL}"),
                                       {"id": user_id})).scalar_one_or_none()
            if last:
                return redirect(_users_back(request), error=LAST_ADMIN_MESSAGE + " Zuerst ein anderes Konto zum "
                                                              "Administrator machen.")
        done = await conn.execute(
            text("UPDATE users SET role = COALESCE(CAST(NULLIF(:r, '') AS text), role), "
                 "role_fixed = auth_provider <> 'local' AND :r <> '', active = :a, "
                 # eine Adresse, die die Verwaltung einträgt oder ausdrücklich bestätigt, gilt als geprüft (B-41, B-59)
                 "email_self = CASE WHEN auth_provider IN ('ldap', 'oidc') THEN email_self "
                 "ELSE email_self AND NOT :ok AND lower(coalesce(email, '')) = lower(:e) END, "
                 "email = CASE WHEN auth_provider IN ('ldap', 'oidc') THEN email ELSE NULLIF(:e, '') END, "
                 "dir_locked_at = CASE WHEN active = :a THEN dir_locked_at END WHERE id = :id"),
            {"r": role, "a": is_active, "e": email.strip(), "id": user_id, "ok": email_ok == "on"},
        )
        if not is_active:
            await delete_user_sessions(conn, user_id)
        if done.rowcount:
            saved = (await conn.execute(text("SELECT username, email FROM users WHERE id = :id"), {"id": user_id})).one()
            await audit.record(conn, "benutzer.geaendert", user, saved.username,
                               gruppe=_group_name(request, role) if role else "nach Verzeichnis", aktiv=is_active,
                               email=saved.email or "–")
    if done.rowcount == 0:
        return redirect(_users_back(request), error="Diesen Benutzer gibt es nicht mehr.")
    log.info("Benutzer geändert", extra={"by": user.id, "user_id": user_id, "role": role, "active": is_active})
    return redirect(_users_back(request), ok="Benutzer gespeichert.")


@router.post("/verwaltung/benutzer/{user_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_service_account(request: Request, user_id: int, user: User = ADMIN):
    """Ein Dienstkonto der Schnittstelle löschen, das keinen Schlüssel mehr hat. Andere Konten werden nur gesperrt."""
    async with request.app.state.engine.begin() as conn:
        try:
            name = await apikeys.delete_account(conn, user_id)
        except apikeys.ApiKeyError as exc:
            return redirect(_users_back(request), error=str(exc))
        await audit.record(conn, "benutzer.geloescht", user, name)
    log.info("Dienstkonto gelöscht", extra={"by": user.id, "user_id": user_id})
    return redirect(_users_back(request), ok="Dienstkonto gelöscht.")


@router.post("/verwaltung/benutzer/{user_id}/kennwort", dependencies=[Depends(csrf_protect)])
async def reset_password(request: Request, user_id: int, password: str = Form(""), user: User = ADMIN):
    problem = password_problem(password, request.app.state.settings)
    if problem:
        return redirect(_users_back(request), error=problem)
    async with request.app.state.engine.begin() as conn:
        await set_password(conn, user_id, password, must_change_password=user_id != user.id)
        await delete_user_sessions(conn, user_id, keep=None if user_id != user.id else
                                   (await current_session(request)).token_hash)
        name = (await conn.execute(text("SELECT username FROM users WHERE id = :id"), {"id": user_id})).scalar_one_or_none()
        await audit.record(conn, "benutzer.kennwort", user, name or str(user_id))
    log.info("Kennwort zurückgesetzt", extra={"by": user.id, "user_id": user_id})
    return redirect(_users_back(request), ok="Kennwort gesetzt. Der Benutzer muss es beim nächsten Anmelden ändern.")


@router.post("/verwaltung/benutzer/{user_id}/zweifaktor", dependencies=[Depends(csrf_protect)])
async def reset_two_factor(request: Request, user_id: int, user: User = ADMIN):
    """Zweiten Faktor eines Kontos entfernen (Telefon oder Schlüssel verloren): Authenticator-App, Passkeys,
    Sicherheitsschlüssel und Ersatzcodes; seine Sitzungen enden."""
    from app import passkeys, totp

    async with request.app.state.engine.begin() as conn:
        name = (await conn.execute(text("SELECT username FROM users WHERE id = :id"), {"id": user_id})).scalar_one_or_none()
        removed = await passkeys.remove_all(conn, user_id) if name is not None else 0
        disabled = await totp.disable(conn, user_id) if name is not None else False
        if not removed and not disabled:
            return redirect(_users_back(request), error="Für dieses Konto ist kein zweiter Faktor eingerichtet.")
        await totp.drop_unused_recovery(conn, user_id)
        if user_id != user.id:
            await delete_user_sessions(conn, user_id)
        await audit.record(conn, "zweifaktor.zurueckgesetzt", user, name, schluessel=removed or None)
    request.app.state.passkeys_exist = None
    log.info("Zwei-Faktor zurückgesetzt", extra={"by": user.id, "user_id": user_id})
    return redirect(_users_back(request), ok=f"Zwei-Faktor-Anmeldung von „{name}“ zurückgesetzt.")


# --- Freigaben --------------------------------------------------------------------------------------

@router.post("/verwaltung/quellen", dependencies=[Depends(csrf_protect)])
async def add_source(request: Request, root: str = Form(""), min_role: str = Form("admin"), user: User = ADMIN):
    if root not in _share_dirs(request.app.state.settings.shares_dir) or min_role not in ROLES:
        return redirect(SOURCES, error="Diesen Ordner gibt es unterhalb der Freigaben nicht.")
    try:
        async with request.app.state.engine.begin() as conn:
            source_id = (await conn.execute(
                text("INSERT INTO sources (kind, name, root, min_role) VALUES ('share', :n, :n, :r) RETURNING id"),
                {"n": root, "r": min_role})).scalar_one()
            await conn.execute(text("INSERT INTO jobs (kind, source_id, priority) VALUES ('scan', :s, :p)"),
                               {"s": source_id, "p": JOB_PRIORITY_SCAN})
            await audit.record(conn, "quelle.angelegt", user, f"Freigabe „{root}“", zugang="eingehängter Ordner",
                               sichtbar_ab=min_role)
    except IntegrityError:
        return redirect(SOURCES, error="Diese Freigabe ist schon aufgenommen.")
    log.info("Freigabe aufgenommen", extra={"by": user.id, "source_id": source_id})
    forget_status(request.app)
    return redirect(SOURCES, ok=f"Freigabe „{root}“ aufgenommen. Der erste Abgleich läuft im Hintergrund.")


@router.post("/verwaltung/quellen/{source_id}", dependencies=[Depends(csrf_protect)])
async def update_source(request: Request, source_id: int, min_role: str = Form(...), enabled: str = Form(""),
                        allowed_groups: str = Form(""), acl: str = Form(""), user: User = ADMIN):
    if min_role not in ROLES or acl not in ("", "quelle", "datei"):
        return redirect(SOURCES, error="Unbekannte Auswahl.")
    groups = sorted({g.strip().lower() for g in allowed_groups.split(",") if g.strip()})[:50]
    async with request.app.state.engine.begin() as conn:
        # die Ablage ist immer eingeschaltet und für alle Angemeldeten sichtbar
        await conn.execute(
            text("UPDATE sources SET min_role = CASE WHEN kind = ANY(:own) THEN 'leser' ELSE :r END, "
                 "allowed_groups = CASE WHEN kind = ANY(:own) THEN '{}'::text[] ELSE CAST(:g AS text[]) END, "
                 "enabled = CASE kind WHEN 'upload' "
                 "THEN true WHEN 'prozess' THEN true WHEN 'seite' THEN true WHEN 'm365' THEN enabled ELSE :e END WHERE id = :id"),
            {"r": min_role, "e": enabled == "on", "g": groups, "id": source_id,
             "own": ["upload", "prozess", "seite", *productindex.KINDS]},  # Quellen der Anwendung: für alle Angemeldeten
        )
        # Rechte je Datei gibt es nur bei Freigaben direkt über SMB; nach dem Einschalten liest ein Abgleich sie
        switched = acl and (await conn.execute(
            text("UPDATE sources SET acl = :acl WHERE id = :id AND kind = 'share' AND access = 'smb' AND acl <> :acl "
                 "RETURNING id"), {"acl": acl, "id": source_id})).first() is not None
        if switched and acl == "datei":
            await conn.execute(
                text("INSERT INTO jobs (kind, source_id, priority) SELECT 'scan', :s, :p WHERE NOT EXISTS (SELECT 1 "
                     "FROM jobs WHERE kind = 'scan' AND source_id = :s AND status = 'queued')"),
                {"s": source_id, "p": JOB_PRIORITY_SCAN})
        source = (await conn.execute(text("SELECT name, kind, min_role, enabled, allowed_groups, acl FROM sources "
                                          "WHERE id = :id"), {"id": source_id})).one_or_none()
        if source is not None and source.kind in productindex.KINDS:  # aus: ihre Angaben verlassen den Index
            await productindex.refresh(conn, request.app.state.settings, (source.kind,))
        if source is not None:
            await audit.record(conn, "quelle.geaendert", user, source.name, sichtbar_ab=source.min_role,
                               eingeschaltet=source.enabled, gruppen=list(source.allowed_groups or []),
                               rechte="je Datei" if source.acl == "datei" else "je Quelle")
    log.info("Quelle geändert", extra={"by": user.id, "source_id": source_id, "min_role": min_role})
    forget_status(request.app)
    return redirect(SOURCES, ok="Quelle gespeichert.")


@router.post("/verwaltung/quellen/{source_id}/abgleich", dependencies=[Depends(csrf_protect)])
async def scan_source(request: Request, source_id: int, user: User = ADMIN):
    async with request.app.state.engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO jobs (kind, source_id, priority) SELECT 'scan', s.id, :p FROM sources s "
                 "WHERE s.id = :s AND s.kind IN ('share', 'm365') AND s.enabled AND NOT EXISTS "
                 "(SELECT 1 FROM jobs j WHERE j.kind = 'scan' AND j.source_id = s.id AND j.status IN ('queued', 'running'))"),
            {"s": source_id, "p": JOB_PRIORITY_SCAN},
        )
    return redirect(SOURCES, ok="Der Abgleich ist vorgemerkt.")


@router.post("/verwaltung/quellen/{source_id}/abgleich-trotzdem", dependencies=[Depends(csrf_protect)])
async def scan_source_anyway(request: Request, source_id: int, fehlend: int = Form(...), user: User = ADMIN):
    """Der letzte Abgleich hat nichts gelöscht, weil plötzlich viele Dateien fehlten. Der nächste darf es einmal:
    höchstens so viele, wie gemeldet und in der Rückfrage bestätigt. Fehlen dann mehr, hält er wieder an."""
    async with request.app.state.engine.begin() as conn:
        source = (await conn.execute(text(
            "SELECT s.name, (SELECT r.files_missing FROM index_runs r WHERE r.source_id = s.id AND r.status <> 'running' "
            "ORDER BY r.id DESC LIMIT 1) AS missing FROM sources s WHERE s.id = :s AND s.kind = 'share' AND s.enabled"),
            {"s": source_id})).one_or_none()
        if source is None or source.missing is None or source.missing != fehlend:
            return redirect(SOURCES, error="Der Stand hat sich geändert. Bitte erneut prüfen.")
        # ein Abgleich, der schon wartet, bekommt die Erlaubnis; läuft gerade einer, kommt sie zu spät
        queued = (await conn.execute(
            text("UPDATE jobs SET mass_delete_limit = :n WHERE kind = 'scan' AND source_id = :s AND status = 'queued'"),
            {"n": fehlend, "s": source_id})).rowcount
        if not queued and (await conn.execute(
            text("INSERT INTO jobs (kind, source_id, priority, mass_delete_limit) SELECT 'scan', :s, :p, :n "
                 "WHERE NOT EXISTS (SELECT 1 FROM jobs j WHERE j.kind = 'scan' AND j.source_id = :s "
                 "AND j.status = 'running') RETURNING id"),
                {"s": source_id, "p": JOB_PRIORITY_SCAN, "n": fehlend})).first() is None:
            return redirect(SOURCES, error="Gerade läuft ein Abgleich. Danach erneut versuchen.")
        await audit.record(conn, "quelle.abgleich_trotzdem", user, source.name, fehlend=fehlend)
    log.info("Abgleich trotz fehlender Dateien vorgemerkt", extra={"by": user.id, "source_id": source_id, "fehlend": fehlend})
    return redirect(SOURCES, ok="Der Abgleich ist vorgemerkt.")


# Tabellen, in denen das Entfernen einer Freigabe Zeilen löscht (über die Fremdschlüssel der Quelle)
CLEANUP_TABLES = ("chunks", "documents", "document_versions", "document_access", "jobs", "index_runs", "page_links")


async def tidy_database(engine) -> None:
    """Nach großem Löschen aufräumen: Der Platz der gelöschten Zeilen wird wieder nutzbar (auch im Vektorindex),
    und die Statistik stimmt wieder. VACUUM läuft außerhalb einer Transaktion und sperrt die Suche nicht."""
    try:
        async with engine.connect() as conn:
            conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
            for table in CLEANUP_TABLES:
                await conn.execute(text(f"VACUUM (ANALYZE) {table}"))
        log.info("Datenbank aufgeräumt", extra={"tabellen": len(CLEANUP_TABLES)})
    except Exception as exc:  # das Entfernen selbst ist schon abgeschlossen
        log.warning("Aufräumen der Datenbank fehlgeschlagen", extra={"error_type": type(exc).__name__})


@router.post("/verwaltung/quellen/{source_id}/entfernen", dependencies=[Depends(csrf_protect)])
async def remove_source(request: Request, source_id: int, user: User = ADMIN):
    """Eine Freigabe entfernen: die Quelle samt Zugang, alle ihre Dokumente mit Abschnitten, Vektoren, Rechten und
    Verknüpfungen, ihre Aufträge und Abgleiche. Die Dateien auf dem Server bleiben unberührt."""
    async with request.app.state.engine.begin() as conn:
        source = (await conn.execute(text(
            "SELECT s.kind, s.name, (SELECT count(*) FROM documents d WHERE d.source_id = s.id) AS documents, "
            "(SELECT count(*) FROM chunks c JOIN documents d ON d.id = c.document_id WHERE d.source_id = s.id) AS chunks "
            "FROM sources s WHERE s.id = :s FOR UPDATE OF s"), {"s": source_id})).one_or_none()
        if source is None:
            raise HTTPException(404, "Diese Quelle gibt es nicht.")
        if source.kind != "share":
            return redirect(SOURCES, error="Entfernen lassen sich nur Freigaben.")
        # Verknüpfungen aus den Bereichen haben keinen Fremdschlüssel; alles andere hängt an der Quelle
        await conn.execute(text(
            "DELETE FROM page_links l USING documents d WHERE l.kind = 'dokument' AND l.target_id = d.id "
            "AND d.source_id = :s"), {"s": source_id})
        await conn.execute(text("DELETE FROM sources WHERE id = :s"), {"s": source_id})
        await audit.record(conn, "quelle.entfernt", user, f"Freigabe „{source.name}“", dokumente=source.documents)
    log.info("Freigabe entfernt", extra={"by": user.id, "source_id": source_id, "dokumente": source.documents,
                                         "abschnitte": source.chunks})
    forget_status(request.app)
    # aufräumen im Hintergrund: bei großen Freigaben dauert das länger als die Anfrage dauern soll
    request.app.state.tidy_task = asyncio.create_task(tidy_database(request.app.state.engine))
    return redirect(SOURCES, ok=f"Freigabe „{source.name}“ entfernt: {source.documents} "
                    f"{'Dokument' if source.documents == 1 else 'Dokumente'} und {source.chunks} "
                    f"{'Abschnitt' if source.chunks == 1 else 'Abschnitte'} aus dem Index gelöscht. "
                    "Die Dateien auf dem Server bleiben unberührt.")


# --- Freigaben über SMB -----------------------------------------------------------------------------

async def _smb_from_form(request: Request, form, stored: dict | None, *, saving: bool = True) -> tuple[smb.SmbTarget, str]:
    """Zugang aus dem Formular. Ein leeres Kennwortfeld übernimmt das gespeicherte. Liefert (Zugang, verschlüsselt).

    saving=False (Verbindungstest): Nichts wird gespeichert, deshalb geht es auch ohne SETTINGS_KEY."""
    server, share, path = smb.SmbTarget.parse_location(str(form.get("location", "")))
    username = str(form.get("smb_user", "")).strip()
    domain = str(form.get("smb_domain", "")).strip()
    if not username:
        raise smb.SmbError("Bitte einen Benutzer angeben, mit dem die Anwendung auf die Freigabe zugreift.")
    if len(username) > 200 or len(domain) > 200 or any(c in username + domain for c in "\r\n\t"):
        raise smb.SmbError("Benutzer oder Domäne sind ungültig.")
    box = request.app.state.box
    password = str(form.get("smb_password", ""))
    if password:
        if not saving:
            encrypted = ""
        elif not box.enabled:
            raise smb.SmbError(f"Kennwörter lassen sich erst speichern, wenn SETTINGS_KEY in .env steht. {box.problem}")
        else:
            encrypted = box.encrypt(password)
    elif stored and stored.get("password"):
        if server.lower() != str(stored.get("server", "")).lower():  # das gespeicherte Kennwort bleibt bei seinem Server
            raise smb.SmbError("Der Server hat sich geändert – bitte das Kennwort neu eingeben.")
        encrypted = stored["password"]
        password = smb.target_from_stored(stored, box).password
    else:
        raise smb.SmbError("Bitte das Kennwort angeben.")
    return smb.SmbTarget(server, share, path, username, password, domain), encrypted


async def _stored_smb(request: Request, source_id: int | None) -> dict | None:
    if not source_id:
        return None
    async with request.app.state.engine.connect() as conn:
        return (await conn.execute(text("SELECT smb FROM sources WHERE id = :id AND kind = 'share'"),
                                   {"id": source_id})).scalar_one_or_none()


@router.post("/verwaltung/smb/test", dependencies=[Depends(csrf_protect)])
async def test_smb(request: Request, user: User = ADMIN):
    """Zugang mit den eingegebenen Werten prüfen, ohne zu speichern."""
    form = await request.form()
    try:
        source_id = int(form.get("source_id") or 0)
        target, _ = await _smb_from_form(request, form, await _stored_smb(request, source_id), saving=False)
        message = await asyncio.to_thread(smb.check, target)
        ok = True
    except (smb.SmbError, ValueError) as exc:
        message, ok = str(exc), False
    log.info("Freigabe getestet", extra={"by": user.id, "ok": ok})
    return checks_response(request, user, [{"label": "Freigabe", "ok": ok, "message": message}])


@router.post("/verwaltung/smb", dependencies=[Depends(csrf_protect)])
async def add_smb_source(request: Request, user: User = ADMIN):
    form = await request.form()
    min_role = str(form.get("min_role", "admin"))
    acl = "quelle" if str(form.get("acl", "datei")) == "quelle" else "datei"
    try:
        target, encrypted = await _smb_from_form(request, form, None)
        name = " ".join(str(form.get("name", "")).split()) or (target.path.rsplit("/", 1)[-1] or target.share)
        if len(name) > 100 or min_role not in ROLES:
            raise smb.SmbError("Name oder Sichtbarkeit sind ungültig.")
        await asyncio.to_thread(smb.check, target)  # nur aufnehmen, was erreichbar ist
    except smb.SmbError as exc:
        return redirect(SOURCES, error=f"Freigabe nicht aufgenommen: {exc}")
    try:
        async with request.app.state.engine.begin() as conn:
            source_id = (await conn.execute(
                text("INSERT INTO sources (kind, name, root, min_role, access, smb, acl) "
                     "VALUES ('share', :n, :n, :r, 'smb', CAST(:smb AS jsonb), :acl) RETURNING id"),
                {"n": name, "r": min_role, "smb": json.dumps(target.as_dict(encrypted)), "acl": acl})).scalar_one()
            await conn.execute(text("INSERT INTO jobs (kind, source_id, priority) VALUES ('scan', :s, :p)"),
                               {"s": source_id, "p": JOB_PRIORITY_SCAN})
            await audit.record(conn, "quelle.angelegt", user, f"Freigabe „{name}“", zugang="SMB",
                               sichtbar_ab=min_role, rechte="je Datei" if acl == "datei" else "je Quelle")
    except IntegrityError:
        return redirect(SOURCES, error=f"Eine Quelle „{name}“ gibt es schon. Bitte einen anderen Namen wählen.")
    log.info("Freigabe über SMB aufgenommen", extra={"by": user.id, "source_id": source_id})
    forget_status(request.app)
    return redirect(SOURCES, ok=f"Freigabe „{name}“ aufgenommen. Der erste Abgleich läuft im Hintergrund.")


@router.post("/verwaltung/quellen/{source_id}/verbindung", dependencies=[Depends(csrf_protect)])
async def update_connection(request: Request, source_id: int, user: User = ADMIN):
    """Zugang einer Freigabe ändern oder zwischen eingehängtem Ordner und SMB wechseln. Der Index bleibt erhalten,
    solange unter dem neuen Zugang dieselben Dateien liegen."""
    form = await request.form()
    access = str(form.get("access", "smb"))
    async with request.app.state.engine.connect() as conn:
        source = (await conn.execute(text("SELECT name, root, smb, acl FROM sources WHERE id = :id AND kind = 'share'"),
                                     {"id": source_id})).one_or_none()
    if source is None:
        return redirect(SOURCES, error="Diese Freigabe gibt es nicht mehr.")
    if access == "mount" and source.acl == "datei":
        return redirect(SOURCES, error="Rechte je Datei lassen sich nur direkt über SMB lesen. Bitte zuerst die Rechte "
                                       "der Freigabe auf „für alle gleich“ stellen.")
    if access == "mount":
        if source.root not in _share_dirs(request.app.state.settings.shares_dir):
            return redirect(SOURCES, error=f"Unter dem Freigaben-Ordner ist kein Ordner „{source.root}“ "
                                                          "eingehängt.")
        values = {"access": "mount", "smb": None}
    else:
        try:
            target, encrypted = await _smb_from_form(request, form, source.smb)
            await asyncio.to_thread(smb.check, target)
        except smb.SmbError as exc:
            return redirect(SOURCES, error=f"Nicht gespeichert: {exc}")
        values = {"access": "smb", "smb": json.dumps(target.as_dict(encrypted))}
    async with request.app.state.engine.begin() as conn:
        await conn.execute(text("UPDATE sources SET access = :access, smb = CAST(:smb AS jsonb) WHERE id = :id"),
                           {**values, "id": source_id})
        await audit.record(conn, "quelle.geaendert", user, f"Freigabe „{source.name}“",
                           zugang="SMB" if access != "mount" else "eingehängter Ordner")
    log.info("Zugang einer Freigabe geändert", extra={"by": user.id, "source_id": source_id, "access": access})
    forget_status(request.app)
    return redirect(SOURCES, ok=f"Zugang zu „{source.name}“ gespeichert. „Jetzt abgleichen“ prüft den Bestand.")


@router.post("/verwaltung/dokumente/alle-neu", dependencies=[Depends(csrf_protect)])
async def retry_all_documents(request: Request, user: User = ADMIN):
    """Alle Dokumente mit Fehler erneut lesen (nicht nur die angezeigten)."""
    async with request.app.state.engine.begin() as conn:
        ids = (await conn.execute(text(
            "UPDATE documents SET status = 'pending', error = NULL, retries = 0, retry_at = NULL "
            "WHERE status = 'error' RETURNING id"))).scalars().all()
        if ids:
            await conn.execute(
                text("INSERT INTO jobs (kind, document_id, priority) SELECT 'index', d, :p "
                     "FROM unnest(CAST(:ids AS bigint[])) AS d WHERE NOT EXISTS "
                     "(SELECT 1 FROM jobs j WHERE j.kind = 'index' AND j.document_id = d AND j.status = 'queued')"),
                {"ids": list(ids), "p": JOB_PRIORITY_SCAN})
    log.info("Alle Dokumente mit Fehler erneut vorgemerkt", extra={"by": user.id, "anzahl": len(ids)})
    if not ids:
        return redirect("/verwaltung#index", ok="Es gibt keine Dokumente mit Fehler.")
    return redirect("/verwaltung#index", ok=f"{len(ids)} {'Dokument wird' if len(ids) == 1 else 'Dokumente werden'} "
                                             "erneut indexiert.")


@router.post("/verwaltung/dokumente/{document_id}/neu", dependencies=[Depends(csrf_protect)])
async def retry_document(request: Request, document_id: int, user: User = ADMIN):
    async with request.app.state.engine.begin() as conn:
        done = await conn.execute(
            text("UPDATE documents SET status = 'pending', error = NULL, retries = 0, retry_at = NULL "
                 "WHERE id = :id AND status = 'error'"),
            {"id": document_id})
        if done.rowcount:
            await enqueue_index(conn, document_id, priority=JOB_PRIORITY_SCAN)
    return redirect("/verwaltung#index", ok="Das Dokument wird erneut indexiert.")


@router.post("/verwaltung/testmail", dependencies=[Depends(csrf_protect)])
async def test_mail(request: Request, user: User = ADMIN):
    """Eine Mitteilung an sich selbst anlegen und sofort per E-Mail schicken; das Ergebnis steht gleich auf der Seite
    (nicht erst beim nächsten Durchlauf). Gesendet wird mit den gespeicherten Einstellungen."""
    target = connection_url("email")
    mailer = request.app.state.mailer
    async with request.app.state.engine.begin() as conn:
        email = (await conn.execute(text("SELECT email FROM users WHERE id = :id"), {"id": user.id})).scalar_one()
        stored = await mailtemplates.stored_templates(conn)
        notification_id = await add_notification(
            conn, user.id, "test", "Testmitteilung",
            "Wenn Sie diese Nachricht auch per E-Mail bekommen, ist der Versand richtig eingerichtet.", "/mitteilungen",
            always=True)  # auch wenn Mitteilungen abgeschaltet sind: Sie dient der Einrichtung
    if not mailer.enabled:
        status, result = "skipped", ("error", "Testmitteilung angelegt, aber der Versand ist nicht eingerichtet "
                                              "(Server und Absender speichern).")
    elif not email:
        status, result = "skipped", ("error", "Testmitteilung angelegt, aber für Ihr Konto ist keine E-Mail-Adresse "
                                              "hinterlegt. Eintragen unter Konto oder Verwaltung › Benutzer.")
    else:
        try:
            subject, content = mailtemplates.render(  # mit der Vorlage, wie sie für alle E-Mails gilt (C-100)
                stored, request.app.state.settings.app_base_url, kind="test", title="Testmitteilung",
                body="Wenn Sie diese Nachricht bekommen, ist der Versand richtig eingerichtet.", link="/mitteilungen",
                recipient=user.display_name)
            await asyncio.to_thread(mailer.send, email, subject, content)
            status, result = "sent", ("ok", f"E-Mail an {email} verschickt. Kommt sie nicht an, den Spam-Ordner "
                                            "prüfen; der Server hat sie angenommen.")
        except Exception as exc:
            log.warning("Test-E-Mail nicht verschickt", extra={"error_type": type(exc).__name__})
            status, result = "failed", ("error", f"E-Mail an {email} nicht verschickt: {smtp_reason(exc)}")
    async with request.app.state.engine.begin() as conn:  # der Durchlauf schickt sie nicht noch einmal
        await conn.execute(text("UPDATE notifications SET mail_status = :s, mailed_at = now() WHERE id = :id"),
                           {"s": status, "id": notification_id})
    kind, message = result
    return redirect(target, ok=message) if kind == "ok" else redirect(target, error=message)
