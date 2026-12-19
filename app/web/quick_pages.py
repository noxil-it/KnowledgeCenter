"""Schnellzugriff (C-220): Treffer zur Eingabe im Fenster, das Strg+K öffnet. Was gefunden wird, steht in app/quick.py."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from app import i18n, quick
from app.auth.deps import require
from app.auth.service import User
from app.web.common import user_language

router = APIRouter(include_in_schema=False)


@router.get("/schnellzugriff")
async def quick_access(request: Request, q: str = "", user: User = Depends(require("leser"))):
    async with request.app.state.engine.connect() as conn:
        groups = await quick.find(conn, user, q[:200])
    lang = user_language(request, user)
    for group in groups:
        group["label"] = i18n.t(group["label"], lang)
    return JSONResponse({"groups": groups}, headers={"Cache-Control": "no-store"})
