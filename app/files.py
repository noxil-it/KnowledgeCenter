"""Ablage: eigene Ordnergliederung und hochgeladene Dokumente.

Alle Funktionen arbeiten in der Transaktion des Aufrufers. Fehler, die der Benutzer beheben kann, kommen als
FilesError mit einer Meldung für die Oberfläche. Dateien auf der Platte räumt der Aufrufer nach dem Commit auf.
"""

from dataclasses import dataclass, field

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.audience import PROFILES, matches
from app.storage import extension

JOB_PRIORITY_UPLOAD = 10  # Uploads kommen vor dem Abgleich großer Freigaben dran

# Ordner auf Abteilungen einschränken (folder_access): Ein eingeschränkter Ordner ist für eine Person geschlossen,
# wenn keiner seiner Einträge auf sie zutrifft – und mit ihm alles darunter. Die Abfrage liefert die geschlossenen
# Ordner der Person :scope_user; ohne Einschränkungen ist sie leer. Administratoren sehen alles (das prüft, wer
# die Abfrage einsetzt: closed_folders() hier, scope_sql() in der Suche).
CLOSED_FOLDERS = (
    "WITH RECURSIVE closed(id) AS (SELECT fa.folder_id FROM (SELECT DISTINCT folder_id FROM folder_access) fa "
    f"WHERE NOT EXISTS (SELECT 1 FROM folder_access r, ({PROFILES}) prof WHERE r.folder_id = fa.folder_id "
    f"AND prof.id = :scope_user AND {matches()}) "
    "UNION SELECT f.id FROM folders f JOIN closed c ON f.parent_id = c.id) SELECT id FROM closed")
# Alle eingeschränkten Ordner samt Unterordnern, gleich für wen: Was darin liegt, geht nicht an alle (Teams)
RESTRICTED_FOLDERS = ("WITH RECURSIVE r(id) AS (SELECT DISTINCT folder_id FROM folder_access UNION SELECT f.id "
                      "FROM folders f JOIN r ON f.parent_id = r.id) SELECT id FROM r")

MAX_DEPARTMENTS = 30  # Abteilungen je Ordner


class FilesError(ValueError):
    pass


@dataclass
class Folder:
    id: int
    parent_id: int | None
    name: str
    children: list["Folder"] = field(default_factory=list)
    documents: int = 0
    departments: list[str] = field(default_factory=list)  # nur für diese Abteilungen sichtbar; leer: für alle


async def closed_folders(conn: AsyncConnection, user) -> frozenset[int]:
    """Ordner der Ablage, die diese Person nicht sehen darf: auf Abteilungen eingeschränkte Ordner, zu denen sie
    nicht gehört, samt allen Unterordnern. Administratoren sehen alle."""
    if user.has("admin"):
        return frozenset()
    return frozenset((await conn.execute(text(CLOSED_FOLDERS), {"scope_user": user.id})).scalars())


async def document_closed(conn: AsyncConnection, user, document_id: int) -> bool:
    """Liegt das Dokument in einem Ordner, den diese Person nicht sehen darf?"""
    closed = await closed_folders(conn, user)
    if not closed:
        return False
    folder_id = (await conn.execute(text("SELECT folder_id FROM documents WHERE id = :d"),
                                    {"d": document_id})).scalar_one_or_none()
    return folder_id in closed


async def folder_tree(conn: AsyncConnection, closed: frozenset[int] = frozenset()) -> tuple[Folder, dict[int, Folder]]:
    """Wurzelordner mit allen Unterordnern (alphabetisch) und die Ordner nach ID. Ordner aus `closed`
    (closed_folders) fehlen."""
    rows = await conn.execute(
        text("SELECT f.id, f.parent_id, f.name, (SELECT count(*) FROM documents d WHERE d.folder_id = f.id) AS documents, "
             "coalesce((SELECT array_agg(a.value ORDER BY lower(a.value)) FROM folder_access a "
             "WHERE a.folder_id = f.id AND a.kind = 'abteilung'), '{}') AS departments "
             "FROM folders f ORDER BY lower(f.name)")
    )
    by_id = {row.id: Folder(row.id, row.parent_id, row.name, documents=row.documents, departments=list(row.departments))
             for row in rows if row.id not in closed}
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


async def _location_changed(conn: AsyncConnection, documents_sql: str, key: int) -> None:
    """Der Ordner steht im Vektor der Abschnitte (shared/passage.py): Der Indexer rechnet ihn neu, bis dahin gilt
    der alte."""
    await conn.execute(
        text(f"UPDATE chunks SET embed_v = 0 WHERE embed_v <> 0 AND document_id IN ({documents_sql})"), {"id": key}
    )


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
    await _location_changed(conn, "SELECT id FROM documents WHERE folder_id = :id", folder_id)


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


async def set_departments(conn: AsyncConnection, folder_id: int, departments: list[str]) -> list[str]:
    """Schränkt einen Ordner auf Abteilungen ein; eine leere Liste hebt die Einschränkung auf. Gilt für alles
    darunter. Die Ablage selbst (Wurzelordner) lässt sich nicht einschränken. Liefert die gespeicherten Namen."""
    row = (await conn.execute(text("SELECT parent_id FROM folders WHERE id = :id FOR UPDATE"),
                              {"id": folder_id})).one_or_none()
    if row is None or row.parent_id is None:
        raise FilesError("Dieser Ordner lässt sich nicht einschränken.")
    names: dict[str, str] = {}
    for raw in departments:
        name = " ".join((raw or "").split())[:120]
        if name:
            names.setdefault(name.lower(), name)
    if len(names) > MAX_DEPARTMENTS:
        raise FilesError(f"Höchstens {MAX_DEPARTMENTS} Abteilungen je Ordner.")
    await conn.execute(text("DELETE FROM folder_access WHERE folder_id = :id"), {"id": folder_id})
    for name in names.values():
        await conn.execute(text("INSERT INTO folder_access (folder_id, kind, value) VALUES (:id, 'abteilung', :v)"),
                           {"id": folder_id, "v": name})
    return sorted(names.values(), key=str.lower)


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
    if await draft_of(conn, document_id) is not None:
        raise FilesError("Für dieses Dokument wartet ein Entwurf. Bitte erst freigeben oder verwerfen.")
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


# --- Entwürfe: eine neue Fassung wartet, bis der Verantwortliche sie freigibt -------------------------------------
async def draft_of(conn: AsyncConnection, document_id: int):
    """Der wartende Entwurf eines Dokuments (höchstens einer) oder None."""
    return (await conn.execute(
        text("SELECT version, path, filename, size_bytes, sha256, uploaded_by, uploaded_at FROM document_versions "
             "WHERE document_id = :d AND state = 'entwurf'"), {"d": document_id})).one_or_none()


async def versions(conn: AsyncConnection, document_id: int) -> list:
    """Alle Fassungen eines Dokuments, die neueste zuerst."""
    return (await conn.execute(
        text("SELECT v.version, v.filename, v.size_bytes, v.uploaded_at, v.state, v.released_at, "
             "u.display_name AS uploaded_by, r.display_name AS released_by FROM document_versions v "
             "LEFT JOIN users u ON u.id = v.uploaded_by LEFT JOIN users r ON r.id = v.released_by "
             "WHERE v.document_id = :d ORDER BY v.version DESC"), {"d": document_id})).mappings().all()


async def add_draft(conn: AsyncConnection, *, document_id: int, key: str, filename: str, size: int, sha256: str,
                    user_id: int | None) -> tuple[int, str | None]:
    """Neue Fassung als Entwurf ablegen. Veröffentlicht bleibt die bisherige: Suche, KI und „Öffnen“ zeigen sie
    weiter. Wartet schon ein Entwurf, tritt der neue an seine Stelle. Liefert die Nummer der Fassung und den
    Speicherort des ersetzten Entwurfs (muss von der Platte)."""
    if (await conn.execute(text("SELECT 1 FROM documents d JOIN sources s ON s.id = d.source_id "
                                "WHERE d.id = :id AND s.kind = 'upload' FOR UPDATE OF d"), {"id": document_id})).first() is None:
        raise FilesError("Das Dokument existiert nicht mehr.")
    values = {"d": document_id, "path": key, "name": filename, "size": size, "sha": sha256, "u": user_id}
    draft = await draft_of(conn, document_id)
    if draft is not None:
        await conn.execute(
            text("UPDATE document_versions SET path = :path, filename = :name, size_bytes = :size, sha256 = :sha, "
                 "uploaded_by = :u, uploaded_at = now() WHERE document_id = :d AND state = 'entwurf'"), values)
        return draft.version, draft.path
    version = (await conn.execute(text("SELECT max(version) + 1 FROM document_versions WHERE document_id = :d"),
                                  {"d": document_id})).scalar_one()
    await conn.execute(
        text("INSERT INTO document_versions (document_id, version, path, filename, size_bytes, sha256, uploaded_by, state) "
             "VALUES (:d, :v, :path, :name, :size, :sha, :u, 'entwurf')"), {**values, "v": version})
    return version, None


async def release_draft(conn: AsyncConnection, document_id: int, user_id: int) -> int:
    """Den Entwurf freigeben: Er wird die geltende Fassung und neu indexiert. Liefert die Nummer der Fassung."""
    if (await conn.execute(text("SELECT 1 FROM documents WHERE id = :id AND folder_id IS NOT NULL FOR UPDATE"),
                           {"id": document_id})).first() is None:
        raise FilesError("Das Dokument existiert nicht mehr.")
    draft = await draft_of(conn, document_id)
    if draft is None:
        raise FilesError("Für dieses Dokument wartet kein Entwurf.")
    try:
        async with conn.begin_nested():
            await conn.execute(
                text("UPDATE documents SET path = :path, filename = :name, ext = :ext, size_bytes = :size, mtime = now(), "
                     "sha256 = :sha, version = :v, uploaded_by = :u, status = 'pending', error = NULL WHERE id = :id"),
                {"path": draft.path, "name": draft.filename, "ext": extension(draft.filename), "size": draft.size_bytes,
                 "sha": draft.sha256, "v": draft.version, "u": draft.uploaded_by, "id": document_id})
    except IntegrityError:
        raise FilesError(f"„{draft.filename}“ heißt in diesem Ordner schon ein anderes Dokument.") from None
    await conn.execute(text("UPDATE document_versions SET state = 'freigegeben', released_by = :u, released_at = now() "
                            "WHERE document_id = :d AND state = 'entwurf'"), {"u": user_id, "d": document_id})
    # Der alte Text darf nicht weiter gefunden werden, bis die neue Fassung indexiert ist
    await conn.execute(text("DELETE FROM chunks WHERE document_id = :id"), {"id": document_id})
    await enqueue_index(conn, document_id)
    return draft.version


async def discard_draft(conn: AsyncConnection, document_id: int) -> str:
    """Den Entwurf verwerfen. Liefert seinen Speicherort (muss von der Platte)."""
    key = (await conn.execute(text("DELETE FROM document_versions WHERE document_id = :d AND state = 'entwurf' "
                                   "RETURNING path"), {"d": document_id})).scalar_one_or_none()
    if key is None:
        raise FilesError("Für dieses Dokument wartet kein Entwurf.")
    return key


async def ensure_folder(conn: AsyncConnection, parent_id: int, name: str, user_id: int | None) -> int:
    """Unterordner mit diesem Namen, bei Bedarf neu angelegt."""
    found = (await conn.execute(text("SELECT id FROM folders WHERE parent_id = :p AND lower(name) = lower(:n)"),
                                {"p": parent_id, "n": _folder_name(name)})).scalar_one_or_none()
    return found if found is not None else await create_folder(conn, parent_id, name, user_id)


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
    await _location_changed(conn, "SELECT :id", document_id)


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
