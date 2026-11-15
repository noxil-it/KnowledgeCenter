"""Dokumente ansehen: je nach Art in der Quelle (Microsoft 365), im Browser (PDF auf der Trefferseite, Text) oder
als Vorschau in der Anwendung (Word, Excel, PowerPoint, HTML).

Die Vorschau zeigt den indexierten Inhalt, nicht die Datei: Überschriften, Absätze und Tabellen in der
Reihenfolge des Dokuments, die Fundstellen markiert. Sie führt keinen Inhalt der Datei im Browser aus. Der
Rechtefilter gilt wie in der Suche; ohne Recht heißt es „nicht gefunden“.
"""

import html
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import text

from app.auth.deps import current_session, require
from app.auth.service import Session, User
from app.search.fulltext import FROM_DOCUMENTS, HIT_START, HIT_STOP, AccessScope, scope_sql
from app.web.common import render
from shared.smb import unc_of_stored

router = APIRouter(include_in_schema=False)

PREVIEW_EXTS = {"docx", "xlsx", "pptx", "html", "htm"}  # im Browser nicht darstellbar oder nicht sicher
BROWSER_EXTS = {"pdf", "txt", "md"}
MAX_CHUNKS = 3000  # mehr Abschnitte zeigt die Vorschau nicht (sehr große Tabellen)


async def _document(request: Request, user: User, document_id: int):
    where, params = scope_sql(AccessScope.of(user))
    async with request.app.state.engine.connect() as conn:
        doc = (await conn.execute(
            text(f"SELECT d.id, d.path, d.filename, d.ext, d.web_url, d.location, d.status, d.error, d.mtime, "
                 f"d.folder_id, s.kind, s.name AS source_name, s.access, s.smb FROM {FROM_DOCUMENTS} "
                 f"WHERE d.id = :id AND {where}"), {**params, "id": document_id})).one_or_none()
    if doc is None:
        raise HTTPException(404, "Dokument nicht gefunden")
    return doc


@router.get("/dokumente/{document_id}/ansehen")
async def view_document(request: Request, document_id: int, seite: int | None = Query(None, ge=1, le=100_000),
                        q: str = Query("", max_length=500), abschnitt: int | None = None,
                        user: User = Depends(require("leser"))):
    """Ein Treffer wird angeklickt: dorthin, wo er sich am besten ansehen lässt."""
    doc = await _document(request, user, document_id)
    if doc.kind == "m365":  # in Microsoft 365; dort prüft Microsoft die Rechte noch einmal
        if not (doc.web_url or "").startswith("https://"):
            raise HTTPException(404, "Die Datei ist in Microsoft 365 nicht mehr vorhanden")
        return RedirectResponse(doc.web_url, status_code=303)
    original = f"/dokumente/{document_id}/oeffnen"
    if doc.ext == "pdf":
        return RedirectResponse(original + (f"#page={seite}" if seite else ""), status_code=303)
    if doc.ext in BROWSER_EXTS:
        return RedirectResponse(original, status_code=303)
    if doc.ext in PREVIEW_EXTS:
        query = urlencode({k: v for k, v in (("q", q.strip()), ("abschnitt", abschnitt)) if v})
        return RedirectResponse(f"/dokumente/{document_id}/vorschau{'?' + query if query else ''}#treffer",
                                status_code=303)
    return RedirectResponse(original, status_code=303)


# --- Vorschau ---------------------------------------------------------------------------------------

@dataclass
class Block:
    kind: str  # text | table
    html: str = ""  # nur bei text: maskiert, Fundstellen als <mark>
    rows: list[list[str]] = field(default_factory=list)  # nur bei table: Zellen, maskiert wie oben
    header: bool = False


@dataclass
class Section:
    id: int
    heading: str | None
    page: int | None
    blocks: list[Block]
    hit: bool
    target: bool = False


def _marked(value: str) -> str:
    return html.escape(value).replace(html.escape(HIT_START), "<mark>").replace(html.escape(HIT_STOP), "</mark>")


def _plain(value: str) -> str:
    return " ".join(value.replace(HIT_START, "").replace(HIT_STOP, "").split())


_SEPARATOR = re.compile(r"^\|?\s*:?-{2,}")


def _blocks(value: str) -> list[Block]:
    """Absätze und Tabellen (Markdown mit |) eines Abschnitts. Inhalt maskiert, Fundstellen als <mark>."""
    blocks = []
    for paragraph in value.split("\n\n"):
        lines = [line for line in paragraph.split("\n") if line.strip()]
        if not lines:
            continue
        if all(line.lstrip().startswith("|") for line in lines):
            header = len(lines) > 1 and bool(_SEPARATOR.match(lines[1].strip()))
            rows = [[_marked(cell.strip()) for cell in line.strip().strip("|").split("|")]
                    for number, line in enumerate(lines) if not (header and number == 1)]
            blocks.append(Block("table", rows=rows, header=header))
        else:
            blocks.append(Block("text", html=_marked("\n".join(lines))))
    return blocks


def _without_overlap(previous: str | None, value: str) -> str:
    """Aufeinanderfolgende Abschnitte überlappen um ein paar Sätze (für die Suche). In der Vorschau steht der Text
    einmal: Ist der erste Absatz das Ende des vorigen Abschnitts, fällt er weg."""
    if not previous or "\n\n" not in value:
        return value
    first, rest = value.split("\n\n", 1)
    return rest if _plain(previous).endswith(_plain(first)) and _plain(first) else value


@router.get("/dokumente/{document_id}/vorschau")
async def preview_document(request: Request, document_id: int, q: str = Query("", max_length=500),
                           abschnitt: int | None = None, user: User = Depends(require("leser")),
                           session: Session = Depends(current_session)):
    doc = await _document(request, user, document_id)
    if doc.kind == "m365":
        return RedirectResponse(f"/dokumente/{document_id}/ansehen", status_code=303)
    async with request.app.state.engine.connect() as conn:
        tsquery = None
        if q.strip():
            strict = (await conn.execute(text("SELECT websearch_to_tsquery('german', :q)::text"),
                                         {"q": q.strip()})).scalar_one()
            tsquery = strict.replace(" & ", " | ") if strict and "!" not in strict else strict or None
        options = f"StartSel={HIT_START},StopSel={HIT_STOP},HighlightAll=true"
        rows = (await conn.execute(
            text("SELECT c.id, c.heading_path, c.page, c.text, "
                 "CASE WHEN CAST(:tsq AS text) IS NULL THEN false ELSE c.tsv @@ CAST(:tsq AS tsquery) END AS hit, "
                 "CASE WHEN CAST(:tsq AS text) IS NOT NULL AND c.tsv @@ CAST(:tsq AS tsquery) "
                 "THEN ts_headline('german', c.text, CAST(:tsq AS tsquery), :options) ELSE c.text END AS marked "
                 "FROM chunks c WHERE c.document_id = :d ORDER BY c.ord LIMIT :limit"),
            {"tsq": tsquery, "options": options, "d": document_id, "limit": MAX_CHUNKS + 1})).all()
        folder = None
        if doc.kind == "upload" and doc.folder_id:
            folder = (await conn.execute(text(
                "WITH RECURSIVE up AS (SELECT id, parent_id, name, 0 AS depth FROM folders WHERE id = :f "
                "UNION ALL SELECT f.id, f.parent_id, f.name, up.depth + 1 FROM folders f JOIN up ON f.id = up.parent_id) "
                "SELECT string_agg(name, ' / ' ORDER BY depth DESC) FROM up"), {"f": doc.folder_id})).scalar_one()
    sections: list[Section] = []
    previous = None
    for row in rows[:MAX_CHUNKS]:
        body = _without_overlap(previous, row.marked)
        previous = row.text
        sections.append(Section(row.id, row.heading_path, row.page, _blocks(body), bool(row.hit)))
    target = next((s for s in sections if s.id == abschnitt), None) or next((s for s in sections if s.hit), None)
    if target is not None:
        target.target = True
    if doc.kind == "upload":
        place = "Ablage" + (f" / {folder}" if folder else "")
    else:
        parent = str(PurePosixPath(doc.path).parent)
        place = doc.source_name + ("" if parent == "." else f" / {parent}")
    return render(request, "preview.html", {
        "doc": doc, "sections": sections, "truncated": len(rows) > MAX_CHUNKS, "q": q.strip(),
        "hits": sum(1 for s in sections if s.hit), "place": place,
        "unc": unc_of_stored(doc.smb, doc.path) if doc.kind == "share" and doc.access == "smb" else None,
    }, session=session, active="search")
