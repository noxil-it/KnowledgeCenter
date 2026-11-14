"""Zustandsabfrage für Docker und Betreiber. Ohne Anmeldung erreichbar, deshalb ohne Einzelheiten."""

import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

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
    return JSONResponse({"status": "ok" if db_ok else "degraded", "version": state.version, "db": db_ok},
                        status_code=200 if db_ok else 503)
