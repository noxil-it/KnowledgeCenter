"""Bereiche: Übersicht, Seiten lesen und bearbeiten, Versionen, Aufgaben, Kommentare, Verknüpfungen, Rechte."""

import asyncio
import logging
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from markupsafe import Markup
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import audience, forms, pagefiles, richtext, spaces, storage, virus
from app import processes as proc
from app.auth.deps import Forbidden, csrf_protect, current_session, require
from app.auth.service import Session, User
from app.digits import is_number
from app.notify import add_notification
from app.search.fulltext import FROM_DOCUMENTS, AccessScope, scope_sql
from app.web.common import IntOrZero, OptInt, redirect, render
from app.web.files_pages import UPLOAD_GUARDS

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.spaces")
PAGE = "/bereiche"
READER = Depends(require("leser"))
# Bereiche anlegen und verwalten: mit dem Recht dazu, und nur Bereiche, die man bearbeiten darf (Administratoren alle)
MANAGER = Depends(require("spaces.manage"))


def _page_url(page_id: int) -> str:
    return f"{PAGE}/seite/{page_id}"


async def _space(conn, space_id: int, user: User, *, edit: bool = False) -> tuple[dict, str]:
    """Bereich mit dem Recht dieser Person; ohne Leserecht gibt es ihn für sie nicht."""
    space = (await conn.execute(text("SELECT * FROM spaces WHERE id = :s"), {"s": space_id})).mappings().one_or_none()
    level = await spaces.access_of(conn, user, space_id) if space else None
    if space is None or level is None:
        raise HTTPException(404, "Diesen Bereich gibt es nicht.")
    if edit and level != "bearbeiten":
        raise Forbidden("In diesem Bereich dürfen Sie lesen, aber nicht bearbeiten.")
    return dict(space), level


async def _page(conn, page_id: int, user: User, *, edit: bool = False) -> tuple[dict, dict, str]:
    page = (await conn.execute(text(
        "SELECT p.*, u.display_name AS editor FROM pages p LEFT JOIN users u ON u.id = p.updated_by WHERE p.id = :p"),
        {"p": page_id})).mappings().one_or_none()
    if page is None:
        raise HTTPException(404, "Diese Seite gibt es nicht.")
    try:
        space, level = await _space(conn, page["space_id"], user, edit=edit)
    except HTTPException:
        raise HTTPException(404, "Diese Seite gibt es nicht.") from None
    return dict(page), space, level


async def _keep_manager(conn, space_id: int, user: User) -> None:
    """Wer einen Bereich anlegt oder einstellt, behält das Bearbeiten darin (Administratoren haben es ohnehin)."""
    if not user.has("admin") and await spaces.access_of(conn, user, space_id) != "bearbeiten":
        await conn.execute(text("INSERT INTO space_access (space_id, level, kind, value) VALUES (:s, 'bearbeiten', "
                                "'benutzer', :u) ON CONFLICT DO NOTHING"), {"s": space_id, "u": str(user.id)})


def _remove_files(request: Request, keys: list[str]) -> None:
    """Dateien von Seiten von der Platte nehmen, nachdem die Datenbank sie nicht mehr kennt."""
    base = Path(request.app.state.settings.upload_dir)
    for key in keys:
        storage.remove(base, key)


async def _take_file(request: Request, upload: UploadFile, user: User) -> dict:
    """Hochgeladene Datei einer Seite ablegen, auf Schadsoftware prüfen und in Anzeige und Suchtext umsetzen.
    Wirft UploadError mit einer Meldung für die Seite; dann liegt nichts mehr auf der Platte."""
    settings = request.app.state.settings
    base = Path(settings.upload_dir)
    key, filename, size, sha256 = await storage.save_upload(upload, base, settings.upload_max_mb << 20, pagefiles.EXTS)
    ext = storage.extension(filename)
    try:
        path = storage.resolve(base, key)
        await virus.guard(request.app, filename=filename, user_id=user.id, path=path)
        shown, content = await asyncio.to_thread(pagefiles.convert, path, ext)
    except pagefiles.Unreadable as exc:
        storage.remove(base, key)
        raise storage.UploadError(f"„{filename}“: {exc}") from None
    except BaseException:
        storage.remove(base, key)
        raise
    return {"filename": filename, "ext": ext, "size_bytes": size, "sha256": sha256, "storage_key": key,
            "html": shown, "content": content}


def _date(value: str, what: str) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        raise ValueError(f"{what} ist kein gültiges Datum.") from None


# --- Übersicht und Bereich ----------------------------------------------------------------------------

@router.get(PAGE)
async def spaces_page(request: Request, user: User = READER, session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        found = await spaces.readable_spaces(conn, user)
        recent = await spaces.recent_for(conn, user, days=30, limit=8)
    return render(request, "spaces.html", {"spaces": found, "recent": recent, "can_manage": user.can("spaces.manage")},
                  session=session, active="spaces")


@router.post(PAGE, dependencies=[Depends(csrf_protect)])
async def add_space(request: Request, name: str = Form(""), user: User = MANAGER):
    name = " ".join(name.split())[:80]
    if not name:
        return redirect(PAGE, error="Bitte einen Namen angeben.")
    try:
        async with request.app.state.engine.begin() as conn:
            space_id = (await conn.execute(text("INSERT INTO spaces (name, created_by) VALUES (:n, :u) RETURNING id"),
                                           {"n": name, "u": user.id})).scalar_one()
            await _keep_manager(conn, space_id, user)  # wer anlegt, darf seinen Bereich bearbeiten und einstellen
    except IntegrityError:
        return redirect(PAGE, error="Einen Bereich mit diesem Namen gibt es schon.")
    log.info("Bereich angelegt", extra={"by": user.id, "space_id": space_id})
    return redirect(f"{PAGE}/{space_id}/einstellungen")


@router.get(PAGE + "/{space_id:int}")
async def space_page(request: Request, space_id: int, user: User = READER, session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        space, level = await _space(conn, space_id, user)
        pages = await spaces.tree(conn, space_id)
        all_spaces = await spaces.readable_spaces(conn, user)
    return render(request, "space_page.html", {
        "space": space, "page": None, "pages": pages, "spaces": all_spaces, "can_edit": level == "bearbeiten",
        "can_manage": user.can("spaces.manage") and level == "bearbeiten", "trail": []}, session=session, active="spaces")


@router.get(PAGE + "/{space_id:int}/einstellungen")
async def space_settings(request: Request, space_id: int, user: User = MANAGER,
                         session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        space, _ = await _space(conn, space_id, user, edit=True)
        access = {}
        for level, _label in spaces.LEVELS:
            access[level] = await audience.describe(conn, (await conn.execute(text(
                "SELECT kind, value FROM space_access WHERE space_id = :s AND level = :l ORDER BY kind, value"),
                {"s": space_id, "l": level})).all())
        choices = await audience.choices(conn)
    return render(request, "space_edit.html", {"space": space, "access": access, "choices": choices,
                                               "levels": spaces.LEVELS, "audience_kinds": audience.KINDS},
                  session=session, active="spaces")


@router.post(PAGE + "/{space_id:int}/einstellungen", dependencies=[Depends(csrf_protect)])
async def save_space(request: Request, space_id: int, name: str = Form(""), description: str = Form(""),
                     lesen: str = Form("[]"), bearbeiten: str = Form("[]"), user: User = MANAGER):
    back = f"{PAGE}/{space_id}/einstellungen"
    name = " ".join(name.split())[:80]
    try:
        if not name:
            raise ValueError("Bitte einen Namen angeben.")
        access = {"lesen": audience.clean(lesen), "bearbeiten": audience.clean(bearbeiten)}
        async with request.app.state.engine.begin() as conn:
            await _space(conn, space_id, user, edit=True)
            await conn.execute(text("UPDATE spaces SET name = :n, description = :d WHERE id = :s"),
                               {"n": name, "d": description.strip()[:500], "s": space_id})
            await conn.execute(text("DELETE FROM space_access WHERE space_id = :s"), {"s": space_id})
            for level, entries in access.items():
                for kind, value in entries:
                    await conn.execute(text("INSERT INTO space_access (space_id, level, kind, value) "
                                            "VALUES (:s, :l, :k, :v)"), {"s": space_id, "l": level, "k": kind, "v": value})
            await _keep_manager(conn, space_id, user)  # niemand sperrt sich aus dem Bereich aus, den er verwaltet
            # der Name des Bereichs steht in der Suche am Fundort
            await conn.execute(text(
                "UPDATE documents d SET location = 'Bereiche › ' || :n FROM sources s, pages p WHERE s.id = d.source_id "
                "AND s.kind = 'seite' AND d.path = CAST(p.id AS text) AND p.space_id = :s"), {"n": name, "s": space_id})
    except ValueError as exc:
        return redirect(back, error=str(exc))
    except IntegrityError:
        return redirect(back, error="Einen Bereich mit diesem Namen gibt es schon.")
    log.info("Bereich geändert", extra={"by": user.id, "space_id": space_id})
    return redirect(f"{PAGE}/{space_id}", ok="Bereich gespeichert.")


@router.post(PAGE + "/{space_id:int}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_space(request: Request, space_id: int, user: User = MANAGER):
    async with request.app.state.engine.begin() as conn:
        await _space(conn, space_id, user, edit=True)
        page_ids = [p["id"] for p in await spaces.tree(conn, space_id)]
        files = await spaces.file_keys(conn, page_ids)
        await spaces.unindex_pages(conn, page_ids)
        await conn.execute(text("DELETE FROM spaces WHERE id = :s"), {"s": space_id})
    _remove_files(request, files)
    log.info("Bereich gelöscht", extra={"by": user.id, "space_id": space_id})
    return redirect(PAGE, ok="Bereich gelöscht.")


# --- Seite lesen --------------------------------------------------------------------------------------

@router.get(PAGE + "/seite/{page_id:int}")
async def page_view(request: Request, page_id: int, version: OptInt = None, user: User = READER,
                    session: Session = Depends(current_session)):
    drafts = proc.sees_drafts(user)  # Prozess-Entwürfe nennen wir nur denen, die sie sehen dürfen
    async with request.app.state.engine.connect() as conn:
        page, space, level = await _page(conn, page_id, user)
        shown = None
        if version is not None and version != page["version"]:
            shown = (await conn.execute(text(
                "SELECT v.version, v.title, v.body, v.file_name, v.created_at, u.display_name AS author FROM page_versions v "
                "LEFT JOIN users u ON u.id = v.author_id WHERE v.page_id = :p AND v.version = :v"),
                {"p": page_id, "v": version})).mappings().one_or_none()
            if shown is None:
                raise HTTPException(404, "Diese Version gibt es nicht.")
        pages = await spaces.tree(conn, space["id"])
        all_spaces = await spaces.readable_spaces(conn, user)
        file = None if shown else await spaces.file_of(conn, page_id)
        file_html = (await conn.execute(text("SELECT html FROM page_files WHERE page_id = :p"),
                                        {"p": page_id})).scalar_one() if file and file["ext"] != "pdf" else ""
        where, params = scope_sql(AccessScope.of(user))  # nur Dokumente, die diese Person auch finden darf
        documents = (await conn.execute(text(
            f"SELECT l.id, d.id AS document_id, d.filename, d.ext, s.name AS source FROM page_links l "
            f"JOIN {FROM_DOCUMENTS} ON d.id = l.target_id WHERE l.page_id = :p AND l.kind = 'dokument' AND {where} "
            "ORDER BY lower(d.filename)"), {**params, "p": page_id})).mappings().all()
        related = (await conn.execute(text(
            f"SELECT l.id, l.kind, l.target_id, coalesce({proc.reader_title('pr')}, f.title) AS title FROM page_links l "
            "LEFT JOIN processes pr ON l.kind = 'prozess' AND pr.id = l.target_id AND (:drafts OR pr.version > 0) "
            # ein verknüpftes Formular sieht nur, wer es auch sonst kennt: Empfänger, wer es angelegt hat, Administratoren
            f"LEFT JOIN forms f ON l.kind = 'formular' AND f.id = l.target_id AND {forms.VISIBLE} "
            f"WHERE l.page_id = :p AND l.kind <> 'dokument' AND coalesce({proc.reader_title('pr')}, f.title) IS NOT NULL "
            "ORDER BY l.kind, 4"), {"p": page_id, "drafts": drafts, **forms.visible_for(user)})).mappings().all()
        tasks = (await conn.execute(text(
            "SELECT t.id, t.text, t.due, t.done, t.assignee_id, u.display_name AS assignee FROM page_tasks t "
            "LEFT JOIN users u ON u.id = t.assignee_id WHERE t.page_id = :p ORDER BY t.done, t.due NULLS LAST, t.id"),
            {"p": page_id})).mappings().all()
        comments = (await conn.execute(text(
            "SELECT c.id, c.body, c.created_at, c.user_id, u.display_name AS author FROM page_comments c "
            "LEFT JOIN users u ON u.id = c.user_id WHERE c.page_id = :p ORDER BY c.id"), {"p": page_id})).mappings().all()
        mine = (await conn.execute(text(
            "SELECT EXISTS (SELECT 1 FROM page_watchers WHERE page_id = :p AND user_id = :u) AS watching, "
            "EXISTS (SELECT 1 FROM page_reads WHERE page_id = :p AND user_id = :u) AS confirmed, "
            "(SELECT count(*) FROM page_reads WHERE page_id = :p) AS confirmations"),
            {"p": page_id, "u": user.id})).one()
        can_edit = level == "bearbeiten"
        extra: dict = {}
        if can_edit:
            extra = {"users": (await audience.choices(conn))["benutzer"], "readers": await spaces.reader_count(conn, space["id"]),
                     "processes": (await conn.execute(text(
                         f"SELECT p.id, {proc.reader_title()} AS title FROM processes p "
                         f"WHERE :drafts OR p.version > 0 ORDER BY lower({proc.reader_title()})"),
                         {"drafts": drafts})).mappings().all(),
                     "forms": (await conn.execute(text(
                         f"SELECT f.id, f.title FROM forms f WHERE NOT f.is_template AND f.status <> 'entwurf' "
                         f"AND {forms.VISIBLE} ORDER BY lower(f.title)"), forms.visible_for(user))).mappings().all()}
        access = {}
        for lvl, _label in spaces.LEVELS:
            access[lvl] = [e["label"] for e in await audience.describe(conn, (await conn.execute(text(
                "SELECT kind, value FROM space_access WHERE space_id = :s AND level = :l ORDER BY kind, value"),
                {"s": space["id"], "l": lvl})).all())]
    if file:  # die Seite besteht aus einer Datei: Word und Excel als beim Hochladen erzeugtes, gefiltertes HTML
        html, toc = Markup(file_html), []
    else:
        html, toc = richtext.render(shown["body"] if shown else page["body"])
    return render(request, "space_page.html", {
        "space": space, "page": page, "shown": shown, "html": html, "toc": toc, "pages": pages, "spaces": all_spaces,
        "file": file, "file_kind": pagefiles.KIND_LABELS.get(file["ext"]) if file else "",
        "trail": spaces.trail(pages, page_id), "can_edit": can_edit, "can_manage": user.can("spaces.manage") and can_edit,
        "documents": documents, "related": related, "tasks": tasks, "comments": comments, "watching": mine.watching,
        "confirmed": mine.confirmed, "confirmations": mine.confirmations, "access": access,
        "link_kinds": spaces.LINK_KINDS, "today": date.today(), **extra,
    }, session=session, active="spaces")


@router.get(PAGE + "/seite/{page_id:int}/versionen")
async def versions_page(request: Request, page_id: int, user: User = READER,
                        session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        page, space, level = await _page(conn, page_id, user)
        versions = (await conn.execute(text(
            "SELECT v.version, v.title, v.file_name, v.created_at, u.display_name AS author FROM page_versions v "
            "LEFT JOIN users u ON u.id = v.author_id WHERE v.page_id = :p ORDER BY v.version DESC"),
            {"p": page_id})).mappings().all()
    return render(request, "space_versions.html", {"space": space, "page": page, "versions": versions,
                                                   "can_edit": level == "bearbeiten"}, session=session, active="spaces")


# --- Seite bearbeiten ---------------------------------------------------------------------------------

@router.get(PAGE + "/{space_id:int}/neu")
async def new_page(request: Request, space_id: int, unter: OptInt = None, user: User = READER,
                   session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        space, _ = await _space(conn, space_id, user, edit=True)
        pages = await spaces.tree(conn, space_id)
    return render(request, "space_page_edit.html", {"space": space, "page": None, "pages": pages, "parent_id": unter,
                                                    "blocked": set(), "can_news": user.can("news.write"), "file": None,
                                                    "max_mb": request.app.state.settings.upload_max_mb},
                  session=session, active="spaces")


@router.get(PAGE + "/seite/{page_id:int}/bearbeiten")
async def edit_page(request: Request, page_id: int, user: User = READER, session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        page, space, _ = await _page(conn, page_id, user, edit=True)
        pages = await spaces.tree(conn, space["id"])
        file = await spaces.file_of(conn, page_id)
    return render(request, "space_page_edit.html", {
        "space": space, "page": page, "pages": pages, "parent_id": page["parent_id"],
        "blocked": spaces.descendants(pages, page_id), "can_news": user.can("news.write"), "file": file,
        "max_mb": request.app.state.settings.upload_max_mb}, session=session, active="spaces")


@router.post(PAGE + "/{space_id:int}/neu", dependencies=UPLOAD_GUARDS)
@router.post(PAGE + "/seite/{page_id:int}/bearbeiten", dependencies=UPLOAD_GUARDS)
async def save_page(request: Request, space_id: int | None = None, page_id: int | None = None, title: str = Form(""),
                    body: str = Form(""), parent_id: str = Form(""), must_confirm: str = Form(""),
                    read_by: str = Form(""), reset_reads: str = Form(""), as_news: str = Form(""),
                    inhalt: str = Form("text"), datei: UploadFile | None = File(None), user: User = READER):
    """Seite speichern. Der Inhalt ist Text oder (inhalt=datei) eine Datei: PDF, Word oder Excel (C-45). Ohne neue
    Datei bleibt die bisherige; mit inhalt=text wird aus einer Datei-Seite wieder eine Text-Seite."""
    back = f"{_page_url(page_id)}/bearbeiten" if page_id is not None else f"{PAGE}/{space_id}/neu"
    title = " ".join(title.split())[:200]
    as_file = inhalt == "datei"
    upload = datei if as_file and datei is not None and datei.filename else None
    async with request.app.state.engine.connect() as conn:  # Rechte prüfen, bevor die Datei angenommen wird
        if page_id is not None:
            await _page(conn, page_id, user, edit=True)
            has_file = await spaces.file_of(conn, page_id) is not None
        else:
            await _space(conn, space_id, user, edit=True)
            has_file = False
    if not title:
        return redirect(back, error="Bitte einen Titel angeben.")
    if as_file and upload is None and not has_file:
        return redirect(back, error="Bitte eine Datei wählen (PDF, Word oder Excel).")
    new_file = None
    if upload is not None:
        try:
            new_file = await _take_file(request, upload, user)
        except storage.UploadError as exc:
            return redirect(back, error=str(exc))
    obsolete: list[str] = []
    try:
        saved = await _store_page(request, user, space_id, page_id, title, "" if as_file else body, parent_id, must_confirm,
                                  read_by, reset_reads, as_news, new_file, not as_file, obsolete, back)
    except BaseException:
        if new_file:  # nichts gespeichert: Die eben abgelegte Datei bleibt nicht liegen
            _remove_files(request, [new_file["storage_key"]])
        raise
    if isinstance(saved, int):
        _remove_files(request, obsolete)
        log.info("Seite gespeichert", extra={"by": user.id, "page_id": saved, "datei": bool(new_file)})
        return redirect(_page_url(saved), ok="Seite gespeichert.")
    if new_file:
        _remove_files(request, [new_file["storage_key"]])
    return saved


async def _store_page(request: Request, user: User, space_id, page_id, title, body, parent_id, must_confirm, read_by,
                      reset_reads, as_news, new_file, drop_file, obsolete, back):
    """Der Datenbankteil des Speicherns: liefert die Nummer der Seite oder eine Weiterleitung mit Fehlermeldung."""
    async with request.app.state.engine.begin() as conn:
        if page_id is not None:
            _, space, _ = await _page(conn, page_id, user, edit=True)
        else:
            space, _ = await _space(conn, space_id, user, edit=True)
        pages = await spaces.tree(conn, space["id"])
        parent = int(parent_id) if is_number(parent_id) else None
        try:
            if not title:
                raise ValueError("Bitte einen Titel angeben.")
            if parent is not None and parent not in {p["id"] for p in pages}:
                raise ValueError("Die übergeordnete Seite gibt es in diesem Bereich nicht.")
            if page_id is not None and parent in spaces.descendants(pages, page_id):
                raise ValueError("Eine Seite kann nicht unter sich selbst liegen.")
            due = _date(read_by, "„Lesen bis“")
        except ValueError as exc:
            return redirect(back, error=str(exc))
        page_id = await spaces.save_page(conn, space_id=space["id"], page_id=page_id, parent_id=parent, title=title,
                                         body=body.replace("\r\n", "\n").strip()[:100_000],
                                         must_confirm=must_confirm == "on", read_by=due, user=user, file=new_file,
                                         drop_file=drop_file, obsolete=obsolete)
        if reset_reads == "on":
            await conn.execute(text("DELETE FROM page_reads WHERE page_id = :p"), {"p": page_id})
        if as_news == "on" and user.can("news.write"):  # eine Nachricht legt nur an, wer Nachrichten erstellen darf
            targets = (await conn.execute(text(
                "SELECT DISTINCT kind, value FROM space_access WHERE space_id = :s AND kind IN ('alle', 'abteilung', "
                "'standort')"), {"s": space["id"]})).all()
            for target in targets:
                await conn.execute(text(
                    "INSERT INTO news (title, body, audience, audience_value, must_confirm, link_url, link_label, author_id) "
                    "VALUES (:t, :b, :a, :v, false, :l, 'Seite öffnen', :u)"),
                    {"t": title, "b": f"Bereich {space['name']}", "a": target.kind, "v": target.value,
                     "l": _page_url(page_id), "u": user.id})
    return page_id


@router.post(PAGE + "/seite/{page_id:int}/versionen/{version:int}/wiederherstellen", dependencies=[Depends(csrf_protect)])
async def restore_version(request: Request, page_id: int, version: int, user: User = READER):
    async with request.app.state.engine.begin() as conn:
        page, space, _ = await _page(conn, page_id, user, edit=True)
        old = (await conn.execute(text(
            "SELECT title, body, file_name FROM page_versions WHERE page_id = :p AND version = :v"),
            {"p": page_id, "v": version})).one_or_none()
        if old is None:
            raise HTTPException(404, "Diese Version gibt es nicht.")
        if old.file_name:  # aufbewahrt wird nur die jeweils aktuelle Datei
            return redirect(_page_url(page_id), error=f"Version {version} bestand aus der Datei „{old.file_name}“; "
                                                      "frühere Dateien werden nicht aufbewahrt.")
        obsolete: list[str] = []
        await spaces.save_page(conn, space_id=space["id"], page_id=page_id, parent_id=page["parent_id"],
                               title=old.title, body=old.body, must_confirm=page["must_confirm"],
                               read_by=page["read_by"], user=user, drop_file=True, obsolete=obsolete)
    _remove_files(request, obsolete)
    return redirect(_page_url(page_id), ok=f"Version {version} wiederhergestellt.")


@router.post(PAGE + "/seite/{page_id:int}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_page(request: Request, page_id: int, user: User = READER):
    async with request.app.state.engine.begin() as conn:
        page, space, _ = await _page(conn, page_id, user, edit=True)
        gone = spaces.descendants(await spaces.tree(conn, space["id"]), page_id)
        files = await spaces.file_keys(conn, gone)
        await spaces.unindex_pages(conn, gone)
        await conn.execute(text("DELETE FROM pages WHERE id = :p"), {"p": page_id})
    _remove_files(request, files)
    log.info("Seite gelöscht", extra={"by": user.id, "page_id": page_id, "seiten": len(gone)})
    target = _page_url(page["parent_id"]) if page["parent_id"] else f"{PAGE}/{space['id']}"
    return redirect(target, ok="Seite gelöscht." if len(gone) == 1 else f"{len(gone)} Seiten gelöscht.")


@router.get(PAGE + "/seite/{page_id:int}/datei")
async def page_file(request: Request, page_id: int, laden: IntOrZero = 0, user: User = READER):
    """Die Datei, aus der die Seite besteht. PDF zeigt der Browser, eingebettet in die Seite oder im eigenen Tab;
    Word und Excel (und alles mit laden=1) kommen als Download."""
    async with request.app.state.engine.connect() as conn:
        await _page(conn, page_id, user)
        file = await spaces.file_of(conn, page_id)
    if file is None:
        raise HTTPException(404, "Diese Seite hat keine Datei.")
    try:
        path = storage.resolve(Path(request.app.state.settings.upload_dir), file["storage_key"])
    except storage.UploadError:
        raise HTTPException(404, "Die Datei gibt es nicht mehr.") from None
    if not path.is_file():
        raise HTTPException(404, "Die Datei gibt es nicht mehr.")
    inline = file["ext"] == "pdf" and not laden
    # eingebettet nur in Seiten dieser Anwendung (sonst gilt überall DENY)
    return FileResponse(path, media_type=pagefiles.MEDIA[file["ext"]], filename=file["filename"],
                        content_disposition_type="inline" if inline else "attachment",
                        headers={"X-Frame-Options": "SAMEORIGIN", "X-Content-Type-Options": "nosniff",
                                 "Cache-Control": "private, no-cache"})


# --- Beobachten, Lesebestätigung, Kommentare ----------------------------------------------------------

@router.post(PAGE + "/seite/{page_id:int}/beobachten", dependencies=[Depends(csrf_protect)])
async def toggle_watch(request: Request, page_id: int, user: User = READER):
    async with request.app.state.engine.begin() as conn:
        await _page(conn, page_id, user)
        gone = (await conn.execute(text("DELETE FROM page_watchers WHERE page_id = :p AND user_id = :u"),
                                   {"p": page_id, "u": user.id})).rowcount
        if not gone:
            await conn.execute(text("INSERT INTO page_watchers (page_id, user_id) VALUES (:p, :u)"),
                               {"p": page_id, "u": user.id})
    return redirect(_page_url(page_id))


@router.post(PAGE + "/seite/{page_id:int}/gelesen", dependencies=[Depends(csrf_protect)])
async def confirm_read(request: Request, page_id: int, user: User = READER):
    async with request.app.state.engine.begin() as conn:
        await _page(conn, page_id, user)
        await conn.execute(text("INSERT INTO page_reads (page_id, user_id) VALUES (:p, :u) ON CONFLICT DO NOTHING"),
                           {"p": page_id, "u": user.id})
    return redirect(_page_url(page_id) + "#gelesen")


@router.post(PAGE + "/seite/{page_id:int}/kommentare", dependencies=[Depends(csrf_protect)])
async def add_comment(request: Request, page_id: int, body: str = Form(""), user: User = READER):
    body = body.strip()[:2000]
    async with request.app.state.engine.begin() as conn:
        page, _, _ = await _page(conn, page_id, user)
        if not body:
            return redirect(_page_url(page_id) + "#kommentare", error="Der Kommentar ist leer.")
        await conn.execute(text("INSERT INTO page_comments (page_id, user_id, body) VALUES (:p, :u, :b)"),
                           {"p": page_id, "u": user.id, "b": body})
        for watcher in await spaces.watchers(conn, page_id, user.id):
            await add_notification(conn, watcher, "page_comment", f"Kommentar zu: {page['title']}",
                                   f"{user.display_name}: {body[:200]}", _page_url(page_id) + "#kommentare")
    return redirect(_page_url(page_id) + "#kommentare")


@router.post(PAGE + "/kommentare/{comment_id:int}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_comment(request: Request, comment_id: int, user: User = READER):
    async with request.app.state.engine.begin() as conn:
        row = (await conn.execute(text("SELECT page_id, user_id FROM page_comments WHERE id = :c"),
                                  {"c": comment_id})).one_or_none()
        if row is None:
            raise HTTPException(404, "Diesen Kommentar gibt es nicht.")
        _, _, level = await _page(conn, row.page_id, user)
        if row.user_id != user.id and level != "bearbeiten":
            raise Forbidden("Kommentare löscht, wer sie geschrieben hat oder die Seite bearbeiten darf.")
        await conn.execute(text("DELETE FROM page_comments WHERE id = :c"), {"c": comment_id})
    return redirect(_page_url(row.page_id) + "#kommentare")


# --- Aufgaben -----------------------------------------------------------------------------------------

@router.post(PAGE + "/seite/{page_id:int}/aufgaben", dependencies=[Depends(csrf_protect)])
async def add_task(request: Request, page_id: int, task: str = Form(""), assignee_id: str = Form(""),
                   due: str = Form(""), user: User = READER):
    back = _page_url(page_id) + "#aufgaben"
    async with request.app.state.engine.begin() as conn:
        page, _, _ = await _page(conn, page_id, user, edit=True)
        try:
            due_on = _date(due, "Der Termin")
            if not task.strip():
                raise ValueError("Bitte die Aufgabe beschreiben.")
        except ValueError as exc:
            return redirect(back, error=str(exc))
        assignee = None
        if is_number(assignee_id):
            assignee = (await conn.execute(text("SELECT id FROM users WHERE id = :u AND active"),
                                           {"u": int(assignee_id)})).scalar_one_or_none()
        await conn.execute(text("INSERT INTO page_tasks (page_id, text, assignee_id, due) VALUES (:p, :t, :a, :d)"),
                           {"p": page_id, "t": task.strip()[:300], "a": assignee, "d": due_on})
        if assignee and assignee != user.id:
            await add_notification(conn, assignee, "page_task", f"Aufgabe: {task.strip()[:150]}",
                                   f"Seite {page['title']}" + (f", bis {due_on:%d.%m.%Y}" if due_on else ""), back)
    return redirect(back)


async def _task(conn, task_id: int, user: User):
    task = (await conn.execute(text("SELECT id, page_id, assignee_id FROM page_tasks WHERE id = :t"),
                               {"t": task_id})).one_or_none()
    if task is None:
        raise HTTPException(404, "Diese Aufgabe gibt es nicht.")
    _, _, level = await _page(conn, task.page_id, user)
    return task, level


@router.post(PAGE + "/aufgaben/{task_id:int}", dependencies=[Depends(csrf_protect)])
async def toggle_task(request: Request, task_id: int, user: User = READER):
    async with request.app.state.engine.begin() as conn:
        task, level = await _task(conn, task_id, user)
        if level != "bearbeiten" and task.assignee_id != user.id:
            raise Forbidden("Aufgaben hakt ab, wem sie zugewiesen sind oder wer die Seite bearbeiten darf.")
        await conn.execute(text("UPDATE page_tasks SET done = NOT done WHERE id = :t"), {"t": task_id})
    return redirect(_page_url(task.page_id) + "#aufgaben")


@router.post(PAGE + "/aufgaben/{task_id:int}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_task(request: Request, task_id: int, user: User = READER):
    async with request.app.state.engine.begin() as conn:
        task, level = await _task(conn, task_id, user)
        if level != "bearbeiten":
            raise Forbidden("Aufgaben löscht, wer die Seite bearbeiten darf.")
        await conn.execute(text("DELETE FROM page_tasks WHERE id = :t"), {"t": task_id})
    return redirect(_page_url(task.page_id) + "#aufgaben")


# --- Verknüpfungen: Dokumente, Prozesse, Formulare ----------------------------------------------------

LINKABLE = "s.kind IN ('upload', 'share', 'm365')"  # Dokumente, die sich mit einer Seite verknüpfen lassen


@router.post(PAGE + "/seite/{page_id:int}/verknuepfungen", dependencies=[Depends(csrf_protect)])
async def add_link(request: Request, page_id: int, kind: str = Form(""), target: str = Form(""),
                   document_id: str = Form(""), user: User = READER):
    """document_id: das in der Vorschlagsliste gewählte Dokument; sonst gilt der eingegebene Name (oder die Nummer)."""
    back = _page_url(page_id) + ("#dateien" if kind == "dokument" else "#verknuepft")
    async with request.app.state.engine.begin() as conn:
        await _page(conn, page_id, user, edit=True)
        target_id = None
        if kind == "dokument":
            where, params = scope_sql(AccessScope.of(user))
            target_id = (await conn.execute(text(
                f"SELECT d.id FROM {FROM_DOCUMENTS} WHERE {LINKABLE} AND {where} "
                "AND (CAST(d.id AS text) = :v OR lower(d.filename) = lower(:v)) ORDER BY d.id LIMIT 1"),
                {**params, "v": document_id.strip() if is_number(document_id.strip()) else target.strip()})).scalar_one_or_none()
        elif kind in ("prozess", "formular") and is_number(target):
            # Prozesse nur, wenn man sie auch sieht (Entwürfe: wer bearbeiten oder freigeben darf); Formulare ebenso
            # (Empfänger, wer sie angelegt hat, Administratoren): Sonst zeigte die Seite den Titel jedes Formulars (B-50)
            if kind == "prozess":
                target_id = (await conn.execute(text("SELECT id FROM processes WHERE (:drafts OR version > 0) AND id = :t"),
                                                {"t": int(target), "drafts": proc.sees_drafts(user)})).scalar_one_or_none()
            else:
                target_id = (await conn.execute(text(
                    f"SELECT f.id FROM forms f WHERE f.id = :t AND NOT f.is_template AND f.status <> 'entwurf' "
                    f"AND {forms.VISIBLE}"), {"t": int(target), **forms.visible_for(user)})).scalar_one_or_none()
        if target_id is None:
            return redirect(back, error="Das Dokument wurde nicht gefunden." if kind == "dokument"
                            else "Bitte etwas zum Verknüpfen wählen.")
        await conn.execute(text("INSERT INTO page_links (page_id, kind, target_id) VALUES (:p, :k, :t) "
                                "ON CONFLICT DO NOTHING"), {"p": page_id, "k": kind, "t": target_id})
    return redirect(back)


@router.post(PAGE + "/verknuepfungen/{link_id:int}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_link(request: Request, link_id: int, user: User = READER):
    async with request.app.state.engine.begin() as conn:
        link = (await conn.execute(text("SELECT page_id, kind FROM page_links WHERE id = :l"),
                                   {"l": link_id})).one_or_none()
        if link is None:
            raise HTTPException(404, "Diese Verknüpfung gibt es nicht.")
        await _page(conn, link.page_id, user, edit=True)
        await conn.execute(text("DELETE FROM page_links WHERE id = :l"), {"l": link_id})
    return redirect(_page_url(link.page_id) + ("#dateien" if link.kind == "dokument" else "#verknuepft"))
