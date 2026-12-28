"""Verwaltung: Benutzer, Gruppen, Rechte, Module, Einstellungen und Protokoll.

Alles hier verlangt die Gruppe Administratoren. Dienstkonten werden nie Administratoren; die Verwaltung erreicht
deshalb nur ein Schlüssel, der als Administrator handelt. API-Schlüssel selbst legt man nur in der Oberfläche an.
"""

import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import text

from app import access, apikeys, audit
from app.admin_settings import (
    API_AREA,
    AREAS,
    AREAS_BY_KEY,
    AUDIT_AREA,
    DESIGN_AREA,
    MAINTENANCE_AREA,
    PHONE_AREA,
    Area,
    page_state,
)
from app.api.v1.common import PREFIX, Body, FormRequest, call_page, changed, items, on
from app.auth.deps import require
from app.auth.service import User
from app.digits import is_number
from app.web import (
    access_pages,
    admin_pages,
    apikey_pages,
    audit_pages,
    design_pages,
    maintenance_pages,
    phone_pages,
    settings_pages,
)

router = APIRouter(prefix=f"{PREFIX}/admin", tags=["Verwaltung"])
ADMIN = Depends(require("admin"))
Group = Literal["leser", "redakteur", "admin"]
# Bereiche mit eigener Seite in der Verwaltung: (Bereich, Funktion der Seite, die speichert)
OWN_PAGES = {area.key: (area, saver) for area, saver in (
    (PHONE_AREA, phone_pages.save_admin), (DESIGN_AREA, design_pages.save_design),
    (MAINTENANCE_AREA, maintenance_pages.save_schedule), (AUDIT_AREA, audit_pages.save_retention),
    (API_AREA, apikey_pages.save_limits))}


class UserIn(Body):
    username: str
    password: str  # Startkennwort; beim ersten Anmelden muss es geändert werden
    display_name: str = ""
    email: str = ""
    group: Group = "leser"  # Standardgruppe


class UserChange(Body):
    group: Group | Literal["auto"] | None = None  # "auto": bei Konten aus dem Verzeichnis wieder nach dessen Gruppen
    active: bool | None = None
    email: str | None = None


class Password(Body):
    password: str


class GroupIn(Body):
    name: str
    description: str = ""
    # Gruppen aus dem Verzeichnis: Objekt-ID (Microsoft 365) oder Name (Active Directory); directory_key ist die
    # frühere Schreibweise für genau eine
    directory_keys: list[str] = []
    directory_key: str = ""
    departments: list[str] = []  # Abteilungen: Wer dazugehört, ist Mitglied
    members: list[int] = []  # Konten, die von Hand dazugehören


class GroupChange(Body):
    name: str | None = None
    description: str | None = None
    directory_keys: list[str] | None = None
    directory_key: str | None = None
    departments: list[str] | None = None
    members: list[int] | None = None


class Grant(Body):
    """An eine Gruppe oder ein Konto (`id`) oder an eine Abteilung (`name`)."""
    kind: Literal["gruppe", "benutzer", "abteilung"]
    id: int | None = None
    name: str = ""


class ModuleState(Body):
    state: Literal["an", "test", "aus"]


# --- Benutzer -----------------------------------------------------------------------------------------

async def _users(request: Request, user_id: int | None = None) -> list[dict]:
    labels = getattr(request.app.state, "group_labels", None) or access.STANDARD_LABELS
    async with request.app.state.engine.connect() as conn:
        rows = (await conn.execute(text(
            "SELECT u.id, u.username, u.display_name, u.email, u.role, u.role_fixed, u.active, u.must_change_password, "
            "u.auth_provider, u.groups, u.last_login_at, u.dir_locked_at, "
            "u.totp_enabled_at IS NOT NULL AS app, "
            "(SELECT count(*) FROM webauthn_credentials w WHERE w.user_id = u.id) AS security_keys, "
            "ARRAY(SELECT m.group_id FROM user_group_members m WHERE m.user_id = u.id ORDER BY 1) AS member_of "
            "FROM users u WHERE CAST(:u AS integer) IS NULL OR u.id = :u ORDER BY lower(u.username)"),
            {"u": user_id})).mappings().all()
    return [{
        "id": r["id"], "username": r["username"], "display_name": r["display_name"], "email": r["email"] or "",
        "group": r["role"], "group_name": labels.get(r["role"], r["role"]),
        # bei Konten aus dem Verzeichnis: folgt die Standardgruppe dessen Gruppen oder ist sie hier festgelegt
        "group_from_directory": r["auth_provider"] in ("oidc", "ldap") and not r["role_fixed"],
        "active": r["active"], "provider": r["auth_provider"], "service_account": r["auth_provider"] == apikeys.SERVICE,
        "must_change_password": r["must_change_password"], "directory_groups": list(r["groups"] or []),
        # zweiter Faktor lokaler Konten: Authenticator-App und Zahl der Passkeys und Sicherheitsschlüssel
        "two_factor": {"app": r["app"], "keys": r["security_keys"]},
        "member_of": list(r["member_of"]), "last_login_at": r["last_login_at"],
        "locked_by_directory": r["dir_locked_at"] is not None} for r in rows]


async def _user(request: Request, user_id: int) -> dict:
    found = await _users(request, user_id)
    if not found:
        raise HTTPException(404, "Diesen Benutzer gibt es nicht.")
    return found[0]


@router.get("/users", summary="Benutzer auflisten")
async def list_users(request: Request, user: User = ADMIN):
    """Alle Konten, auch gesperrte und die Dienstkonten der Schnittstelle. `member_of` nennt die Gruppen, zu denen
    das Konto von Hand gehört."""
    return items(await _users(request))


@router.get("/users/{user_id}", summary="Einen Benutzer lesen")
async def get_user(request: Request, user_id: int, user: User = ADMIN):
    return await _user(request, user_id)


@router.post("/users", status_code=201, summary="Lokalen Benutzer anlegen")
async def create_user(request: Request, body: UserIn, user: User = ADMIN):
    done = await call_page(admin_pages.add_user, request, user, {
        "username": body.username, "display_name": body.display_name, "email": body.email, "role": body.group,
        "password": body.password})
    return await _user(request, done.number())


@router.patch("/users/{user_id}", summary="Benutzer ändern: Gruppe, aktiv, E-Mail")
@router.put("/users/{user_id}", include_in_schema=False)
async def update_user(request: Request, user_id: int, body: UserChange, user: User = ADMIN):
    """Nur die angegebenen Felder ändern sich. Der letzte aktive Administrator bleibt es; das eigene Konto lässt
    sich nicht herabstufen oder sperren."""
    current = await _user(request, user_id)
    changes = changed(body)
    group = changes.get("group") or ("auto" if current["group_from_directory"] else current["group"])
    await call_page(admin_pages.update_user, request, user, {
        "role": "" if group == "auto" else group, "active": on(changes.get("active", current["active"])),
        "email": current["email"] if changes.get("email") is None else changes["email"]}, user_id=user_id)
    return await _user(request, user_id)


@router.post("/users/{user_id}/password", status_code=204, summary="Kennwort eines lokalen Benutzers setzen")
async def set_password(request: Request, user_id: int, body: Password, user: User = ADMIN):
    """Der Benutzer muss es beim nächsten Anmelden ändern; seine Sitzungen enden."""
    if (await _user(request, user_id))["provider"] != "local":
        raise HTTPException(400, "Ein Kennwort haben nur lokale Benutzer.")
    await call_page(admin_pages.reset_password, request, user, {"password": body.password}, user_id=user_id)


@router.post("/users/{user_id}/two-factor/reset", status_code=204,
             summary="Zwei-Faktor-Anmeldung eines Benutzers zurücksetzen")
async def reset_two_factor(request: Request, user_id: int, user: User = ADMIN):
    """Entfernt Authenticator-App, Passkeys, Sicherheitsschlüssel und Ersatzcodes (Telefon oder Schlüssel verloren);
    die Sitzungen des Benutzers enden. Danach meldet das Kennwort allein an, bis ein neuer zweiter Faktor eingerichtet
    ist."""
    await _user(request, user_id)
    await call_page(admin_pages.reset_two_factor, request, user, user_id=user_id)


# --- Gruppen ------------------------------------------------------------------------------------------

async def _groups(request: Request) -> list[dict]:
    async with request.app.state.engine.connect() as conn:
        groups = await access.groups(conn)
        by_hand: dict[int, list[int]] = {}
        for row in await conn.execute(text("SELECT group_id, user_id FROM user_group_members ORDER BY user_id")):
            by_hand.setdefault(row.group_id, []).append(row.user_id)
        rights: dict[str, list[str]] = {}
        for row in await conn.execute(text("SELECT value, right_key FROM right_grants WHERE kind = 'gruppe' ORDER BY 2")):
            rights.setdefault(row.value, []).append(row.right_key)
    return [{"id": g["id"], "name": g["name"], "description": g["description"],
             "directory_keys": [d["key"] for d in g["directory"]], "directory": g["directory"],
             "directory_key": g["directory"][0]["key"] if g["directory"] else "", "departments": g["departments"],
             "standard": g["system_key"], "member_count": g["members"], "members": by_hand.get(g["id"], []),
             "rights": rights.get(str(g["id"]), [])} for g in groups]


async def _group(request: Request, group_id: int) -> dict:
    found = next((g for g in await _groups(request) if g["id"] == group_id), None)
    if found is None:
        raise HTTPException(404, "Diese Gruppe gibt es nicht.")
    async with request.app.state.engine.connect() as conn:
        found["effective_members"] = await access.member_ids(conn, group_id)  # mit Verzeichnis und Standardgruppe
    return found


def _group_form(values: dict) -> dict:
    return {"name": values["name"], "description": values["description"], "directory_key": _keys(values),
            "department": list(values.get("departments") or []), "members": [str(m) for m in values["members"]]}


def _keys(values: dict) -> list[str]:
    """Gruppen aus dem Verzeichnis aus einem Auftrag: directory_keys, sonst die frühere Angabe directory_key."""
    if values.get("directory_keys") is not None and (values["directory_keys"] or not values.get("directory_key")):
        return [str(key) for key in values["directory_keys"]]
    return [values["directory_key"]] if values.get("directory_key") else []


@router.get("/groups", summary="Gruppen auflisten")
async def list_groups(request: Request, user: User = ADMIN):
    """Zuerst die Standardgruppen (`standard`: leser, redakteur, admin), dann die eigenen. `members` sind die von
    Hand eingetragenen Konten, `member_count` zählt alle Mitglieder, `rights` die Rechte der Gruppe."""
    return items(await _groups(request))


@router.get("/groups/{group_id}", summary="Eine Gruppe mit allen Mitgliedern lesen")
async def get_group(request: Request, group_id: int, user: User = ADMIN):
    return await _group(request, group_id)


@router.post("/groups", status_code=201, summary="Gruppe anlegen")
async def create_group(request: Request, body: GroupIn, user: User = ADMIN):
    keys = _keys(body.model_dump())
    done = await call_page(access_pages.add_group, request, user, {"name": body.name})
    group_id = done.number(r"/verwaltung/gruppen/(\d+)")
    if body.description or body.members or keys or body.departments:
        await call_page(access_pages.save_group, request, user, _group_form(body.model_dump()), group_id=group_id)
    return await _group(request, group_id)


@router.patch("/groups/{group_id}", summary="Gruppe ändern")
@router.put("/groups/{group_id}", include_in_schema=False)
async def update_group(request: Request, group_id: int, body: GroupChange, user: User = ADMIN):
    """`members` ersetzt die von Hand eingetragenen Konten. Bei den Standardgruppen ändern sich nur Name und
    Beschreibung; wer dazugehört, steht am Konto (`group` des Benutzers)."""
    current = await _group(request, group_id)
    changes = {key: value for key, value in changed(body).items() if value is not None}
    if "directory_keys" in changes:
        changes.pop("directory_key", None)
    elif "directory_key" in changes:  # frühere Schreibweise: genau eine, leer hebt die Zuordnung auf
        changes["directory_keys"] = [changes.pop("directory_key")] if changes["directory_key"] else []
    if current["standard"] and ("members" in changes or "directory_keys" in changes or "departments" in changes):
        raise HTTPException(409, "Mitglieder einer Standardgruppe legt man am Benutzer fest (group).")
    await call_page(access_pages.save_group, request, user,
                    _group_form({**current, "directory_key": "", **changes}), group_id=group_id)
    return await _group(request, group_id)


@router.delete("/groups/{group_id}", status_code=204, summary="Gruppe löschen")
async def delete_group(request: Request, group_id: int, user: User = ADMIN):
    """Ihre Rechte sind damit entzogen. Standardgruppen lassen sich nicht löschen."""
    await call_page(access_pages.delete_group, request, user, group_id=group_id)


# --- Rechte und Module --------------------------------------------------------------------------------

async def _rights(request: Request) -> tuple[list[dict], list[dict]]:
    async with request.app.state.engine.connect() as conn:
        grants = await access.grants(conn)
        states = await access.module_states(conn)

    def holders(key: str) -> list[dict]:
        return [{"kind": g["kind"], "id": int(g["value"]) if g["kind"] != "abteilung" and is_number(g["value"]) else g["value"],
                 "name": g["label"]}
                for g in grants.get(key, [])]

    rights = [{"key": key, "module": module, "label": label, "grants": holders(key)} for key, module, label in access.RIGHTS]
    modules = [{"key": key, "label": label, "state": states.get(key, "an"), "right": f"modul.{key}",
                "testers": holders(f"modul.{key}")} for key, label in access.MODULES]
    return rights, modules


def _right(key: str) -> str:
    if key in access.RIGHT_KEYS or (key.startswith("modul.") and key[6:] in access.MODULE_LABELS):
        return key
    raise HTTPException(404, "Dieses Recht gibt es nicht.")


async def _one_right(request: Request, key: str) -> dict:
    rights, modules = await _rights(request)
    if key.startswith("modul."):
        return next(m for m in modules if m["right"] == key)
    return next(r for r in rights if r["key"] == key)


@router.get("/rights", summary="Rechte und wer sie hat")
async def list_rights(request: Request, user: User = ADMIN):
    """Die Gruppe Administratoren hat immer alle Rechte und steht deshalb nirgends."""
    return items((await _rights(request))[0])


@router.post("/rights/{key}/grants", status_code=201, summary="Recht vergeben")
async def add_grant(request: Request, key: str, body: Grant, user: User = ADMIN):
    """An eine Gruppe, ein einzelnes Konto (`id`) oder eine Abteilung (`name`). `key` ist ein Recht aus `/rights`
    oder `modul.<Modul>` für den Testbetrieb eines Moduls."""
    target = body.name if body.kind == "abteilung" else "" if body.id is None else body.id
    await call_page(access_pages.add_grant, request, user, {"right_key": _right(key), "target": f"{body.kind}:{target}"})
    return await _one_right(request, key)


@router.delete("/rights/{key}/grants/{kind}/{ident}", status_code=204, summary="Recht entziehen")
async def remove_grant(request: Request, key: str, kind: Literal["gruppe", "benutzer", "abteilung"], ident: str,
                       user: User = ADMIN):
    """`ident`: die Nummer der Gruppe oder des Kontos, bei einer Abteilung ihr Name."""
    if kind != "abteilung" and not is_number(ident):
        raise HTTPException(422, "Gruppen und Konten nennt man mit ihrer Nummer.")
    await call_page(access_pages.remove_grant, request, user, {"right_key": _right(key), "kind": kind, "value": ident})


@router.get("/modules", summary="Module und ihr Stand")
async def list_modules(request: Request, user: User = ADMIN):
    """`an`, `aus` oder `test` (Testbetrieb: nur für Administratoren und die Konten unter `testers`)."""
    return items((await _rights(request))[1])


@router.patch("/modules/{key}", summary="Modul an, aus oder in den Testbetrieb stellen")
@router.put("/modules/{key}", include_in_schema=False)
async def set_module(request: Request, key: str, body: ModuleState, user: User = ADMIN):
    await call_page(access_pages.set_module, request, user, {"state": body.state}, key=key)
    return await _one_right(request, f"modul.{key}")


# --- Einstellungen ------------------------------------------------------------------------------------

def _area(key: str) -> Area:
    area = AREAS_BY_KEY.get(key) or (OWN_PAGES[key][0] if key in OWN_PAGES else None)
    if area is None:
        raise HTTPException(404, "Diesen Bereich der Einstellungen gibt es nicht.")
    return area


async def _settings(request: Request, areas) -> list[dict]:
    async with request.app.state.engine.connect() as conn:
        values = (await page_state(conn, request.app.state.settings))["values"]
    return [{"key": area.key, "title": area.title, "testable": area.testable and area.key in AREAS_BY_KEY, "fields": [{
        "key": f.key, "label": f.label, "kind": f.kind, "options": [value for value, _label in f.options],
        "value": None if f.secret else values[f.key]["value"], "is_set": values[f.key]["is_set"],
        "source": values[f.key]["source"], "updated_at": values[f.key]["updated_at"]} for f in area.fields]}
        for area in areas]


async def _settings_form(request: Request, area: Area, changes: dict) -> dict:
    """Die Angaben als Formular des Bereichs: Was die Anfrage nicht nennt, bleibt, wie es ist."""
    unknown = sorted(set(changes) - set(area.keys))
    if unknown:
        raise HTTPException(400, f"Diese Einstellungen gibt es im Bereich „{area.title}“ nicht: {', '.join(unknown)}.")
    current = {f["key"]: f["value"] for f in (await _settings(request, [area]))[0]["fields"]}
    form = {}
    for f in area.fields:
        if f.secret:  # Kennwörter: nur was genannt ist; null oder leer löscht
            if f.key in changes:
                form.update({f"{f.key}__loeschen": "on"} if changes[f.key] in (None, "") else {f.key: str(changes[f.key])})
            continue
        value = changes[f.key] if f.key in changes else current[f.key]
        if f.kind == "bool":
            if value is True or str(value).lower() in ("true", "on", "1"):
                form[f.key] = "on"
        else:
            form[f.key] = "" if value is None else str(value)
    return form


@router.get("/settings", summary="Einstellungen lesen")
async def list_settings(request: Request, user: User = ADMIN):
    """Alle Bereiche mit ihren Feldern. Kennwörter und Schlüssel werden nie ausgegeben (`value` ist `null`,
    `is_set` sagt, ob etwas gespeichert ist). `source`: gespeichert in der Verwaltung oder aus `.env`."""
    return items(await _settings(request, [*AREAS, *(area for area, _saver in OWN_PAGES.values())]))


@router.get("/settings/{area_key}", summary="Einen Bereich der Einstellungen lesen")
async def get_settings(request: Request, area_key: str, user: User = ADMIN):
    return (await _settings(request, [_area(area_key)]))[0]


@router.patch("/settings/{area_key}", summary="Einstellungen eines Bereichs ändern")
@router.put("/settings/{area_key}", include_in_schema=False)
async def update_settings(request: Request, area_key: str, body: dict[str, str | int | bool | None], user: User = ADMIN):
    """Ein Objekt aus Feldname und Wert; nur die genannten Felder ändern sich. Die Änderung gilt sofort. Ein
    Kennwort oder Schlüssel wird mit `null` gelöscht."""
    area = _area(area_key)
    form = await _settings_form(request, area, body)
    if area.key in OWN_PAGES:
        done = await call_page(OWN_PAGES[area.key][1], request, user, form)
    else:
        done = await call_page(settings_pages.save_settings, request, user, form, area_key=area.key)
    return {**(await _settings(request, [area]))[0], "message": done.message}


@router.post("/settings/{area_key}/reset", summary="Bereich auf die Werte aus .env zurücksetzen")
async def reset_settings(request: Request, area_key: str, user: User = ADMIN):
    area = _area(area_key)
    if area.key == DESIGN_AREA.key:
        done = await call_page(design_pages.reset_design, request, user)
    elif area.key in AREAS_BY_KEY:
        done = await call_page(settings_pages.reset_settings, request, user, area_key=area.key)
    else:
        raise HTTPException(400, f"„{area.title}“ lässt sich nicht als Ganzes zurücksetzen.")
    return {**(await _settings(request, [area]))[0], "message": done.message}


@router.post("/settings/{area_key}/test", summary="Verbindung eines Bereichs prüfen")
async def test_settings(request: Request, area_key: str, body: dict[str, str | int | bool | None] | None = None,
                        user: User = ADMIN):
    """Prüft mit den gespeicherten Werten, überschrieben von denen in der Anfrage (ohne sie zu speichern). Antwort:
    `checks` mit `label`, `ok` und `message`."""
    area = _area(area_key)
    if area.key not in AREAS_BY_KEY or not area.testable:
        raise HTTPException(400, f"„{area.title}“ hat keine Verbindung zum Prüfen.")
    form = await _settings_form(request, area, body or {})
    response = await settings_pages.test_settings(FormRequest(request, form), area.key, user)
    return json.loads(response.body)


# --- Protokoll ----------------------------------------------------------------------------------------

@router.get("/audit", summary="Protokoll lesen")
async def audit_log(request: Request, start: str = Query("", alias="from"), end: str = Query("", alias="to"),
                    user_id: int | None = None, event: str = "", before: int | None = None,
                    limit: int = Query(200, ge=1, le=1000), user: User = ADMIN):
    """Neueste zuerst. `from`/`to` (JJJJ-MM-TT), `user_id`, `event` (Schlüssel wie `benutzer.angelegt` oder die Gruppe
    davor, `benutzer`). Weiter zurück: `before` mit der kleinsten `id` der letzten Antwort."""
    chosen = audit.Filter.parse(start, end, str(user_id) if user_id is not None else "", event)
    async with request.app.state.engine.connect() as conn:
        rows = await audit.entries(conn, chosen, before, limit)
    return items([{"id": r.id, "at": r.at, "user_id": r.user_id, "actor": r.actor, "event": r.event,
                   "event_label": audit.EVENTS.get(r.event, r.event), "target": r.target, "detail": r.detail,
                   "ip": r.ip} for r in rows])
