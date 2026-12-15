"""Verwaltung › Wartung: Sicherung und Wiederherstellung, Optimierung der Datenbank, verwaiste Einträge."""

import asyncio
import logging
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from app import audit, backup, maintenance, offsite
from app.admin_settings import (
    MAINTENANCE_AREA,
    OFFSITE_AREA,
    SettingsError,
    candidate,
    page_state,
    read_form,
    reload_settings,
    save_area,
)
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.web.common import checks_response, format_filesize, redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.maintenance")
PAGE = "/verwaltung/wartung"
ADMIN = Depends(require("admin"))


def _busy(app) -> str:
    """Was gerade läuft („Sicherung“, „Wiederherstellung“ …), sonst leer."""
    job = getattr(app.state, "maintenance_job", None)
    return getattr(app.state, "maintenance_kind", "") if job is not None and not job.done() else ""


def _start(app, kind: str, work, done_text) -> None:
    """Arbeit im Hintergrund beginnen; das Ergebnis zeigt die Seite, sobald sie fertig ist."""

    async def run() -> None:
        try:
            outcome = {"ok": True, "text": done_text(await work())}
        except backup.BackupError as exc:
            outcome = {"ok": False, "text": str(exc)}
        except Exception as exc:  # die Meldung der Datenbank gehört ins Log, nicht auf die Seite
            log.error("%s fehlgeschlagen", kind, exc_info=exc)
            outcome = {"ok": False, "text": f"{kind} fehlgeschlagen ({type(exc).__name__}). Einzelheiten stehen im Log."}
        app.state.maintenance_result = {**outcome, "kind": kind, "at": datetime.now().astimezone()}

    app.state.maintenance_kind = kind
    app.state.maintenance_result = None
    app.state.maintenance_job = asyncio.create_task(run())


def _blocked(request: Request):
    busy = _busy(request.app)
    return redirect(PAGE, error=f"Gerade läuft: {busy}. Bitte warten.") if busy else None


@router.get(PAGE)
async def maintenance_page(request: Request, user: User = ADMIN, session: Session = Depends(current_session)):
    settings = request.app.state.settings
    async with request.app.state.engine.connect() as conn:
        values = await page_state(conn, settings)
    current = await maintenance.state(request.app.state.engine)
    backups = await asyncio.to_thread(backup.listing, settings)
    return render(request, "maintenance.html", {
        "busy": _busy(request.app), "result": getattr(request.app.state, "maintenance_result", None),
        "backups": backups, "kinds": backup.KIND_LABELS, "state": current, "values": values["values"],
        "fields": {f.key: f for f in (*MAINTENANCE_AREA.fields, *OFFSITE_AREA.fields)},
        "folder": str(backup.directory(settings)), "target": OFFSITE_AREA,
    }, session=session, active="admin-maintenance")


@router.post(PAGE, dependencies=[Depends(csrf_protect)])
async def save_schedule(request: Request, user: User = ADMIN):
    settings = request.app.state.settings
    try:
        values = read_form(MAINTENANCE_AREA, await request.form(), settings)
        async with request.app.state.engine.begin() as conn:
            result = await save_area(conn, MAINTENANCE_AREA, values, settings, request.app.state.box, user.id)
    except SettingsError as exc:
        return redirect(PAGE, error=str(exc))
    if result.changed:
        await reload_settings(request.app)
    return redirect(PAGE, ok="Gespeichert." if result.changed else "Nichts geändert.")


def _backed_up(m: dict) -> str:
    text = f"Sicherung {m['name']} angelegt ({format_filesize(m['size'])})."
    sent = m.get("offsite")
    if sent is None:
        return text
    if sent["error"]:
        return f"{text} Nicht ans externe Ziel übertragen: {sent['error']}"
    return f"{text} Ans externe Ziel übertragen{' (verschlüsselt)' if sent['encrypted'] else ''}."


async def _target_settings(request: Request):
    """Formular der Karte „Externes Ziel“ lesen. Ein SFTP-Ziel ohne Fingerabdruck fragt den Server danach: So
    wird er beim ersten Speichern gemerkt und später verglichen. Liefert (Werte, Einstellungen damit, gemerkt)."""
    settings = request.app.state.settings
    values = read_form(OFFSITE_AREA, await request.form(), settings)
    trial = candidate(settings, values)
    learned = ""
    if trial.backup_target == "sftp" and trial.backup_target_location and not trial.backup_target_hostkey:
        target = offsite.Target.of(trial)
        learned = await asyncio.to_thread(lambda: offsite.SftpStore(target).probe())
        values["backup_target_hostkey"] = learned
        trial = candidate(settings, values)
    if trial.backup_target and not trial.backup_target_location:
        raise SettingsError("Adresse: Bitte angeben, wohin die Sicherung gehen soll.")
    return values, trial, learned


@router.post(PAGE + "/ziel", dependencies=[Depends(csrf_protect)])
async def save_target(request: Request, user: User = ADMIN):
    settings = request.app.state.settings
    try:
        values, _, learned = await _target_settings(request)
        async with request.app.state.engine.begin() as conn:
            result = await save_area(conn, OFFSITE_AREA, values, settings, request.app.state.box, user.id)
    except (SettingsError, offsite.OffsiteError) as exc:
        return redirect(PAGE, error=str(exc))
    if result.changed:
        await reload_settings(request.app)
    note = f" Fingerabdruck des SFTP-Servers gemerkt: {learned}" if learned else ""
    return redirect(PAGE, ok=("Gespeichert." if result.changed else "Nichts geändert.") + note)


@router.post(PAGE + "/ziel/test", dependencies=[Depends(csrf_protect)])
async def test_target(request: Request, user: User = ADMIN):
    try:
        _, trial, learned = await _target_settings(request)
        message = await asyncio.to_thread(offsite.check, trial)
        if learned:
            message += f" Fingerabdruck des Servers: {learned}"
        ok = True
    except (SettingsError, offsite.OffsiteError) as exc:
        ok, message = False, str(exc)
    return checks_response(request, user, [{"label": "Externes Ziel", "ok": ok, "message": message}])


@router.post(PAGE + "/sicherung/{name}/uebertragen", dependencies=[Depends(csrf_protect)])
async def send_backup(request: Request, name: str, user: User = ADMIN):
    """Eine vorhandene Sicherung (noch einmal) ans externe Ziel übertragen."""
    if blocked := _blocked(request):
        return blocked
    _path(request, name)
    app = request.app

    def done(sent: dict | None) -> str:
        if sent is None:
            raise backup.BackupError("Es ist kein externes Ziel eingestellt.")
        if sent["error"]:
            raise backup.BackupError(f"Nicht übertragen: {sent['error']}")
        return f"{name} ans externe Ziel übertragen{' (verschlüsselt)' if sent['encrypted'] else ''}."

    _start(app, "Übertragung", lambda: maintenance.send_offsite(app, name, user), done)
    return redirect(PAGE)


@router.post(PAGE + "/sicherung", dependencies=[Depends(csrf_protect)])
async def create_backup(request: Request, user: User = ADMIN):
    if blocked := _blocked(request):
        return blocked
    app = request.app
    _start(app, "Sicherung", lambda: maintenance.make_backup(app, user=user), _backed_up)
    log.info("Sicherung gestartet", extra={"by": user.id})
    return redirect(PAGE)


@router.post(PAGE + "/hochladen", dependencies=[Depends(csrf_protect)])
async def upload_backup(request: Request, datei: UploadFile | None = File(None), kennwort: str = Form(""),
                        user: User = ADMIN):
    """Eine Sicherung von einem anderen Server oder vom externen Ziel in die Liste legen; wiederhergestellt wird
    sie erst von dort. Eine verschlüsselte wird mit dem angegebenen, sonst mit dem eingestellten Kennwort geöffnet."""
    folder = backup.directory(request.app.state.settings)
    if datei is None or not datei.filename:
        return redirect(PAGE, error="Bitte eine Sicherungsdatei wählen.")
    name = backup.new_name(request.app.state.settings, "hochgeladen")
    part = folder / f".{name}.teil"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with part.open("wb") as out:
            while chunk := await datei.read(1 << 20):
                await asyncio.to_thread(out.write, chunk)
        if await asyncio.to_thread(offsite.is_encrypted, part):
            passphrase = kennwort or request.app.state.settings.backup_passphrase
            if not passphrase:
                raise backup.BackupError("Die Sicherung ist verschlüsselt. Bitte das Kennwort angeben.")
            plain = folder / f".{name}.offen"
            try:
                await asyncio.to_thread(offsite.decrypt_file, part, plain, passphrase)
            except offsite.OffsiteError as exc:
                raise backup.BackupError(str(exc)) from None
            plain.replace(part)
        await asyncio.to_thread(backup.read_manifest, part)
        part.rename(folder / name)
    except backup.BackupError as exc:
        part.unlink(missing_ok=True)
        return redirect(PAGE, error=str(exc))
    except OSError as exc:
        part.unlink(missing_ok=True)
        return redirect(PAGE, error=f"Die Datei ließ sich nicht speichern ({exc.strerror}).")
    log.info("Sicherung hochgeladen", extra={"by": user.id, "datei": name})
    return redirect(PAGE, ok="Sicherung hochgeladen. Sie steht jetzt in der Liste.")


def _path(request: Request, name: str) -> Path:
    try:
        return backup.path_of(request.app.state.settings, name)
    except backup.BackupError as exc:
        raise HTTPException(404, str(exc)) from None


@router.get(PAGE + "/sicherung/{name}")
async def download_backup(request: Request, name: str, user: User = ADMIN):
    path = _path(request, name)
    # Eine Sicherung enthält den ganzen Bestand: Wer sie mitnimmt, steht im Protokoll (C-187)
    await audit.record_now(request.app.state.engine, "sicherung.heruntergeladen", user, name)
    log.info("Sicherung heruntergeladen", extra={"by": user.id, "datei": name})
    return FileResponse(path, media_type="application/zip", filename=name)


@router.post(PAGE + "/sicherung/{name}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_backup(request: Request, name: str, user: User = ADMIN):
    _path(request, name).unlink(missing_ok=True)
    await audit.record_now(request.app.state.engine, "sicherung.geloescht", user, name)
    log.info("Sicherung gelöscht", extra={"by": user.id, "datei": name})
    return redirect(PAGE, ok="Sicherung gelöscht.")


def _restored(name: str, r: dict) -> str:
    """Meldung nach dem Wiederherstellen."""
    if not r["parts"]:
        return (f"Stand aus {name} wiederhergestellt: {r['rows']} Zeilen, {r['files']} Dateien. "
                f"Der Stand von vorher liegt in {r['before']}. Alle Benutzer müssen sich neu anmelden.")
    notes = [f"Aus {name} wiederhergestellt: {', '.join(r['labels'])} ({r['rows']} Zeilen, {r['files']} Dateien)."]
    if r["cleared"] or r["removed"]:
        notes.append(f"{r['cleared']} Verweise auf nicht mehr Vorhandenes geleert, {r['removed']} abhängige Einträge entfernt.")
    if r["absent"]:
        notes.append(f"{r['absent']} Dateien fehlen in der Sicherung.")
    notes.append(f"Der Stand von vorher liegt in {r['before']}.")
    return " ".join(notes)


@router.get(PAGE + "/sicherung/{name}/wiederherstellen")
async def restore_page(request: Request, name: str, user: User = ADMIN, session: Session = Depends(current_session)):
    """Auswahl: alles oder einzelne Teile der Sicherung."""
    try:
        found = await asyncio.to_thread(backup.describe, request.app.state.settings, name)
    except backup.BackupError as exc:
        raise HTTPException(404, str(exc)) from None
    return render(request, "restore.html", {"backup": found, "kinds": backup.KIND_LABELS, "busy": _busy(request.app)},
                  session=session, active="admin-maintenance")


@router.post(PAGE + "/sicherung/{name}/wiederherstellen", dependencies=[Depends(csrf_protect)])
async def restore_backup(request: Request, name: str, umfang: str = Form(""), teil: list[str] = Form([]),
                         user: User = ADMIN):
    if blocked := _blocked(request):
        return blocked
    _path(request, name)
    choice = f"{PAGE}/sicherung/{name}/wiederherstellen"
    if umfang not in ("alles", "teile"):
        return redirect(choice, error="Bitte wählen, was wiederhergestellt werden soll.")
    parts = None if umfang == "alles" else [key for key in teil if key in backup.PART_KEYS]
    if parts is not None and not parts:
        return redirect(choice, error="Bitte mindestens einen Teil wählen.")
    app = request.app

    async def work() -> dict:
        outcome = await maintenance.restore_backup(app, name, parts, user)
        if parts is None or "einstellungen" in parts:
            await reload_settings(app)  # die Einstellungen kommen jetzt aus der Sicherung
        return outcome

    _start(app, "Wiederherstellung", work, lambda r: _restored(name, r))
    log.info("Wiederherstellung gestartet", extra={"by": user.id, "datei": name, "teile": parts or "alles"})
    return redirect(PAGE)


@router.post(PAGE + "/optimieren", dependencies=[Depends(csrf_protect)])
async def optimize_now(request: Request, user: User = ADMIN):
    if blocked := _blocked(request):
        return blocked
    engine = request.app.state.engine
    days = request.app.state.settings.audit_retention_days
    months = request.app.state.settings.permreq_keep_months
    _start(request.app, "Optimierung", lambda: maintenance.optimize(engine, days, months),
           lambda r: f"Datenbank optimiert in {str(r['sekunden']).replace('.', ',')} s: "
                     f"{format_filesize(r['vorher'])} → {format_filesize(r['nachher'])}.")
    return redirect(PAGE)


@router.post(PAGE + "/platz", dependencies=[Depends(csrf_protect)])
async def compact_now(request: Request, user: User = ADMIN):
    if blocked := _blocked(request):
        return blocked
    engine = request.app.state.engine
    _start(request.app, "Freigeben des Platzes", lambda: maintenance.compact(engine),
           lambda r: f"Platz freigegeben in {str(r['sekunden']).replace('.', ',')} s: "
                     f"{format_filesize(r['vorher'])} → {format_filesize(r['nachher'])}.")
    log.info("Platz freigeben gestartet", extra={"by": user.id})
    return redirect(PAGE)


@router.post(PAGE + "/verwaist", dependencies=[Depends(csrf_protect)])
async def orphans_now(request: Request, user: User = ADMIN):
    if blocked := _blocked(request):
        return blocked
    engine, settings = request.app.state.engine, request.app.state.settings
    _start(request.app, "Bereinigung", lambda: maintenance.remove_orphans(engine, settings),
           lambda r: (r["uebersprungen"] + " " if r["uebersprungen"] else "")
           + f"Entfernt: {r['dokumente']} Dokumente ohne Datei, {r['dateien']} Dateien ohne Dokument, "
             f"{r['treffer']} Suchtreffer, {r['verknuepfungen']} Verknüpfungen, {r['rechte']} Rechte.")
    return redirect(PAGE)
