"""Reiter Dokumente: Ablage (Ordner der Anwendung, hochladen und ordnen für Redakteure) und alle anderen Quellen
zum Durchblättern.

Ein Dokument der Ablage kann eine verantwortliche Person haben (documents.responsible_id); sie ist es auch für seine
Überprüfung (app/reviews.py). Eine neue Fassung kann als Entwurf warten (aus einer Freigabe übernommen,
app/intake.py, beim Ersetzen so abgelegt oder zur Überprüfung hochgeladen, app/web/review_pages.py): Veröffentlicht
bleibt die bisherige Fassung, bis die verantwortliche Person oder ein Administrator den Entwurf freigibt oder verwirft.

Ordner der Ablage lassen sich auf Abteilungen einschränken (files.closed_folders). Einen geschlossenen Ordner und
seine Dokumente gibt es für die Person nicht: Jede Route prüft das mit _visible() und antwortet sonst mit 404."""

import logging
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy import text

from app import audience, audit, browse, files, intake, reviews, storage, virus
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.digits import is_number
from app.notify import add_notification
from app.search.fulltext import AccessScope
from app.web.common import IntOrZero, OptInt, redirect, render
from shared.smb import unc_of_stored

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.files")
EDITOR = Depends(require("docs.edit"))
ADMIN = Depends(require("admin"))


async def _visible(request: Request, user: User, *, folders: tuple[int, ...] = (), document_id: int | None = None,
                   conn=None) -> None:
    """Ordner und Dokumente in Ordnern, die diese Person nicht sehen darf, gibt es für sie nicht (404)."""
    if conn is None:
        async with request.app.state.engine.connect() as fresh:
            return await _visible(request, user, folders=folders, document_id=document_id, conn=fresh)
    closed = await files.closed_folders(conn, user)
    if any(folder in closed for folder in folders):
        raise HTTPException(404, "Diesen Ordner gibt es nicht.")
    if document_id is not None and closed:
        folder_id = (await conn.execute(text("SELECT folder_id FROM documents WHERE id = :d"),
                                        {"d": document_id})).scalar_one_or_none()
        if folder_id in closed:
            raise HTTPException(404, "Dokument nicht gefunden")


async def limit_body(request: Request) -> None:
    """Uploads müssen ihre Größe nennen. Die Grenze selbst setzt app/bodylimit.py schon durch, bevor der Inhalt
    gelesen wird (eine Abhängigkeit wie diese läuft erst danach)."""
    limit = request.app.state.settings.upload_request_max_mb << 20
    length = request.headers.get("content-length")
    if length is None or not is_number(length):
        raise HTTPException(411, "Die Anfrage nennt ihre Größe nicht")
    if int(length) > limit:
        raise HTTPException(413, f"Die Anfrage ist größer als {limit >> 20} MB")


UPLOAD_GUARDS = [Depends(limit_body), Depends(csrf_protect)]


def may_release(user: User, responsible_id: int | None) -> bool:
    """Einen Entwurf gibt die verantwortliche Person des Dokuments frei oder ein Administrator."""
    return user.has("admin") or (responsible_id is not None and responsible_id == user.id)


def _after(von: str, document_id: int, folder_id: int) -> str:
    """Zurück zur Seite der Überprüfung, wenn das Formular von dort kam, sonst in den Ordner."""
    return reviews.detail_link(document_id) if von == "ueberpruefung" else _folder_url(folder_id)


def _folder_url(folder_id: int) -> str:
    return f"/dokumente?ordner={folder_id}#ordner-{folder_id}"


def _document_url(folder_id: int, document_id: int) -> str:
    return f"/dokumente?ordner={folder_id}#dok-{document_id}"


@router.get("/ablage")
async def old_files_page(ordner: OptInt = None):
    """Früher „Ablage“; die Ablage steht jetzt oben im Reiter Dokumente."""
    return RedirectResponse(f"/dokumente?ordner={ordner}" if ordner else "/dokumente", status_code=301)


@router.get("/dokumente")
async def documents_page(request: Request, ordner: OptInt = None, quelle: OptInt = None, pfad: str = "",
                         zu: IntOrZero = 0, user: User = Depends(require("leser")), session: Session = Depends(current_session)):
    """Alle Quellen zum Durchblättern: oben die Ablage (Ordner der Anwendung; für alle sichtbar, soweit ein Ordner
    nicht auf Abteilungen eingeschränkt ist), darunter Freigaben und Microsoft 365 mit dem Rechtefilter der Suche.
    zu=1: der gewählte Ordner ist gewählt, aber zugeklappt."""
    scope = AccessScope.of(user)
    pfad = "/".join(p for p in pfad.split("/") if p not in ("", ".", ".."))[:1000]
    async with request.app.state.engine.connect() as conn:
        root, by_id = await files.folder_tree(conn, await files.closed_folders(conn, user))
        current = by_id.get(ordner) if ordner is not None else None
        departments = (await audience.choices(conn))["abteilung"] if user.has("admin") else []
        documents, versions, picked, choices, rule = [], {}, {}, [], None
        if current is not None:
            documents = (
                await conn.execute(
                    text("SELECT d.id, d.filename, d.ext, d.size_bytes, d.mtime, d.version, d.status, d.error, "
                         "u.display_name AS uploaded_by, r.interval_months, r.next_due, "
                         "d.responsible_id AS owner_id, ou.display_name AS owner, "
                         "os.name AS origin FROM documents d "
                         "LEFT JOIN users u ON u.id = d.uploaded_by LEFT JOIN reviews r ON r.document_id = d.id "
                         "LEFT JOIN users ou ON ou.id = d.responsible_id "
                         "LEFT JOIN document_origins og ON og.document_id = d.id LEFT JOIN documents od ON od.id = og.origin_id "
                         "LEFT JOIN sources os ON os.id = od.source_id "
                         "WHERE d.folder_id = :f ORDER BY lower(d.filename)"),
                    {"f": current.id},
                )
            ).mappings().all()
            for row in await conn.execute(
                    text("SELECT v.document_id, v.version, v.filename, v.size_bytes, v.uploaded_at, v.state, "
                         "u.display_name AS uploaded_by FROM document_versions v LEFT JOIN users u ON u.id = v.uploaded_by "
                         "WHERE v.document_id = ANY(CAST(:ids AS bigint[])) ORDER BY v.version DESC"), {"ids": [d["id"] for d in documents]}):
                versions.setdefault(row.document_id, []).append(row)
            if user.can("docs.responsible"):
                for row in await conn.execute(text(
                        "SELECT x.document_id, 'u' || x.user_id AS k, u.display_name AS name, 1 AS rank, "
                        "lower(u.plain_name) AS sort FROM review_reviewers x JOIN users u ON u.id = x.user_id "
                        "WHERE x.document_id = ANY(CAST(:ids AS bigint[])) UNION ALL "
                        "SELECT rg.document_id, 'g' || rg.group_id, 'Gruppe ' || g.name, 0, lower(g.name) "
                        "FROM review_groups rg JOIN user_groups g ON g.id = rg.group_id "
                        "WHERE rg.document_id = ANY(CAST(:ids AS bigint[])) ORDER BY rank, sort"),
                        {"ids": [d["id"] for d in documents]}):
                    picked.setdefault(row.document_id, []).append({"k": row.k, "name": row.name})
        root_documents = (await conn.execute(
            text("SELECT id, filename, ext FROM documents WHERE folder_id = :f ORDER BY lower(filename)"),
            {"f": root.id})).mappings().all()
        people = []
        if user.can("docs.responsible"):
            people = (await conn.execute(
                text("SELECT id, display_name FROM users WHERE active ORDER BY lower(plain_name)"))).mappings().all()
            if current is not None:
                choices = await reviews.pick_choices(conn)
                rule = await reviews.folder_rule(conn, current.id)
        sources = await browse.visible_sources(conn, scope)
        chosen = next((s for s in sources if s.id == quelle), None)
        tree, entries, total = [], [], 0
        if chosen is not None:
            tree = await browse.folder_tree(conn, scope, chosen.id, pfad, closed=bool(zu))
            entries, total = await browse.files_in(conn, scope, chosen, pfad)
    today = date.today()
    notice_days = request.app.state.settings.review_notice_days
    documents = [
        {**doc, "review_status": reviews.status_of(doc["next_due"], today, notice_days) if doc["next_due"] else None,
         "versions": versions.get(doc["id"], []),
         "draft": next((v for v in versions.get(doc["id"], []) if v.state == "entwurf"), None),
         "picked": picked.get(doc["id"], []),
         "may_release": may_release(user, doc["owner_id"])}
        for doc in documents
    ]
    see_versions = user.can("docs.edit") or user.can("docs.responsible")
    trail = files.breadcrumb(by_id, current.id) if current is not None else []
    # Einschränkungen, die für den gewählten Ordner gelten: seine eigene und die der Ordner darüber
    limits = [{"folder": f.name, "departments": f.departments, "own": f.id == current.id} for f in trail if f.departments]
    settings = request.app.state.settings
    folder_unc = None
    if chosen is not None and chosen.kind == "share" and chosen.access == "smb":
        folder_unc = unc_of_stored(chosen.smb, pfad)
    return render(
        request, "documents.html",
        {"root": root, "current": current, "trail": trail, "open_ids": {f.id for f in (trail[:-1] if zu else trail)},
         "top": trail[1] if len(trail) > 1 else None, "documents": documents, "root_documents": root_documents,
         "all_folders": sorted(((files.breadcrumb(by_id, f.id), f) for f in by_id.values()),
                               key=lambda item: [x.name.lower() for x in item[0]]),
         "can_edit": user.can("docs.edit"), "can_review": user.can("docs.responsible"), "people": people, "choices": choices, "rule": rule,
         "see_versions": see_versions,
         "can_restrict": user.has("admin"), "departments": departments, "limits": limits, "me": user.id, "today": today.isoformat(),
         "max_mb": settings.upload_max_mb, "allowed_exts": sorted(settings.allowed_exts),
         "sources": sources, "chosen": chosen, "pfad": pfad, "pfad_parts": [p for p in pfad.split("/") if p],
         "tree": tree, "entries": entries, "total": total, "folder_unc": folder_unc},
        session=session, active="files",
    )


@router.post("/ablage/ordner", dependencies=[Depends(csrf_protect)])
async def create_folder(request: Request, parent_id: int = Form(...), name: str = Form(""), user: User = EDITOR):
    try:
        async with request.app.state.engine.begin() as conn:
            await _visible(request, user, folders=(parent_id,), conn=conn)
            folder_id = await files.create_folder(conn, parent_id, name, user.id)
    except files.FilesError as exc:
        return redirect(_folder_url(parent_id), error=str(exc))
    return redirect(_folder_url(folder_id), ok="Ordner angelegt.")


@router.post("/ablage/ordner/{folder_id}/umbenennen", dependencies=[Depends(csrf_protect)])
async def rename_folder(request: Request, folder_id: int, name: str = Form(""), user: User = EDITOR):
    try:
        async with request.app.state.engine.begin() as conn:
            await _visible(request, user, folders=(folder_id,), conn=conn)
            await files.rename_folder(conn, folder_id, name)
    except files.FilesError as exc:
        return redirect(_folder_url(folder_id), error=str(exc))
    return redirect(_folder_url(folder_id), ok="Ordner umbenannt.")


@router.post("/ablage/ordner/{folder_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_folder(request: Request, folder_id: int, user: User = EDITOR):
    try:
        async with request.app.state.engine.begin() as conn:
            await _visible(request, user, folders=(folder_id,), conn=conn)
            name = (await conn.execute(text("SELECT name FROM folders WHERE id = :id"), {"id": folder_id})).scalar()
            parent_id = await files.delete_folder(conn, folder_id)
            await audit.record(conn, "ordner.geloescht", user, name or str(folder_id))
    except files.FilesError as exc:
        return redirect(_folder_url(folder_id), error=str(exc))
    return redirect(_folder_url(parent_id), ok="Ordner gelöscht.")


@router.post("/ablage/ordner/{folder_id}/abteilungen", dependencies=[Depends(csrf_protect)])
async def restrict_folder(request: Request, folder_id: int, department: list[str] = Form(default=[]), user: User = ADMIN):
    """Ordner auf Abteilungen einschränken (nur Administratoren); ohne Abteilung ist er wieder für alle sichtbar."""
    try:
        async with request.app.state.engine.begin() as conn:
            name = (await conn.execute(text("SELECT name FROM folders WHERE id = :id"), {"id": folder_id})).scalar()
            saved = await files.set_departments(conn, folder_id, department)
            await audit.record(conn, "ordner.eingeschraenkt", user, name or str(folder_id),
                               abteilungen=", ".join(saved) or "alle")
    except files.FilesError as exc:
        return redirect(_folder_url(folder_id), error=str(exc))
    return redirect(_folder_url(folder_id), ok="Einschränkung gespeichert." if saved else "Einschränkung aufgehoben.")


@router.post("/ablage/hochladen", dependencies=UPLOAD_GUARDS)
async def upload(request: Request, folder_id: int = Form(...), dateien: list[UploadFile] = File(default=[]),
                 user: User = EDITOR):
    await _visible(request, user, folders=(folder_id,))
    settings = request.app.state.settings
    base = Path(settings.upload_dir)
    done, problems, last_id, new_ids = 0, [], None, []
    for item in dateien or []:
        if not item.filename:
            continue
        key = None
        try:
            key, filename, size, sha256 = await storage.save_upload(
                item, base, settings.upload_max_mb << 20, settings.allowed_exts)
            await virus.guard(request.app, filename=filename, user_id=user.id, path=storage.resolve(base, key))
            async with request.app.state.engine.begin() as conn:
                last_id = await files.add_document(conn, folder_id=folder_id, key=key, filename=filename, size=size,
                                                   sha256=sha256, user_id=user.id)
            new_ids.append(last_id)
            done += 1
        except (storage.UploadError, files.FilesError) as exc:
            if key:
                storage.remove(base, key)
            problems.append(str(exc))
    if new_ids:  # die Regel des Ordners: eine Überprüfung für alles, was neu hineinkommt
        async with request.app.state.engine.begin() as conn:
            await reviews.apply_folder_rule(conn, document_ids=new_ids, today=date.today(), actor_id=user.id)
    if not done and not problems:
        problems.append("Es wurde keine Datei ausgewählt.")
    log.info("Upload", extra={"user_id": user.id, "folder_id": folder_id, "angenommen": done, "abgelehnt": len(problems)})
    ok = f"{done} {'Dokument' if done == 1 else 'Dokumente'} hochgeladen. Die Indexierung läuft im Hintergrund." if done else None
    if problems:
        text_ = " ".join(problems[:5]) + (f" (und {len(problems) - 5} weitere)" if len(problems) > 5 else "")
        return redirect(_folder_url(folder_id), error=(f"{ok} Nicht angenommen: " if ok else "") + text_)
    return redirect(_folder_url(folder_id), ok=ok, new_id=last_id)


@router.post("/ablage/dokument/{document_id}/ersetzen", dependencies=UPLOAD_GUARDS)
async def replace(request: Request, document_id: int, folder_id: int = Form(...), datei: UploadFile | None = File(None),
                  entwurf: str = Form(""), user: User = EDITOR):
    """Neue Fassung. entwurf: Sie wartet, bis der Verantwortliche sie freigibt; bis dahin gilt die bisherige."""
    await _visible(request, user, document_id=document_id)
    settings = request.app.state.settings
    base = Path(settings.upload_dir)
    if datei is None or not datei.filename:
        return redirect(_folder_url(folder_id), error="Es wurde keine Datei ausgewählt.")
    key = None
    try:
        key, filename, size, sha256 = await storage.save_upload(
            datei, base, settings.upload_max_mb << 20, settings.allowed_exts)
        await virus.guard(request.app, filename=filename, user_id=user.id, path=storage.resolve(base, key))
        async with request.app.state.engine.begin() as conn:
            if entwurf:
                version, replaced = await files.add_draft(conn, document_id=document_id, key=key, filename=filename,
                                                          size=size, sha256=sha256, user_id=user.id)
                doc = (await conn.execute(text("SELECT filename, folder_id, responsible_id FROM documents WHERE id = :d"),
                                          {"d": document_id})).one()
                if doc.responsible_id is not None and doc.responsible_id != user.id:
                    await add_notification(
                        conn, doc.responsible_id, intake.NOTIFY_KIND, f"Neue Fassung wartet auf Freigabe: „{doc.filename}“",
                        f"{user.display_name} hat Fassung {version} als Entwurf abgelegt. Veröffentlicht bleibt die "
                        "bisherige Fassung, bis Sie den Entwurf freigeben oder verwerfen.",
                        _document_url(doc.folder_id, document_id), data={"dokument": doc.filename})
            else:
                replaced = None
                version = await files.replace_document(conn, document_id=document_id, key=key, filename=filename,
                                                       size=size, sha256=sha256, user_id=user.id)
    except (storage.UploadError, files.FilesError) as exc:
        if key:
            storage.remove(base, key)
        return redirect(_folder_url(folder_id), error=str(exc))
    if replaced:
        storage.remove(base, replaced)
    if entwurf:
        return redirect(_folder_url(folder_id), ok=f"Fassung {version} wartet als Entwurf auf die Freigabe.")
    return redirect(_folder_url(folder_id), ok=f"„{filename}“ ist jetzt Version {version}.")


@router.get("/ablage/dokument/{document_id}/fassung/{version}")
async def open_version(request: Request, document_id: int, version: int, user: User = Depends(require("leser"))):
    """Eine bestimmte Fassung herunterladen: frühere Fassungen und der Entwurf. Für Redakteure, den
    Verantwortlichen des Dokuments und alle, die an seiner Überprüfung beteiligt sind (verantwortlich oder
    prüfend: Der Entwurf ist ihr gemeinsamer Arbeitsstand); alle anderen bekommen über „Öffnen“ die geltende Fassung."""
    async with request.app.state.engine.connect() as conn:
        await _visible(request, user, document_id=document_id, conn=conn)
        row = (await conn.execute(
            text("SELECT v.path, v.filename, d.responsible_id FROM document_versions v JOIN documents d ON d.id = v.document_id "
                 "WHERE v.document_id = :d AND v.version = :v AND d.folder_id IS NOT NULL"),
            {"d": document_id, "v": version})).one_or_none()
        mine = await reviews.part(conn, document_id, user) if row is not None else None
    if row is None or not (user.can("docs.edit") or user.can("docs.responsible") or may_release(user, row.responsible_id)
                           or (mine is not None and mine.involved)):
        raise HTTPException(404, "Dokument nicht gefunden")
    try:
        path = storage.resolve(Path(request.app.state.settings.upload_dir), row.path)
    except storage.UploadError:
        raise HTTPException(404, "Dokument nicht gefunden") from None
    if not path.is_file():
        raise HTTPException(404, "Die Datei ist am Speicherort nicht mehr vorhanden")
    return FileResponse(path, filename=row.filename, media_type="application/octet-stream",
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store",
                                 "Content-Security-Policy": "sandbox"})


async def _release_check(request: Request, conn, user: User, document_id: int):
    """Das Dokument, wenn diese Person seinen Entwurf freigeben oder verwerfen darf."""
    await _visible(request, user, document_id=document_id, conn=conn)
    doc = (await conn.execute(text("SELECT filename, folder_id, responsible_id FROM documents "
                                   "WHERE id = :d AND folder_id IS NOT NULL"), {"d": document_id})).one_or_none()
    if doc is None:
        raise HTTPException(404, "Dokument nicht gefunden")
    if not may_release(user, doc.responsible_id):
        raise HTTPException(403, "Den Entwurf gibt der Verantwortliche des Dokuments frei.")
    return doc


@router.post("/ablage/dokument/{document_id}/entwurf/freigeben", dependencies=[Depends(csrf_protect)])
async def release_draft(request: Request, document_id: int, von: str = Form(""), user: User = Depends(require("leser"))):
    async with request.app.state.engine.begin() as conn:
        doc = await _release_check(request, conn, user, document_id)
        back = _after(von, document_id, doc.folder_id)
        try:
            version = await files.release_draft(conn, document_id, user.id)
        except files.FilesError as exc:
            return redirect(back, error=str(exc))
        await audit.record(conn, "dokument.entwurf_freigegeben", user, doc.filename, fassung=version)
    return redirect(back, ok=f"Fassung {version} ist freigegeben. Die Indexierung läuft im Hintergrund.")


@router.post("/ablage/dokument/{document_id}/entwurf/verwerfen", dependencies=[Depends(csrf_protect)])
async def discard_draft(request: Request, document_id: int, von: str = Form(""), user: User = Depends(require("leser"))):
    async with request.app.state.engine.begin() as conn:
        doc = await _release_check(request, conn, user, document_id)
        back = _after(von, document_id, doc.folder_id)
        try:
            key = await files.discard_draft(conn, document_id)
        except files.FilesError as exc:
            return redirect(back, error=str(exc))
        await audit.record(conn, "dokument.entwurf_verworfen", user, doc.filename)
    storage.remove(Path(request.app.state.settings.upload_dir), key)  # erst nach dem Commit
    return redirect(back, ok="Entwurf verworfen. Es gilt weiter die bisherige Fassung.")


@router.post("/ablage/dokument/{document_id}/verantwortlich", dependencies=[Depends(csrf_protect)])
async def set_responsible(request: Request, document_id: int, folder_id: int = Form(...), responsible_id: int = Form(0),
                          user: User = Depends(require("docs.responsible"))):
    """Die verantwortliche Person des Dokuments setzen: Sie gibt Entwürfe neuer Fassungen frei und ist für seine
    Überprüfung verantwortlich (Termin, Prüfende, Abschluss). Gibt es eine Überprüfung, erfährt sie es."""
    async with request.app.state.engine.begin() as conn:
        await _visible(request, user, document_id=document_id, conn=conn)
        name = (await conn.execute(text("SELECT display_name FROM users WHERE id = :id AND active"),
                                   {"id": responsible_id})).scalar_one_or_none()
        if name is None:
            return redirect(_folder_url(folder_id), error="Bitte einen Verantwortlichen wählen.")
        before = (await conn.execute(
            text("SELECT d.filename, d.responsible_id, r.next_due, r.interval_months FROM documents d "
                 "LEFT JOIN reviews r ON r.document_id = d.id WHERE d.id = :d AND d.folder_id IS NOT NULL FOR UPDATE OF d"),
            {"d": document_id})).one_or_none()
        if before is None:
            raise HTTPException(404, "Dokument nicht gefunden")
        filename = before.filename
        await conn.execute(text("UPDATE documents SET responsible_id = :r WHERE id = :d"),
                           {"r": responsible_id, "d": document_id})
        if before.next_due is not None and before.responsible_id != responsible_id and responsible_id != user.id:
            await add_notification(
                conn, responsible_id, "review_assigned", f"Sie sind verantwortlich für die Überprüfung von „{filename}“",
                f"Nächster Termin: {reviews.german_date(before.next_due)}, danach alle {before.interval_months} Monate. "
                f"Eingetragen von {user.display_name}.", reviews.detail_link(document_id))
        await audit.record(conn, "dokument.verantwortlich", user, filename, verantwortlich=name)
    return redirect(_folder_url(folder_id), ok="Verantwortlicher gespeichert.")


@router.post("/ablage/dokument/{document_id}/verschieben", dependencies=[Depends(csrf_protect)])
async def move(request: Request, document_id: int, folder_id: int = Form(...), ziel: int = Form(...),
               user: User = EDITOR):
    try:
        async with request.app.state.engine.begin() as conn:
            await _visible(request, user, folders=(ziel,), document_id=document_id, conn=conn)
            await files.move_document(conn, document_id, ziel)
            # hat das Dokument noch keine Überprüfung, gilt die Regel des Zielordners
            await reviews.apply_folder_rule(conn, document_ids=[document_id], today=date.today(), actor_id=user.id)
            row = (await conn.execute(text(
                "SELECT d.filename, f.name FROM documents d JOIN folders f ON f.id = d.folder_id WHERE d.id = :d"),
                {"d": document_id})).one()
            await audit.record(conn, "dokument.verschoben", user, row.filename, nach=row.name)
    except files.FilesError as exc:
        return redirect(_folder_url(folder_id), error=str(exc))
    return redirect(_folder_url(folder_id), ok="Dokument verschoben.")


@router.post("/ablage/dokument/{document_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete(request: Request, document_id: int, folder_id: int = Form(...), user: User = EDITOR):
    try:
        async with request.app.state.engine.begin() as conn:
            await _visible(request, user, document_id=document_id, conn=conn)
            name = (await conn.execute(text("SELECT filename FROM documents WHERE id = :d"), {"d": document_id})).scalar()
            keys = await files.delete_document(conn, document_id)
            await audit.record(conn, "dokument.geloescht", user, name or str(document_id), fassungen=len(keys))
    except files.FilesError as exc:
        return redirect(_folder_url(folder_id), error=str(exc))
    base = Path(request.app.state.settings.upload_dir)
    for key in keys:  # erst nach dem Commit: lieber eine verwaiste Datei als ein Dokument ohne Datei
        storage.remove(base, key)
    log.info("Dokument gelöscht", extra={"user_id": user.id, "document_id": document_id})
    return redirect(_folder_url(folder_id), ok="Dokument gelöscht.")
