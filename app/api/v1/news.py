"""Nachrichten lesen, schreiben und veröffentlichen.

Eine gespeicherte Nachricht ist sofort für ihre Zielgruppe sichtbar. Was erst geprüft werden soll, legt man als
Vorlage ab (`publish: false`): Vorlagen sehen nur die, die Nachrichten schreiben dürfen. `POST …/publish` macht aus
einer Vorlage eine sichtbare Nachricht.
"""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import text

from app import news, richtext
from app.api.v1.common import PREFIX, Body, call_page, changed, items, on
from app.auth.deps import require
from app.auth.service import User
from app.web import news_pages as pages

router = APIRouter(prefix=f"{PREFIX}/news", tags=["Nachrichten"])
READER = Depends(require("leser"))
WRITER = Depends(require("news.write"))
FIELDS = ("title", "body", "audience", "audience_value", "must_confirm", "important", "link_url", "link_label",
          "expires_on")


class NewsIn(Body):
    title: str
    body: str = ""
    audience: Literal["alle", "abteilung", "standort"] = "alle"
    audience_value: str = ""  # Name der Abteilung oder des Standorts
    must_confirm: bool = False
    important: bool = False
    link_url: str = ""
    link_label: str = ""
    expires_on: date | None = None
    notify: bool = False  # Zielgruppe benachrichtigen (Mitteilung, mit eingerichtetem Versand auch E-Mail, Teams)
    publish: bool = True  # false: als Vorlage ablegen, noch nicht sichtbar


class NewsChange(Body):
    title: str | None = None
    body: str | None = None
    audience: Literal["alle", "abteilung", "standort"] | None = None
    audience_value: str | None = None
    must_confirm: bool | None = None
    important: bool | None = None
    link_url: str | None = None
    link_label: str | None = None
    expires_on: date | None = None
    notify: bool = False


class Publish(Body):
    expires_on: date | None = None
    notify: bool = False


def _out(row, images: list[int] | None = None, *, full: bool = False) -> dict:
    out = {key: row[key] for key in ("id", *FIELDS, "is_template", "created_at", "notified_at", "publish_at",
                                     "feedback_off")}
    out |= {"author": row.get("author"), "excerpt": richtext.plain(row["body"], 220), "url": f"/nachrichten/{row['id']}"}
    if "confirmed" in row:
        out["confirmed"] = row["confirmed"]  # so viele haben das Lesen bestätigt
    if full:
        out["html"] = str(richtext.render(row["body"])[0])
    if images is not None:
        out["images"] = [{"id": i, "url": f"/api/v1/news/{row['id']}/images/{i}"} for i in images]
    return out


def _form(values: dict, *, notify: bool, template: bool = False) -> dict:
    kind = values["audience"]
    return {"title": values["title"], "body": values["body"], "audience_kind": kind,
            "department": values["audience_value"] if kind == "abteilung" else "",
            "location": values["audience_value"] if kind == "standort" else "",
            "must_confirm": on(values["must_confirm"]), "important": on(values["important"]),
            "link_url": values["link_url"], "link_label": values["link_label"],
            "expires_on": values["expires_on"].isoformat() if values["expires_on"] else "",
            "no_feedback": on(values.get("feedback_off", False)),  # bleibt bei einer Änderung, wie es ist
            "notify": on(notify), "aktion": "vorlage" if template else "speichern"}


async def _load(request: Request, news_id: int, user: User) -> dict:
    async with request.app.state.engine.connect() as conn:
        row = await news.get_news(conn, news_id, user.id, everything=user.can("news.write"))
        if row is None or (row["is_template"] and not user.can("news.write")):
            raise HTTPException(404, "Diese Nachricht gibt es nicht.")
        return _out(row, await news.image_ids(conn, news_id), full=True)


@router.get("", summary="Nachrichten auflisten")
async def list_news(request: Request, scope: Literal["visible", "all", "templates"] = "visible", user: User = READER):
    """`visible`: was dieses Konto sieht. `all` (alle Zielgruppen) und `templates` (Vorlagen) verlangen das Recht,
    Nachrichten zu schreiben."""
    if scope != "visible" and not user.can("news.write"):
        raise HTTPException(403, "Dafür fehlt das Recht, Nachrichten zu schreiben.")
    async with request.app.state.engine.connect() as conn:
        if scope == "templates":
            ids = [t["id"] for t in await news.templates(conn)]
            rows = [await news.get_news(conn, i, user.id, everything=True) for i in ids]
        else:
            rows = await news.list_news(conn, user.id, everything=scope == "all")
    return items([_out(r) for r in rows])


@router.get("/{news_id}", summary="Eine Nachricht lesen")
async def get_news(request: Request, news_id: int, user: User = READER):
    return await _load(request, news_id, user)


@router.post("", status_code=201, summary="Nachricht schreiben")
async def create_news(request: Request, body: NewsIn, user: User = WRITER):
    """Mit `publish: false` entsteht eine Vorlage statt einer sichtbaren Nachricht."""
    done = await call_page(pages.save_news, request, user,
                           _form(body.model_dump(), notify=body.notify and body.publish, template=not body.publish))
    return await _load(request, done.number(r"/nachrichten/(\d+)"), user)


@router.patch("/{news_id}", summary="Nachricht ändern")
@router.put("/{news_id}", include_in_schema=False)
async def update_news(request: Request, news_id: int, body: NewsChange, user: User = WRITER):
    """Nur die angegebenen Felder ändern sich."""
    current = await _load(request, news_id, user)
    values = {**{k: current[k] for k in (*FIELDS, "feedback_off")}, **changed(body, "notify")}
    await call_page(pages.save_news, request, user, _form(values, notify=body.notify), news_id=news_id)
    return await _load(request, news_id, user)


@router.post("/{news_id}/publish", status_code=201, summary="Vorlage veröffentlichen")
async def publish_news(request: Request, news_id: int, body: Publish | None = None, user: User = WRITER):
    """Aus der Vorlage entsteht eine sichtbare Nachricht; die Vorlage bleibt stehen."""
    body = body or Publish()
    template = await _load(request, news_id, user)
    if not template["is_template"]:
        raise HTTPException(409, "Diese Nachricht ist schon veröffentlicht.")
    values = {**{k: template[k] for k in (*FIELDS, "feedback_off")}, "expires_on": body.expires_on}
    done = await call_page(pages.save_news, request, user, _form(values, notify=body.notify))
    return await _load(request, done.number(r"/nachrichten/(\d+)"), user)


@router.delete("/{news_id}", status_code=204, summary="Nachricht oder Vorlage löschen")
async def delete_news(request: Request, news_id: int, user: User = WRITER):
    await call_page(pages.delete_news, request, user, news_id=news_id)


@router.get("/{news_id}/images/{image_id}", summary="Bild einer Nachricht", response_class=Response)
async def get_image(request: Request, news_id: int, image_id: int, user: User = READER):
    await _load(request, news_id, user)
    async with request.app.state.engine.connect() as conn:
        row = (await conn.execute(text("SELECT media_type, data FROM news_images WHERE id = :i AND news_id = :n"),
                                  {"i": image_id, "n": news_id})).one_or_none()
    if row is None:
        raise HTTPException(404, "Dieses Bild gibt es nicht.")
    return Response(bytes(row.data), media_type=row.media_type)


@router.post("/{news_id}/images", status_code=201, summary="Bild anhängen")
async def add_image(request: Request, news_id: int, file: UploadFile, user: User = WRITER):
    """Datei als `multipart/form-data` im Feld `file`: PNG, JPEG, GIF oder WebP."""
    current = await _load(request, news_id, user)
    await call_page(pages.save_news, request, user, _form(current, notify=False), news_id=news_id, images=[file])
    after = await _load(request, news_id, user)
    if len(after["images"]) == len(current["images"]):
        raise HTTPException(400, f"Höchstens {news.IMAGES_PER_NEWS} Bilder je Nachricht.")
    return after


@router.delete("/{news_id}/images/{image_id}", status_code=204, summary="Bild entfernen")
async def delete_image(request: Request, news_id: int, image_id: int, user: User = WRITER):
    current = await _load(request, news_id, user)
    await call_page(pages.save_news, request, user, _form(current, notify=False), news_id=news_id, remove=[image_id])
