"""Verwaltung: Benutzer, Freigaben und Stand der Indexierung (nur Administratoren)."""

import logging
from pathlib import Path

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import ROLES, Session, User, create_user, delete_user_sessions, password_problem, set_password
from app.files import enqueue_index
from app.notify import add_notification
from app.web.common import redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.admin")
ADMIN = Depends(require("admin"))
JOB_PRIORITY_SCAN = 5


async def _reachable(http, base_url: str) -> bool:
    """Antwortet der Dienst überhaupt? Jede HTTP-Antwort zählt; nur ein Verbindungsfehler heißt nein."""
    try:
        response = await http.get(base_url.rstrip("/") + "/health", timeout=2.0)
        return response.status_code < 500
    except Exception:
        return False


async def ai_status(request: Request) -> list[dict]:
    settings, http = request.app.state.settings, request.app.state.http
    services = [
        ("Bedeutungssuche (Embedding)", settings.embed_base_url, settings.embed_model, False),
        ("Reranker", settings.rerank_base_url, "", False),
        ("Antwort-KI", settings.llm_base_url, settings.llm_model, settings.llm_external),
    ]
    status = []
    for label, url, model, external in services:
        entry = {"label": label, "configured": bool(url), "model": model, "external": external, "reachable": None}
        if url and not external:
            entry["reachable"] = await _reachable(http, url)
        status.append(entry)
    return status


def _share_dirs(shares_dir: str) -> list[str]:
    """Ordner unterhalb von SHARES_DIR, die als Freigabe aufgenommen werden können."""
    base = Path(shares_dir)
    try:
        return sorted(p.name for p in base.iterdir() if p.is_dir() and not p.name.startswith("."))
    except OSError:
        return []


@router.get("/verwaltung")
async def admin_page(request: Request, user: User = ADMIN, session: Session = Depends(current_session)):
    settings = request.app.state.settings
    async with request.app.state.engine.connect() as conn:
        users = (await conn.execute(text(
            "SELECT id, username, display_name, email, role, active, must_change_password, auth_provider, groups, last_login_at "
            "FROM users ORDER BY lower(username)"))).mappings().all()
        sources = (await conn.execute(text(
            "SELECT s.id, s.kind, s.name, s.root, s.min_role, s.enabled, s.allowed_groups, "
            "count(d.id) AS documents, count(d.id) FILTER (WHERE d.status = 'ok') AS ok, "
            "count(d.id) FILTER (WHERE d.status = 'pending') AS pending, "
            "count(d.id) FILTER (WHERE d.status = 'error') AS errors, "
            "count(d.id) FILTER (WHERE d.status = 'skipped') AS empty, "
            "(SELECT max(r.finished_at) FROM index_runs r WHERE r.source_id = s.id AND r.status = 'ok') AS last_scan, "
            "EXISTS (SELECT 1 FROM jobs j WHERE j.kind = 'scan' AND j.source_id = s.id AND j.status IN ('queued', 'running')) AS scanning "
            "FROM sources s LEFT JOIN documents d ON d.source_id = s.id GROUP BY s.id ORDER BY s.kind DESC, lower(s.name)"
        ))).mappings().all()
        totals = (await conn.execute(text(
            "SELECT (SELECT count(*) FROM documents) AS documents, (SELECT count(*) FROM chunks) AS chunks, "
            "(SELECT count(*) FROM jobs WHERE status = 'queued') AS queued, "
            "(SELECT count(*) FROM jobs WHERE status = 'running') AS running"))).mappings().one()
        errors = (await conn.execute(text(
            "SELECT d.id, d.filename, d.error, d.indexed_at, s.name AS source_name FROM documents d "
            "JOIN sources s ON s.id = d.source_id WHERE d.status = 'error' ORDER BY d.indexed_at DESC NULLS LAST LIMIT 25"
        ))).mappings().all()
        runs = (await conn.execute(text(
            "SELECT r.started_at, r.finished_at, r.status, r.error, r.files_found, r.files_unchanged, r.files_queued, "
            "r.files_deleted, s.name AS source_name FROM index_runs r JOIN sources s ON s.id = r.source_id "
            "ORDER BY r.id DESC LIMIT 10"))).mappings().all()
        vectors = (await conn.execute(text(
            "SELECT count(*) AS chunks, count(embedding) AS embedded FROM chunks"))).mappings().one()
        mail_failed = (await conn.execute(text(
            "SELECT count(*) FROM notifications WHERE mail_status = 'failed' AND mailed_at > now() - interval '7 days'"
        ))).scalar_one()
    known_roots = {s["root"] for s in sources if s["kind"] == "share"}
    return render(
        request, "admin.html",
        {"users": users, "sources": sources, "totals": totals, "errors": errors, "runs": runs,
         "new_shares": [d for d in _share_dirs(settings.shares_dir) if d not in known_roots],
         "min_length": settings.password_min_length, "mail_enabled": request.app.state.mailer.enabled,
         "smtp_host": settings.smtp_host, "mail_failed": mail_failed, "ai_status": await ai_status(request),
         "vectors": vectors,
         "signin": {"oidc": request.app.state.oidc.enabled, "ldap": request.app.state.ldap.enabled,
                    "redirect_uri": request.app.state.oidc.redirect_uri if settings.app_base_url else "",
                    "oidc_label": settings.oidc_label}},
        session=session, active="admin",
    )


# --- Benutzer ---------------------------------------------------------------------------------------

@router.post("/verwaltung/benutzer", dependencies=[Depends(csrf_protect)])
async def add_user(request: Request, username: str = Form(""), display_name: str = Form(""), email: str = Form(""),
                   role: str = Form("leser"), password: str = Form(""), user: User = ADMIN):
    try:
        async with request.app.state.engine.begin() as conn:
            await create_user(conn, username=username, display_name=display_name, email=email, role=role,
                              password=password, must_change_password=True, settings=request.app.state.settings)
    except ValueError as exc:
        return redirect("/verwaltung#benutzer", error=str(exc))
    log.info("Benutzer angelegt", extra={"by": user.id, "role": role})
    return redirect("/verwaltung#benutzer", ok="Benutzer angelegt. Beim ersten Anmelden muss das Kennwort geändert werden.")


@router.post("/verwaltung/benutzer/{user_id}", dependencies=[Depends(csrf_protect)])
async def update_user(request: Request, user_id: int, role: str = Form(...), active: str = Form(""),
                      email: str = Form(""), user: User = ADMIN):
    if role not in ROLES:
        return redirect("/verwaltung#benutzer", error="Unbekannte Rolle.")
    is_active = active == "on"
    async with request.app.state.engine.begin() as conn:
        if user_id == user.id and (role != "admin" or not is_active):
            return redirect("/verwaltung#benutzer", error="Das eigene Konto lässt sich nicht herabstufen oder sperren.")
        done = await conn.execute(
            text("UPDATE users SET role = :r, active = :a, email = NULLIF(:e, '') WHERE id = :id"),
            {"r": role, "a": is_active, "e": email.strip(), "id": user_id},
        )
        if not is_active:
            await delete_user_sessions(conn, user_id)
    if done.rowcount == 0:
        return redirect("/verwaltung#benutzer", error="Diesen Benutzer gibt es nicht mehr.")
    log.info("Benutzer geändert", extra={"by": user.id, "user_id": user_id, "role": role, "active": is_active})
    return redirect("/verwaltung#benutzer", ok="Benutzer gespeichert.")


@router.post("/verwaltung/benutzer/{user_id}/kennwort", dependencies=[Depends(csrf_protect)])
async def reset_password(request: Request, user_id: int, password: str = Form(""), user: User = ADMIN):
    problem = password_problem(password, request.app.state.settings)
    if problem:
        return redirect("/verwaltung#benutzer", error=problem)
    async with request.app.state.engine.begin() as conn:
        await set_password(conn, user_id, password, must_change_password=user_id != user.id)
        await delete_user_sessions(conn, user_id, keep=None if user_id != user.id else
                                   (await current_session(request)).token_hash)
    log.info("Kennwort zurückgesetzt", extra={"by": user.id, "user_id": user_id})
    return redirect("/verwaltung#benutzer", ok="Kennwort gesetzt. Der Benutzer muss es beim nächsten Anmelden ändern.")


# --- Freigaben --------------------------------------------------------------------------------------

@router.post("/verwaltung/quellen", dependencies=[Depends(csrf_protect)])
async def add_source(request: Request, root: str = Form(""), min_role: str = Form("admin"), user: User = ADMIN):
    if root not in _share_dirs(request.app.state.settings.shares_dir) or min_role not in ROLES:
        return redirect("/verwaltung#quellen", error="Diesen Ordner gibt es unterhalb der Freigaben nicht.")
    try:
        async with request.app.state.engine.begin() as conn:
            source_id = (await conn.execute(
                text("INSERT INTO sources (kind, name, root, min_role) VALUES ('share', :n, :n, :r) RETURNING id"),
                {"n": root, "r": min_role})).scalar_one()
            await conn.execute(text("INSERT INTO jobs (kind, source_id, priority) VALUES ('scan', :s, :p)"),
                               {"s": source_id, "p": JOB_PRIORITY_SCAN})
    except IntegrityError:
        return redirect("/verwaltung#quellen", error="Diese Freigabe ist schon aufgenommen.")
    log.info("Freigabe aufgenommen", extra={"by": user.id, "source_id": source_id})
    return redirect("/verwaltung#quellen", ok=f"Freigabe „{root}“ aufgenommen. Der erste Abgleich läuft im Hintergrund.")


@router.post("/verwaltung/quellen/{source_id}", dependencies=[Depends(csrf_protect)])
async def update_source(request: Request, source_id: int, min_role: str = Form(...), enabled: str = Form(""),
                        allowed_groups: str = Form(""), user: User = ADMIN):
    if min_role not in ROLES:
        return redirect("/verwaltung#quellen", error="Unbekannte Rolle.")
    groups = sorted({g.strip().lower() for g in allowed_groups.split(",") if g.strip()})[:50]
    async with request.app.state.engine.begin() as conn:
        # die Ablage bleibt immer eingeschaltet; ihre Sichtbarkeit lässt sich ändern
        await conn.execute(
            text("UPDATE sources SET min_role = :r, enabled = (kind = 'upload' OR :e), allowed_groups = :g WHERE id = :id"),
            {"r": min_role, "e": enabled == "on", "g": groups, "id": source_id},
        )
    log.info("Quelle geändert", extra={"by": user.id, "source_id": source_id, "min_role": min_role})
    return redirect("/verwaltung#quellen", ok="Quelle gespeichert.")


@router.post("/verwaltung/quellen/{source_id}/abgleich", dependencies=[Depends(csrf_protect)])
async def scan_source(request: Request, source_id: int, user: User = ADMIN):
    async with request.app.state.engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO jobs (kind, source_id, priority) SELECT 'scan', s.id, :p FROM sources s "
                 "WHERE s.id = :s AND s.kind = 'share' AND s.enabled AND NOT EXISTS "
                 "(SELECT 1 FROM jobs j WHERE j.kind = 'scan' AND j.source_id = s.id AND j.status IN ('queued', 'running'))"),
            {"s": source_id, "p": JOB_PRIORITY_SCAN},
        )
    return redirect("/verwaltung#quellen", ok="Der Abgleich ist vorgemerkt.")


@router.post("/verwaltung/dokumente/{document_id}/neu", dependencies=[Depends(csrf_protect)])
async def retry_document(request: Request, document_id: int, user: User = ADMIN):
    async with request.app.state.engine.begin() as conn:
        done = await conn.execute(
            text("UPDATE documents SET status = 'pending', error = NULL WHERE id = :id AND status = 'error'"),
            {"id": document_id})
        if done.rowcount:
            await enqueue_index(conn, document_id, priority=JOB_PRIORITY_SCAN)
    return redirect("/verwaltung#index", ok="Das Dokument wird erneut indexiert.")


@router.post("/verwaltung/testmail", dependencies=[Depends(csrf_protect)])
async def test_mail(request: Request, user: User = ADMIN):
    """Eine Mitteilung an sich selbst anlegen; der nächste Durchlauf verschickt sie auch per E-Mail."""
    async with request.app.state.engine.begin() as conn:
        await add_notification(conn, user.id, "test", "Testmitteilung",
                               "Wenn Sie diese Nachricht auch per E-Mail bekommen, ist der Versand richtig eingerichtet.",
                               "/mitteilungen")
    minutes = request.app.state.settings.notify_interval_minutes
    return redirect("/verwaltung#mitteilungen",
                    ok=f"Testmitteilung angelegt. Die E-Mail geht beim nächsten Durchlauf hinaus (alle {minutes} Minuten).")
