"""Überprüfungen einrichten und erledigen, Rückmeldungen der Prüfenden, Mitteilungen lesen."""

import logging
from datetime import date, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from sqlalchemy import text

from app import files, notify, reviews, storage, virus
from app.auth.deps import Forbidden, csrf_protect, current_session, require
from app.auth.service import Session, User
from app.digits import is_number
from app.search.fulltext import folder_paths
from app.web.common import local_target, redirect, render
from app.web.files_pages import UPLOAD_GUARDS, may_release

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.reviews")
EDITOR = Depends(require("docs.responsible"))
READER = Depends(require("leser"))


def _target(ansicht: str, document_id: int) -> str:
    """Zurück dorthin, woher das Formular kam: Seite der Überprüfung (ansicht=dokument) oder Liste."""
    if ansicht == "dokument":
        return reviews.detail_link(document_id)
    return f"/ueberpruefungen?ansicht={'alle' if ansicht == 'alle' else 'meine'}"


def _back(folder_id: str) -> str:
    """Zurück in den Ordner der Ablage, aus dem das Formular kam, sonst zur Liste der Überprüfungen."""
    return f"/dokumente?ordner={int(folder_id)}#ordner-{int(folder_id)}" if is_number(folder_id) else "/ueberpruefungen"


async def _visible(conn, user: User, document_id: int) -> None:
    """Ein Dokument in einem Ordner, den diese Person nicht sehen darf, gibt es für sie nicht (404)."""
    if await files.document_closed(conn, user, document_id):
        raise HTTPException(404, "Dokument nicht gefunden")


def _item(row, user: User, today: date, notice_days: int) -> dict:
    """Eine Überprüfung für die Anzeige: Stand, Tage bis zum Termin und was diese Person an ihr tun darf."""
    people = [{**r, "at": datetime.fromisoformat(r["at"]) if r["at"] else None} for r in row["reviewers"]]
    groups = [{**g, "at": datetime.fromisoformat(g["at"]) if g["at"] else None} for g in row["review_groups"]]
    # die eigene Rückmeldung: als eingetragene Person, sonst die, die man für eine Gruppe gegeben hat
    mine = next((r for r in people if r["id"] == user.id), None) or next(
        (g for g in groups if g["member"] and g["by_id"] == user.id), None)
    return {
        **row, "reviewers": people, "review_groups": groups,
        "status": reviews.status_of(row["next_due"], today, notice_days), "days": (row["next_due"] - today).days,
        "may_complete": user.can("docs.responsible") or row["responsible_id"] == user.id,
        # Rückmeldung geben: als eingetragene Person oder für eine prüfende Gruppe, für die noch niemand anderes
        # gemeldet hat
        "can_check": any(r["id"] == user.id for r in people)
        or any(g["member"] and (not g["checked"] or g["by_id"] == user.id) for g in groups),
        "open": any(r["id"] == user.id and not r["checked"] for r in people)
        or any(g["member"] and not g["checked"] for g in groups),
        "mine": mine,
    }


def chosen_reviewers(form) -> tuple[list[int], list[int]]:
    """Die im Formular gewählten Prüfenden: (Personen, Gruppen). Felder reviewers und groups, dazu pruefende mit
    den Schlüsseln der Auswahl (u12, g3)."""
    users = [int(v) for v in form.getlist("reviewers") if is_number(str(v))]
    groups = [int(v) for v in form.getlist("groups") if is_number(str(v))]
    for key in form.getlist("pruefende"):
        kind, number = str(key)[:1], str(key)[1:]
        if is_number(number) and kind in ("u", "g"):
            (users if kind == "u" else groups).append(int(number))
    return users, groups


@router.get("/ueberpruefungen")
async def reviews_page(request: Request, ansicht: str = "meine", user: User = READER,
                       session: Session = Depends(current_session)):
    settings = request.app.state.settings
    show_all = ansicht == "alle" and user.can("docs.responsible")
    today = date.today()
    async with request.app.state.engine.connect() as conn:
        rows = await reviews.list_reviews(conn, user=user, only_mine=not show_all)
        paths = folder_paths((await conn.execute(text("SELECT id, parent_id, name FROM folders"))).all())
        closed = await files.closed_folders(conn, user)
    items = [{**_item(row, user, today, settings.review_notice_days),
              # eigene Überprüfung in einem Ordner, den die Person nicht sehen darf: Termin ja, Ort nein
              "location": "" if row["folder_id"] in closed else paths.get(row["folder_id"], "")} for row in rows]
    return render(request, "reviews.html", {"items": items, "show_all": show_all, "can_see_all": user.can("docs.responsible")},
                  session=session, active="reviews")


@router.get("/ueberpruefungen/dokument/{document_id}")
async def review_page(request: Request, document_id: int, user: User = READER,
                      session: Session = Depends(current_session)):
    """Die Überprüfung eines Dokuments: Arbeitsstand (geltende Fassung oder Entwurf), Rückmeldungen der Prüfenden
    und was diese Person tun darf. Zu sehen für die Beteiligten und für alle, die Überprüfungen einrichten dürfen."""
    settings = request.app.state.settings
    today = date.today()
    async with request.app.state.engine.connect() as conn:
        rows = await reviews.list_reviews(conn, user=user, only_mine=False, document_id=document_id)
        if not rows:
            raise HTTPException(404, "Für dieses Dokument ist keine Überprüfung eingerichtet.")
        item = _item(rows[0], user, today, settings.review_notice_days)
        closed = await files.document_closed(conn, user, document_id)
        draft = None if closed else (await conn.execute(text(
            "SELECT v.version, v.filename, v.uploaded_at, v.sha256, u.display_name AS uploaded_by "
            "FROM document_versions v LEFT JOIN users u ON u.id = v.uploaded_by "
            "WHERE v.document_id = :d AND v.state = 'entwurf'"), {"d": document_id})).mappings().one_or_none()
        choices = await reviews.pick_choices(conn) if item["may_complete"] else []
        log_rows = (await conn.execute(text(
            "SELECT l.reviewed_at, l.note, u.display_name AS reviewed_by FROM review_log l "
            "LEFT JOIN users u ON u.id = l.reviewed_by WHERE l.document_id = :d ORDER BY l.reviewed_at DESC, l.id DESC "
            "LIMIT 5"), {"d": document_id})).mappings().all()
    involved = item["responsible_id"] == user.id or item["can_check"] or item["open"]
    return render(request, "review_detail.html", {
        "item": item, "draft": draft, "closed": closed, "choices": choices, "log": log_rows,
        "results": reviews.RESULTS,
        "picked": [{"k": f"g{g['id']}", "name": f"Gruppe {g['name']}"} for g in item["review_groups"]]
        + [{"k": f"u{r['id']}", "name": r["name"]} for r in item["reviewers"]],
        # Entwurf hochladen: wer an der Überprüfung beteiligt ist oder freigeben darf
        "may_draft": not closed and (involved or may_release(user, item["responsible_id"])),
        "may_release": not closed and may_release(user, item["responsible_id"]),
        "max_mb": settings.upload_max_mb, "allowed_exts": sorted(settings.allowed_exts),
    }, session=session, active="reviews")


@router.post("/ueberpruefungen/dokument/{document_id}", dependencies=[Depends(csrf_protect)])
async def set_review(request: Request, document_id: int, interval_months: int = Form(...), responsible_id: str = Form(""),
                     next_due: str = Form(""), folder_id: str = Form(""), mit_pruefenden: str = Form(""),
                     user: User = EDITOR):
    """responsible_id: die verantwortliche Person des Dokuments; ohne Angabe bleibt sie, wie sie ist.
    mit_pruefenden: Das Formular trägt auch die Auswahl der Prüfenden (Ablage › Ändern); sie wird mit gespeichert."""
    try:
        due = date.fromisoformat(next_due) if next_due else None
    except ValueError:
        return redirect(_back(folder_id), error="Der Termin ist kein gültiges Datum.")
    try:
        async with request.app.state.engine.begin() as conn:
            await _visible(conn, user, document_id)
            due = await reviews.set_review(conn, document_id=document_id, interval_months=interval_months,
                                           responsible_id=int(responsible_id) if is_number(str(responsible_id)) else None,
                                           next_due=due, user=user, today=date.today())
            if mit_pruefenden:
                users, groups = chosen_reviewers(await request.form())
                await reviews.set_reviewers(conn, document_id=document_id, user_ids=users, user=user, group_ids=groups)
    except reviews.ReviewError as exc:
        return redirect(_back(folder_id), error=str(exc))
    log.info("Überprüfung eingerichtet", extra={"by": user.id, "document_id": document_id})
    return redirect(_back(folder_id), ok=f"Überprüfung eingerichtet. Nächster Termin: {reviews.german_date(due)}.")


@router.post("/ueberpruefungen/ordner/{folder_id}", dependencies=[Depends(csrf_protect)])
async def set_folder_review(request: Request, folder_id: int, interval_months: int = Form(...),
                            responsible_id: int = Form(...), next_due: str = Form(""), unterordner: str = Form(""),
                            bestehende: str = Form(""), user: User = EDITOR):
    """Überprüfung, verantwortliche Person und Prüfende für alle Dokumente eines Ordners der Ablage einrichten und
    als Regel am Ordner festhalten: Was später in den Ordner kommt, bekommt sie auch (reviews.apply_folder_rule).
    unterordner: auch die Ordner darunter; bestehende: auch Dokumente ändern, die schon eine Überprüfung haben."""
    back = _back(str(folder_id))
    try:
        due = date.fromisoformat(next_due) if next_due else None
    except ValueError:
        return redirect(back, error="Der Termin ist kein gültiges Datum.")
    users, groups = chosen_reviewers(await request.form())
    try:
        async with request.app.state.engine.begin() as conn:
            _root, by_id = await files.folder_tree(conn, await files.closed_folders(conn, user))
            folder = by_id.get(folder_id)
            if folder is None:  # auch: ein Ordner, den diese Person nicht sehen darf
                raise HTTPException(404, "Diesen Ordner gibt es nicht.")
            ids, queue = [], [folder]
            while queue:
                current = queue.pop()
                ids.append(current.id)
                if unterordner:
                    queue.extend(current.children)
            await reviews.set_folder_rule(
                conn, folder_id=folder_id, interval_months=interval_months, responsible_id=responsible_id,
                subfolders=bool(unterordner), user_ids=users, group_ids=groups, user=user)
            done, skipped = await reviews.set_folder(
                conn, folder_ids=ids, folder_name=folder.name, interval_months=interval_months,
                responsible_id=responsible_id, next_due=due, user_ids=users, group_ids=groups,
                overwrite=bool(bestehende), user=user, today=date.today())
    except reviews.ReviewError as exc:
        return redirect(back, error=str(exc))
    log.info("Überprüfung je Ordner eingerichtet", extra={"by": user.id, "folder_id": folder_id, "dokumente": done})
    if not done and not skipped:
        return redirect(back, ok="Regel gespeichert. Sie gilt für neue Dokumente.")
    text_ = f"Überprüfung für {'ein Dokument' if done == 1 else f'{done} Dokumente'} eingerichtet."
    if skipped:
        text_ += f" {skipped} mit bestehender Überprüfung unverändert."
    return redirect(back, ok=text_ + " Sie gilt auch für neue Dokumente.")


@router.post("/ueberpruefungen/ordner/{folder_id}/entfernen", dependencies=[Depends(csrf_protect)])
async def remove_folder_rule(request: Request, folder_id: int, user: User = EDITOR):
    """Die Regel des Ordners entfernen: Neue Dokumente bekommen keine Überprüfung mehr; bestehende bleiben."""
    async with request.app.state.engine.begin() as conn:
        _root, by_id = await files.folder_tree(conn, await files.closed_folders(conn, user))
        if folder_id not in by_id:
            raise HTTPException(404, "Diesen Ordner gibt es nicht.")
        removed = await reviews.remove_folder_rule(conn, folder_id)
    log.info("Regel des Ordners entfernt", extra={"by": user.id, "folder_id": folder_id})
    return redirect(_back(str(folder_id)), ok="Regel entfernt. Bestehende Überprüfungen bleiben." if removed else None)


@router.post("/ueberpruefungen/dokument/{document_id}/entfernen", dependencies=[Depends(csrf_protect)])
async def remove_review(request: Request, document_id: int, folder_id: str = Form(""), user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        await _visible(conn, user, document_id)
        await reviews.remove_review(conn, document_id)
    return redirect(_back(folder_id), ok="Die Überprüfung ist entfernt. Das Protokoll bleibt erhalten.")


@router.post("/ueberpruefungen/dokument/{document_id}/erledigt", dependencies=[Depends(csrf_protect)])
async def complete_review(request: Request, document_id: int, note: str = Form(""), ansicht: str = Form("meine"),
                          user: User = READER):
    target = _target(ansicht, document_id)
    try:
        async with request.app.state.engine.begin() as conn:
            due = await reviews.mark_reviewed(conn, document_id=document_id, user=user, note=note, today=date.today())
    except reviews.NotAllowed:
        raise Forbidden("Diese Überprüfung erledigt die verantwortliche Person oder wer Überprüfungen einrichten darf.") from None
    except reviews.ReviewError as exc:
        return redirect(target, error=str(exc))
    log.info("Überprüfung erledigt", extra={"by": user.id, "document_id": document_id})
    return redirect(target, ok=f"Als überprüft eingetragen. Nächster Termin: {reviews.german_date(due)}.")


@router.post("/ueberpruefungen/dokument/{document_id}/pruefer", dependencies=[Depends(csrf_protect)])
async def set_reviewers(request: Request, document_id: int, ansicht: str = Form("meine"), user: User = READER):
    target = _target(ansicht, document_id)
    chosen, chosen_groups = chosen_reviewers(await request.form())
    try:
        async with request.app.state.engine.begin() as conn:
            count = await reviews.set_reviewers(conn, document_id=document_id, user_ids=chosen, user=user,
                                                group_ids=chosen_groups)
    except reviews.NotAllowed:
        raise Forbidden("Prüfende legt die verantwortliche Person fest oder wer Überprüfungen einrichten darf.") from None
    except reviews.ReviewError as exc:
        return redirect(target, error=str(exc))
    log.info("Prüfende festgelegt", extra={"by": user.id, "document_id": document_id, "pruefende": count})
    return redirect(target, ok="Keine Prüfenden mehr eingetragen." if not count else
                    f"{count} Prüfende eingetragen." if count > 1 else "Eine prüfende Person oder Gruppe eingetragen.")


@router.post("/ueberpruefungen/dokument/{document_id}/geprueft", dependencies=[Depends(csrf_protect)])
async def checked(request: Request, document_id: int, note: str = Form(""), ansicht: str = Form("meine"),
                  ergebnis: str = Form("ohne"), user: User = READER):
    """Rückmeldung eines Prüfenden: ohne (keine Änderungen) oder vorschlag (Änderungsvorschlag als Text). Einen
    Entwurf lädt man mit /entwurf hoch."""
    target = _target(ansicht, document_id)
    if ergebnis not in ("ohne", "vorschlag"):
        return redirect(target, error="Diese Rückmeldung gibt es nicht.")
    try:
        async with request.app.state.engine.begin() as conn:
            await reviews.report(conn, document_id=document_id, user=user, result=ergebnis, note=note)
    except reviews.NotAllowed:
        raise Forbidden("Für dieses Dokument sind Sie nicht zur Prüfung eingetragen.") from None
    except reviews.ReviewError as exc:
        return redirect(target, error=str(exc))
    log.info("Rückmeldung zur Prüfung", extra={"by": user.id, "document_id": document_id, "ergebnis": ergebnis})
    return redirect(target, ok="Ihr Änderungsvorschlag ist gemeldet." if ergebnis == "vorschlag"
                    else "Gemeldet: keine Änderungen.")


@router.post("/ueberpruefungen/dokument/{document_id}/entwurf", dependencies=UPLOAD_GUARDS)
async def upload_draft(request: Request, document_id: int, datei: UploadFile | None = File(None), note: str = Form(""),
                       basis: str = Form(""), user: User = READER):
    """Zur Überprüfung einen Entwurf hochladen. Je Dokument gibt es einen Entwurf: Der neue tritt an die Stelle des
    wartenden. basis: Prüfsumme des Entwurfs, den die Seite beim Laden zeigte (leer: keiner) – liegt inzwischen ein
    anderer vor, wird nichts überschrieben. Erlaubt für die Beteiligten und für alle, die freigeben dürfen."""
    target = reviews.detail_link(document_id)
    settings = request.app.state.settings
    base = Path(settings.upload_dir)
    async with request.app.state.engine.connect() as conn:
        mine = await reviews.part(conn, document_id, user)
        if mine is None:
            raise HTTPException(404, "Für dieses Dokument ist keine Überprüfung eingerichtet.")
        if not (mine.involved or may_release(user, mine.responsible_id)):
            raise Forbidden("Einen Entwurf lädt hoch, wer an der Überprüfung beteiligt ist.")
        await _visible(conn, user, document_id)
    if datei is None or not datei.filename:
        return redirect(target, error="Es wurde keine Datei ausgewählt.")
    key = None
    try:
        key, filename, size, sha256 = await storage.save_upload(
            datei, base, settings.upload_max_mb << 20, settings.allowed_exts)
        await virus.guard(request.app, filename=filename, user_id=user.id, path=storage.resolve(base, key))
        async with request.app.state.engine.begin() as conn:
            # erst sperren, dann vergleichen: Zwei gleichzeitige Uploads überschreiben einander nicht
            await conn.execute(text("SELECT 1 FROM documents WHERE id = :d FOR UPDATE"), {"d": document_id})
            waiting = await files.draft_of(conn, document_id)
            if (waiting.sha256 if waiting else "") != basis:
                raise files.FilesError("Inzwischen liegt ein anderer Entwurf vor. Bitte arbeiten Sie auf diesem Stand "
                                       "weiter und laden Sie dann erneut hoch.")
            # Das Dokument behält seinen Namen, wie auch immer die Datei beim Prüfenden heißt; nur die Endung folgt ihr
            filename = Path(mine.filename).stem + Path(filename).suffix.lower()
            version, replaced = await files.add_draft(conn, document_id=document_id, key=key, filename=filename,
                                                      size=size, sha256=sha256, user_id=user.id)
            await reviews.draft_uploaded(conn, document_id=document_id, user=user, version=version, note=note)
    except (storage.UploadError, files.FilesError, reviews.ReviewError) as exc:
        if key:
            storage.remove(base, key)
        return redirect(target, error=str(exc))
    if replaced:
        storage.remove(base, replaced)
    log.info("Entwurf zur Überprüfung", extra={"by": user.id, "document_id": document_id, "fassung": version})
    return redirect(target, ok=f"Fassung {version} liegt als Entwurf vor. Veröffentlicht bleibt die bisherige Fassung.")


@router.get("/mitteilungen")
async def notifications_page(request: Request, user: User = READER, session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        items = await notify.list_notifications(conn, user.id)
    return render(request, "notifications.html", {"items": items}, session=session, active="notifications")


@router.post("/mitteilungen/gelesen", dependencies=[Depends(csrf_protect)])
async def read_all(request: Request, user: User = READER):
    async with request.app.state.engine.begin() as conn:
        await notify.mark_read(conn, user.id)
    return redirect("/mitteilungen")


@router.post("/mitteilungen/{notification_id}/gelesen", dependencies=[Depends(csrf_protect)])
async def read_one(request: Request, notification_id: int, weiter: str = Form(""), user: User = READER):
    """Als gelesen vermerken und, wenn die Mitteilung auf eine Seite zeigt, dorthin gehen."""
    async with request.app.state.engine.begin() as conn:
        await notify.mark_read(conn, user.id, notification_id)
        link = (
            await conn.execute(text("SELECT link FROM notifications WHERE id = :id AND user_id = :u"),
                               {"id": notification_id, "u": user.id})
        ).scalar_one_or_none()
    return redirect(local_target(link, "/mitteilungen") if weiter == "1" else "/mitteilungen")
