"""Telefonliste: Liste mit Suche und Details, Einträge von Hand, Favoriten, Einstellungen in der Verwaltung."""

import logging
import re
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import text

from app import i18n, org, phones, photos, presence, syncjobs, topics
from app.admin_settings import PHONE_AREA, SettingsError, page_state, read_form, reload_settings, save_area
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.web import topic_pages
from app.web.common import OptInt, redirect, render, user_language

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.phones")
PAGE = "/telefonliste"
ADMIN_PAGE = "/verwaltung/telefonliste"
READER = Depends(require("leser"))
EDITOR = Depends(require("phones.edit"))
EXPORT = Depends(require("phones.export"))
ADMIN = Depends(require("admin"))
SOURCE_FILTERS = (("", "Alle"), ("m365", "Microsoft 365"), ("ldap", "Active Directory"), ("hand", "Von Hand"))
SORT_LABELS = (("durchwahl", "Durchwahl"), ("name", "Name"), ("abteilung", "Abteilung"))


@router.get(PAGE + "/bild/{photo_id}")
async def photo(request: Request, photo_id: int, user: User = READER):
    """Profilbild aus dem Verzeichnis (app/photos.py)."""
    async with request.app.state.engine.connect() as conn:
        return await photos.response(conn, photo_id)


@router.get(PAGE)
async def phone_page(request: Request, q: str = "", quelle: str = "", sortierung: str = "", eintrag: OptInt = None,
                     user: User = READER, session: Session = Depends(current_session)):
    settings = request.app.state.settings
    order = sortierung if sortierung in phones.SORTS else settings.phone_sort
    async with request.app.state.engine.connect() as conn:
        topics_on = user.sees(topics.MODULE)
        rows = await phones.list_rows(conn, settings, user.id, with_topics=topics_on)
        state = await phones.sync_state(conn)
        stamp = await phones.stamp(conn)
        own_email = (await conn.execute(text("SELECT CASE WHEN email_self THEN NULL ELSE lower(email) END FROM users WHERE id = :u"),
                                        {"u": user.id})).scalar_one_or_none()
        by_email, by_name = await org.person_places(conn) if user.sees("organigramm") else ({}, {})
        allowed = await topics.editable(conn, user) if topics_on else frozenset()
    used = {r["source"] for r in rows}
    total = len(rows)
    columns = phones.visible_columns(settings, rows)
    keys = [c["key"] for c in columns]
    has_landline = any(r["landline"] for r in rows)
    if quelle in phones.SOURCE_LABELS:
        rows = [r for r in rows if r["source"] == quelle]
    rows = phones.sort_rows(rows, order, settings.phone_group_sites)
    for r in rows:
        r.pop("created_at")
        # „Im Organigramm“ führt gleich zur Stelle der Person in ihrer Abteilung; wer dort nicht steht, hat keinen Verweis
        place = by_email.get(r["email"].lower()) if r["email"] else None
        if place is None:
            place = by_name.get(r["name"].lower())
        r["org"] = "" if place is None else "/organigramm?" + urlencode(place or {"ansicht": "personen", "q": r["name"]})
        # Tätigkeitsfelder pflegen: die Person selbst, ihre Führungskräfte, Administratoren
        r["topics_edit"] = (topic_pages.edit_url(r["email"], f"{PAGE}?eintrag={r['id']}")
                            if r["kind"] == "person" and topics.may_edit(allowed, r["email"]) else "")
        # mit sich selbst chattet niemand
        if own_email and r["email"].lower() == own_email:
            r["teams"] = ""
    # beim Suchen ist der erste Treffer gewählt, sonst der eigene Eintrag
    words = [w for w in (phones.digits(w) if re.fullmatch(r"[\d+()/-]+", w) else w for w in q.lower().split()) if w]
    selected = (next((r for r in rows if r["id"] == eintrag), None)
                or next((r for r in rows if words and all(w in r["text"] for w in words)), None)
                or next((r for r in rows if own_email and r["email"].lower() == own_email), None)
                or (rows[0] if rows else None))
    n = max(1, min(6, settings.phone_ext_digits))
    return render(request, "phones.html", {
        "rows": rows, "total": total, "selected": selected, "q": q.strip(), "quelle": quelle, "order": order,
        "columns": columns, "column_keys": keys, "print_landline": "festnetz" not in keys and has_landline,
        "print_before": next((k for k in ("mobil", "quelle") if k in keys), ""),
        "filters": [f for f in SOURCE_FILTERS if not f[0] or f[0] in used], "sorts": SORT_LABELS,
        "live": {"stamp": stamp, "running": syncjobs.running(request.app, phones.JOB),
                 "presence": presence.ready(settings)},
        "synced_at": state["at"], "sync_error": state["error"], "sync_tried_at": state["tried_at"], "group_sites": settings.phone_group_sites, "may_print": settings.phone_print and user.can("phones.export"),
        "can_edit": user.can("phones.edit"), "may_export": user.can("phones.export"), "can_sync": user.has("admin") and (settings.phone_m365 or settings.phone_ldap),
        "is_admin": user.has("admin"),
        "sort_hint": {"durchwahl": ("Feld ipPhone, sonst " if settings.phone_ext_source == "ipphone" else "")
                      + f"letzte {n} Ziffer{'n' if n != 1 else ''} der Festnetznummer · ohne Festnetz am Ende"}.get(order, ""),
    }, session=session, active="phones")


@router.post(PAGE + "/abgleich", dependencies=[Depends(csrf_protect)])
async def sync_now(request: Request, user: User = ADMIN):
    """Sofort abgleichen; läuft gerade ein Abgleich, dessen Ende abwarten statt einen zweiten zu starten."""
    done = await syncjobs.run(request.app, phones.JOB)
    if done.status != "ok":
        return redirect(PAGE, error=done.error)
    return redirect(PAGE, ok=f"Abgeglichen: {done.counts['eintraege']} Einträge, {done.counts['entfernt']} entfernt.")


@router.get(PAGE + "/stand")
async def phone_stamp(request: Request, user: User = READER):
    """Für die offene Liste: hat sich etwas geändert, läuft gerade ein Abgleich?"""
    async with request.app.state.engine.connect() as conn:
        stamp = await phones.stamp(conn)
    return JSONResponse({"stamp": stamp, "running": syncjobs.running(request.app, phones.JOB)},
                        headers={"Cache-Control": "no-store"})


@router.get(PAGE + "/status")
async def phone_presence(request: Request, user: User = READER):
    """Für die offene Liste: Status aus Teams je Eintrag (app/presence.py); leer, wenn abgeschaltet."""
    lang = user_language(request, user)
    found = await presence.of_entries(request.app)
    return JSONResponse({"status": {key: {"s": item["s"], "t": i18n.t(item["t"], lang)} for key, item in found.items()}},
                        headers={"Cache-Control": "no-store"})


def _kick_sync(request: Request) -> None:
    """Nach einer Änderung von Hand den Abgleich im Hintergrund anstoßen (wenn eine Quelle gewählt ist); der
    Eintrag selbst steht schon in der Liste, auf den Abgleich wartet niemand."""
    settings = request.app.state.settings
    if settings.phone_m365 or settings.phone_ldap:
        syncjobs.kick(request.app, phones.JOB)


@router.post(PAGE + "/favorit/{entry_id}", dependencies=[Depends(csrf_protect)])
async def toggle_favorite(request: Request, entry_id: int, user: User = READER):
    async with request.app.state.engine.begin() as conn:
        gone = (await conn.execute(text("DELETE FROM phone_favorites WHERE user_id = :u AND entry_id = :e"),
                                   {"u": user.id, "e": entry_id})).rowcount
        if not gone and (await conn.execute(text("SELECT 1 FROM phone_entries WHERE id = :e"),
                                            {"e": entry_id})).scalar_one_or_none():
            await conn.execute(text("INSERT INTO phone_favorites (user_id, entry_id) VALUES (:u, :e)"),
                               {"u": user.id, "e": entry_id})
    return redirect(f"{PAGE}?eintrag={entry_id}")


@router.get(PAGE + "/{entry_id}/vcard")
async def entry_vcard(request: Request, entry_id: int, user: User = EXPORT):
    async with request.app.state.engine.connect() as conn:
        rows = await phones.list_rows(conn, request.app.state.settings, user.id)
    row = next((r for r in rows if r["id"] == entry_id), None)
    if row is None:
        raise HTTPException(404, "Diesen Eintrag gibt es nicht.")
    name = quote(row["full_name"].replace("/", "-") + ".vcf")
    return Response(phones.vcard(row), media_type="text/vcard; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}"})


# --- Einträge von Hand --------------------------------------------------------------------------------

async def _choices(conn) -> dict:
    """Vorschläge für Firma, Abteilung und Standort: was in der Liste und im Organigramm schon vorkommt."""
    companies = (await conn.execute(text(
        "SELECT DISTINCT company FROM phone_entries WHERE company <> '' "
        "UNION SELECT name FROM org_companies ORDER BY 1"))).scalars().all()
    departments = (await conn.execute(text(
        "SELECT DISTINCT department FROM phone_entries WHERE department <> '' "
        "UNION SELECT name FROM org_units WHERE NOT hidden ORDER BY 1"))).scalars().all()
    locations = (await conn.execute(text(
        "SELECT DISTINCT location FROM phone_entries WHERE location <> '' ORDER BY 1"))).scalars().all()
    return {"companies": companies, "departments": departments, "locations": locations}


@router.get(PAGE + "/eintrag")
@router.get(PAGE + "/eintrag/{entry_id}")
async def entry_form(request: Request, entry_id: int | None = None, user: User = EDITOR,
                     session: Session = Depends(current_session)):
    settings = request.app.state.settings
    async with request.app.state.engine.connect() as conn:
        entry = None
        if entry_id is not None:
            entry = (await conn.execute(text("SELECT * FROM phone_entries WHERE id = :e AND source = 'hand'"),
                                        {"e": entry_id})).mappings().one_or_none()
            if entry is None:
                raise HTTPException(404, "Diesen Eintrag gibt es nicht oder er kommt aus dem Verzeichnis.")
        hand = (await conn.execute(text(
            "SELECT id, kind, name, title, landline, extension FROM phone_entries WHERE source = 'hand' "
            "ORDER BY lower(name)"))).mappings().all()
        choices = await _choices(conn)
    return render(request, "phone_entry.html", {
        "entry": entry, "kinds": phones.KINDS, "digits": max(1, min(6, settings.phone_ext_digits)), **choices,
        "hand": [{**h, "ext": phones.extension_of(h["landline"], h["extension"], settings)} for h in hand],
    }, session=session, active="phones")


def _entry_values(kind: str, name: str, title: str, department: str, location: str, landline: str, mobile: str,
                  email: str, company: str = "", speed_dial: str = "", fax: str = "", honorific: str = "") -> dict:
    kind = kind if kind in dict(phones.KINDS) else "person"
    values = {"k": kind, "n": " ".join(name.split())[:120],
              "h": " ".join(honorific.split())[:64] if kind == "person" else "",
              "t": title.strip()[:120], "d": department.strip()[:120], "l": location.strip()[:120],
              "c": company.strip()[:120], "q": " ".join(speed_dial.split())[:40], "x": fax.strip()[:40],
              "f": landline.strip()[:40], "m": mobile.strip()[:40], "e": email.strip()[:200]}
    if not values["n"]:
        raise ValueError("Bitte einen Namen oder eine Bezeichnung angeben.")
    if not (phones.digits(values["f"]) or phones.digits(values["m"]) or phones.digits(values["x"])):
        raise ValueError("Bitte eine Festnetz-, Mobil- oder Faxnummer angeben.")
    return values


@router.post(PAGE + "/eintrag", dependencies=[Depends(csrf_protect)])
@router.post(PAGE + "/eintrag/{entry_id}", dependencies=[Depends(csrf_protect)])
async def save_entry(request: Request, entry_id: int | None = None, kind: str = Form("person"), name: str = Form(""),
                     title: str = Form(""), department: str = Form(""), location: str = Form(""),
                     landline: str = Form(""), mobile: str = Form(""), email: str = Form(""),
                     company: str = Form(""), speed_dial: str = Form(""), fax: str = Form(""),
                     honorific: str = Form(""), user: User = EDITOR):
    back = f"{PAGE}/eintrag" + (f"/{entry_id}" if entry_id is not None else "")
    try:
        values = _entry_values(kind, name, title, department, location, landline, mobile, email, company, speed_dial,
                               fax, honorific)
    except ValueError as exc:
        return redirect(back, error=str(exc))
    async with request.app.state.engine.begin() as conn:
        if entry_id is None:
            entry_id = (await conn.execute(text(
                "INSERT INTO phone_entries (source, kind, name, honorific, title, department, location, company, landline, "
                "mobile, speed_dial, fax, email, updated_by) "
                "VALUES ('hand', :k, :n, :h, :t, :d, :l, :c, :f, :m, :q, :x, :e, :u) "
                "RETURNING id"),
                {**values, "u": user.id})).scalar_one()
        elif not (await conn.execute(text(
                "UPDATE phone_entries SET kind = :k, name = :n, honorific = :h, title = :t, department = :d, location = :l, company = :c, "
                "landline = :f, mobile = :m, speed_dial = :q, fax = :x, email = :e, updated_by = :u, updated_at = now() "
                "WHERE id = :id AND source = 'hand'"), {**values, "u": user.id, "id": entry_id})).rowcount:
            raise HTTPException(404, "Diesen Eintrag gibt es nicht oder er kommt aus dem Verzeichnis.")
    log.info("Telefonliste: Eintrag gespeichert", extra={"by": user.id, "entry_id": entry_id})
    _kick_sync(request)
    return redirect(f"{PAGE}?eintrag={entry_id}", ok="Eintrag gespeichert.")


@router.post(PAGE + "/eintrag/{entry_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_entry(request: Request, entry_id: int, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        gone = (await conn.execute(text("DELETE FROM phone_entries WHERE id = :e AND source = 'hand'"),
                                   {"e": entry_id})).rowcount
    if not gone:
        raise HTTPException(404, "Diesen Eintrag gibt es nicht oder er kommt aus dem Verzeichnis.")
    log.info("Telefonliste: Eintrag gelöscht", extra={"by": user.id, "entry_id": entry_id})
    _kick_sync(request)
    return redirect(PAGE, ok="Eintrag gelöscht.")


# --- Eigene Mobilnummer ausblenden (Mein Konto) -------------------------------------------------------

@router.post("/konto/mobilnummer", dependencies=[Depends(csrf_protect)])
async def hide_mobile(request: Request, hide: str = Form(""), session: Session = Depends(current_session)):
    if not request.app.state.settings.phone_hide_mobile:
        return redirect("/konto", error="Das Ausblenden ist in der Verwaltung abgeschaltet.")
    async with request.app.state.engine.begin() as conn:
        await conn.execute(text("UPDATE users SET hide_mobile = :h WHERE id = :u"),
                           {"h": hide == "on", "u": session.user.id})
    return redirect("/konto", ok="Mobilnummer ausgeblendet." if hide == "on" else "Mobilnummer wird wieder angezeigt.")


# --- Verwaltung ---------------------------------------------------------------------------------------

@router.get(ADMIN_PAGE)
async def admin_page(request: Request, user: User = ADMIN, session: Session = Depends(current_session)):
    settings = request.app.state.settings
    status = await presence.current(request.app)  # eingeschaltet: gleich zeigen, ob Microsoft den Status herausgibt
    async with request.app.state.engine.connect() as conn:
        state = await page_state(conn, settings)
        sync = await phones.sync_state(conn)
        samples = (await conn.execute(text(
            "SELECT landline FROM phone_entries WHERE landline <> '' ORDER BY id LIMIT 3"))).scalars().all()
        hand = (await conn.execute(text("SELECT count(*) FROM phone_entries WHERE source = 'hand'"))).scalar_one()
    return render(request, "phone_admin.html", {
        "fields": {f.key: f for f in PHONE_AREA.fields}, "state": state["values"], "sync": sync, "hand": hand,
        "samples": samples or ["+49 123 45678-410", "+49 123 98765-535", "+49 123 45678-200"],
        "ready": {"phone_m365": bool(settings.m365_app_object_id), "phone_ldap": request.app.state.ldap.enabled},
        "teams_possible": phones.teams_ready(settings.model_copy(update={"phone_teams": True})),
        "presence_error": status.error,
        "mapped": phones.MAPPED,
        "columns": {"all": [{"key": key, "label": label} for key, label, _field in phones.COLUMNS],
                    "chosen": phones.columns(settings), "default": list(phones.DEFAULT_COLUMNS)},
    }, session=session, active="admin-phones")


@router.post(ADMIN_PAGE, dependencies=[Depends(csrf_protect)])
async def save_admin(request: Request, user: User = ADMIN):
    settings = request.app.state.settings
    try:
        values = read_form(PHONE_AREA, await request.form(), settings)
        async with request.app.state.engine.begin() as conn:
            result = await save_area(conn, PHONE_AREA, values, settings, request.app.state.box, user.id)
    except SettingsError as exc:
        return redirect(ADMIN_PAGE, error=str(exc))
    if not result.changed:
        return redirect(ADMIN_PAGE, ok="Nichts geändert.")
    await reload_settings(request.app)
    log.info("Einstellungen geändert", extra={"by": user.id, "bereich": PHONE_AREA.key, "keys": result.changed})
    return redirect(ADMIN_PAGE, ok="Gespeichert. Die Änderung gilt ab sofort.")
