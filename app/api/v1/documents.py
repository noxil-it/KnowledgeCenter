"""Ablage: Ordner und Dokumente lesen, Dateien hochladen, ersetzen, verschieben, löschen und laden.

Die Ablage ist für alle Angemeldeten lesbar, soweit ein Ordner nicht auf Abteilungen eingeschränkt ist: Einen
solchen Ordner und seine Dokumente sieht nur, wer zu einer der Abteilungen gehört, und Konten mit der Rolle
Administrator; für alle anderen gibt es sie nicht (404). Schreiben verlangt das Recht „Dokumente hochladen und
bearbeiten“.
Ein hochgeladenes Dokument wird im Hintergrund indexiert (`status`: `pending`, dann `ok`). Laden lässt sich jedes
Dokument, das die Suche diesem Konto zeigt, auch aus Freigaben.
"""

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import text

from app import files
from app.api.v1.common import PREFIX, Body, call_page, items
from app.auth.deps import require
from app.auth.service import User
from app.web import files_pages as pages
from app.web import search_pages
from app.web.files_pages import limit_body

router = APIRouter(prefix=f"{PREFIX}/documents", tags=["Dokumente"])
READER = Depends(require("leser"))
EDITOR = Depends(require("docs.edit"))


class FolderIn(Body):
    name: str
    parent_id: int | None = None  # ohne Angabe: direkt in der Ablage


class FolderChange(Body):
    name: str


class Move(Body):
    folder_id: int


async def _tree(request: Request, user: User) -> tuple[files.Folder, dict[int, files.Folder]]:
    """Die Ordner, die dieses Konto sehen darf: Ordner, die auf Abteilungen eingeschränkt sind, zu denen es nicht
    gehört, fehlen samt allem darunter (files.closed_folders)."""
    async with request.app.state.engine.connect() as conn:
        return await files.folder_tree(conn, await files.closed_folders(conn, user))


def _folder(folder: files.Folder, by_id: dict[int, files.Folder]) -> dict:
    return {"id": folder.id, "parent_id": folder.parent_id, "name": folder.name,
            "path": " / ".join(f.name for f in files.breadcrumb(by_id, folder.id)), "documents": folder.documents}


async def _one_folder(request: Request, user: User, folder_id: int) -> dict:
    _root, by_id = await _tree(request, user)
    if folder_id not in by_id:
        raise HTTPException(404, "Diesen Ordner gibt es nicht.")
    return _folder(by_id[folder_id], by_id)


async def _documents(request: Request, user: User, *, folder_id: int | None = None, q: str = "", document_id: int | None = None) -> list[dict]:
    _root, by_id = await _tree(request, user)
    async with request.app.state.engine.connect() as conn:
        rows = (await conn.execute(text(
            "SELECT d.id, d.folder_id, d.filename, d.ext, d.size_bytes, d.mtime, d.version, d.status, d.error, "
            "u.display_name AS uploaded_by, r.interval_months, r.next_due, d.responsible_id FROM documents d "
            "LEFT JOIN users u ON u.id = d.uploaded_by LEFT JOIN reviews r ON r.document_id = d.id "
            "WHERE d.folder_id = ANY(:open) AND (CAST(:f AS bigint) IS NULL OR d.folder_id = :f) "
            "AND (CAST(:d AS bigint) IS NULL OR d.id = :d) AND (:q = '' OR d.filename ILIKE :p) "
            "ORDER BY lower(d.filename), d.id LIMIT 2000"),
            {"f": folder_id, "d": document_id, "q": q, "p": f"%{q}%", "open": list(by_id)})).mappings().all()
    return [{
        **{key: r[key] for key in ("id", "folder_id", "filename", "ext", "size_bytes", "mtime", "version", "status",
                                   "error", "uploaded_by", "responsible_id")},
        "folder": " / ".join(f.name for f in files.breadcrumb(by_id, r["folder_id"])),
        "review": {"interval_months": r["interval_months"], "next_due": r["next_due"],
                   "responsible_id": r["responsible_id"]} if r["next_due"] else None,
        "url": f"/dokumente/{r['id']}/oeffnen", "file": f"{PREFIX}/documents/{r['id']}/file"} for r in rows]


async def _one(request: Request, user: User, document_id: int) -> dict:
    found = await _documents(request, user, document_id=document_id)
    if not found:
        raise HTTPException(404, "Dieses Dokument gibt es in der Ablage nicht.")
    return found[0]


# --- Ordner -------------------------------------------------------------------------------------------

@router.get("/folders", summary="Ordner der Ablage")
async def list_folders(request: Request, user: User = READER):
    """Alle Ordner in Baumreihenfolge; der erste ist die Ablage selbst."""
    root, by_id = await _tree(request, user)
    ordered: list[dict] = []

    def walk(folder: files.Folder) -> None:
        ordered.append(_folder(folder, by_id))
        for child in folder.children:
            walk(child)

    walk(root)
    return items(ordered)


@router.post("/folders", status_code=201, summary="Ordner anlegen")
async def create_folder(request: Request, body: FolderIn, user: User = EDITOR):
    parent = body.parent_id if body.parent_id is not None else (await _tree(request, user))[0].id
    await _one_folder(request, user, parent)
    done = await call_page(pages.create_folder, request, user, {"parent_id": parent, "name": body.name})
    return await _one_folder(request, user, done.number(r"ordner=(\d+)"))


@router.patch("/folders/{folder_id}", summary="Ordner umbenennen")
@router.put("/folders/{folder_id}", include_in_schema=False)
async def rename_folder(request: Request, folder_id: int, body: FolderChange, user: User = EDITOR):
    await _one_folder(request, user, folder_id)
    await call_page(pages.rename_folder, request, user, {"name": body.name}, folder_id=folder_id)
    return await _one_folder(request, user, folder_id)


@router.delete("/folders/{folder_id}", status_code=204, summary="Leeren Ordner löschen")
async def delete_folder(request: Request, folder_id: int, user: User = EDITOR):
    await _one_folder(request, user, folder_id)
    await call_page(pages.delete_folder, request, user, folder_id=folder_id)


# --- Dokumente ----------------------------------------------------------------------------------------

@router.get("", summary="Dokumente der Ablage")
async def list_documents(request: Request, folder_id: int | None = None, q: str = "", user: User = READER):
    """Mit `folder_id` die Dokumente dieses Ordners, sonst alle; `q` sucht im Dateinamen."""
    if folder_id is not None:
        await _one_folder(request, user, folder_id)
    return items(await _documents(request, user, folder_id=folder_id, q=q.strip()))


@router.post("", status_code=201, summary="Datei hochladen", dependencies=[Depends(limit_body)])
async def upload(request: Request, file: UploadFile, folder_id: int | None = Form(None), user: User = EDITOR):
    """`multipart/form-data` mit `file` und wahlweise `folder_id` (ohne Angabe: direkt in die Ablage). Gibt es im
    Ordner schon ein Dokument dieses Namens, lehnt die Ablage ab; eine neue Fassung kommt über `…/{id}/file`."""
    folder = folder_id if folder_id is not None else (await _tree(request, user))[0].id
    await _one_folder(request, user, folder)
    done = await call_page(pages.upload, request, user, {"folder_id": folder}, dateien=[file])
    return await _one(request, user, done.number())


@router.get("/{document_id}", summary="Ein Dokument der Ablage lesen")
async def get_document(request: Request, document_id: int, user: User = READER):
    return await _one(request, user, document_id)


@router.get("/{document_id}/file", summary="Datei laden", response_class=Response)
async def download(request: Request, document_id: int, user: User = READER):
    """Die Datei selbst. Geht für jedes Dokument, das die Suche diesem Konto zeigt (Ablage und Freigaben); bei
    Microsoft 365 leitet die Antwort (303) dorthin weiter."""
    response = await search_pages.open_document(request, document_id, user)
    if isinstance(response, RedirectResponse) and not response.headers["location"].startswith("https://"):
        raise HTTPException(404, "Dieser Treffer ist keine Datei, sondern eine Seite oder ein Prozess.")
    return response


@router.post("/{document_id}/file", summary="Datei durch eine neue Fassung ersetzen", dependencies=[Depends(limit_body)])
async def replace(request: Request, document_id: int, file: UploadFile, user: User = EDITOR):
    """`multipart/form-data` mit `file`. Die bisherige Fassung bleibt als Version erhalten."""
    current = await _one(request, user, document_id)
    await call_page(pages.replace, request, user, {"folder_id": current["folder_id"]}, document_id=document_id, datei=file)
    return await _one(request, user, document_id)


@router.patch("/{document_id}", summary="Dokument in einen anderen Ordner verschieben")
@router.put("/{document_id}", include_in_schema=False)
async def move(request: Request, document_id: int, body: Move, user: User = EDITOR):
    current = await _one(request, user, document_id)
    await call_page(pages.move, request, user, {"folder_id": current["folder_id"], "ziel": body.folder_id},
                    document_id=document_id)
    return await _one(request, user, document_id)


@router.delete("/{document_id}", status_code=204, summary="Dokument mit allen Fassungen löschen")
async def delete(request: Request, document_id: int, user: User = EDITOR):
    current = await _one(request, user, document_id)
    await call_page(pages.delete, request, user, {"folder_id": current["folder_id"]}, document_id=document_id)
