"""Suche (Startseite), Such-API, Antwort der KI und das Öffnen von Dokumenten."""

import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncIterator
from contextlib import aclosing
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from starlette.concurrency import iterate_in_threadpool

from app import i18n, productindex
from app.ai.clients import Token, Usage
from app.ai.prompt import build_messages
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.search import stats
from app.search.fulltext import FROM_DOCUMENTS, AccessScope, scope_sql
from app.search.hybrid import ChunkRow, load_chunks, within_budget
from app.search.service import run_search
from app.storage import UploadError, resolve
from app.web.common import IntOrZero, OptInt, render, user_language
from shared import smb

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.search")

# Im Browser angezeigt wird nur, was dort keinen Code ausführen kann; alles andere wird heruntergeladen.
INLINE_TYPES = {"pdf": "application/pdf", "txt": "text/plain; charset=utf-8", "md": "text/plain; charset=utf-8"}
# Office-Dateien kommen als Datei mit ihrem richtigen Typ: Der Browser bietet „Öffnen“ an und kann sich merken, sie
# immer gleich in Word, Excel oder PowerPoint zu öffnen (bei application/octet-stream geht das nicht).
OFFICE_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}
MEDIA_TYPES = {**INLINE_TYPES, **OFFICE_TYPES}
NOTHING_FOUND = "Dazu habe ich in den freigegebenen Dokumenten nichts gefunden."
_CITATION = re.compile(r"\[(\d{1,2})\]")


def ai_info(request: Request) -> dict:
    """Welche KI-Dienste verbunden sind und wo die Antwort entsteht (für die Oberfläche)."""
    ai, settings = request.app.state.ai, request.app.state.settings
    return {
        "embed": ai.embed is not None, "rerank": ai.rerank is not None, "llm": ai.llm is not None,
        "external": settings.llm_external, "provider": settings.llm_provider_name,
    }


@router.get("/suchen")
async def search_page(request: Request, user: User = Depends(require("leser")),
                      session: Session = Depends(current_session)):
    where, params = scope_sql(AccessScope.of(user))
    async with request.app.state.engine.connect() as conn:
        sources = (
            await conn.execute(
                # nur Quellen, in denen der Benutzer mindestens ein Dokument sehen darf
                text(f"SELECT s.id, s.name, s.kind FROM sources s WHERE "
                     f"EXISTS (SELECT 1 FROM documents d WHERE d.source_id = s.id AND {where}) "
                     "ORDER BY s.kind DESC, lower(s.name)"),
                params,
            )
        ).mappings().all()
    return render(request, "search.html", {"sources": [dict(s) for s in sources], "ai": ai_info(request)},
                  session=session, active="search")


class SearchRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    source_ids: list[int] = Field(default_factory=list, max_length=100)

    @field_validator("question")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Frage ist leer")
        return value


class HitOut(BaseModel):
    document_id: int
    filename: str
    ext: str
    source_name: str
    source_kind: str
    location: str
    mtime: datetime
    match: str
    page: int | None
    heading_path: str | None
    snippet_html: str | None
    unc: str | None = None


class SearchResponse(BaseModel):
    query_id: int
    hits: list[HitOut]
    t_search_ms: int
    t_rerank_ms: int
    mode: str
    answerable: bool  # es gibt Quellen für eine KI-Antwort
    context_chunk_ids: list[int]
    message: str | None
    degraded: list[str]


@router.post("/api/search", response_model=SearchResponse, dependencies=[Depends(csrf_protect)])
async def api_search(request: Request, body: SearchRequest, user: User = Depends(require("leser"))) -> SearchResponse:
    state = request.app.state
    outcome = await run_search(engine=state.engine, ai=state.ai, settings=state.settings, question=body.question,
                               scope=AccessScope.of(user), source_ids=body.source_ids or None, user_id=user.id)
    with_answer = bool(outcome.context_chunk_ids)
    return SearchResponse(
        query_id=outcome.query_id, hits=[HitOut(**hit.__dict__) for hit in outcome.hits],
        t_search_ms=outcome.t_search_ms, t_rerank_ms=outcome.t_rerank_ms, mode=outcome.mode,
        answerable=with_answer, context_chunk_ids=outcome.context_chunk_ids,
        message=(i18n.t(NOTHING_FOUND, user_language(request, user))
                 if state.ai.llm is not None and not with_answer else None),
        degraded=outcome.degraded,
    )


class AnswerRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    chunk_ids: list[int] = Field(min_length=1, max_length=10)
    query_id: int | None = None


class FeedbackRequest(BaseModel):
    query_id: int
    value: int

    @field_validator("value")
    @classmethod
    def plus_or_minus_one(cls, value: int) -> int:
        if value not in (1, -1):
            raise ValueError("value muss 1 oder -1 sein")
        return value


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def source_entry(number: int, chunk: ChunkRow) -> dict:
    return {"n": number, "chunk_id": chunk.id, "document_id": chunk.document_id, "filename": chunk.filename,
            "ext": chunk.ext, "location": chunk.location, "page": chunk.page, "heading_path": chunk.heading_path}


def cited_numbers(answer: str, n_sources: int) -> list[int]:
    return sorted({int(n) for n in _CITATION.findall(answer) if 1 <= int(n) <= n_sources})


@router.post("/api/answer", dependencies=[Depends(csrf_protect)])
async def api_answer(request: Request, body: AnswerRequest, user: User = Depends(require("leser"))) -> StreamingResponse:
    """Antwort der KI aus den übergebenen Abschnitten, als Ereignisstrom (queue, sources, token, done, error)."""
    state = request.app.state
    if state.ai.llm is None:
        raise HTTPException(404, "Es ist keine Antwort-KI verbunden.")
    async with state.engine.connect() as conn:
        rows = await load_chunks(conn, body.chunk_ids, AccessScope.of(user))
    # Reihenfolge des Clients behalten; Abschnitte ohne Leserecht fehlen in rows
    # ebenso Abschnitte aus Quellen, aus denen die KI nicht antwortet (Stufe „Volltext“)
    chunks = within_budget([rows[i] for i in dict.fromkeys(body.chunk_ids) if i in rows and rows[i].ki],
                           state.settings.context_max_chars)
    if not chunks:
        raise HTTPException(404, "Keine der Quellen ist verfügbar.")
    messages = build_messages(body.question, chunks)

    async def stream() -> AsyncIterator[str]:
        started = time.perf_counter()
        holding_slot = False
        first_token_ms = None
        usage = Usage(None, None)
        parts: list[str] = []
        try:
            async with aclosing(state.llm_queue.acquire()) as positions:
                async for position in positions:
                    yield sse("queue", {"position": position})
            holding_slot = True
            yield sse("sources", {"sources": [source_entry(n, c) for n, c in enumerate(chunks, start=1)]})
            async for event in state.ai.llm.stream_chat(messages):
                if isinstance(event, Token):
                    if first_token_ms is None:
                        first_token_ms = round((time.perf_counter() - started) * 1000)
                    parts.append(event.text)
                    yield sse("token", {"text": event.text})
                else:
                    usage = event
            total_ms = round((time.perf_counter() - started) * 1000)
            cited = cited_numbers("".join(parts), len(chunks))
            if body.query_id is not None:
                async with state.engine.begin() as conn:
                    await conn.execute(
                        text("UPDATE query_log SET t_first_token_ms = :first, t_total_ms = :total, prompt_tokens = :pt, "
                             "completion_tokens = :ct, source_ids = CAST(:src AS bigint[]), model = :model "
                             "WHERE id = :id AND user_id = :u"),
                        {"first": first_token_ms, "total": total_ms, "pt": usage.prompt_tokens,
                         "ct": usage.completion_tokens, "src": [c.id for c in chunks],
                         "model": state.settings.llm_model or None, "id": body.query_id, "u": user.id},
                    )
            yield sse("done", {"query_id": body.query_id, "t_first_token_ms": first_token_ms, "t_total_ms": total_ms,
                               "prompt_tokens": usage.prompt_tokens, "completion_tokens": usage.completion_tokens,
                               "cited": cited, "uncited": not cited})
        except Exception as exc:  # Fehler der Antwort-KI gehen als Ereignis an den Client
            log.error("Antwort fehlgeschlagen", extra={"error_type": type(exc).__name__}, exc_info=exc)
            yield sse("error", {"message": "Die KI-Antwort konnte nicht erzeugt werden."})
        finally:
            if holding_slot:
                state.llm_queue.release()

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/api/feedback", status_code=204, dependencies=[Depends(csrf_protect)])
async def api_feedback(request: Request, body: FeedbackRequest, user: User = Depends(require("leser"))) -> None:
    async with request.app.state.engine.begin() as conn:
        done = await conn.execute(
            text("UPDATE query_log SET feedback = :v WHERE id = :id AND user_id = :u"),
            {"v": body.value, "id": body.query_id, "u": user.id},
        )
    if done.rowcount == 0:
        raise HTTPException(404, "Anfrage nicht gefunden.")


@router.get("/suchen/auswertung")
async def search_stats(request: Request, tage: IntOrZero = 30, user: User = Depends(require("search.stats")),
                       session: Session = Depends(current_session)):
    """Häufigste Suchen, Suchen ohne Treffer und schlecht bewertete, als Summen ohne Namen (C-60)."""
    days = tage if tage in dict(stats.PERIODS) else 30
    async with request.app.state.engine.connect() as conn:
        found = await stats.overview(conn, days)
    return render(request, "search_stats.html", {**found, "days": days, "periods": stats.PERIODS},
                  session=session, active="search")


SUGGESTIONS = 12


@router.get("/dokumente/vorschlaege")
async def document_suggestions(request: Request, q: str = "", quelle: str = "", seite: OptInt = None,
                               prozess: OptInt = None, schritt: OptInt = None, einheit: OptInt = None,
                               user: User = Depends(require("leser"))):
    """Vorschläge für das Feld „Dokument suchen“ (C-46, C-48): Dokumente, deren Name alle eingegebenen Wörter enthält,
    die Namen, die so beginnen, zuerst. Nur was diese Person auch finden darf. quelle=ablage: nur die Ablage
    (Prozesse, Organigramm). Was an der Seite, am Prozess (oder seinem Schritt) oder an der Abteilung schon hängt,
    fehlt."""
    words = [w for w in q.lower().split() if w][:6]
    if sum(len(w) for w in words) < 2:
        return JSONResponse({"items": []}, headers={"Cache-Control": "no-store"})
    where, params = scope_sql(AccessScope.of(user))
    names = " AND ".join(f"lower(d.filename) LIKE :w{i} ESCAPE '!'" for i in range(len(words)))
    for i, word in enumerate(words):
        params[f"w{i}"] = "%" + word.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
    kinds = "s.kind = 'upload'" if quelle == "ablage" else "s.kind IN ('upload', 'share', 'm365')"
    linked = []
    if seite:
        linked.append("EXISTS (SELECT 1 FROM page_links l WHERE l.page_id = :seite AND l.kind = 'dokument' AND l.target_id = d.id)")
    if prozess:
        linked.append("EXISTS (SELECT 1 FROM process_documents pd WHERE pd.process_id = :prozess AND pd.document_id = d.id "
                      "AND COALESCE(pd.step_id, 0) = :schritt)")
    if einheit:
        linked.append("EXISTS (SELECT 1 FROM org_links ol WHERE ol.unit_id = :einheit AND ol.document_id = d.id)")
    skip = "".join(f" AND NOT {condition}" for condition in linked)
    async with request.app.state.engine.connect() as conn:
        rows = (await conn.execute(text(
            "SELECT d.id, d.filename, d.ext, s.name AS source, s.kind, d.path, d.location, f.name AS folder "
            f"FROM {FROM_DOCUMENTS} LEFT JOIN folders f ON f.id = d.folder_id WHERE {kinds} AND {where} AND {names}{skip} "
            "ORDER BY lower(d.filename) NOT LIKE :first ESCAPE '!', lower(d.filename), d.id LIMIT :n"),
            {**params, "seite": seite or 0, "prozess": prozess or 0, "schritt": schritt or 0, "einheit": einheit or 0,
             "first": params["w0"][1:], "n": SUGGESTIONS + 1})).mappings().all()
    items = []
    for r in rows[:SUGGESTIONS]:
        # wo es liegt: Ordner der Ablage, Ordner in der Freigabe oder der Ort aus Microsoft 365
        folder = r["folder"] if r["kind"] == "upload" else r["path"].rpartition("/")[0] if r["kind"] == "share" else r["location"]
        items.append({"id": r["id"], "filename": r["filename"], "ext": r["ext"],
                      "where": " › ".join(part for part in (r["source"], folder) if part)})
    return JSONResponse({"items": items, "more": len(rows) > SUGGESTIONS}, headers={"Cache-Control": "no-store"})


@router.get("/dokumente/{document_id}/oeffnen")
async def open_document(request: Request, document_id: int, user: User = Depends(require("leser"))):
    """Dokument ausliefern. Der Rechtefilter gilt wie in der Suche; ohne Recht heißt es „nicht gefunden“."""
    settings = request.app.state.settings
    where, params = scope_sql(AccessScope.of(user))
    async with request.app.state.engine.connect() as conn:
        doc = (
            await conn.execute(
                text(f"SELECT d.path, d.filename, d.ext, d.web_url, s.kind, s.root, s.access, s.smb FROM {FROM_DOCUMENTS} "
                     f"WHERE d.id = :id AND {where}"),
                {**params, "id": document_id},
            )
        ).one_or_none()
    if doc is None:
        raise HTTPException(404, "Dokument nicht gefunden")
    if doc.kind == "prozess":
        return RedirectResponse(f"/prozesse/{int(doc.path)}", status_code=303)
    if doc.kind == "seite":
        return RedirectResponse(f"/bereiche/seite/{int(doc.path)}", status_code=303)
    if own := productindex.target_url(doc.kind, doc.path):  # Nachricht, Eintrag der Telefonliste, Organigramm
        return RedirectResponse(own, status_code=303)
    inline = doc.ext in INLINE_TYPES
    headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"}
    if doc.ext != "pdf":  # mit sandbox zeigen Chrome und Edge ein PDF nicht an; Skripte im PDF laufen nur im Betrachter
        headers["Content-Security-Policy"] = "sandbox"
    if doc.kind == "share" and doc.access == "smb":
        return await _open_remote(request, doc, inline, headers)
    if doc.kind == "m365":  # in Microsoft 365 öffnen; dort prüft Microsoft die Rechte noch einmal
        if not (doc.web_url or "").startswith("https://"):
            raise HTTPException(404, "Die Datei ist in Microsoft 365 nicht mehr vorhanden")
        return RedirectResponse(doc.web_url, status_code=303)
    base = Path(settings.upload_dir) if doc.kind == "upload" else Path(settings.shares_dir) / doc.root
    try:
        path = resolve(base, doc.path)
    except UploadError:
        raise HTTPException(404, "Dokument nicht gefunden") from None
    if not path.is_file():
        raise HTTPException(404, "Die Datei ist am Speicherort nicht mehr vorhanden")
    return FileResponse(
        path, filename=doc.filename, media_type=MEDIA_TYPES.get(doc.ext, "application/octet-stream"),
        content_disposition_type="inline" if inline else "attachment", headers=headers,
    )


@router.get("/dokumente/{document_id}/ansehen")
async def view_document(request: Request, document_id: int, seite: int | None = Query(None, ge=1, le=100_000),
                        user: User = Depends(require("leser"))):
    """Ein Treffer wird angeklickt: Microsoft 365 in der Quelle, PDF im Browser auf der Seite des Treffers, alles
    andere direkt als Datei (Text im Browser, Office zum Öffnen in Word, Excel oder PowerPoint)."""
    where, params = scope_sql(AccessScope.of(user))
    async with request.app.state.engine.connect() as conn:
        doc = (await conn.execute(text(f"SELECT d.ext, d.path, d.web_url, s.kind FROM {FROM_DOCUMENTS} "
                                       f"WHERE d.id = :id AND {where}"),
                                  {**params, "id": document_id})).one_or_none()
    if doc is None:
        raise HTTPException(404, "Dokument nicht gefunden")
    if doc.kind == "prozess":
        return RedirectResponse(f"/prozesse/{int(doc.path)}", status_code=303)
    if doc.kind == "seite":
        return RedirectResponse(f"/bereiche/seite/{int(doc.path)}", status_code=303)
    if own := productindex.target_url(doc.kind, doc.path):
        return RedirectResponse(own, status_code=303)
    if doc.kind == "m365":  # dort prüft Microsoft die Rechte noch einmal
        if not (doc.web_url or "").startswith("https://"):
            raise HTTPException(404, "Die Datei ist in Microsoft 365 nicht mehr vorhanden")
        return RedirectResponse(doc.web_url, status_code=303)
    page = f"#page={seite}" if doc.ext == "pdf" and seite else ""
    return RedirectResponse(f"/dokumente/{document_id}/oeffnen{page}", status_code=303)


async def _open_remote(request: Request, doc, inline: bool, headers: dict) -> StreamingResponse:
    """Datei einer SMB-Freigabe vom Dateiserver durchreichen, ohne sie zwischenzuspeichern."""
    try:
        target = smb.target_from_stored(doc.smb, request.app.state.box)
        exists = await asyncio.to_thread(smb.is_file, target, doc.path)
    except Exception as exc:
        log.warning("Dateiserver nicht erreichbar", extra={"error": smb.describe(exc)})
        raise HTTPException(503, "Der Dateiserver ist gerade nicht erreichbar.") from None
    if not exists:
        raise HTTPException(404, "Die Datei ist am Speicherort nicht mehr vorhanden")
    disposition = "inline" if inline else "attachment"
    quoted = quote(doc.filename)
    headers = {**headers, "Content-Disposition": f'{disposition}; filename="{doc.filename}"' if quoted == doc.filename
               else f"{disposition}; filename*=utf-8''{quoted}"}
    return StreamingResponse(iterate_in_threadpool(smb.iter_chunks(target, doc.path)),
                             media_type=MEDIA_TYPES.get(doc.ext, "application/octet-stream"), headers=headers)
