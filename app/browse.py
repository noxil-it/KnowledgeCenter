"""Quellen durchblättern (Reiter Dokumente): Freigaben und Microsoft 365 als Ordner.

Freigaben und Microsoft 365 haben keine eigene Ordnertabelle; die Ordner ergeben sich aus den indexierten
Dokumenten: bei Freigaben aus dem Pfad, bei Microsoft 365 aus dem Ort („Seite / Bibliothek / Ordner“). Jede Abfrage
geht über scope_sql(): Wer eine Datei nicht finden darf, sieht weder sie noch einen Ordner, der nur ihretwegen
bestünde.
"""

from dataclasses import dataclass, field

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.search.fulltext import FROM_DOCUMENTS, AccessScope, scope_sql
from shared.smb import unc_of_stored

# Ordner eines Dokuments als Pfad mit "/", ohne Datei; leer: oberste Ebene der Quelle
FOLDER_SQL = ("CASE WHEN s.kind = 'm365' THEN replace(coalesce(d.location, ''), ' / ', '/') "
              "WHEN position('/' in d.path) > 0 THEN regexp_replace(d.path, '/[^/]*$', '') ELSE '' END")
MAX_FILES = 500  # mehr Dateien je Ordner zeigt die Seite nicht auf einmal


@dataclass
class Source:
    id: int
    kind: str
    name: str
    access: str | None
    smb: dict | None
    documents: int


@dataclass
class Entry:
    id: int
    filename: str
    ext: str
    unc: str | None = None


@dataclass
class Node:
    """Ordner im Baum links: Name, Pfad und, wenn er auf dem Weg zum gewählten Ordner liegt, seine Unterordner."""
    name: str
    path: str
    children: list["Node"] = field(default_factory=list)
    open: bool = False


async def visible_sources(conn: AsyncConnection, scope: AccessScope) -> list[Source]:
    """Freigaben und Quellen aus Microsoft 365, in denen der Benutzer mindestens ein Dokument sehen darf."""
    where, params = scope_sql(scope)
    rows = await conn.execute(text(
        f"SELECT s.id, s.kind, s.name, s.access, s.smb, count(*) AS documents FROM {FROM_DOCUMENTS} "
        f"WHERE s.kind IN ('share', 'm365') AND {where} GROUP BY s.id "
        "ORDER BY CASE s.kind WHEN 'share' THEN 0 ELSE 1 END, lower(s.name)"), params)
    return [Source(r.id, r.kind, r.name, r.access, r.smb, r.documents) for r in rows]


async def subfolders(conn: AsyncConnection, scope: AccessScope, source_id: int, path: str) -> list[str]:
    """Namen der Ordner direkt unter path (leer: oberste Ebene), in denen sichtbare Dokumente liegen."""
    where, params = scope_sql(scope)
    prefix = f"{path}/" if path else ""
    rows = await conn.execute(text(
        f"SELECT DISTINCT split_part(substr(f.folder, :n + 1), '/', 1) AS name FROM "
        f"(SELECT {FOLDER_SQL} AS folder FROM {FROM_DOCUMENTS} WHERE s.id = :s AND {where}) f "
        "WHERE f.folder <> '' AND (:p = '' OR starts_with(f.folder, :p)) AND length(f.folder) > :n "
        "ORDER BY 1"), {**params, "s": source_id, "p": prefix, "n": len(prefix)})
    return [r.name for r in rows if r.name]


async def files_in(conn: AsyncConnection, scope: AccessScope, source: Source, path: str) -> tuple[list[Entry], int]:
    """Sichtbare Dokumente genau in diesem Ordner (nicht in Unterordnern) und ihre Gesamtzahl."""
    where, params = scope_sql(scope)
    query = (f"FROM {FROM_DOCUMENTS} WHERE s.id = :s AND {FOLDER_SQL} = :p AND {where}")
    values = {**params, "s": source.id, "p": path}
    total = (await conn.execute(text(f"SELECT count(*) {query}"), values)).scalar_one()
    rows = await conn.execute(text(f"SELECT d.id, d.filename, d.ext, d.path {query} ORDER BY lower(d.filename) "
                                   "LIMIT :limit"), {**values, "limit": MAX_FILES})
    smb = source.smb if source.kind == "share" and source.access == "smb" else None
    return [Entry(r.id, r.filename, r.ext, unc_of_stored(smb, r.path) if smb else None) for r in rows], total


async def folder_tree(conn: AsyncConnection, scope: AccessScope, source_id: int, path: str,
                      closed: bool = False) -> list[Node]:
    """Baum für die linke Spalte: die oberste Ebene, und entlang des gewählten Pfads die Unterordner.
    closed: der gewählte Ordner selbst bleibt zugeklappt."""
    parts = [p for p in path.split("/") if p]
    top = [Node(name, name) for name in await subfolders(conn, scope, source_id, "")]
    level = top
    for depth in range(len(parts)):
        current = next((n for n in level if n.name == parts[depth]), None)
        if current is None or (closed and depth == len(parts) - 1):
            break
        current.open = True
        current.children = [Node(name, f"{current.path}/{name}")
                            for name in await subfolders(conn, scope, source_id, current.path)]
        level = current.children
    return top
