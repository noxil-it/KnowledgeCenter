"""Auskunft über die Schnittstelle selbst: wer der Schlüssel ist und was er darf, die Beschreibung im
OpenAPI-Format, und die Suche über alle Quellen."""

from fastapi import APIRouter, Depends, Query, Request
from fastapi.openapi.utils import get_openapi

from app import access
from app.api.v1.common import PREFIX
from app.auth.deps import require
from app.auth.service import User
from app.web import search_pages

router = APIRouter(prefix=PREFIX)
READER = Depends(require("leser"))
SOURCES = Query(default=[])
DESCRIPTION = (
    "Schnittstelle des KnowledgeCenters für andere Programme. Anmeldung mit einem API-Schlüssel aus Verwaltung › "
    "Benutzer und Rechte › API-Schlüssel: `Authorization: Bearer <Schlüssel>`. Ein Schlüssel darf, was sein Konto "
    "darf (Gruppen, Rechte, Module). Fehler kommen als `{\"detail\": \"…\"}` mit 400 (Angaben abgelehnt), 401 (kein "
    "gültiger Schlüssel), 403 (Recht fehlt), 404 (gibt es nicht oder nicht für dieses Konto), 409 (Konflikt), 422 "
    "(Anfrage passt nicht zum Schema) oder 429 (zu viele Anfragen; `Retry-After` nennt die Sekunden bis zur "
    "nächsten).")


@router.get("", tags=["Allgemein"], summary="Wer bin ich, was darf ich")
async def whoami(request: Request, user: User = READER):
    """Konto und Rechte des Schlüssels. Gut als erster Aufruf, um Adresse und Schlüssel zu prüfen."""
    labels = getattr(request.app.state, "group_labels", None) or access.STANDARD_LABELS
    rights = [key for key, _module, _label in access.RIGHTS if user.can(key)]
    return {"name": "KnowledgeCenter", "version": request.app.state.version, "api": "v1",
            "account": {"id": user.id, "username": user.username, "display_name": user.display_name,
                        "group": labels.get(user.role, user.role), "service_account": user.auth_provider == "api"},
            "read_only": bool(getattr(request.state, "api_read_only", False)),
            # Anfragen je Minute für diesen Schlüssel; 0: unbegrenzt
            "limits": dict(zip(("requests_per_minute", "search_per_minute"),
                               getattr(request.state, "api_limits", (0, 0)), strict=True)),
            "rights": rights,
            "modules": [key for key, _label in access.MODULES if user.sees(key)]}


@router.get("/openapi.json", include_in_schema=False)
async def openapi(request: Request, user: User = READER):
    """Die Beschreibung aller Endpunkte, etwa zum Einlesen in Postman oder zum Erzeugen eines Clients."""
    app = request.app
    if getattr(app.state, "api_schema", None) is None:
        from app.api.v1 import routers  # erst hier: dieses Modul gehört selbst dazu
        routes = [route for part in routers for route in part.routes]
        schema = get_openapi(title="KnowledgeCenter API", version=app.state.version, description=DESCRIPTION,
                             routes=routes)
        schema.setdefault("components", {})["securitySchemes"] = {"apiKey": {"type": "http", "scheme": "bearer"}}
        schema["security"] = [{"apiKey": []}]
        app.state.api_schema = schema
    return app.state.api_schema


@router.get("/search", tags=["Suche"], summary="In allen Quellen suchen", response_model=search_pages.SearchResponse)
async def search(request: Request, q: str = Query(min_length=1, max_length=1000),
                 source_id: list[int] = SOURCES, user: User = READER):
    """Treffer aus Ablage, Freigaben, Microsoft 365, Bereichen und Prozessen, soweit dieses Konto sie sehen darf.
    Mit `source_id` (mehrfach möglich) nur in diesen Quellen."""
    body = search_pages.SearchRequest(question=q, source_ids=source_id)
    return await search_pages.api_search(request, body, user)
