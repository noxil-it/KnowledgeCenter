"""Dateneigentümer: Tabelle der Orte mit Eigentümern und Kontaktdaten, Einträge von Hand, Abgleich mit Microsoft 365."""

import logging
import re
from datetime import date
from itertools import zip_longest

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import text

from app import audit, formpicks, owners, permgroups, phones, productindex, recert, syncjobs
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.connections import connection_url
from app.digits import is_number
from app.web.common import OptInt, redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.owners")
PAGE = "/dateneigentuemer"
CONNECTION = connection_url("dateneigentuemer")  # dort stehen Abgleich an/aus, Uhrzeit und Stand
READER = Depends(require("leser"))
EDITOR = Depends(require("owners.edit"))
ADMIN = Depends(require("admin"))
MAX_OWNERS = 20
MAIL = re.compile(r"[^@\s]+@[^@\s]+")


@router.get(PAGE)
async def owners_page(request: Request, q: str = "", art: str = "", eintrag: OptInt = None, user: User = READER,
                      session: Session = Depends(current_session)):
    settings = request.app.state.settings
    editor = user.can("owners.edit")
    async with request.app.state.engine.connect() as conn:
        rows = await owners.list_rows(conn, settings, editor=editor)
        state = await owners.sync_state(conn)
        email = (await conn.execute(text("SELECT coalesce(email, '') FROM users WHERE id = :u"), {"u": user.id})).scalar_one()
        groups = await permgroups.by_place(conn, settings)
        # Testzustand (C-305): wer gerade an Stelle der Dateneigentümer und Zuständigen entscheidet; Administratoren wählen das Konto
        stand_in = await owners.stand_in(conn)
        accounts = await formpicks.people(conn, settings, "konten") if user.has("admin") and not stand_in else []
    for r in rows:
        recert.annotate(r, settings.owners_recert_months, date.today(), email, editor)
        r["groups"] = groups.get(r["id"], [])
    hidden = [r for r in rows if r["hidden"]]
    visible = [r for r in rows if not r["hidden"]]
    if eintrag is not None:  # aus der Suche: die Liste zeigt diesen Ort
        q = next((r["name"] for r in visible if r["id"] == eintrag), q)
    unowned = [r for r in visible if not r["owners"]]
    chips = [("", "Alle", len(visible))]
    chips += [(key, label, n) for key, label in owners.KINDS if (n := sum(r["kind"] == key for r in visible))]
    if unowned:
        chips.append(("offen", "Ohne Dateneigentümer", len(unowned)))
    due = [r for r in visible if r["recert"]["due"] and (editor or r["recert"]["may"])]
    if due:
        chips.append(("faellig", "Rezertifizierung fällig", len(due)))
    if editor and hidden:
        chips.append(("ausgeblendet", "Ausgeblendet", len(hidden)))
    if art not in {key for key, _label, _n in chips}:
        art = ""
    shown = {"": visible, "offen": unowned, "ausgeblendet": hidden, "faellig": due}.get(art)
    if shown is None:
        shown = [r for r in visible if r["kind"] == art]
    return render(request, "owners.html", {
        "rows": shown, "total": len(visible), "unowned": len(unowned), "chips": chips, "art": art, "q": q.strip(),
        "editor": editor, "is_admin": user.has("admin"), "can_sync": user.has("admin") and settings.owners_m365,
        "synced_at": state.synced_at, "sync_error": state.error, "sync_tried_at": state.tried_at,
        "running": syncjobs.running(request.app, owners.JOB), "connection": CONNECTION,
        "stand_in": stand_in, "accounts": accounts,
    }, session=session, active="owners")


@router.post(PAGE + "/abgleich", dependencies=[Depends(csrf_protect)])
async def sync_now(request: Request, user: User = ADMIN):
    """Sofort abgleichen; läuft gerade ein Abgleich, dessen Ende abwarten statt einen zweiten zu starten."""
    back = PAGE if (await request.form()).get("zurueck") == "liste" else CONNECTION
    if not request.app.state.settings.owners_m365:
        return redirect(back, error="Der Abgleich mit Microsoft 365 ist ausgeschaltet.")
    done = await syncjobs.run(request.app, owners.JOB)
    if done.status != "ok":
        return redirect(back, error=f"Abgleich fehlgeschlagen: {done.error}")
    counts = done.counts
    productindex.kick(request.app)  # Suche und KI kennen die Änderung gleich
    return redirect(back, ok=f"Abgeglichen: {counts['orte']} Orte, {counts['entfernt']} entfernt.")


@router.post(PAGE + "/{location_id:int}/bestaetigen", dependencies=[Depends(csrf_protect)])
async def confirm_access(request: Request, location_id: int, user: User = READER):
    """Rezertifizierung: Der Eigentümer (oder wer Dateneigentümer bearbeiten darf) bestätigt die Zugriffe (C-62)."""
    note = str((await request.form()).get("note", ""))
    async with request.app.state.engine.begin() as conn:
        name = await recert.confirm(conn, location_id, user, note)
        if name is None:
            raise HTTPException(404, "Diesen Eintrag gibt es nicht, oder Sie sind dort nicht als Dateneigentümer eingetragen.")
        await audit.record(conn, "dateneigentuemer.bestaetigt", user, name, bemerkung=note.strip()[:200] or None)
    return redirect(PAGE, ok=f"Zugriffe auf „{name}“ bestätigt.")


@router.post(PAGE + "/testzustand", dependencies=[Depends(csrf_protect)])
async def test_state(request: Request, user: User = ADMIN):
    """Testzustand (C-305): Anträge gehen statt an Dateneigentümer und Zuständige aus der Auswahl an ein Konto – oder
    wieder an sie (aktion=aus).
    Kein Eintrag ändert sich dabei."""
    form = await request.form()
    async with request.app.state.engine.begin() as conn:
        if form.get("aktion") == "aus":
            if (found := await owners.stand_in(conn)) is not None:
                await audit.record(conn, "dateneigentuemer.test_aus", user, found["name"])
            await owners.end_test(conn)
            return redirect(PAGE, ok="Testzustand beendet. Anträge gehen wieder an die Zuständigen.")
        chosen = str(form.get("konto", ""))
        accounts = {a["id"]: a for a in await formpicks.people(conn, request.app.state.settings, "konten")}
        account = accounts.get(int(chosen)) if is_number(chosen) else None
        if account is None:
            return redirect(PAGE, error="Bitte ein Konto aus der Liste wählen.")
        await owners.start_test(conn, account["id"], user.display_name)
        await audit.record(conn, "dateneigentuemer.test_an", user, account["name"])
    return redirect(PAGE, ok=f"Testzustand eingeschaltet: Anträge gehen an {account['name']}.")


# --- Einträge von Hand --------------------------------------------------------------------------------

@router.get(PAGE + "/eintrag")
@router.get(PAGE + "/eintrag/{location_id}")
async def entry_form(request: Request, location_id: int | None = None, quelle: OptInt = None, user: User = EDITOR,
                     session: Session = Depends(current_session)):
    settings = request.app.state.settings
    async with request.app.state.engine.connect() as conn:
        entry = None
        if location_id is not None:
            entry = await owners.load(conn, location_id)
        elif quelle is not None:
            entry = await owners.share(conn, quelle)
        if entry is None and (location_id is not None or quelle is not None):
            raise HTTPException(404, "Diesen Eintrag gibt es nicht.")
        people = await owners.suggestions(conn, settings, user.id)
    # alle Eigentümer in der Reihenfolge ihres Rangs; die aus Microsoft 365 lassen sich nur umstellen
    own = [{"id": o["id"] if o["source"] == "m365" else "", "name": o["name"], "email": o["email"],
            "phone": o["phone"], "synced": o["source"] == "m365"} for o in (entry["owners"] if entry else [])]
    recert_own, recert_history = None, []
    group_mode = permgroups.uses_places(settings)
    groups, by_prefix, group_names, group_prefix = [], [], [], ""
    if group_mode:
        async with request.app.state.engine.connect() as conn:
            group_names = [g["name"] for g in await permgroups.catalog(conn, settings, "ad")]
            if location_id is not None:
                groups = await permgroups.assigned(conn, location_id)
                shown = {g["display"] for g in await permgroups.catalog(conn, settings, "ad")
                         if g["place_id"] == location_id and g["location_id"] != location_id}
                by_prefix = sorted(shown, key=str.lower)
                group_prefix = (await conn.execute(text("SELECT group_prefix FROM data_locations WHERE id = :l"),
                                                   {"l": location_id})).scalar_one()
    if location_id is not None:
        async with request.app.state.engine.connect() as conn:
            recert_own = (await conn.execute(text("SELECT recert_months FROM data_locations WHERE id = :l"),
                                             {"l": location_id})).scalar_one_or_none()
            recert_history = await recert.history(conn, location_id)
    return render(request, "owner_entry.html", {
        "recert_own": recert_own, "recert_history": recert_history, "recert_default": settings.owners_recert_months,
        "entry": entry, "kinds": owners.KINDS, "kind_labels": owners.KIND_LABELS, "people": people, "own": own,
        "max_owners": MAX_OWNERS,
        "path_hint": (entry or {}).get("share_path") or r"\\server\freigabe\ordner",
        "group_mode": group_mode, "groups": groups, "by_prefix": by_prefix, "group_names": group_names,
        "group_prefix": group_prefix,
    }, session=session, active="owners")


def _values(form) -> dict:
    kind = str(form.get("kind", "verzeichnis"))
    values = {"kind": kind if kind in owners.KIND_LABELS else "verzeichnis",
              "name": " ".join(str(form.get("name", "")).split())[:200], "path": str(form.get("path", "")).strip()[:500],
              "note": " ".join(str(form.get("note", "")).split())[:500], "hidden": form.get("hidden") == "on"}
    if not values["name"]:
        raise ValueError("Bitte einen Namen für das Verzeichnis oder die Seite angeben.")
    return values


def _owners(form) -> list[dict]:
    """Die Zeilen des Formulars in der Reihenfolge ihres Rangs; ganz leere Zeilen zählen nicht. Eine Zeile mit
    `owner_id` steht für einen Besitzer aus Microsoft 365: Von ihr zählt nur der Platz."""
    found = []
    rows = zip_longest(form.getlist("owner_id"), form.getlist("owner_name"), form.getlist("owner_email"),
                       form.getlist("owner_phone"), fillvalue="")
    for owner_id, name, email, phone in rows:
        if is_number(str(owner_id).strip()):
            found.append({"id": int(str(owner_id).strip())})
            continue
        owner = {"name": " ".join(str(name).split())[:120], "email": str(email).strip()[:200],
                 "phone": str(phone).strip()[:40]}
        if not any(owner.values()):
            continue
        if not owner["name"]:
            raise ValueError("Bitte zu jedem Dateneigentümer einen Namen angeben.")
        if owner["email"] and not MAIL.fullmatch(owner["email"]):
            raise ValueError(f"{owner['name']}: Die E-Mail-Adresse ist ungültig.")
        if owner["phone"] and not phones.digits(owner["phone"]):
            raise ValueError(f"{owner['name']}: Die Telefonnummer enthält keine Ziffern.")
        found.append(owner)
    if sum("id" not in owner for owner in found) > MAX_OWNERS:
        raise ValueError(f"Höchstens {MAX_OWNERS} Dateneigentümer je Eintrag.")
    return found


@router.post(PAGE + "/eintrag", dependencies=[Depends(csrf_protect)])
@router.post(PAGE + "/eintrag/{location_id}", dependencies=[Depends(csrf_protect)])
async def save_entry(request: Request, location_id: int | None = None, quelle: OptInt = None, user: User = EDITOR):
    form = await request.form()
    back = f"{PAGE}/eintrag" + (f"/{location_id}" if location_id is not None else f"?quelle={quelle}" if quelle else "")
    try:
        values, people = _values(form), _owners(form)
    except ValueError as exc:
        return redirect(back, error=str(exc))
    raw = str(form.get("recert_months", "")).strip()
    if raw and not (is_number(raw) and int(raw) <= 120):
        return redirect(back, error="Rezertifizierung: Bitte eine Zahl von 0 bis 120 Monaten (leer: Vorgabe).")
    turnus = int(raw) if raw else None  # leer: Vorgabe aus den Einstellungen
    settings = request.app.state.settings
    try:
        async with request.app.state.engine.begin() as conn:
            if location_id is None and quelle is not None and await owners.share(conn, quelle) is None:
                raise HTTPException(404, "Diese Freigabe gibt es nicht oder sie ist schon eingetragen.")
            saved = await owners.save(conn, location_id, values, people, user.id, source_id=quelle)
            if saved is None:
                raise HTTPException(404, "Diesen Eintrag gibt es nicht.")
            await conn.execute(text("UPDATE data_locations SET recert_months = :m WHERE id = :l"),
                               {"m": turnus, "l": saved})
            row = (await conn.execute(text("SELECT name, source FROM data_locations WHERE id = :l"), {"l": saved})).one()
            name, groups = row.name, None
            if permgroups.uses_places(settings) and row.source == "hand" and "group_prefix" in form:
                # Gruppen aus dem Active Directory, die zu diesem Ort gehören (Berechtigungsanträge)
                groups = [str(g) for g in form.getlist("perm_group") if str(g).strip()]
                await permgroups.assign(conn, saved, str(form.get("group_prefix", "")), groups)
            ranked = list((await conn.execute(text(
                "SELECT name FROM data_owners WHERE location_id = :l ORDER BY position, lower(name), id"),
                {"l": saved})).scalars())
            await audit.record(conn, "dateneigentuemer.geaendert", user, name, eigentuemer=ranked,
                               ausgeblendet=values["hidden"] or None, gruppen=groups)
    except permgroups.PermGroupError as exc:  # nichts gespeichert
        return redirect(back, error=str(exc))
    productindex.kick(request.app)  # Suche und KI kennen die Änderung gleich
    return redirect(PAGE, ok="Eintrag gespeichert.")


@router.post(PAGE + "/eintrag/{location_id}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_entry(request: Request, location_id: int, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        name = (await conn.execute(text("DELETE FROM data_locations WHERE id = :l AND source = 'hand' RETURNING name"),
                                   {"l": location_id})).scalar_one_or_none()
        if name is None:
            raise HTTPException(404, "Diesen Eintrag gibt es nicht oder er kommt aus Microsoft 365.")
        await audit.record(conn, "dateneigentuemer.geloescht", user, name)
    productindex.kick(request.app)  # Suche und KI kennen die Änderung gleich
    return redirect(PAGE, ok="Eintrag gelöscht.")
