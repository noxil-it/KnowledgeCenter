"""Schwarzes Brett (C-234–C-236): ansehen, verwalten (Seiten, Fenster, Inhalte) und die Anzeige ohne Anmeldung.
Regeln in app/board.py."""

import asyncio
import json
import logging
import shutil
import uuid
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy import text

from app import access, audit, board, i18n, licensing, storage, virus
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.digits import is_number
from app.web.common import STATIC_VERSION, redirect, render, user_language

router = APIRouter(include_in_schema=False)
public = APIRouter(include_in_schema=False)  # ohne Anmeldung: nur die Anzeige
log = logging.getLogger("kc.board")
PAGE = board.PAGE
READER = Depends(require("leser"))
EDITOR = Depends(require(board.RIGHT))
MANAGE = PAGE + "/verwalten"
IMAGE_HEADERS = {"Cache-Control": "private, max-age=31536000, immutable", "Content-Security-Policy": "default-src 'none'"}
EMPTY = "Zurzeit hängt nichts am Brett."


def frames(request: Request, response):
    """Die Seite bettet fremde Webseiten ein: Dafür erlaubt ihre Regel Rahmen von überall (sonst nur von hier)."""
    if request.app.state.settings.csp_enabled:
        from app.main import CSP  # erst hier: app.main bindet diese Seiten ein

        rule = CSP.replace("frame-src 'self'", "frame-src 'self' http: https:")
        response.headers["Content-Security-Policy"] = f"{rule}; frame-ancestors 'none'"
    return response


def _date(value: str) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        raise board.BoardError("Bitte ein gültiges Datum angeben.") from None


# --- ansehen ---

@router.get(PAGE)
async def board_page(request: Request, seite: int | None = None, user: User = READER,
                     session: Session = Depends(current_session)):
    preview = None
    if seite is not None and user.can(board.RIGHT):
        async with request.app.state.engine.connect() as conn:
            found = await board.slides(conn, slide_id=seite)
        preview = found[0] if found else None
    source = f"{PAGE}/daten" + (f"?seite={preview['id']}" if preview else "")
    return frames(request, render(request, "board.html", {
        "source": source, "preview": preview, "can_edit": user.can(board.RIGHT), "empty": EMPTY,
    }, session=session, active="board", fresh=True))


@router.get(PAGE + "/daten")
async def board_data(request: Request, seite: int | None = None, user: User = READER):
    async with request.app.state.engine.connect() as conn:
        if seite is not None and user.can(board.RIGHT):  # Vorschau einer Seite, auch einer abgeschalteten
            shown = await board.slides(conn, slide_id=seite)
        else:
            shown = await board.slides(conn, shown_only=True)
    return JSONResponse({**board.playlist(shown, f"{PAGE}/bild"), "build": STATIC_VERSION},
                        headers={"Cache-Control": "no-store"})


@router.get(PAGE + "/bild/{file_id:int}/{revision:int}/{page:int}")
async def board_image(request: Request, file_id: int, revision: int, page: int, klein: int = 0, user: User = READER):
    """Bild einer Seite; `klein=1` die Vorschau für den Editor. Wer das Brett verwaltet, sieht auch die Seiten einer
    Datei, die er gerade hochgeladen hat und die noch in keinem Fenster steckt."""
    async with request.app.state.engine.connect() as conn:
        if not user.can(board.RIGHT):
            # wie die Anzeige: nur, was das Brett heute zeigt – keine Bilder abgeschalteter, geplanter oder
            # abgelaufener Seiten (die Nummern der Dateien sind fortlaufend, B-71)
            shown = await board.slides(conn, shown_only=True)
            if not any(w["file_id"] == file_id for s in shown for w in s["windows"]):
                raise HTTPException(404, "Dieses Bild gibt es nicht.")
        image = await board.page_image(conn, file_id, page, small=bool(klein), pending=user.can(board.RIGHT))
    if image is None:
        raise HTTPException(404, "Dieses Bild gibt es nicht.")
    return Response(image, media_type="image/webp", headers=IMAGE_HEADERS)


# --- verwalten ---

@router.get(MANAGE)
async def manage_page(request: Request, user: User = EDITOR, session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        items = await board.slides(conn)
        shown = await board.display(conn)
        open_to_all = (await access.module_states(conn)).get(board.MODULE) == "an"
    address = f"{str(request.base_url).rstrip('/')}{board.PUBLIC}/{shown['token']}" if shown else ""
    return render(request, "board_manage.html", {
        "items": items, "address": address, "open_to_all": open_to_all, "ext_labels": board.EXT_LABELS,
    }, session=session, active="board", fresh=True)


@router.post(PAGE + "/seite", dependencies=[Depends(csrf_protect)])
async def create_slide(request: Request, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        slide_id = await board.create_slide(conn, user.id)
    return redirect(f"{PAGE}/seite/{slide_id}")


async def _slide(conn, slide_id: int) -> dict:
    found = await board.slides(conn, slide_id=slide_id)
    if not found:
        raise HTTPException(404, "Diese Seite gibt es nicht.")
    return found[0]


def _editor_window(window: dict) -> dict:
    keys = ("id", "x", "y", "w", "h", "kind", "url", "title", "body", "page_seconds", "name", "ext", "state", "error",
            "pages", "sheets", "sheet", "cell_range", "file_id", "revision", "size")
    return {key: window[key] for key in keys}


def _file_json(entry: dict) -> dict:
    """Was der Editor von einer Datei wissen muss (ohne den Speicherort)."""
    return {key: entry[key] for key in ("file_id", "name", "ext", "size", "state", "error", "pages", "sheets", "revision",
                                        "sheet", "cell_range")}


def _problem(request: Request, user: User, message: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": i18n.t(message, user_language(request, user))}, status_code=status)


@router.get(PAGE + "/seite/{slide_id:int}")
async def slide_page(request: Request, slide_id: int, user: User = EDITOR, session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        slide = await _slide(conn, slide_id)
        number = (await conn.execute(text(
            "SELECT count(*) FROM board_slides WHERE (position, id) <= (SELECT position, id FROM board_slides WHERE id = :s)"),
            {"s": slide_id})).scalar_one()
    slide["label"] = slide["title"] or f"Seite {number}"
    settings = request.app.state.settings
    return render(request, "board_slide.html", {
        "slide": slide, "windows": [_editor_window(w) for w in slide["windows"]],
        "layouts": [{"key": key, "label": label, "rects": [list(r) for r in rects]} for key, label, rects in board.LAYOUTS],
        "kinds": board.KINDS, "exts": sorted(board.EXTS), "sheet_exts": sorted(board.SHEET_EXTS),
        "max_mb": settings.upload_max_mb, "limits": {
            "seconds": [board.SECONDS_MIN, board.SECONDS_MAX], "page": [board.PAGE_SECONDS_MIN, board.PAGE_SECONDS_MAX],
            "windows": board.WINDOWS_MAX, "side": board.SIDE_MIN, "page_default": board.PAGE_SECONDS, "thumbs": 24},
    }, session=session, active="board", fresh=True)


# --- Dateien im Editor ---
# Eine Datei wird hochgeladen, sobald sie gewählt oder abgelegt ist: So läuft das Umwandeln schon, während man die
# Seite weiter einrichtet, und der Editor zeigt, was am Brett stehen wird. Zu ihrem Fenster gehört sie erst mit dem
# Speichern der Seite (board.save_slide); bis dahin ändert sie nichts am Brett.

@router.post(PAGE + "/datei", dependencies=[Depends(csrf_protect)])
async def upload_file(request: Request, user: User = EDITOR):
    form = await request.form()
    upload = form.get("file")
    settings = request.app.state.settings
    base = Path(settings.upload_dir)
    if upload is None or isinstance(upload, str) or not upload.filename:
        return _problem(request, user, "Bitte eine Datei wählen.")
    try:
        key, name, size, _digest = await storage.save_upload(upload, base, settings.upload_max_mb << 20, board.EXTS)
    except storage.UploadError as exc:
        return _problem(request, user, str(exc))
    try:
        await virus.guard(request.app, filename=name, user_id=user.id, path=storage.resolve(base, key))
        async with request.app.state.engine.begin() as conn:
            entry = await board.add_file(conn, name=name, ext=storage.extension(name), key=key, size=size)
            dropped = await _drop_pending(conn, form.get("ersetzt"))
    except storage.UploadError as exc:
        storage.remove(base, key)
        return _problem(request, user, str(exc))
    except BaseException:
        storage.remove(base, key)
        raise
    if dropped:
        storage.remove(base, dropped)
    return JSONResponse(_file_json(entry))


async def _drop_pending(conn, value) -> str | None:
    """Die Datei, an deren Stelle die neue tritt, gleich wieder löschen, wenn sie noch in keinem Fenster steckt."""
    try:
        return await board.drop_pending(conn, int(str(value))) if value not in (None, "") else None
    except ValueError:
        return None


@router.post(PAGE + "/datei/{file_id:int}/ausschnitt", dependencies=[Depends(csrf_protect)])
async def file_part(request: Request, file_id: int, user: User = EDITOR):
    """Anderes Blatt oder anderer Bereich einer Excel-Datei: als eigene Datei, die gleich umgewandelt wird. Die
    bisherige bleibt, bis die Seite gespeichert ist; so ändert die Vorschau im Editor nichts am Brett."""
    form = await request.form()
    settings = request.app.state.settings
    base = Path(settings.upload_dir)
    async with request.app.state.engine.connect() as conn:
        source = await board.file(conn, file_id)
    if source is None or source["ext"] not in board.SHEET_EXTS:
        raise HTTPException(404, "Diese Datei gibt es nicht.")
    try:
        cell_range = board.normal_range(str(form.get("cell_range", "")))
    except board.BoardError as exc:
        return _problem(request, user, str(exc))
    sheet = " ".join(str(form.get("sheet", "")).split())[:200]
    token = uuid.uuid4().hex
    key = f"{token[:2]}/{token}/{storage.safe_filename(source['name'])}"
    try:
        origin, target = storage.resolve(base, source["storage_key"]), storage.resolve(base, key)
        if not origin.is_file():
            return _problem(request, user, "Die Datei liegt nicht mehr in der Ablage.", 404)
        target.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(shutil.copyfile, origin, target)
        async with request.app.state.engine.begin() as conn:
            entry = await board.add_file(conn, name=source["name"], ext=source["ext"], key=key, size=source["size"],
                                         sheet=sheet, cell_range=cell_range, like=file_id)
            dropped = await _drop_pending(conn, form.get("ersetzt"))
    except BaseException:
        storage.remove(base, key)
        raise
    if dropped:
        storage.remove(base, dropped)
    return JSONResponse(_file_json(entry))


@router.post(PAGE + "/datei/{file_id:int}/verwerfen", dependencies=[Depends(csrf_protect)])
async def file_discard(request: Request, file_id: int, user: User = EDITOR):
    """Eine hochgeladene Datei wieder löschen, die noch in keinem Fenster steckt (im Editor entfernt oder ersetzt)."""
    async with request.app.state.engine.begin() as conn:
        dropped = await board.drop_pending(conn, file_id)
    if dropped:
        storage.remove(Path(request.app.state.settings.upload_dir), dropped)
    return JSONResponse({"removed": bool(dropped)})


@router.get(PAGE + "/datei/stand")
async def file_states(request: Request, ids: str = "", user: User = EDITOR):
    """Stand der Dateien, die der Editor gerade zeigt (Seitenzahl, Blätter, Fehler)."""
    wanted = [int(part) for part in ids.split(",")[:board.WINDOWS_MAX * 2] if is_number(part) and len(part) < 10]
    async with request.app.state.engine.connect() as conn:
        found = await board.files(conn, wanted) if wanted else []
    return JSONResponse({"files": [_file_json(entry) for entry in found]}, headers={"Cache-Control": "no-store"})


@router.get(PAGE + "/datei/{file_id:int}/zellen")
async def file_cells(request: Request, file_id: int, user: User = EDITOR):
    async with request.app.state.engine.connect() as conn:
        if await board.file(conn, file_id) is None:
            raise HTTPException(404, "Diese Datei gibt es nicht.")
        sheets = await board.cells(conn, file_id)
    return JSONResponse({"sheets": sheets}, headers={"Cache-Control": "no-store"})


@router.get(PAGE + "/datei/{file_id:int}/original")
async def file_original(request: Request, file_id: int, user: User = EDITOR):
    async with request.app.state.engine.connect() as conn:
        entry = await board.file(conn, file_id)
    if entry is None:
        raise HTTPException(404, "Diese Datei gibt es nicht.")
    try:
        path = storage.resolve(Path(request.app.state.settings.upload_dir), entry["storage_key"])
    except storage.UploadError:
        raise HTTPException(404, "Diese Datei gibt es nicht.") from None
    if not path.is_file():
        raise HTTPException(404, "Die Datei ist am Speicherort nicht mehr vorhanden")
    return FileResponse(path, filename=entry["name"], media_type="application/octet-stream",
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store",
                                 "Content-Security-Policy": "sandbox"})


@router.post(PAGE + "/seite/{slide_id:int}", dependencies=[Depends(csrf_protect)])
async def save_slide(request: Request, slide_id: int, user: User = EDITOR):
    back = f"{PAGE}/seite/{slide_id}"
    form = await request.form()
    base = Path(request.app.state.settings.upload_dir)
    try:
        try:
            items = json.loads(str(form.get("windows", "")) or "[]")
        except ValueError:
            raise board.BoardError("Die Aufteilung ist nicht lesbar.") from None
        if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
            raise board.BoardError("Die Aufteilung ist nicht lesbar.")
        for item in items:
            item.pop("upload", None)  # Dateien kommen über „/brett/datei“, nie als Speicherort aus dem Formular
        async with request.app.state.engine.begin() as conn:
            slide = await _slide(conn, slide_id)
            result = await board.save_slide(
                conn, slide_id, user.id, title=str(form.get("title", "")), seconds=form.get("seconds", ""),
                active=bool(form.get("active")), show_from=_date(str(form.get("show_from", ""))),
                show_until=_date(str(form.get("show_until", ""))), windows=items)
            await audit.record(conn, "brett.seite", user, str(form.get("title", "")).strip()[:200] or slide["label"])
    except board.BoardError as exc:
        return redirect(back, error=str(exc))
    for key in result["removed"]:
        storage.remove(base, key)
    cause = result["raised"]
    if cause:
        return redirect(back, ok=f"Gespeichert. Dauer der Seite auf {result['seconds']} Sekunden angehoben: „{cause['name']}“ "
                                 f"hat {cause['pages']} Seiten zu je {cause['page_seconds']} Sekunden.")
    return redirect(back, ok="Gespeichert.")


@router.post(PAGE + "/seite/{slide_id:int}/{action}", dependencies=[Depends(csrf_protect)])
async def slide_action(request: Request, slide_id: int, action: str, user: User = EDITOR):
    if action not in ("hoch", "runter", "loeschen"):
        raise HTTPException(404, "Diese Seite gibt es nicht.")
    removed: list[str] = []
    async with request.app.state.engine.begin() as conn:
        slide = await _slide(conn, slide_id)
        if action == "loeschen":
            removed = await board.delete_slide(conn, slide_id)
            await audit.record(conn, "brett.seite_geloescht", user, slide["title"] or f"Seite {slide_id}")
        else:
            await board.move_slide(conn, slide_id, -1 if action == "hoch" else 1)
    base = Path(request.app.state.settings.upload_dir)
    for key in removed:
        storage.remove(base, key)
    return redirect(MANAGE, ok="Seite gelöscht." if action == "loeschen" else None)


@router.post(PAGE + "/anzeige/{action}", dependencies=[Depends(csrf_protect)])
async def display_action(request: Request, action: str, user: User = EDITOR):
    if action not in ("erzeugen", "abschalten"):
        raise HTTPException(404, "Diese Seite gibt es nicht.")
    async with request.app.state.engine.begin() as conn:
        if action == "erzeugen":
            await board.create_display(conn, user.id)
        else:
            await board.remove_display(conn)
        await audit.record(conn, "brett.anzeige", user, "Adresse erzeugt" if action == "erzeugen" else "abgeschaltet")
    return redirect(MANAGE, ok="Neue Adresse erzeugt. Eine frühere gilt nicht mehr." if action == "erzeugen"
                    else "Anzeige ohne Anmeldung abgeschaltet.")


# --- Anzeige ohne Anmeldung ---

async def _open(request: Request, conn, token: str) -> None:
    """Die Anzeige gibt es nur mit gültiger Lizenz, eingeschaltetem Modul und dem Kennzeichen aus der Verwaltung."""
    states = await access.module_states(conn)
    if not licensing.valid(request.app) or states.get(board.MODULE) != "an" or not await board.display_open(conn, token):
        raise HTTPException(404, "Diese Seite gibt es nicht.")


@public.get(board.PUBLIC + "/{token}")
async def display_page(request: Request, token: str):
    async with request.app.state.engine.connect() as conn:
        await _open(request, conn, token)
    response = render(request, "board_public.html", {"source": f"{board.PUBLIC}/{token}/daten", "empty": EMPTY})
    response.headers["Referrer-Policy"] = "no-referrer"  # die Adresse verrät das Kennzeichen: nie weitergeben
    response.headers["Cache-Control"] = "no-store"
    return frames(request, response)


@public.get(board.PUBLIC + "/{token}/daten")
async def display_data(request: Request, token: str):
    async with request.app.state.engine.connect() as conn:
        await _open(request, conn, token)
        shown = await board.slides(conn, shown_only=True)
    return JSONResponse({**board.playlist(shown, f"{board.PUBLIC}/{token}/bild"), "build": STATIC_VERSION},
                        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@public.get(board.PUBLIC + "/{token}/bild/{file_id:int}/{revision:int}/{page:int}")
async def display_image(request: Request, token: str, file_id: int, revision: int, page: int):
    async with request.app.state.engine.connect() as conn:
        await _open(request, conn, token)
        # nur, was die Anzeige gerade zeigt: keine Bilder abgeschalteter oder noch nicht fälliger Seiten
        shown = await board.slides(conn, shown_only=True)
        if not any(w["file_id"] == file_id for s in shown for w in s["windows"]):
            raise HTTPException(404, "Dieses Bild gibt es nicht.")
        image = await board.page_image(conn, file_id, page)
    if image is None:
        raise HTTPException(404, "Dieses Bild gibt es nicht.")
    return Response(image, media_type="image/webp", headers={**IMAGE_HEADERS, "Referrer-Policy": "no-referrer"})
