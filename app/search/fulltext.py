"""Volltextsuche mit Rechtefilter.

Jede Abfrage, die Dokumente oder Abschnitte für einen Benutzer liest, baut ihre WHERE-Bedingung über
scope_sql(). Es gibt keinen zweiten Weg an den Daten vorbei.
"""

import html
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import PurePosixPath

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.access import SOURCE_MODULES
from app.audience import PROFILES, matches
from app.auth.service import User
from app.files import CLOSED_FOLDERS
from app.news import CURRENT as NEWS_CURRENT
from app.news import VISIBLE as NEWS_VISIBLE
from shared.smb import unc_of_stored

HIT_START, HIT_STOP = "[[kc-hit]]", "[[/kc-hit]]"
# Bezug der Abfragen: documents d JOIN sources s ON s.id = d.source_id
FROM_DOCUMENTS = "documents d JOIN sources s ON s.id = d.source_id"
# Eine Datei einer Freigabe, die in die Ablage übernommen ist (app/intake.py), findet die Suche nur dort: Die Ablage
# führt die freigegebene Fassung. Öffnen und Durchblättern der Freigabe bleiben, wie sie sind.
NOT_TAKEN = "NOT EXISTS (SELECT 1 FROM document_origins taken WHERE taken.origin_id = d.id)"


@dataclass(frozen=True)
class AccessScope:
    """Wessen Rechte gelten: die Rollen, die der Benutzer erfüllt, und seine Gruppen aus dem Verzeichnis.
    Ohne Rollen und Gruppen sieht er nichts."""

    roles: tuple[str, ...]
    groups: tuple[str, ...] = ()
    m365: tuple[str, ...] = ()  # Kennungen aus Microsoft 365 (u:…, g:…, org); leer: keine Dokumente aus M365
    user_id: int = 0  # für Seiten der Bereiche: Leserecht je Bereich; 0: keine Seiten
    off: tuple[str, ...] = ()  # Quellenarten, deren Modul für die Person zu ist (seite, prozess)
    sids: tuple[str, ...] = ()  # Windows-Kennungen (SID) für Freigaben mit Rechten je Datei; leer: dort nichts

    @classmethod
    def of(cls, user: User) -> "AccessScope":
        off = tuple(sorted(kind for kind, module in SOURCE_MODULES.items() if not user.sees(module)))
        return cls(user.roles, user.groups, user.m365_principals, user.id, off, user.sids)


def scope_sql(scope: AccessScope, source_ids: list[int] | None = None) -> tuple[str, dict]:
    """WHERE-Bedingung auf d und s: nur eingeschaltete Quellen, die der Benutzer sehen darf, über seine
    Rolle oder als Mitglied einer Gruppe, der die Quelle freigegeben ist.

    Dokumente aus Microsoft 365 brauchen zusätzlich ein Recht je Dokument (document_access), das zu einer
    Kennung des Benutzers passt. Die Rolle hebt das nicht auf: Auch Administratoren sehen nur, was sie in
    Microsoft 365 öffnen dürften.

    Dasselbe gilt für Freigaben mit Rechten je Datei (sources.acl = 'datei'): Es braucht ein Leserecht auf dem
    Server für eine Windows-Kennung des Benutzers (s:<SID>), und keine seiner Kennungen darf ein Verbot haben
    (x:<SID>). Ohne Kennungen sieht er aus diesen Freigaben nichts.

    Nachrichten (app/productindex.py) findet nur ihre Zielgruppe, und nur solange sie gelten.

    Dokumente der Ablage in einem Ordner, der auf Abteilungen eingeschränkt ist (files.CLOSED_FOLDERS), sieht nur,
    wer zu einer dieser Abteilungen gehört, und Administratoren."""
    clauses = ["s.enabled",
               "(s.min_role = ANY(CAST(:scope_roles AS text[])) OR s.allowed_groups && CAST(:scope_groups AS text[]))",
               "(s.kind <> 'm365' OR EXISTS (SELECT 1 FROM document_access da WHERE da.document_id = d.id "
               "AND da.principal = ANY(CAST(:scope_m365 AS text[]))))",
               "(s.acl <> 'datei' OR (EXISTS (SELECT 1 FROM document_access da WHERE da.document_id = d.id "
               "AND da.principal = ANY(CAST(:scope_sids AS text[]))) AND NOT EXISTS (SELECT 1 FROM document_access da "
               "WHERE da.document_id = d.id AND da.principal = ANY(CAST(:scope_denied AS text[])))))",
               # Seiten der Bereiche: nur mit Leserecht im Bereich (Administratoren sehen alle)
               "(s.kind <> 'seite' OR 'admin' = ANY(CAST(:scope_roles AS text[])) OR EXISTS (SELECT 1 FROM pages pg "
               f"JOIN space_access r ON r.space_id = pg.space_id, ({PROFILES}) prof WHERE prof.id = :scope_user "
               f"AND CAST(pg.id AS text) = d.path AND {matches()}))",
               # Nachrichten: nur geltende und nur für die Zielgruppe, zu der die Person gehört (Administratoren: alle)
               f"(s.kind <> 'nachricht' OR EXISTS (SELECT 1 FROM news n, ({PROFILES}) prof WHERE prof.id = :scope_user "
               f"AND CAST(n.id AS text) = d.path AND {NEWS_CURRENT} "
               f"AND ('admin' = ANY(CAST(:scope_roles AS text[])) OR {NEWS_VISIBLE})))",
               # Ablage: nichts aus Ordnern, die auf Abteilungen eingeschränkt sind, zu denen die Person nicht gehört
               # (Administratoren sehen alle). Die Unterabfrage hängt nicht am Dokument und läuft je Abfrage einmal.
               "(d.folder_id IS NULL OR 'admin' = ANY(CAST(:scope_roles AS text[])) "
               f"OR NOT (d.folder_id = ANY(ARRAY({CLOSED_FOLDERS}))))"]
    params: dict = {"scope_roles": list(scope.roles), "scope_groups": list(scope.groups), "scope_m365": list(scope.m365),
                    "scope_user": scope.user_id, "scope_sids": [f"s:{sid}" for sid in scope.sids],
                    "scope_denied": [f"x:{sid}" for sid in scope.sids]}
    if scope.off:
        clauses.append("NOT (s.kind = ANY(CAST(:scope_off AS text[])))")
        params["scope_off"] = list(scope.off)
    if source_ids:
        clauses.append("s.id = ANY(CAST(:scope_sources AS bigint[]))")
        params["scope_sources"] = source_ids
    return " AND ".join(clauses), params


@dataclass
class Hit:
    document_id: int
    filename: str
    ext: str
    source_name: str
    source_kind: str
    location: str  # Ordner in der Ablage bzw. Ordner innerhalb der Freigabe
    mtime: datetime
    match: str  # "name" (Treffer im Dateinamen) oder "inhalt"
    page: int | None = None
    heading_path: str | None = None
    snippet_html: str | None = None
    unc: str | None = None  # Freigabe über SMB: Pfad wie im Windows-Explorer, zum Kopieren


async def _chunk_hits(conn: AsyncConnection, tsquery: str, limit: int, where: str, params: dict) -> list:
    result = await conn.execute(
        text(
            f"""
            SELECT c.id, c.document_id
            FROM chunks c JOIN {FROM_DOCUMENTS} ON d.id = c.document_id, CAST(:tsquery AS tsquery) AS query
            WHERE c.tsv @@ query AND d.status = 'ok' AND {where}
            ORDER BY ts_rank_cd(c.tsv, query) DESC, c.id
            LIMIT :limit
            """
        ),
        {**params, "tsquery": tsquery, "limit": limit},
    )
    return result.all()


async def fulltext_chunks(conn: AsyncConnection, query: str, limit: int, scope: AccessScope,
                          source_ids: list[int] | None = None) -> tuple[list[tuple[int, int]], str | None]:
    """Volltextsuche in zwei Stufen. Liefert (Abschnitt, Dokument) in Rangfolge und die Abfrage zum Hervorheben.

    1. Alle Wörter der Frage müssen im Abschnitt vorkommen (websearch_to_tsquery).
    2. Liefert das weniger als limit Treffer, dieselben Wörter mit ODER verknüpft; bei ausformulierten Fragen
       findet Stufe 1 sonst nichts. Treffer aus Stufe 1 stehen vorn.

    Stufe 2 entfällt bei Ausschlüssen (-wort): mit ODER träfe "nicht wort" fast jeden Abschnitt.
    """
    where, params = scope_sql(scope, source_ids)
    where = f"{where} AND {NOT_TAKEN}"
    strict = (await conn.execute(text("SELECT websearch_to_tsquery('german', :q)::text"), {"q": query})).scalar_one()
    if not strict:  # nur Stoppwörter
        return [], None
    rows = [(r.id, r.document_id) for r in await _chunk_hits(conn, strict, limit, where, params)]
    highlight = strict
    if len(rows) < limit and " & " in strict and "!" not in strict:
        highlight = strict.replace(" & ", " | ")
        seen = {chunk_id for chunk_id, _ in rows}
        relaxed = await _chunk_hits(conn, highlight, limit, where, params)
        rows += [(r.id, r.document_id) for r in relaxed if r.id not in seen][: limit - len(rows)]
    return rows, highlight


def _like_pattern(word: str) -> str:
    return "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


async def filename_hits(conn: AsyncConnection, query: str, limit: int, scope: AccessScope,
                        source_ids: list[int] | None = None) -> list[int]:
    """Dokumente, deren Dateiname alle Wörter der Suche enthält, kürzeste Namen zuerst.

    Umlaute gelten auch in der Schreibweise ae, oe, ue, ss: Dateinamen werden oft ohne Umlaute vergeben.
    """
    words = [w for w in re.findall(r"[\w.-]+", query.lower()) if len(w) >= 2][:12]
    if not words:
        return []
    where, params = scope_sql(scope, source_ids)
    where = f"{where} AND {NOT_TAKEN}"
    clauses = []
    for number, word in enumerate(words):
        variants = list(dict.fromkeys([word, word.translate(_UMLAUTS)]))
        params[f"name_{number}"] = [_like_pattern(v) for v in variants]
        clauses.append(f"d.filename ILIKE ANY(CAST(:name_{number} AS text[]))")
    result = await conn.execute(
        text(f"SELECT d.id FROM {FROM_DOCUMENTS} WHERE {' AND '.join(clauses)} AND {where} "
             "ORDER BY length(d.filename), d.id LIMIT :limit"),
        {**params, "limit": limit},
    )
    return [row.id for row in result]


def render_snippet(headline: str) -> str:
    """Ausschnitt für die Oberfläche: Inhalt maskiert, Fundstellen als <mark>."""
    return html.escape(headline).replace(HIT_START, "<mark>").replace(HIT_STOP, "</mark>")


def folder_paths(folders: list) -> dict[int, str]:
    """Ordner-ID -> Pfad wie "Ablage / IT / Formblätter"."""
    by_id = {f.id: f for f in folders}
    paths: dict[int, str] = {}

    def path(folder_id: int) -> str:
        if folder_id not in paths:
            folder = by_id[folder_id]
            parent = path(folder.parent_id) + " / " if folder.parent_id in by_id else ""
            paths[folder_id] = parent + folder.name
        return paths[folder_id]

    for folder_id in by_id:
        path(folder_id)
    return paths


async def search(conn: AsyncConnection, query: str, scope: AccessScope, *, source_ids: list[int] | None = None,
                 k: int = 50, max_hits: int = 20) -> list[Hit]:
    """Suche ohne KI. Treffer je Dokument: zuerst Treffer im Dateinamen, dann Treffer im Inhalt."""
    chunk_rows, highlight = await fulltext_chunks(conn, query, k, scope, source_ids)
    return await assemble_hits(conn, query, chunk_rows, highlight, scope, source_ids=source_ids, max_hits=max_hits)


async def assemble_hits(conn: AsyncConnection, query: str, ranked_chunks: list[tuple[int, int]], highlight: str | None,
                        scope: AccessScope, *, source_ids: list[int] | None = None, max_hits: int = 20) -> list[Hit]:
    """Trefferliste aus einer Rangfolge von (Abschnitt, Dokument): je Dokument die beste Fundstelle.

    Treffer im Dateinamen stehen vorn. `highlight` ist die Volltextabfrage zum Hervorheben; fehlt sie
    (die Frage besteht nur aus Füllwörtern), zeigt der Ausschnitt den Anfang des Abschnitts.
    """
    best_chunk: dict[int, int] = {}
    for chunk_id, document_id in ranked_chunks:
        best_chunk.setdefault(document_id, chunk_id)
    by_name = await filename_hits(conn, query, max_hits, scope, source_ids)
    order = list(dict.fromkeys(by_name + list(best_chunk)))[:max_hits]
    if not order:
        return []

    where, params = scope_sql(scope, source_ids)
    documents = {
        row.id: row
        for row in await conn.execute(
            text(f"SELECT d.id, d.filename, d.ext, d.path, d.folder_id, d.mtime, d.location, s.name AS source_name, "
                 f"s.kind AS source_kind, s.access, s.smb FROM {FROM_DOCUMENTS} "
                 f"WHERE d.id = ANY(CAST(:ids AS bigint[])) AND {where}"),
            {**params, "ids": order},
        )
    }
    snippets = {}
    chunk_ids = [best_chunk[d] for d in order if d in best_chunk]
    if chunk_ids and highlight:
        options = f'StartSel={HIT_START},StopSel={HIT_STOP},MaxWords=45,MinWords=20,MaxFragments=2,FragmentDelimiter=" … "'
        snippets = {
            row.document_id: row
            for row in await conn.execute(
                text("SELECT c.document_id, c.page, c.heading_path, "
                     "ts_headline('german', c.text, CAST(:tsquery AS tsquery), :options) AS headline "
                     "FROM chunks c WHERE c.id = ANY(CAST(:ids AS bigint[]))"),
                {"tsquery": highlight, "options": options, "ids": chunk_ids},
            )
        }
    elif chunk_ids:
        snippets = {
            row.document_id: row
            for row in await conn.execute(
                text("SELECT c.document_id, c.page, c.heading_path, left(c.text, 300) AS headline "
                     "FROM chunks c WHERE c.id = ANY(CAST(:ids AS bigint[]))"),
                {"ids": chunk_ids},
            )
        }
    paths = folder_paths((await conn.execute(text("SELECT id, parent_id, name FROM folders"))).all())

    hits: list[Hit] = []
    name_matches = set(by_name)
    for document_id in order:
        doc = documents.get(document_id)
        if doc is None:
            continue
        if doc.source_kind == "upload":
            location = paths.get(doc.folder_id, "")
        elif doc.source_kind in ("nachricht", "kontakt", "organigramm"):
            location = (doc.location or "").partition(" › ")[2]  # vorn steht der Name der Quelle, den zeigt der Treffer schon
        elif doc.source_kind in ("m365", "prozess", *SOURCE_MODULES):
            location = doc.location or ""
        else:
            parent = str(PurePosixPath(doc.path).parent)
            location = "" if parent == "." else parent
        snippet = snippets.get(document_id)
        hits.append(Hit(
            document_id=doc.id, filename=doc.filename, ext=doc.ext, source_name=doc.source_name,
            source_kind=doc.source_kind, location=location, mtime=doc.mtime,
            match="name" if document_id in name_matches else "inhalt",
            page=snippet.page if snippet else None, heading_path=snippet.heading_path if snippet else None,
            snippet_html=render_snippet(snippet.headline) if snippet else None,
            unc=unc_of_stored(doc.smb, doc.path) if doc.source_kind == "share" and doc.access == "smb" else None,
        ))
    return hits
