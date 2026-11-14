"""Ablage: eigene Ordnergliederung und hochgeladene Dokumente.

Alle Funktionen arbeiten in der Transaktion des Aufrufers. Fehler, die der Benutzer beheben kann, kommen als
FilesError mit einer Meldung für die Oberfläche. Dateien auf der Platte räumt der Aufrufer nach dem Commit auf.
"""

from dataclasses import dataclass, field

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.storage import extension

JOB_PRIORITY_UPLOAD = 10  # Uploads kommen vor dem Abgleich großer Freigaben dran


class FilesError(ValueError):
    pass


@dataclass
class Folder:
    id: int
    parent_id: int | None
    name: str
    children: list["Folder"] = field(default_factory=list)
    documents: int = 0


async def folder_tree(conn: AsyncConnection) -> tuple[Folder, dict[int, Folder]]:
    """Wurzelordner mit allen Unterordnern (alphabetisch) und die Ordner nach ID."""
    rows = await conn.execute(
        text("SELECT f.id, f.parent_id, f.name, (SELECT count(*) FROM documents d WHERE d.folder_id = f.id) AS documents "
             "FROM folders f ORDER BY lower(f.name)")
    )
    by_id = {row.id: Folder(row.id, row.parent_id, row.name, documents=row.documents) for row in rows}
    root = None
    for folder in by_id.values():
        if folder.parent_id is None:
            root = folder
        elif folder.parent_id in by_id:
            by_id[folder.parent_id].children.append(folder)
    if root is None:
        raise RuntimeError("Wurzelordner fehlt")
    return root, by_id


def breadcrumb(by_id: dict[int, Folder], folder_id: int) -> list[Folder]:
    trail = []
    current = by_id.get(folder_id)
    while current is not None:
        trail.append(current)
        current = by_id.get(current.parent_id)
    return trail[::-1]


def _folder_name(name: str) -> str:
    name = " ".join((name or "").split())
    if not name or len(name) > 100 or any(ch in name for ch in '/\\<>:"|?*') or name in (".", ".."):
        raise FilesError("Der Ordnername ist leer, zu lang oder enthält eines der Zeichen / \\ < > : \" | ? *.")
    return name


async def create_folder(conn: AsyncConnection, parent_id: int, name: str, user_id: int) -> int:
    name = _folder_name(name)
    if (await conn.execute(text("SELECT 1 FROM folders WHERE id = :id"), {"id": parent_id})).first() is None:
        raise FilesError("Der übergeordnete Ordner existiert nicht mehr.")
    try:
        async with conn.begin_nested():
            return (
                await conn.execute(
                    text("INSERT INTO folders (parent_id, name, created_by) VALUES (:p, :n, :u) RETURNING id"),
                    {"p": parent_id, "n": name, "u": user_id},
                )
            ).scalar_one()
    except IntegrityError:
        raise FilesError(f"Einen Ordner „{name}“ gibt es hier schon.") from None


async def rename_folder(conn: AsyncConnection, folder_id: int, name: str) -> None:
    name = _folder_name(name)
    try:
        async with conn.begin_nested():
            done = await conn.execute(
                text("UPDATE folders SET name = :n WHERE id = :id AND parent_id IS NOT NULL"), {"n": name, "id": folder_id}
            )
    except IntegrityError:
        raise FilesError(f"Einen Ordner „{name}“ gibt es hier schon.") from None
    if done.rowcount == 0:
        raise FilesError("Dieser Ordner lässt sich nicht umbenennen.")


async def delete_folder(conn: AsyncConnection, folder_id: int) -> int:
    """Löscht einen leeren Ordner und liefert die ID des übergeordneten Ordners."""
    row = (await conn.execute(text("SELECT parent_id FROM folders WHERE id = :id"), {"id": folder_id})).one_or_none()
    if row is None or row.parent_id is None:
        raise FilesError("Dieser Ordner lässt sich nicht löschen.")
    used = (
        await conn.execute(
            text("SELECT (SELECT count(*) FROM folders WHERE parent_id = :id) + "
                 "(SELECT count(*) FROM documents WHERE folder_id = :id)"),
            {"id": folder_id},
        )
    ).scalar_one()
    if used:
        raise FilesError("Der Ordner ist nicht leer. Bitte zuerst Dokumente und Unterordner entfernen.")
    await conn.execute(text("DELETE FROM folders WHERE id = :id"), {"id": folder_id})
    return row.parent_id


async def _upload_source_id(conn: AsyncConnection) -> int:
    return (await conn.execute(text("SELECT id FROM sources WHERE kind = 'upload'"))).scalar_one()


async def enqueue_index(conn: AsyncConnection, document_id: int, priority: int = JOB_PRIORITY_UPLOAD) -> None:
    await conn.execute(
        text("INSERT INTO jobs (kind, document_id, priority) SELECT 'index', :d, :p WHERE NOT EXISTS "
             "(SELECT 1 FROM jobs WHERE kind = 'index' AND document_id = :d AND status = 'queued')"),
        {"d": document_id, "p": priority},
    )


async def add_document(conn: AsyncConnection, *, folder_id: int, key: str, filename: str, size: int, sha256: str,
                       user_id: int) -> int:
    """Neues Dokument in einem Ordner anlegen und zum Indexieren vormerken."""
    if (await conn.execute(text("SELECT 1 FROM folders WHERE id = :id"), {"id": folder_id})).first() is None:
        raise FilesError("Der Ordner existiert nicht mehr.")
    try:
        async with conn.begin_nested():
            document_id = (
                await conn.execute(
                    text("INSERT INTO documents (source_id, path, folder_id, filename, ext, size_bytes, mtime, sha256, uploaded_by) "
                         "VALUES (:s, :path, :f, :name, :ext, :size, now(), :sha, :u) RETURNING id"),
                    {"s": await _upload_source_id(conn), "path": key, "f": folder_id, "name": filename,
                     "ext": extension(filename), "size": size, "sha": sha256, "u": user_id},
                )
            ).scalar_one()
    except IntegrityError:
        raise FilesError(f"„{filename}“ gibt es in diesem Ordner schon. Zum Austauschen bitte „Ersetzen“ verwenden.") from None
    await _add_version(conn, document_id, 1, key, filename, size, sha256, user_id)
    await enqueue_index(conn, document_id)
    return document_id


async def _add_version(conn, document_id, version, key, filename, size, sha256, user_id) -> None:
    await conn.execute(
        text("INSERT INTO document_versions (document_id, version, path, filename, size_bytes, sha256, uploaded_by) "
             "VALUES (:d, :v, :path, :name, :size, :sha, :u)"),
        {"d": document_id, "v": version, "path": key, "name": filename, "size": size, "sha": sha256, "u": user_id},
    )


async def replace_document(conn: AsyncConnection, *, document_id: int, key: str, filename: str, size: int,
                           sha256: str, user_id: int) -> int:
    """Neue Version eines Dokuments der Ablage. Liefert die neue Versionsnummer."""
    row = (
        await conn.execute(
            text("SELECT d.version FROM documents d JOIN sources s ON s.id = d.source_id "
                 "WHERE d.id = :id AND s.kind = 'upload' FOR UPDATE OF d"),
            {"id": document_id},
        )
    ).one_or_none()
    if row is None:
        raise FilesError("Das Dokument existiert nicht mehr.")
    version = row.version + 1
    try:
        async with conn.begin_nested():
            await conn.execute(
                text("UPDATE documents SET path = :path, filename = :name, ext = :ext, size_bytes = :size, mtime = now(), "
                     "sha256 = :sha, version = :v, uploaded_by = :u, status = 'pending', error = NULL WHERE id = :id"),
                {"path": key, "name": filename, "ext": extension(filename), "size": size, "sha": sha256, "v": version,
                 "u": user_id, "id": document_id},
            )
    except IntegrityError:
        raise FilesError(f"„{filename}“ heißt in diesem Ordner schon ein anderes Dokument.") from None
    await _add_version(conn, document_id, version, key, filename, size, sha256, user_id)
    # Der alte Text darf nicht weiter gefunden werden, bis die neue Fassung indexiert ist
    await conn.execute(text("DELETE FROM chunks WHERE document_id = :id"), {"id": document_id})
    await enqueue_index(conn, document_id)
    return version


async def move_document(conn: AsyncConnection, document_id: int, folder_id: int) -> None:
    if (await conn.execute(text("SELECT 1 FROM folders WHERE id = :id"), {"id": folder_id})).first() is None:
        raise FilesError("Der Zielordner existiert nicht mehr.")
    try:
        async with conn.begin_nested():
            done = await conn.execute(
                text("UPDATE documents SET folder_id = :f WHERE id = :id AND folder_id IS NOT NULL"),
                {"f": folder_id, "id": document_id},
            )
    except IntegrityError:
        raise FilesError("Im Zielordner gibt es schon ein Dokument mit diesem Namen.") from None
    if done.rowcount == 0:
        raise FilesError("Das Dokument existiert nicht mehr.")


async def delete_document(conn: AsyncConnection, document_id: int) -> list[str]:
    """Löscht ein Dokument der Ablage samt Versionen. Liefert die Speicherorte, die von der Platte müssen."""
    keys = [
        row.path
        for row in await conn.execute(
            text("SELECT v.path FROM document_versions v JOIN documents d ON d.id = v.document_id "
                 "WHERE d.id = :id AND d.folder_id IS NOT NULL"),
            {"id": document_id},
        )
    ]
    done = await conn.execute(text("DELETE FROM documents WHERE id = :id AND folder_id IS NOT NULL"), {"id": document_id})
    if done.rowcount == 0:
        raise FilesError("Das Dokument existiert nicht mehr.")
    return keys
