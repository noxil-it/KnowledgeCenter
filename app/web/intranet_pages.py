"""Startseite des Intranets: Nachrichten, Anwendungs-Kacheln, Systemstatus."""

import logging
from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import text

from app import audience, forms, intranet, phones, reviews, spaces
from app.auth.deps import Forbidden, csrf_protect, current_session, require
from app.auth.service import Session, User
from app.web.common import redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.intranet")
READER = Depends(require("leser"))
EDITOR = Depends(require("redakteur"))
ADMIN = Depends(require("admin"))


@router.get("/")
async def start_page(request: Request, nachrichten: str = "", user: User = READER,
                     session: Session = Depends(current_session)):
    settings = request.app.state.settings
    today = date.today()
    show_all = nachrichten == "alle" and user.has("redakteur")
    async with request.app.state.engine.connect() as conn:
        profile = await intranet.profile_of(conn, user.id)
        news = await intranet.list_news(conn, user.id, profile, everything=show_all)
        tiles = await intranet.list_tiles(conn, user.id, profile)
        status = await intranet.system_status(conn)
        colleagues = await intranet.new_colleagues(conn)
        due = [r for r in await reviews.list_reviews(conn, user=user, only_mine=True)
               if reviews.status_of(r["next_due"], today, settings.review_notice_days) != "planned"]
        open_forms = await forms.open_for(conn, user.id)
        recent_pages = await spaces.recent_for(conn, user)
        favorites = [r for r in await phones.list_rows(conn, settings, user.id) if r["fav"]]
    filters = [("", "Für Sie"), ("unternehmen", "Unternehmen")]
    if profile.department:
        filters.append(("abteilung", profile.department))
    if profile.location:
        filters.append(("standort", profile.location))
    if user.has("redakteur"):
        filters.append(("alle", "Alle Zielgruppen"))
    if nachrichten in ("unternehmen", "abteilung", "standort"):
        wanted = "alle" if nachrichten == "unternehmen" else nachrichten
        news = [n for n in news if n["audience"] == wanted]
    return render(request, "start.html", {
        "greeting": intranet.greeting(user.display_name, datetime.now().astimezone()),
        "today": intranet.long_date(today), "profile": profile, "news": news, "filters": filters,
        "filter": nachrichten if nachrichten in dict(filters) else "", "tiles": tiles, "status": status,
        "colleagues": colleagues, "due": due[:3], "due_count": len(due),
        "recent_pages": recent_pages, "open_forms": open_forms[:3], "open_forms_count": len(open_forms),
        "favorites": phones.sort_rows(favorites, "durchwahl", False)[:6],
        "can_write": user.has("redakteur"), "is_admin": user.has("admin"),
    }, session=session, active="start")


# --- Nachrichten --------------------------------------------------------------------------------------

async def _news(conn, news_id: int, user: User):
    row = (await conn.execute(text("SELECT * FROM news WHERE id = :n"), {"n": news_id})).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Diese Nachricht gibt es nicht.")
    if not (user.has("admin") or row["author_id"] == user.id):
        raise Forbidden("Nachrichten ändert, wer sie geschrieben hat, oder ein Administrator.")
    return row


async def _audience_choices(conn) -> dict:
    found = await audience.choices(conn)
    return {"departments": found["abteilung"], "locations": found["standort"]}


@router.get("/nachrichten/{news_id}")
@router.get("/nachrichten/neu")  # zuerst angemeldet (Dekoratoren von unten), sonst gilt „neu“ als Nummer
async def news_form(request: Request, news_id: int | None = None, user: User = EDITOR,
                    session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        item = await _news(conn, news_id, user) if news_id is not None else None
        choices = await _audience_choices(conn)
    return render(request, "news_edit.html", {"item": item, "audiences": intranet.AUDIENCES, **choices},
                  session=session, active="start")


@router.post("/nachrichten/{news_id}", dependencies=[Depends(csrf_protect)])
@router.post("/nachrichten/neu", dependencies=[Depends(csrf_protect)])
async def save_news(request: Request, news_id: int | None = None, title: str = Form(""), body: str = Form(""),
                    audience: str = Form("alle"), department: str = Form(""), location: str = Form(""),
                    must_confirm: str = Form(""), link_url: str = Form(""), link_label: str = Form(""),
                    expires_on: str = Form(""), user: User = EDITOR):
    back = f"/nachrichten/{news_id}" if news_id is not None else "/nachrichten/neu"
    audience = audience if audience in dict(intranet.AUDIENCES) else "alle"
    value = {"abteilung": department, "standort": location}.get(audience, "").strip()[:120]
    link_url = link_url.strip()[:500]
    try:
        expires = date.fromisoformat(expires_on) if expires_on else None
    except ValueError:
        return redirect(back, error="Das Ablaufdatum ist kein gültiges Datum.")
    if not title.strip():
        return redirect(back, error="Bitte einen Titel angeben.")
    if audience != "alle" and not value:
        return redirect(back, error="Bitte die Abteilung oder den Standort wählen.")
    if link_url and not (link_url.startswith(("https://", "http://", "/")) and not link_url.startswith("//")):
        return redirect(back, error="Der Verweis muss mit https:// oder / beginnen.")
    values = {"t": title.strip()[:200], "b": body.strip()[:4000], "a": audience, "v": value,
              "c": must_confirm == "on", "lu": link_url, "ll": link_label.strip()[:60], "x": expires}
    async with request.app.state.engine.begin() as conn:
        if news_id is None:
            news_id = (await conn.execute(text(
                "INSERT INTO news (title, body, audience, audience_value, must_confirm, link_url, link_label, expires_on, "
                "author_id) VALUES (:t, :b, :a, :v, :c, :lu, :ll, :x, :u) RETURNING id"),
                {**values, "u": user.id})).scalar_one()
        else:
            await _news(conn, news_id, user)
            await conn.execute(text(
                "UPDATE news SET title = :t, body = :b, audience = :a, audience_value = :v, must_confirm = :c, "
                "link_url = :lu, link_label = :ll, expires_on = :x WHERE id = :n"), {**values, "n": news_id})
    log.info("Nachricht gespeichert", extra={"by": user.id, "news_id": news_id})
    return redirect("/", ok="Nachricht gespeichert.")


@router.post("/nachrichten/{news_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_news(request: Request, news_id: int, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        await _news(conn, news_id, user)
        await conn.execute(text("DELETE FROM news WHERE id = :n"), {"n": news_id})
    log.info("Nachricht gelöscht", extra={"by": user.id, "news_id": news_id})
    return redirect("/", ok="Nachricht gelöscht.")


@router.post("/nachrichten/{news_id}/gelesen", dependencies=[Depends(csrf_protect)])
async def confirm_news(request: Request, news_id: int, user: User = READER):
    async with request.app.state.engine.begin() as conn:
        profile = await intranet.profile_of(conn, user.id)
        visible = (await conn.execute(text(
            f"SELECT 1 FROM news n WHERE n.id = :n AND n.must_confirm AND {intranet.AUDIENCE_SQL}"),
            {"n": news_id, **profile.params})).scalar_one_or_none()
        if not visible:
            raise HTTPException(404, "Diese Nachricht gibt es nicht.")
        await conn.execute(text("INSERT INTO news_reads (news_id, user_id) VALUES (:n, :u) ON CONFLICT DO NOTHING"),
                           {"n": news_id, "u": user.id})
    return redirect(f"/#nachricht-{news_id}")


# --- Systemstatus -------------------------------------------------------------------------------------

@router.post("/systemstatus", dependencies=[Depends(csrf_protect)])
async def set_status(request: Request, state: str = Form("ok"), note: str = Form(""), user: User = ADMIN):
    values = {"intranet_status": "stoerung" if state == "stoerung" else "ok", "intranet_status_text": note.strip()[:300],
              "intranet_status_by": user.display_name, "intranet_status_at": datetime.now(UTC).isoformat()}
    async with request.app.state.engine.begin() as conn:
        for key, value in values.items():
            await conn.execute(text("INSERT INTO meta (key, value) VALUES (:k, :v) "
                                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"), {"k": key, "v": value})
    log.info("Systemstatus gesetzt", extra={"by": user.id, "status": values["intranet_status"]})
    return redirect("/", ok="Systemstatus gespeichert.")


# --- Anwendungs-Kacheln -------------------------------------------------------------------------------

@router.get("/anwendungen")
async def tiles_page(request: Request, user: User = READER, session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        own = (await conn.execute(text("SELECT id, name, hint, url FROM app_tiles WHERE user_id = :u "
                                       "ORDER BY position, lower(name)"), {"u": user.id})).mappings().all()
        given = (await conn.execute(text("SELECT id, name, hint, url, department FROM app_tiles WHERE user_id IS NULL "
                                         "ORDER BY lower(department), position, lower(name)"))).mappings().all()
        choices = await _audience_choices(conn)
    return render(request, "tiles.html", {"own": own, "given": given if user.has("admin") else [],
                                          "is_admin": user.has("admin"), "departments": choices["departments"]},
                  session=session, active="start")


@router.post("/anwendungen", dependencies=[Depends(csrf_protect)])
async def add_tile(request: Request, name: str = Form(""), hint: str = Form(""), url: str = Form(""),
                   department: str = Form(""), given: str = Form(""), user: User = READER):
    url = url.strip()[:500]
    if not name.strip() or not url.startswith(("https://", "http://")):
        return redirect("/anwendungen", error="Bitte einen Namen und eine Adresse mit https:// angeben.")
    shared = given == "on" and user.has("admin")
    async with request.app.state.engine.begin() as conn:
        await conn.execute(text(
            "INSERT INTO app_tiles (name, hint, url, department, user_id, position) VALUES (:n, :h, :url, :d, :u, "
            "(SELECT coalesce(max(position), 0) + 1 FROM app_tiles))"),
            {"n": name.strip()[:60], "h": hint.strip()[:80], "url": url,
             "d": department.strip()[:120] if shared else "", "u": None if shared else user.id})
    return redirect("/anwendungen", ok="Kachel hinzugefügt.")


@router.post("/anwendungen/{tile_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_tile(request: Request, tile_id: int, user: User = READER):
    async with request.app.state.engine.begin() as conn:
        gone = (await conn.execute(text(
            "DELETE FROM app_tiles WHERE id = :t AND (user_id = :u OR (user_id IS NULL AND :admin))"),
            {"t": tile_id, "u": user.id, "admin": user.has("admin")})).rowcount
    if not gone:
        raise HTTPException(404, "Diese Kachel gibt es nicht.")
    return redirect("/anwendungen", ok="Kachel entfernt.")
