"""Startseite des Intranets und Anwendungs-Kacheln."""

import json
import logging
from datetime import date, datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import text

from app import audience, forms, intranet, it, news, notify, phones, photos, reviews, spaces
from app.admin_settings import START_AREA, reload_settings, save_area
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.web.board_pages import frames as board_frames
from app.web.common import OptInt, redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.intranet")
READER = Depends(require("leser"))
ADMIN = Depends(require("admin"))
APPS = Depends(require("apps.edit"))
TILE_PROBLEM = "Bitte einen Namen und eine Adresse mit https:// angeben."
GROUP_PROBLEM = "Bitte einen Namen angeben."


@router.get("/")
async def start_page(request: Request, bearbeiten: str = "", user: User = READER,
                     session: Session = Depends(current_session)):
    settings = request.app.state.settings
    can_edit = user.has("admin")  # die Anordnung gilt für alle
    today = date.today()
    async with request.app.state.engine.connect() as conn:
        profile = await intranet.profile_of(conn, user.id)
        items = await news.list_news(conn, user.id, limit=60)
        tiles = await intranet.list_tiles(conn, profile)
        status = await it.current(conn)
        # „Neu im Team“ verweist auf die Nachricht zum Eintritt, wenn es eine gibt, die der Leser sehen darf
        welcome = items if user.sees("nachrichten") else []
        colleagues = [{**c, "news_id": intranet.welcome_news(c["name"], welcome),
                       "ini": phones.initials(c["name"], "person"),
                       "photo": photos.url("/telefonliste", c["photo_id"], c["photo_v"])}
                      for c in await intranet.new_colleagues(conn)]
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
        poll = await forms.quick_for(conn, user.id) if user.sees("formulare") else None
        if poll is None and not (can_edit and bearbeiten == "1"):
            # ohne laufende Umfrage zeigt das Feld nichts (wie „Neu im Team“ ohne Neuzugänge)
            layout = {zone: [key for key in keys if key != "umfrage"] for zone, keys in layout.items()}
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
    board_on = user.sees("brett") and ("brett" in placed or can_edit)  # beim Anordnen liegt das Feld bereit
    response = render(request, "start.html", {
        "board_on": board_on,
        "greeting": intranet.greeting(user.display_name, datetime.now().astimezone()),
        "today": intranet.long_date(today), "profile": profile, "news": shown, "news_more": len(items) - len(shown),
        "tiles": tiles, "status": status, "colleagues": colleagues, "photos_on": settings.directory_photos, "due": due[:3], "due_count": len(due),
        "recent_pages": recent_pages, "open_forms": open_forms[:3], "open_forms_count": len(open_forms),
        "favorites": phones.sort_rows(favorites, "durchwahl", False)[:6],
        "can_write": user.can("news.write"), "feedback_on": settings.news_feedback, "is_admin": user.has("admin"), "layout": layout, "tasks": tasks,
        "poll": poll, "poll_minimum": forms.ANONYMOUS_MIN,
        "notes": notes, "can_search": user.sees("suche"), "can_it": user.can("it.view"), "can_report": settings.it_reports, "can_apps": user.can("apps.edit"),
        "can_edit": can_edit, "editing": can_edit and bearbeiten == "1", "stored_layout": stored,
        "counts": {zone: len(keys) for zone, keys in layout.items()},
        "spare": [key for key in visible if key not in placed] if can_edit else [],
        "widgets": {key: {"label": intranet.WIDGETS[key][0], "kind": intranet.WIDGETS[key][1]} for key in visible},
    }, session=session, active="start", fresh=True)
    # das Feld „Schwarzes Brett“ spielt die Seiten ab, auch eingebettete Webseiten
    return board_frames(request, response) if board_on else response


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
# Kacheln gelten für alle oder für eine Abteilung; pflegen darf sie, wer das Recht „Anwendungen bearbeiten“ hat.
# Eine Gruppe fasst mehrere Verlinkungen zusammen: ein Eintrag ohne Adresse, immer ganz oben.

def _tile_values(name: str, hint: str, url: str, department: str, is_group: bool = False) -> dict | None:
    url = "" if is_group else url.strip()[:500]
    if not name.strip() or not (is_group or url.startswith(("https://", "http://"))):
        return None
    return {"n": name.strip()[:60], "h": hint.strip()[:80], "url": url, "d": " ".join(department.split())[:120]}


async def _tile_group(conn, group: str) -> int | None:
    """Die gewählte Gruppe einer Kachel: None für „ohne Gruppe“, 0, wenn es die Gruppe nicht gibt."""
    if not group.strip():
        return None
    if not group.strip().isdecimal():
        return 0
    found = (await conn.execute(text("SELECT id FROM app_tiles WHERE id = :g AND is_group"),
                                {"g": int(group)})).scalar_one_or_none()
    return found or 0


@router.get("/anwendungen")
async def tiles_page(request: Request, kachel: OptInt = None, gruppe: OptInt = None, user: User = APPS,
                     session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        tiles = await intranet.all_tiles(conn)
        choices = await _audience_choices(conn)
    editing = intranet.find_tile(tiles, kachel)
    return render(request, "tiles.html", {
        "tiles": tiles, "editing": editing, "groups": [t for t in tiles if t["is_group"]],
        "into": editing["group_id"] if editing else gruppe,  # die im Formular vorgewählte Gruppe
        "departments": choices["departments"]}, session=session, active="start")


@router.post("/anwendungen", dependencies=[Depends(csrf_protect)])
async def add_tile(request: Request, name: str = Form(""), hint: str = Form(""), url: str = Form(""),
                   department: str = Form(""), kind: str = Form(""), group: str = Form(""), user: User = APPS):
    is_group = kind == "gruppe"
    values = _tile_values(name, hint, url, department, is_group)
    if values is None:
        return redirect("/anwendungen", error=GROUP_PROBLEM if is_group else TILE_PROBLEM)
    async with request.app.state.engine.begin() as conn:
        group_id = None if is_group else await _tile_group(conn, group)
        if group_id == 0:
            return redirect("/anwendungen", error="Diese Gruppe gibt es nicht.")
        tile_id = (await conn.execute(text(
            "INSERT INTO app_tiles (name, hint, url, department, is_group, group_id, position) "
            "VALUES (:n, :h, :url, :d, :is_group, :g, (SELECT coalesce(max(position), 0) + 1 FROM app_tiles)) "
            "RETURNING id"), {**values, "is_group": is_group, "g": group_id})).scalar_one()
    log.info("Gruppe hinzugefügt" if is_group else "Kachel hinzugefügt", extra={"by": user.id, "tile_id": tile_id})
    return redirect("/anwendungen", ok="Gruppe hinzugefügt." if is_group else "Kachel hinzugefügt.")


@router.post("/anwendungen/{tile_id}", dependencies=[Depends(csrf_protect)])
async def save_tile(request: Request, tile_id: int, name: str = Form(""), hint: str = Form(""), url: str = Form(""),
                    department: str = Form(""), group: str = Form(""), user: User = APPS):
    back = f"/anwendungen?kachel={tile_id}"
    async with request.app.state.engine.begin() as conn:
        row = (await conn.execute(text("SELECT is_group, group_id FROM app_tiles WHERE id = :t FOR UPDATE"),
                                  {"t": tile_id})).first()
        if row is None:
            raise HTTPException(404, "Diese Kachel gibt es nicht.")
        values = _tile_values(name, hint, url, department, row.is_group)
        if values is None:
            return redirect(back, error=GROUP_PROBLEM if row.is_group else TILE_PROBLEM)
        group_id = None if row.is_group else await _tile_group(conn, group)
        if group_id == 0:
            return redirect(back, error="Diese Gruppe gibt es nicht.")
        await conn.execute(text(
            "UPDATE app_tiles SET name = :n, hint = :h, url = :url, department = :d, group_id = :g WHERE id = :t"),
            {**values, "g": group_id, "t": tile_id})
        if group_id != row.group_id:  # in eine andere Gruppe oder heraus: dort ans Ende
            await conn.execute(text(
                "UPDATE app_tiles SET position = (SELECT coalesce(max(position), 0) + 1 FROM app_tiles) WHERE id = :t"),
                {"t": tile_id})
    log.info("Gruppe geändert" if row.is_group else "Kachel geändert", extra={"by": user.id, "tile_id": tile_id})
    return redirect("/anwendungen", ok="Gruppe gespeichert." if row.is_group else "Kachel gespeichert.")


@router.post("/anwendungen/{tile_id}/verschieben", dependencies=[Depends(csrf_protect)])
async def move_tile(request: Request, tile_id: int, richtung: str = Form(""), user: User = APPS):
    async with request.app.state.engine.begin() as conn:
        if not await intranet.move_tile(conn, tile_id, -1 if richtung == "hoch" else 1):
            raise HTTPException(404, "Diese Kachel gibt es nicht.")
    return redirect("/anwendungen")


@router.post("/anwendungen/{tile_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_tile(request: Request, tile_id: int, user: User = APPS):
    async with request.app.state.engine.begin() as conn:
        gone = await intranet.remove_tile(conn, tile_id)
    if gone is None:
        raise HTTPException(404, "Diese Kachel gibt es nicht.")
    log.info("Gruppe entfernt" if gone == "gruppe" else "Kachel entfernt", extra={"by": user.id, "tile_id": tile_id})
    return redirect("/anwendungen", ok="Gruppe entfernt." if gone == "gruppe" else "Kachel entfernt.")
