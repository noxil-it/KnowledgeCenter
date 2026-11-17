"""Startseite des Intranets und Anwendungs-Kacheln."""

import json
import logging
from datetime import date, datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import text

from app import audience, forms, intranet, it, news, notify, phones, reviews, spaces
from app.admin_settings import START_AREA, reload_settings, save_area
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.web.common import redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.intranet")
READER = Depends(require("leser"))
ADMIN = Depends(require("admin"))


@router.get("/")
async def start_page(request: Request, bearbeiten: str = "", user: User = READER,
                     session: Session = Depends(current_session)):
    settings = request.app.state.settings
    can_edit = user.has("admin")  # die Anordnung gilt für alle
    today = date.today()
    async with request.app.state.engine.connect() as conn:
        profile = await intranet.profile_of(conn, user.id)
        items = await news.list_news(conn, user.id, limit=60)
        tiles = await intranet.list_tiles(conn, user.id, profile)
        status = await it.current(conn)
        colleagues = await intranet.new_colleagues(conn)
        due = [r for r in await reviews.list_reviews(conn, user=user, only_mine=True)
               if reviews.status_of(r["next_due"], today, settings.review_notice_days) != "planned"]
        open_forms = await forms.open_for(conn, user.id)
        recent_pages = await spaces.recent_for(conn, user)
        favorites = [r for r in await phones.list_rows(conn, settings, user.id) if r["fav"]]
        # Felder geschlossener Module entfallen; Überprüfungen sieht nur, wer damit zu tun hat (wie der Reiter)
        reviewing = session.has_reviews or user.can("docs.responsible")
        visible = [key for key in intranet.WIDGETS if user.sees(intranet.WIDGET_MODULES.get(key, ""))
                   and (key != "ueberpruefungen" or reviewing)]
        stored = intranet.clean_layout(settings.start_layout)
        layout = {zone: [key for key in keys if key in visible] for zone, keys in stored.items()}
        if not colleagues and not (can_edit and bearbeiten == "1"):
            # ohne Neuzugänge zeigt das Feld nichts: es zählt nicht für das Raster (bleibt aber in der Anordnung)
            layout = {zone: [key for key in keys if key != "neu_im_team"] for zone, keys in layout.items()}
        placed = {key for keys in layout.values() for key in keys}
        # wer bearbeiten darf, bekommt auch die nicht platzierten Felder (zum Hinzufügen)
        tasks = await intranet.my_tasks(conn, user.id) if "aufgaben" in placed or can_edit else []
        notes = [n for n in await notify.list_notifications(conn, user.id, 20) if n["read_at"] is None][:3] \
            if "mitteilungen" in placed or can_edit else []
    # oben, was nicht untergehen darf: Wichtiges, offene Bestätigungen und Neues; dann das Neueste
    urgent = [n for n in items if n["important"] or not n["seen"] or (n["must_confirm"] and not n["confirmed_at"])]
    shown = (urgent + [n for n in items if n not in urgent])[:5]
    return render(request, "start.html", {
        "greeting": intranet.greeting(user.display_name, datetime.now().astimezone()),
        "today": intranet.long_date(today), "profile": profile, "news": shown, "news_more": len(items) - len(shown),
        "tiles": tiles, "status": status, "colleagues": colleagues, "due": due[:3], "due_count": len(due),
        "recent_pages": recent_pages, "open_forms": open_forms[:3], "open_forms_count": len(open_forms),
        "favorites": phones.sort_rows(favorites, "durchwahl", False)[:6],
        "can_write": user.can("news.write"), "is_admin": user.has("admin"), "layout": layout, "tasks": tasks,
        "notes": notes, "can_search": user.sees("suche"), "can_it": user.can("it.view"),
        "can_edit": can_edit, "editing": can_edit and bearbeiten == "1", "stored_layout": stored,
        "counts": {zone: len(keys) for zone, keys in layout.items()},
        "spare": [key for key in visible if key not in placed] if can_edit else [],
        "widgets": {key: {"label": intranet.WIDGETS[key][0], "kind": intranet.WIDGETS[key][1]} for key in visible},
    }, session=session, active="start")


async def _save_layout(request: Request, user: User, value: str) -> None:
    async with request.app.state.engine.begin() as conn:
        result = await save_area(conn, START_AREA, {"start_layout": value}, request.app.state.settings,
                                 request.app.state.box, user.id)
    if result.changed:
        await reload_settings(request.app)
        log.info("Startseite angeordnet", extra={"by": user.id})


@router.post("/start/anordnung", dependencies=[Depends(csrf_protect)])
async def save_start(request: Request, layout: str = Form(""), user: User = ADMIN):
    """Anordnung aus dem Bearbeiten-Modus; gilt für alle."""
    try:
        if not isinstance(json.loads(layout), dict):
            raise ValueError
    except ValueError:
        return redirect("/", error="Die Anordnung war nicht lesbar und wurde nicht gespeichert.")
    cleaned = intranet.clean_layout(layout)
    await _save_layout(request, user, "" if cleaned == intranet.DEFAULT_LAYOUT else json.dumps(cleaned))
    return redirect("/", ok="Startseite gespeichert.")


@router.post("/start/anordnung/zuruecksetzen", dependencies=[Depends(csrf_protect)])
async def reset_start(request: Request, user: User = ADMIN):
    await _save_layout(request, user, "")
    return redirect("/", ok="Die Startseite entspricht wieder der Vorgabe.")


async def _audience_choices(conn) -> dict:
    found = await audience.choices(conn)
    return {"departments": found["abteilung"], "locations": found["standort"]}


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
