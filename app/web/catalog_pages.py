"""Kataloge pflegen (C-266): die Datengrundlage der „Auswahl mit Zuständigen“, unter Anträge › Kataloge.
Regeln in app/catalogs.py; die Übersicht steht auf der Seite der Anträge (form_pages.requests_page)."""

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response

from app import audience, catalogs, forms, i18n, virus
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.storage import UploadError
from app.web.common import redirect, render, user_language

router = APIRouter()

PAGE = forms.REQUESTS + "/kataloge"
LIST = forms.REQUESTS + "?ansicht=kataloge"
EDITOR = Depends(require(catalogs.RIGHT))
READER = Depends(require("leser"))


@router.post(PAGE, dependencies=[Depends(csrf_protect)])
async def create_catalog(request: Request, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        try:
            catalog_id = await catalogs.create(conn, user.id)
        except catalogs.CatalogError as exc:
            return redirect(LIST, error=str(exc))
    return redirect(f"{PAGE}/{catalog_id}")


@router.get(PAGE + "/{catalog_id:int}")
async def catalog_page(request: Request, catalog_id: int, user: User = EDITOR,
                       session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        catalog = await catalogs.get(conn, catalog_id)
        if catalog is None:
            raise HTTPException(404, "Diesen Katalog gibt es nicht.")
        users = (await audience.choices(conn))["benutzer"]
    lang = user_language(request, user)
    english = lang == "en"
    entries = [{"id": e["id"], "name": e["name"], "category": e["category"], "description": e["description"],
                "owner": str(e["owner_id"] or ""), "active": e["active"], "price": catalogs.price_field(e["price_cents"]),
                "max": str(e["max_quantity"] or ""), "image": e["image_id"],
                "values": {f"f{f['id']}": (catalogs.number_text(e["data"][str(f["id"])], english) if f["kind"] == "zahl"
                                           else e["data"][str(f["id"])])
                           for f in catalog["fields"] if (e["data"] or {}).get(str(f["id"])) is not None}}
               for e in catalog["entries"]]
    fields = [{"id": f["id"], "key": f"f{f['id']}", "name": f["name"], "kind": f["kind"],
               "options": ", ".join(f["options"]), "shown": f["shown"]} for f in catalog["fields"]]
    return render(request, "catalog_edit.html", {
        "catalog": catalog, "entries": entries, "fields": fields,
        # die Arten eines Felds zur Wahl; once: Preis, Menge, Bild gibt es je einmal, names: wie sie ohne eigenen
        # Namen heißen (C-278)
        "kinds": {"all": [[key, i18n.t(label, lang)] for key, label in catalogs.FIELD_KINDS],
                  "once": catalogs.SHOP_KINDS,
                  "names": {key: i18n.t(name, lang) for key, name in catalogs.SHOP_NAMES.items()}},
        "max_fields": catalogs.MAX_FIELDS, "users": users, "limit": catalogs.MAX_ENTRIES,
        "most": catalogs.QUANTITY_MAX, "image_mb": catalogs.IMAGE_MAX >> 20,
        "lengths": {"name": catalogs.NAME, "description": catalogs.DESCRIPTION, "entry": catalogs.ENTRY,
                    "category": catalogs.CATEGORY, "text": catalogs.ENTRY_TEXT, "currency": catalogs.CURRENCY,
                    "field": catalogs.FIELD_NAME, "value": catalogs.FIELD_TEXT}},
        session=session, active="requests")


@router.post(PAGE + "/{catalog_id:int}", dependencies=[Depends(csrf_protect)])
async def save_catalog(request: Request, catalog_id: int, name: str = Form(""), description: str = Form(""),
                       default_owner: str = Form(""), entries: str = Form("[]"), currency: str = Form("€"),
                       fields: str = Form("[]"), user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        if not await catalogs.known(conn, [catalog_id]):
            raise HTTPException(404, "Diesen Katalog gibt es nicht.")
        try:
            await catalogs.save(conn, catalog_id, name, description, default_owner, entries, currency=currency,
                                raw_fields=fields)
        except catalogs.CatalogError as exc:  # geprüft wird vor dem ersten Schreiben: nichts ist halb gespeichert
            return redirect(f"{PAGE}/{catalog_id}", error=str(exc))
    return redirect(f"{PAGE}/{catalog_id}", ok="Gespeichert.")


@router.post(PAGE + "/{catalog_id:int}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_catalog(request: Request, catalog_id: int, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        if not await catalogs.known(conn, [catalog_id]):
            raise HTTPException(404, "Diesen Katalog gibt es nicht.")
        try:
            await catalogs.delete(conn, catalog_id)
        except catalogs.CatalogError as exc:
            return redirect(f"{PAGE}/{catalog_id}", error=str(exc))
    return redirect(LIST, ok="Katalog gelöscht.")


@router.post(PAGE + "/{catalog_id:int}/bild", dependencies=[Depends(csrf_protect)])
async def upload_image(request: Request, catalog_id: int, bild: UploadFile = File(...), user: User = EDITOR):
    """Ein Bild für einen Eintrag hochladen, gleich beim Wählen (app.js, kcCatalog). Antwort: {id, url}; zum
    Eintrag gehört es erst mit dem Speichern des Katalogs."""
    def refused(message: str, status: int = 400) -> JSONResponse:
        return JSONResponse({"error": i18n.t(message, user_language(request, user))}, status_code=status)

    data = await bild.read(catalogs.IMAGE_MAX + 1)
    try:
        if catalogs.image_type(data) is not None and len(data) <= catalogs.IMAGE_MAX:
            await virus.guard(request.app, filename=bild.filename or "Bild", user_id=user.id, data=data)
        async with request.app.state.engine.begin() as conn:
            if not await catalogs.known(conn, [catalog_id]):
                return refused("Diesen Katalog gibt es nicht.", 404)
            image_id = await catalogs.add_image(conn, catalog_id, data)
    except (catalogs.CatalogError, UploadError) as exc:
        return refused(str(exc))
    return JSONResponse({"id": image_id, "url": catalogs.image_url(image_id)})


@router.get(PAGE + "/bild/{image_id:int}")
async def catalog_image(request: Request, image_id: int, user: User = READER):
    """Das Bild eines Eintrags. Ein neues Bild hat eine neue Nummer: Der Browser darf es lange behalten."""
    async with request.app.state.engine.connect() as conn:
        found = await catalogs.image(conn, image_id)
    if found is None:
        raise HTTPException(404, "Dieses Bild gibt es nicht.")
    return Response(found[1], media_type=found[0], headers={
        "Cache-Control": "private, max-age=2592000, immutable", "Content-Security-Policy": "default-src 'none'",
        "X-Content-Type-Options": "nosniff"})
