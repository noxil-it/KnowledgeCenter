"""Zustandsabfrage für Docker und Betreiber. Ohne Anmeldung erreichbar, deshalb ohne Einzelheiten: Die Version
nennt sie nur einer angemeldeten Sitzung – wer von außen fragt, soll nicht ablesen, welche Korrekturen fehlen (C-182).
"""

import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.bodylimit import role_of

router = APIRouter(prefix="/api")


@router.get("/health")
async def health(request: Request) -> JSONResponse:
    state = request.app.state
    try:
        async with asyncio.timeout(3):
            async with state.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False
    answer = {"status": "ok" if db_ok else "degraded", "db": db_ok}
    try:
        if db_ok and await role_of(request):
            answer["version"] = state.version
    except Exception:  # noqa: S110 - die Zustandsabfrage antwortet auch, wenn die Sitzung nicht lesbar ist
        pass
    return JSONResponse(answer, status_code=200 if db_ok else 503)
