"""Nachrichten: Übersicht, Ansicht, Schreiben aus Vorlagen, Bilder, Benachrichtigung."""

import logging
from datetime import date, datetime, time

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import text

from app import audience, news, productindex, richtext, teams, virus
from app.auth.deps import Forbidden, csrf_protect, current_session, require
from app.auth.service import Session, User
from app.notify import add_notification, muted
from app.storage import UploadError
from app.web.common import OptInt, redirect, render
from app.web.org_pages import logo_type as image_type

COMMENTS_PER_HOUR = 30  # je Person, über alle Nachrichten

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.news")
PAGE = "/nachrichten"
READER = Depends(require("leser"))
EDITOR = Depends(require("news.write"))
VIEWS = (("", "Alle"), ("neu", "Neu"), ("wichtig", "Wichtig"), ("offen", "Bestätigung offen"))
PUBLISH_TIME = time(7, 0)  # ohne Uhrzeit erscheint eine geplante Nachricht um 07:00 Uhr
EDITOR_VIEWS = (("zielgruppen", "Alle Zielgruppen"), ("geplant", "Geplant"), ("vorlagen", "Vorlagen"))


def _may_edit(item, user: User) -> bool:
    return user.can("news.write")


@router.get(PAGE)
async def news_page(request: Request, ansicht: str = "", user: User = READER,
                    session: Session = Depends(current_session)):
    can_write = user.can("news.write")
    view = ansicht if ansicht in dict(VIEWS) or (can_write and ansicht in dict(EDITOR_VIEWS)) else ""
    async with request.app.state.engine.connect() as conn:
        current = await news.list_news(conn, user.id, everything=view == "zielgruppen")
        items = await news.list_news(conn, user.id, planned=True) if view == "geplant" else current
        templates = await news.templates(conn) if view == "vorlagen" else []
        planned = await news.planned_count(conn) if can_write else 0
    counts = {"neu": sum(not n["seen"] for n in current),
              "offen": sum(n["must_confirm"] and not n["confirmed_at"] for n in current), "geplant": planned}
    if view == "neu":
        items = [n for n in items if not n["seen"]]
    elif view == "wichtig":
        items = [n for n in items if n["important"]]
    elif view == "offen":
        items = [n for n in items if n["must_confirm"] and not n["confirmed_at"]]
    return render(request, "news.html", {
        "items": items, "templates": templates, "view": view, "counts": counts, "can_write": can_write,
        "views": VIEWS + (EDITOR_VIEWS if can_write else ()), "is_admin": user.has("admin"),
        "feedback_on": request.app.state.settings.news_feedback,
    }, session=session, active="news", fresh=True)


@router.post(PAGE + "/gelesen", dependencies=[Depends(csrf_protect)])
async def all_seen(request: Request, user: User = READER):
    async with request.app.state.engine.begin() as conn:
        await news.mark_seen(conn, user.id)
    return redirect(PAGE)


@router.get(PAGE + "/{news_id:int}")
async def news_view(request: Request, news_id: int, user: User = READER, session: Session = Depends(current_session)):
    async with request.app.state.engine.begin() as conn:
        item = await news.get_news(conn, news_id, user.id, everything=user.can("news.write"))
        if item is None or item["is_template"]:
            raise HTTPException(404, "Diese Nachricht gibt es nicht.")
        images = await news.image_ids(conn, news_id)
        await news.mark_seen(conn, user.id, news_id)
        unread = (await conn.execute(text(f"SELECT {news.UNREAD_SQL} FROM users u WHERE u.id = :u"),
                                     {"u": user.id})).scalar_one()
        feedback = _feedback(request, item)
        fans = await news.likes(conn, news_id) if feedback else []
        comments = await news.comments(conn, news_id) if feedback else []
    html, _toc = richtext.render(item["body"])
    return render(request, "news_view.html", {
        "item": item, "html": html, "images": images, "news_unread": unread, "may_edit": _may_edit(item, user),
        "feedback": feedback, "fans": fans, "comments": comments}, session=session, active="news")


def _feedback(request: Request, item) -> bool:
    """„Gefällt mir“ und Kommentare: in der Verwaltung an und an dieser Nachricht nicht abgeschaltet."""
    return request.app.state.settings.news_feedback and not item["feedback_off"] and not item["is_template"]


async def _open_news(conn, request: Request, news_id: int, user: User) -> dict:
    """Die Nachricht, wenn die Person sie sehen darf und Reaktionen möglich sind; sonst 404."""
    item = await news.get_news(conn, news_id, user.id, everything=user.can("news.write"))
    if item is None or not _feedback(request, item):
        raise HTTPException(404, "Diese Nachricht gibt es nicht.")
    return item


@router.post(PAGE + "/{news_id:int}/gefaellt", dependencies=[Depends(csrf_protect)])
async def like_news(request: Request, news_id: int, user: User = READER):
    """„Gefällt mir“ setzen oder zurücknehmen."""
    async with request.app.state.engine.begin() as conn:
        await _open_news(conn, request, news_id, user)
        gone = (await conn.execute(text("DELETE FROM news_likes WHERE news_id = :n AND user_id = :u"),
                                   {"n": news_id, "u": user.id})).rowcount
        if not gone:
            await conn.execute(text("INSERT INTO news_likes (news_id, user_id) VALUES (:n, :u) ON CONFLICT DO NOTHING"),
                               {"n": news_id, "u": user.id})
    return redirect(f"{PAGE}/{news_id}#reaktionen")


@router.post(PAGE + "/{news_id:int}/kommentare", dependencies=[Depends(csrf_protect)])
async def comment_news(request: Request, news_id: int, body: str = Form(""), user: User = READER):
    body = body.replace("\r\n", "\n").strip()[:2000]
    async with request.app.state.engine.begin() as conn:
        item = await _open_news(conn, request, news_id, user)
        if not body:
            return redirect(f"{PAGE}/{news_id}#kommentare", error="Der Kommentar ist leer.")
        # jeder Kommentar benachrichtigt, wer die Nachricht schrieb: nicht beliebig viele in kurzer Zeit (B-75)
        if (await conn.execute(text("SELECT count(*) FROM news_comments WHERE user_id = :u "
                                    "AND created_at > now() - interval '1 hour'"), {"u": user.id})).scalar_one() >= COMMENTS_PER_HOUR:
            return redirect(f"{PAGE}/{news_id}#kommentare",
                            error="Das waren sehr viele Kommentare in kurzer Zeit. Bitte versuchen Sie es später noch einmal.")
        await conn.execute(text("INSERT INTO news_comments (news_id, user_id, body) VALUES (:n, :u, :b)"),
                           {"n": news_id, "u": user.id, "b": body})
        if item["author_id"] and item["author_id"] != user.id:  # wer die Nachricht schrieb, erfährt von Kommentaren
            await add_notification(conn, item["author_id"], "news_comment", f"Kommentar zu: {item['title']}",
                                   f"{user.display_name}: {body[:200]}", f"{PAGE}/{news_id}#kommentare",
                                   data={"titel": item["title"], "autor": user.display_name})
    return redirect(f"{PAGE}/{news_id}#kommentare")


@router.post(PAGE + "/kommentare/{comment_id:int}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_news_comment(request: Request, comment_id: int, user: User = READER):
    """Den eigenen Kommentar löschen; jeden, wer Nachrichten schreiben darf."""
    async with request.app.state.engine.begin() as conn:
        row = (await conn.execute(text("SELECT news_id, user_id FROM news_comments WHERE id = :c"),
                                  {"c": comment_id})).one_or_none()
        if row is None or await news.get_news(conn, row.news_id, user.id, everything=user.can("news.write")) is None:
            raise HTTPException(404, "Diesen Kommentar gibt es nicht.")
        if row.user_id != user.id and not user.can("news.write"):
            raise Forbidden("Kommentare löscht, wer sie geschrieben hat oder Nachrichten schreiben darf.")
        await conn.execute(text("DELETE FROM news_comments WHERE id = :c"), {"c": comment_id})
    return redirect(f"{PAGE}/{row.news_id}#kommentare")


@router.get(PAGE + "/bild/{image_id:int}")
async def news_image(request: Request, image_id: int, user: User = READER):
    async with request.app.state.engine.connect() as conn:
        row = (await conn.execute(text("SELECT news_id, media_type, data FROM news_images WHERE id = :i"),
                                  {"i": image_id})).one_or_none()
        if row is None or await news.get_news(conn, row.news_id, user.id, everything=user.can("news.write")) is None:
            raise HTTPException(404, "Dieses Bild gibt es nicht.")
    return Response(bytes(row.data), media_type=row.media_type,
                    headers={"Cache-Control": "private, max-age=86400", "Content-Security-Policy": "default-src 'none'"})


@router.post(PAGE + "/{news_id:int}/gelesen", dependencies=[Depends(csrf_protect)])
async def confirm_news(request: Request, news_id: int, user: User = READER):
    async with request.app.state.engine.begin() as conn:
        item = await news.get_news(conn, news_id, user.id)
        if item is None or not item["must_confirm"] or item["is_template"]:
            raise HTTPException(404, "Diese Nachricht gibt es nicht.")
        await conn.execute(text("INSERT INTO news_reads (news_id, user_id) VALUES (:n, :u) ON CONFLICT DO NOTHING"),
                           {"n": news_id, "u": user.id})
        await news.mark_seen(conn, user.id, news_id)
    return redirect(f"{PAGE}/{news_id}")


# --- Schreiben ----------------------------------------------------------------------------------------

async def _editable(conn, news_id: int, user: User, *, lock: bool = False) -> dict:
    """Die Nachricht zum Ändern. `lock` sperrt die Zeile bis zum Ende der Transaktion: Erscheint eine geplante
    Nachricht im selben Augenblick, wartet das Speichern und sieht danach, dass sie erschienen ist."""
    row = (await conn.execute(text("SELECT * FROM news WHERE id = :n" + (" FOR UPDATE" if lock else "")),
                              {"n": news_id})).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Diese Nachricht gibt es nicht.")
    if not _may_edit(row, user):
        raise Forbidden("Nachrichten ändert, wer Nachrichten schreiben darf.")
    return dict(row)


@router.get(PAGE + "/{news_id:int}/bearbeiten")
@router.get(PAGE + "/neu")
async def news_form(request: Request, news_id: int | None = None, vorlage: OptInt = None, user: User = EDITOR,
                    session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        item = await _editable(conn, news_id, user) if news_id is not None else None
        templates = await news.templates(conn)
        images = await news.image_ids(conn, news_id) if news_id is not None else []
        choices = await audience.choices(conn)
    source = item or next((dict(t) for t in templates if t["id"] == vorlage), None)
    return render(request, "news_edit.html", {
        "item": item, "source": source, "templates": templates, "chosen": vorlage, "images": images,
        "audiences": news.AUDIENCES, "departments": choices["abteilung"], "locations": choices["standort"],
        "max_images": news.IMAGES_PER_NEWS, "max_mb": news.IMAGE_MAX >> 20,
        "feedback_on": request.app.state.settings.news_feedback,
    }, session=session, active="news")


@router.post(PAGE + "/{news_id:int}/bearbeiten", dependencies=[Depends(csrf_protect)])
@router.post(PAGE + "/neu", dependencies=[Depends(csrf_protect)])
async def save_news(request: Request, news_id: int | None = None, title: str = Form(""), body: str = Form(""),
                    audience_kind: str = Form("alle"), department: str = Form(""), location: str = Form(""),
                    must_confirm: str = Form(""), important: str = Form(""), link_url: str = Form(""),
                    link_label: str = Form(""), expires_on: str = Form(""), notify: str = Form(""),
                    no_feedback: str = Form(""), planned: str = Form(""), publish_on: str = Form(""),
                    publish_time: str = Form(""), aktion: str = Form("speichern"),
                    images: list[UploadFile] = File(default=[]),
                    remove: list[int] = Form(default=[]), user: User = EDITOR):
    back = f"{PAGE}/{news_id}/bearbeiten" if news_id is not None else f"{PAGE}/neu"
    kind = audience_kind if audience_kind in dict(news.AUDIENCES) else "alle"
    value = {"abteilung": department, "standort": location}.get(kind, "").strip()[:120]
    link_url = link_url.strip()[:500]
    as_template = aktion == "vorlage"
    uploads = []
    try:
        expires = date.fromisoformat(expires_on) if expires_on else None
    except ValueError:
        return redirect(back, error="Das Ablaufdatum ist kein gültiges Datum.")
    # Zeitpunkt des Erscheinens: nur aus dem Formular der Oberfläche (Feld „planned“); liegt er nicht in der Zukunft,
    # erscheint die Nachricht sofort
    publish_at = None
    if planned == "1" and publish_on.strip() and not as_template:
        try:
            clock = time.fromisoformat(publish_time.strip()) if publish_time.strip() else PUBLISH_TIME
            publish_at = datetime.combine(date.fromisoformat(publish_on.strip()), clock).astimezone()
        except ValueError:
            return redirect(back, error="Der Zeitpunkt des Erscheinens ist kein gültiges Datum.")
        if publish_at <= datetime.now().astimezone():
            publish_at = None
        elif expires is not None and expires < publish_at.date():
            return redirect(back, error="„Anzeigen bis“ liegt vor dem Erscheinen.")
    problem = ""
    if not title.strip():
        problem = "Bitte einen Titel angeben."
    elif kind != "alle" and not value and not as_template:
        problem = "Bitte die Abteilung oder den Standort wählen."
    elif link_url and not (link_url.startswith(("https://", "http://", "/")) and not link_url.startswith("//")):
        problem = "Der Verweis muss mit https:// oder / beginnen."
    for upload in images if not problem else []:
        data = await upload.read(news.IMAGE_MAX + 1)
        if not data:
            continue
        media_type = image_type(data)
        if media_type is None or len(data) > news.IMAGE_MAX:
            problem = (f"„{upload.filename}“: Bilder müssen PNG, JPEG, GIF oder WebP sein und höchstens "
                       f"{news.IMAGE_MAX >> 20} MB groß.")
            break
        try:
            await virus.guard(request.app, filename=upload.filename or "Bild", user_id=user.id, data=data)
        except UploadError as exc:
            problem = str(exc)
            break
        uploads.append((media_type, data))
    if problem:
        return redirect(back, error=problem)
    values = {"t": title.strip()[:200], "b": body.replace("\r\n", "\n").strip()[:8000], "a": kind, "v": value,
              "c": must_confirm == "on", "i": important == "on", "lu": link_url, "ll": link_label.strip()[:60],
              "x": expires, "nf": no_feedback == "on"}
    insert = ("INSERT INTO news (title, body, audience, audience_value, must_confirm, important, link_url, link_label, "
              "expires_on, feedback_off, author_id, is_template, publish_at) "
              "VALUES (:t, :b, :a, :v, :c, :i, :lu, :ll, :x, :nf, :u, :tpl, :pa) RETURNING id")
    async with request.app.state.engine.begin() as conn:
        if as_template:  # der Stand des Formulars wird als neue Vorlage abgelegt; die Nachricht selbst bleibt, wie sie ist
            template_id = (await conn.execute(text(insert), {**values, "x": None, "u": user.id, "tpl": True,
                                                             "pa": None})).scalar_one()
            return redirect(f"{PAGE}?ansicht=vorlagen", ok="Als Vorlage gespeichert.", new_id=template_id)
        template = False
        later = notify == "on"  # beim Erscheinen benachrichtigen
        if news_id is None:
            news_id = (await conn.execute(text(insert), {**values, "u": user.id, "tpl": False, "pa": publish_at})).scalar_one()
            await conn.execute(text("INSERT INTO news_seen (news_id, user_id) VALUES (:n, :u)"), {"n": news_id, "u": user.id})
        else:
            before = await _editable(conn, news_id, user, lock=True)
            template = before["is_template"]
            if not request.app.state.settings.news_feedback:
                values["nf"] = before["feedback_off"]  # das Kästchen fehlt im Formular: Der Wert bleibt

            await conn.execute(text(
                "UPDATE news SET title = :t, body = :b, audience = :a, audience_value = :v, must_confirm = :c, "
                "important = :i, link_url = :lu, link_label = :ll, expires_on = :x, feedback_off = :nf "
                "WHERE id = :n"), {**values, "n": news_id})
            if before["publish_at"] is None or template:
                publish_at = None  # was erschienen ist, bleibt es
            elif planned != "1":
                publish_at = before["publish_at"]  # Schnittstelle: Der Zeitpunkt bleibt, wie er ist
                later = later or before["notify_on_publish"]
            else:  # geplante Nachricht: neuer Zeitpunkt, oder sie erscheint jetzt (dann gilt das Datum von jetzt)
                await conn.execute(text("UPDATE news SET publish_at = :pa, created_at = CASE WHEN CAST(:pa AS timestamptz) "
                                        "IS NULL THEN now() ELSE created_at END WHERE id = :n"),
                                   {"pa": publish_at, "n": news_id})
        if publish_at is not None or not template:
            # benachrichtigt wird beim Erscheinen; ist die Nachricht da, ist nichts mehr vorgemerkt
            await conn.execute(text("UPDATE news SET notify_on_publish = :f WHERE id = :n"),
                               {"f": publish_at is not None and later, "n": news_id})
        if remove:
            await conn.execute(text("DELETE FROM news_images WHERE news_id = :n AND id = ANY(:ids)"),
                               {"n": news_id, "ids": remove})
        room = news.IMAGES_PER_NEWS - len(await news.image_ids(conn, news_id))
        skipped = max(0, len(uploads) - room)
        for media_type, data in uploads[:max(0, room)]:
            await conn.execute(text("INSERT INTO news_images (news_id, media_type, data) VALUES (:n, :m, :d)"),
                               {"n": news_id, "m": media_type, "d": data})
        sent = posted = 0
        if notify == "on" and not template and publish_at is None and not muted():
            sent, posted = await news.announce(conn, {
                "id": news_id, "title": values["t"], "body": values["b"], "audience": kind, "audience_value": value,
                "important": values["i"]}, user.id, user.display_name)
    if posted:
        teams.kick(request.app)
    productindex.kick(request.app)  # Suche und KI kennen die Nachricht gleich
    log.info("Nachricht gespeichert", extra={"by": user.id, "news_id": news_id, "bilder": len(uploads),
                                             "benachrichtigt": sent})
    if template:
        return redirect(f"{PAGE}?ansicht=vorlagen", ok="Vorlage gespeichert.")
    if publish_at is not None:
        note = " Die Zielgruppe wird dann benachrichtigt." if later else ""
        if skipped:
            note += f" {skipped} {'Bild' if skipped == 1 else 'Bilder'} nicht übernommen: höchstens {news.IMAGES_PER_NEWS} je Nachricht."
        return redirect(f"{PAGE}/{news_id}", ok=f"Nachricht geplant: Sie erscheint am {publish_at:%d.%m.%Y} um {publish_at:%H:%M} Uhr." + note)
    note = "" if notify != "on" else " Niemand benachrichtigt: Mitteilungen sind abgeschaltet." if muted() else \
        f" {sent} {'Person' if sent == 1 else 'Personen'} benachrichtigt."
    if skipped:
        note += f" {skipped} {'Bild' if skipped == 1 else 'Bilder'} nicht übernommen: höchstens {news.IMAGES_PER_NEWS} je Nachricht."
    return redirect(f"{PAGE}/{news_id}", ok="Nachricht gespeichert." + note)


@router.post(PAGE + "/{news_id:int}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_news(request: Request, news_id: int, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        item = await _editable(conn, news_id, user)
        await conn.execute(text("DELETE FROM news WHERE id = :n"), {"n": news_id})
    productindex.kick(request.app)
    log.info("Nachricht gelöscht", extra={"by": user.id, "news_id": news_id})
    return redirect(f"{PAGE}?ansicht=vorlagen" if item["is_template"] else PAGE,
                    ok="Vorlage gelöscht." if item["is_template"] else "Nachricht gelöscht.")
