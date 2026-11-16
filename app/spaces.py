"""Bereiche: Seiten je Abteilung oder Thema, mit Leserecht und Bearbeitungsrecht je Bereich.

Rechte sind Zielgruppen (app.audience): Wer unter „Bearbeiten“ steht, darf auch lesen. Administratoren dürfen in
jedem Bereich alles und legen Bereiche an. Jede Änderung einer Seite ergibt eine Version. Seiten stehen als
Dokumente der Quelle „Bereiche“ in der Suche; dort gilt dasselbe Leserecht (search.fulltext.scope_sql).
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import audience, richtext
from app.auth.service import User
from app.notify import add_notification

LEVELS = (("lesen", "Lesen"), ("bearbeiten", "Bearbeiten"))
LINK_KINDS = {"dokument": "Dokument", "prozess": "Prozess", "formular": "Formular"}


async def access_of(conn: AsyncConnection, user: User, space_id: int) -> str | None:
    """„bearbeiten“, „lesen“ oder None."""
    if user.has("admin"):
        return "bearbeiten"
    levels = set((await conn.execute(text(
        f"SELECT r.level FROM space_access r, ({audience.PROFILES}) prof WHERE prof.id = :u AND r.space_id = :s "
        f"AND {audience.matches()}"), {"u": user.id, "s": space_id})).scalars())
    return "bearbeiten" if "bearbeiten" in levels else "lesen" if levels else None


async def readable_spaces(conn: AsyncConnection, user: User) -> list[dict]:
    rows = (await conn.execute(text(
        "SELECT s.id, s.name, s.description, (SELECT count(*) FROM pages p WHERE p.space_id = s.id) AS pages, "
        "(SELECT max(p.updated_at) FROM pages p WHERE p.space_id = s.id) AS changed FROM spaces s "
        f"WHERE :admin OR EXISTS (SELECT 1 FROM space_access r, ({audience.PROFILES}) prof WHERE prof.id = :u "
        f"AND r.space_id = s.id AND {audience.matches()}) ORDER BY lower(s.name)"),
        {"admin": user.has("admin"), "u": user.id})).mappings().all()
    return [dict(r) for r in rows]


async def reader_count(conn: AsyncConnection, space_id: int) -> int:
    return (await conn.execute(text(
        f"SELECT count(*) FROM ({audience.PROFILES}) prof WHERE EXISTS (SELECT 1 FROM space_access r "
        f"WHERE r.space_id = :s AND {audience.matches()})"), {"s": space_id})).scalar_one()


async def tree(conn: AsyncConnection, space_id: int) -> list[dict]:
    """Seiten des Bereichs in Baumreihenfolge, jede mit ihrer Tiefe."""
    rows = (await conn.execute(text(
        "SELECT id, parent_id, title FROM pages WHERE space_id = :s ORDER BY lower(title), id"),
        {"s": space_id})).mappings().all()
    children: dict[int | None, list] = {}
    for r in rows:
        children.setdefault(r["parent_id"], []).append(r)
    ordered: list[dict] = []

    def walk(parent: int | None, depth: int) -> None:
        for r in children.get(parent, []):
            ordered.append({**r, "depth": depth})
            walk(r["id"], depth + 1)

    walk(None, 0)
    return ordered


def trail(pages: list[dict], page_id: int | None) -> list[dict]:
    """Weg von der obersten Seite bis zu dieser (ohne sie selbst)."""
    by_id = {p["id"]: p for p in pages}
    path = []
    current = by_id.get(page_id) if page_id else None
    while current and current["parent_id"] in by_id:
        current = by_id[current["parent_id"]]
        path.append(current)
    return path[::-1]


def descendants(pages: list[dict], page_id: int) -> set[int]:
    found = {page_id}
    for p in pages:  # Baumreihenfolge: Eltern stehen vor ihren Kindern
        if p["parent_id"] in found:
            found.add(p["id"])
    return found


# --- Suche --------------------------------------------------------------------------------------------

async def _source(conn: AsyncConnection) -> int:
    source = (await conn.execute(text("SELECT id FROM sources WHERE kind = 'seite'"))).scalar_one_or_none()
    if source is None:
        source = (await conn.execute(text(
            "INSERT INTO sources (kind, name, root, min_role, enabled) SELECT 'seite', CASE WHEN EXISTS (SELECT 1 FROM "
            "sources WHERE name = 'Bereiche') THEN 'Bereiche (Seiten)' ELSE 'Bereiche' END, '', 'leser', true "
            "RETURNING id"))).scalar_one()
    return source


async def index_page(conn: AsyncConnection, page_id: int) -> None:
    """Seite als Dokument der Quelle „Bereiche“ ablegen (Abschnitte ohne Vektor; die rechnet der Indexer nach)."""
    page = (await conn.execute(text(
        "SELECT p.id, p.title, p.body, p.version, s.name AS space FROM pages p JOIN spaces s ON s.id = p.space_id "
        "WHERE p.id = :p"), {"p": page_id})).mappings().one()
    document_id = (await conn.execute(text(
        "INSERT INTO documents (source_id, path, filename, ext, size_bytes, mtime, sha256, status, location, indexed_at) "
        "VALUES (:s, :p, :n, 'seite', 0, now(), :v, 'ok', :loc, now()) ON CONFLICT (source_id, path) DO UPDATE SET "
        "filename = EXCLUDED.filename, mtime = now(), sha256 = EXCLUDED.sha256, status = 'ok', error = NULL, "
        "location = EXCLUDED.location, indexed_at = now() RETURNING id"),
        {"s": await _source(conn), "p": str(page_id), "n": page["title"], "v": f"seite-v{page['version']}",
         "loc": f"Bereiche › {page['space']}"})).scalar_one()
    await conn.execute(text("DELETE FROM chunks WHERE document_id = :d"), {"d": document_id})
    for order, (heading, body) in enumerate(richtext.sections(page["title"], page["body"])):
        await conn.execute(text(
            "INSERT INTO chunks (document_id, ord, heading_path, page, text, token_count) VALUES (:d, :o, :h, NULL, :t, :n)"),
            {"d": document_id, "o": order, "h": page["title"] if heading == page["title"] else f"{page['title']} > {heading}",
             "t": body[:20000], "n": max(1, int(len(body.split()) * 1.4))})


async def unindex_pages(conn: AsyncConnection, page_ids: set[int] | list[int]) -> None:
    await conn.execute(text("DELETE FROM documents d USING sources s WHERE s.id = d.source_id AND s.kind = 'seite' "
                            "AND d.path = ANY(:p)"), {"p": [str(i) for i in page_ids]})


# --- Seiten -------------------------------------------------------------------------------------------

async def save_page(conn: AsyncConnection, *, space_id: int, page_id: int | None, parent_id: int | None, title: str,
                    body: str, must_confirm: bool, read_by, user: User) -> int:
    """Seite anlegen oder ändern. Ändert sich Titel oder Text, entsteht eine neue Version; Beobachter erfahren es."""
    if page_id is None:
        page_id = (await conn.execute(text(
            "INSERT INTO pages (space_id, parent_id, title, body, must_confirm, read_by, updated_by) "
            "VALUES (:s, :pa, :t, :b, :c, :r, :u) RETURNING id"),
            {"s": space_id, "pa": parent_id, "t": title, "b": body, "c": must_confirm, "r": read_by,
             "u": user.id})).scalar_one()
        changed = True
    else:
        old = (await conn.execute(text("SELECT title, body FROM pages WHERE id = :p"), {"p": page_id})).one()
        changed = (old.title, old.body) != (title, body)
        await conn.execute(text(
            "UPDATE pages SET parent_id = :pa, title = :t, body = :b, must_confirm = :c, read_by = :r, "
            "version = version + CASE WHEN :ch THEN 1 ELSE 0 END, "
            "updated_at = CASE WHEN :ch THEN now() ELSE updated_at END, "
            "updated_by = CASE WHEN :ch THEN :u ELSE updated_by END WHERE id = :p"),
            {"pa": parent_id, "t": title, "b": body, "c": must_confirm, "r": read_by, "ch": changed, "u": user.id,
             "p": page_id})
    if changed:
        await conn.execute(text(
            "INSERT INTO page_versions (page_id, version, title, body, author_id) "
            "SELECT id, version, title, body, :u FROM pages WHERE id = :p"), {"u": user.id, "p": page_id})
        await index_page(conn, page_id)
        watchers = (await conn.execute(text("SELECT user_id FROM page_watchers WHERE page_id = :p AND user_id <> :u"),
                                       {"p": page_id, "u": user.id})).scalars().all()
        for watcher in watchers:
            await add_notification(conn, watcher, "page_changed", f"Seite geändert: {title}",
                                   f"von {user.display_name}", f"/bereiche/seite/{page_id}")
    return page_id


async def recent_for(conn: AsyncConnection, user: User, days: int = 14, limit: int = 3) -> list:
    """Zuletzt geänderte Seiten in den Bereichen, die diese Person lesen darf."""
    return (await conn.execute(text(
        "SELECT p.id, p.title, s.name AS space, p.updated_at FROM pages p JOIN spaces s ON s.id = p.space_id "
        "WHERE p.updated_at > now() - make_interval(days => :d) AND (:admin OR EXISTS (SELECT 1 FROM space_access r, "
        f"({audience.PROFILES}) prof WHERE prof.id = :u AND r.space_id = s.id AND {audience.matches()})) "
        "ORDER BY p.updated_at DESC LIMIT :l"),
        {"d": days, "admin": user.has("admin"), "u": user.id, "l": limit})).mappings().all()
