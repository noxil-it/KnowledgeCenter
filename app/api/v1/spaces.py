"""Bereiche und ihre Seiten: lesen, erstellen, ändern.

Welche Bereiche ein Schlüssel sieht und wo er schreiben darf, steht am Bereich (Lesen, Bearbeiten), wie für jeden
Benutzer. Bereiche anlegen und einstellen verlangt das Recht „Bereiche anlegen und verwalten“.
"""

import json
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import text

from app import audience, pagefiles, richtext, spaces, storage
from app.api.v1.common import PREFIX, Body, Target, call_page, changed, items, on
from app.auth.deps import require
from app.auth.service import User
from app.web import space_pages as pages
from app.web.files_pages import limit_body

router = APIRouter(prefix=PREFIX, tags=["Bereiche"])
READER = Depends(require("leser"))
MANAGER = Depends(require("spaces.manage"))


class SpaceIn(Body):
    name: str
    description: str = ""
    read: list[Target] = []  # wer lesen darf
    edit: list[Target] = []  # wer Seiten schreiben darf; das anlegende Konto gehört immer dazu


class SpaceChange(Body):
    name: str | None = None
    description: str | None = None
    read: list[Target] | None = None
    edit: list[Target] | None = None


class PageIn(Body):
    title: str
    body: str = ""  # Text mit einfacher Auszeichnung: # Überschrift, - Liste, **fett**, [Text](https://…)
    parent_id: int | None = None
    must_confirm: bool = False
    read_by: date | None = None
    as_news: bool = False  # zusätzlich als Nachricht (verlangt das Recht, Nachrichten zu schreiben)


class PageChange(Body):
    title: str | None = None
    body: str | None = None  # macht aus einer Seite, die aus einer Datei besteht, wieder eine Textseite
    parent_id: int | None = None
    must_confirm: bool | None = None
    read_by: date | None = None
    reset_reads: bool = False  # Lesebestätigungen zurücksetzen


# --- Bereiche -----------------------------------------------------------------------------------------

async def _space(request: Request, space_id: int, user: User) -> dict:
    async with request.app.state.engine.connect() as conn:
        space, level = await pages._space(conn, space_id, user)
        access = {}
        for name, key in (("read", "lesen"), ("edit", "bearbeiten")):
            access[name] = await audience.describe(conn, (await conn.execute(text(
                "SELECT kind, value FROM space_access WHERE space_id = :s AND level = :l ORDER BY kind, value"),
                {"s": space_id, "l": key})).all())
        tree = await spaces.tree(conn, space_id)
    return {"id": space["id"], "name": space["name"], "description": space["description"],
            "created_at": space["created_at"], "can_edit": level == "bearbeiten", **access,
            "pages": [dict(p) for p in tree], "url": f"/bereiche/{space_id}"}


def _access(values: dict) -> dict:
    return {"name": values["name"], "description": values["description"],
            "lesen": json.dumps([{"kind": t["kind"], "value": t["value"]} for t in values["read"]]),
            "bearbeiten": json.dumps([{"kind": t["kind"], "value": t["value"]} for t in values["edit"]])}


@router.get("/spaces", summary="Bereiche auflisten")
async def list_spaces(request: Request, user: User = READER):
    """Die Bereiche, die dieses Konto lesen darf."""
    async with request.app.state.engine.connect() as conn:
        return items(await spaces.readable_spaces(conn, user))


@router.get("/spaces/{space_id}", summary="Einen Bereich mit Rechten und Seitenbaum lesen")
async def get_space(request: Request, space_id: int, user: User = READER):
    return await _space(request, space_id, user)


@router.post("/spaces", status_code=201, summary="Bereich erstellen")
async def create_space(request: Request, body: SpaceIn, user: User = MANAGER):
    done = await call_page(pages.add_space, request, user, {"name": body.name})
    space_id = done.number(r"/bereiche/(\d+)")
    try:
        await call_page(pages.save_space, request, user, _access(body.model_dump()), space_id=space_id)
    except HTTPException:
        await call_page(pages.delete_space, request, user, space_id=space_id)
        raise
    return await _space(request, space_id, user)


@router.patch("/spaces/{space_id}", summary="Bereich ändern")
@router.put("/spaces/{space_id}", include_in_schema=False)
async def update_space(request: Request, space_id: int, body: SpaceChange, user: User = MANAGER):
    """Nur die angegebenen Felder ändern sich; `read` und `edit` ersetzen jeweils die ganze Liste."""
    current = await _space(request, space_id, user)
    await call_page(pages.save_space, request, user, _access({**current, **changed(body)}),
                    space_id=space_id)
    return await _space(request, space_id, user)


@router.delete("/spaces/{space_id}", status_code=204, summary="Bereich mit allen Seiten löschen")
async def delete_space(request: Request, space_id: int, user: User = MANAGER):
    await call_page(pages.delete_space, request, user, space_id=space_id)


# --- Seiten -------------------------------------------------------------------------------------------

async def _page(request: Request, page_id: int, user: User) -> dict:
    async with request.app.state.engine.connect() as conn:
        page, space, level = await pages._page(conn, page_id, user)
        file = await spaces.file_of(conn, page_id)
        content = (await conn.execute(text("SELECT content FROM page_files WHERE page_id = :p"),
                                      {"p": page_id})).scalar_one_or_none() if file else None
        confirmations = (await conn.execute(text("SELECT count(*) FROM page_reads WHERE page_id = :p"),
                                            {"p": page_id})).scalar_one()
    out = {key: page[key] for key in ("id", "space_id", "parent_id", "title", "body", "version", "must_confirm",
                                      "read_by", "created_at", "updated_at", "editor")}
    out |= {"space": space["name"], "can_edit": level == "bearbeiten", "confirmations": confirmations,
            "html": "" if file else str(richtext.render(page["body"])[0]), "url": f"/bereiche/seite/{page_id}",
            "file": None}
    if file:  # die Seite besteht aus einer Datei: ihr Text, wie die Suche ihn kennt
        out["file"] = {"filename": file["filename"], "ext": file["ext"], "size_bytes": file["size_bytes"],
                       "text": content or "", "url": f"/api/v1/pages/{page_id}/file"}
    return out


def _page_form(values: dict, *, as_file: bool = False) -> dict:
    return {"title": values["title"], "body": values["body"], "parent_id": str(values["parent_id"] or ""),
            "must_confirm": on(values["must_confirm"]),
            "read_by": values["read_by"].isoformat() if values["read_by"] else "",
            "reset_reads": on(values.get("reset_reads")), "as_news": on(values.get("as_news")),
            "inhalt": "datei" if as_file else "text"}


@router.get("/spaces/{space_id}/pages", summary="Seiten eines Bereichs")
async def list_pages(request: Request, space_id: int, user: User = READER):
    """Die Seiten in Baumreihenfolge, jede mit ihrer Tiefe."""
    return items((await _space(request, space_id, user))["pages"])


@router.get("/pages/{page_id}", summary="Eine Seite lesen")
async def get_page(request: Request, page_id: int, user: User = READER):
    """`body` ist der Text mit Auszeichnung, `html` seine Darstellung. Besteht die Seite aus einer Datei, steht
    deren Text in `file.text`."""
    return await _page(request, page_id, user)


@router.get("/pages/{page_id}/file", summary="Datei einer Seite laden", response_class=FileResponse)
async def get_page_file(request: Request, page_id: int, user: User = READER):
    async with request.app.state.engine.connect() as conn:
        await pages._page(conn, page_id, user)
        file = await spaces.file_of(conn, page_id)
    try:
        path = storage.resolve(Path(request.app.state.settings.upload_dir), file["storage_key"]) if file else None
    except storage.UploadError:
        path = None
    if path is None or not path.is_file():
        raise HTTPException(404, "Diese Seite hat keine Datei.")
    return FileResponse(path, media_type=pagefiles.MEDIA[file["ext"]], filename=file["filename"])


@router.post("/spaces/{space_id}/pages", status_code=201, summary="Seite erstellen")
async def create_page(request: Request, space_id: int, body: PageIn, user: User = READER):
    """Verlangt „Bearbeiten“ im Bereich."""
    done = await call_page(pages.save_page, request, user, _page_form(body.model_dump()), space_id=space_id)
    return await _page(request, done.number(r"/bereiche/seite/(\d+)"), user)


@router.post("/spaces/{space_id}/pages/file", status_code=201, summary="Seite aus einer Datei erstellen",
             dependencies=[Depends(limit_body)])
async def create_file_page(request: Request, space_id: int, file: UploadFile, title: str = Form(""),
                           parent_id: int | None = Form(None), user: User = READER):
    """`multipart/form-data` mit `file` (PDF, Word .docx oder Excel .xlsx), `title` und wahlweise `parent_id`.
    Ohne Titel heißt die Seite wie die Datei."""
    values = {"title": title or Path(file.filename or "").stem, "body": "", "parent_id": parent_id,
              "must_confirm": False, "read_by": None}
    done = await call_page(pages.save_page, request, user, _page_form(values, as_file=True), space_id=space_id,
                           datei=file)
    return await _page(request, done.number(r"/bereiche/seite/(\d+)"), user)


@router.patch("/pages/{page_id}", summary="Seite ändern")
@router.put("/pages/{page_id}", include_in_schema=False)
async def update_page(request: Request, page_id: int, body: PageChange, user: User = READER):
    """Nur die angegebenen Felder ändern sich. Ändern sich Titel oder Text, entsteht eine neue Version."""
    current = await _page(request, page_id, user)
    changes = changed(body)
    keep_file = current["file"] is not None and "body" not in changes
    await call_page(pages.save_page, request, user, _page_form({**current, **changes}, as_file=keep_file),
                    page_id=page_id)
    return await _page(request, page_id, user)


@router.delete("/pages/{page_id}", status_code=204, summary="Seite mit ihren Unterseiten löschen")
async def delete_page(request: Request, page_id: int, user: User = READER):
    await call_page(pages.delete_page, request, user, page_id=page_id)
