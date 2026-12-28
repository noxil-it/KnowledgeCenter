"""Verwaltung › Benutzer und Rechte: Gruppen (auch die Standardgruppen), Rechte und Module."""

import logging
from collections import Counter

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import access, audience, audit, productindex, topics
from app.accounts import ldap_groups
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.digits import is_number
from app.m365 import list_groups
from app.web.common import redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.access")
PAGE = "/verwaltung/berechtigungen"
GROUPS = "/verwaltung/gruppen"
ADMIN = Depends(require("admin"))
VIEWS = (("rechte", "Rechte"), ("gruppen", "Gruppen"), ("module", "Module"))


async def _directory_groups(request: Request, conn) -> list[dict]:
    """Gruppen aus dem Verzeichnis zur Auswahl: die aus Microsoft 365 und die aus dem Active Directory, dazu alle,
    die Benutzer bei der Anmeldung mitgebracht haben. Je Gruppe: key (klein geschrieben, wie am Konto abgelegt),
    name, source (woher) und label (der Name, bei gleichen Namen mit Herkunft oder Kennung: eindeutig)."""
    found: dict[str, dict] = {}
    for source, groups in (("Microsoft 365", await list_groups(request.app)),
                           ("Active Directory", await ldap_groups(request.app))):
        for key, name in groups or []:
            found.setdefault(key.lower(), {"key": key.lower(), "name": name, "source": source})
    for key in (await conn.execute(text("SELECT DISTINCT unnest(groups) FROM users ORDER BY 1"))).scalars():
        found.setdefault(key, {"key": key, "name": key, "source": ""})
    groups = sorted(found.values(), key=lambda g: (g["name"].lower(), g["source"], g["key"]))
    for g in groups:
        g["label"] = g["name"]
    # gleiche Namen: erst die Herkunft dazu, dann der Anfang der Kennung
    for longer in (lambda g: f"{g['name']} ({g['source']})" if g["source"] else g["name"],
                   lambda g: f"{g['label']} [{g['key'][:8]}]"):
        seen = Counter(g["label"].lower() for g in groups)
        for g in groups:
            if seen[g["label"].lower()] > 1:
                g["label"] = longer(g)
    return groups


@router.get(PAGE)
async def access_page(request: Request, ansicht: str = "rechte", user: User = ADMIN,
                      session: Session = Depends(current_session)):
    view = ansicht if ansicht in dict(VIEWS) else "rechte"
    async with request.app.state.engine.connect() as conn:
        groups = await access.groups(conn)
        grants = await access.grants(conn)
        states = await access.module_states(conn)
        people = (await conn.execute(text(
            "SELECT id, display_name FROM users WHERE active ORDER BY lower(plain_name)"))).mappings().all()
        directory = await _directory_groups(request, conn) if view == "gruppen" else []
        departments = (await audience.choices(conn))["abteilung"] if view != "gruppen" else []
    linked = {d["key"] for g in groups for d in g["directory"]}
    return render(request, "access.html", {
        "view": view, "views": VIEWS, "groups": groups, "grants": grants, "people": people,
        "rights": [{"key": key, "module": access.RIGHT_AREAS[module], "label": label} for key, module, label in access.RIGHTS],
        "modules": [{"key": key, "label": label, "state": states.get(key, "an")} for key, label in access.MODULES],
        "states": access.STATES,
        # Rechte vergibt man an Gruppen und Benutzer; Administratoren haben ohnehin alle
        "grant_groups": [g for g in groups if g["system_key"] != "admin"],
        "directory": [g for g in directory if g["key"] not in linked], "departments": departments,
    }, session=session, active="admin-access")


def _right(key: str) -> str:
    if key in access.RIGHT_KEYS or (key.startswith("modul.") and key[6:] in access.MODULE_LABELS):
        return key
    raise HTTPException(404, "Dieses Recht gibt es nicht.")


def _right_label(key: str) -> str:
    if key.startswith("modul."):
        return f"Testbetrieb: {access.MODULE_LABELS.get(key[6:], key)}"
    return next((label for k, _module, label in access.RIGHTS if k == key), key)


async def _holder(conn, kind: str, value: str) -> str:
    """Wem ein Recht gehört, lesbar fürs Protokoll."""
    if kind == "gruppe" and is_number(value):
        name = (await conn.execute(text("SELECT name FROM user_groups WHERE id = :i"), {"i": int(value)})).scalar()
        return f"Gruppe {name or value}"
    if kind == "benutzer" and is_number(value):
        name = (await conn.execute(text("SELECT username FROM users WHERE id = :i"), {"i": int(value)})).scalar()
        return f"Benutzer {name or value}"
    if kind == "abteilung":
        return f"Abteilung {value}"
    return f"{kind} {value}"


def _back(key: str) -> str:
    return f"{PAGE}?ansicht=module#{key[6:]}" if key.startswith("modul.") else f"{PAGE}#{key}"


@router.post(PAGE + "/recht", dependencies=[Depends(csrf_protect)])
async def add_grant(request: Request, right_key: str = Form(""), target: str = Form(""), user: User = ADMIN):
    key = _right(right_key)
    kind, _, value = target.partition(":")
    async with request.app.state.engine.begin() as conn:
        if kind == "abteilung":  # nur Abteilungen, die es in Organigramm oder Telefonliste gibt, in deren Schreibweise
            wanted = " ".join(value.split()).lower()
            value = next((d for d in (await audience.choices(conn))["abteilung"] if d.lower() == wanted), "")
            known = bool(value)
        else:
            known = is_number(value) and (
                (kind == "gruppe" and (await conn.execute(text(
                    "SELECT 1 FROM user_groups WHERE id = :i AND system_key <> 'admin'"), {"i": int(value)})).first())
                or (kind == "benutzer" and (await conn.execute(text("SELECT 1 FROM users WHERE id = :i"), {"i": int(value)})).first()))
        if not known:
            return redirect(_back(key), error="Bitte eine Gruppe, Abteilung oder Person wählen.")
        await conn.execute(text("INSERT INTO right_grants (right_key, kind, value) VALUES (:r, :k, :v) "
                                "ON CONFLICT DO NOTHING"), {"r": key, "k": kind, "v": value})
        await audit.record(conn, "recht.geaendert", user, _right_label(key), vergeben_an=await _holder(conn, kind, value))
    log.info("Recht vergeben", extra={"by": user.id, "recht": key, "art": kind})
    return redirect(_back(key))


@router.post(PAGE + "/recht/entfernen", dependencies=[Depends(csrf_protect)])
async def remove_grant(request: Request, right_key: str = Form(""), kind: str = Form(""), value: str = Form(""),
                       user: User = ADMIN):
    key = _right(right_key)
    async with request.app.state.engine.begin() as conn:
        done = await conn.execute(text("DELETE FROM right_grants WHERE right_key = :r AND kind = :k AND value = :v"),
                                  {"r": key, "k": kind, "v": value})
        if done.rowcount:
            await audit.record(conn, "recht.geaendert", user, _right_label(key),
                               entzogen=await _holder(conn, kind, value))
    log.info("Recht entzogen", extra={"by": user.id, "recht": key, "art": kind})
    return redirect(_back(key))


@router.post(PAGE + "/modul/{key}", dependencies=[Depends(csrf_protect)])
async def set_module(request: Request, key: str, state: str = Form(""), user: User = ADMIN):
    if key not in access.MODULE_LABELS or state not in dict(access.STATES):
        raise HTTPException(404, "Dieses Modul gibt es nicht.")
    async with request.app.state.engine.begin() as conn:
        await conn.execute(text("INSERT INTO modules (key, state) VALUES (:k, :s) "
                                "ON CONFLICT (key) DO UPDATE SET state = EXCLUDED.state"), {"k": key, "s": state})
        await audit.record(conn, "modul.geaendert", user, access.MODULE_LABELS[key], stand=dict(access.STATES)[state])
    log.info("Modul umgestellt", extra={"by": user.id, "modul": key, "stand": state})
    if key == topics.MODULE:  # Tätigkeitsfelder stehen nur bei „an“ im Index: gleich angleichen
        productindex.kick(request.app)
    return redirect(f"{PAGE}?ansicht=module#{key}", ok=f"{access.MODULE_LABELS[key]}: {dict(access.STATES)[state]}.")


# --- Gruppen ------------------------------------------------------------------------------------------

@router.post(GROUPS, dependencies=[Depends(csrf_protect)])
async def add_group(request: Request, name: str = Form(""), directory: str = Form(""), user: User = ADMIN):
    """Gruppe von Hand anlegen oder aus dem Verzeichnis übernehmen (`directory`: „Schlüssel|Name“)."""
    key, _, label = directory.partition("|")
    name = " ".join((name or label).split())[:80]
    if not name:
        return redirect(f"{PAGE}?ansicht=gruppen", error="Bitte einen Namen angeben oder eine Gruppe wählen.")
    try:
        async with request.app.state.engine.begin() as conn:
            group_id = (await conn.execute(text("INSERT INTO user_groups (name) VALUES (:n) RETURNING id"),
                                           {"n": name})).scalar_one()
            if key.strip():
                await access.set_directory(conn, group_id, [(key, label)])
            await audit.record(conn, "gruppe.angelegt", user, name, verzeichnisgruppe=label.strip() if key else "")
    except IntegrityError:
        return redirect(f"{PAGE}?ansicht=gruppen", error="Eine Gruppe mit diesem Namen gibt es schon.")
    log.info("Gruppe angelegt", extra={"by": user.id, "group_id": group_id, "verzeichnis": bool(key)})
    return redirect(f"{GROUPS}/{group_id}")


async def _group(conn, group_id: int) -> dict:
    row = (await conn.execute(text("SELECT * FROM user_groups WHERE id = :g"), {"g": group_id})).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Diese Gruppe gibt es nicht.")
    return dict(row)


@router.get(GROUPS + "/{group_id:int}")
async def group_page(request: Request, group_id: int, user: User = ADMIN, session: Session = Depends(current_session)):
    async with request.app.state.engine.connect() as conn:
        group = await _group(conn, group_id)
        people = (await conn.execute(text(
            "SELECT u.id, u.display_name, u.active, EXISTS (SELECT 1 FROM user_group_members m WHERE m.group_id = :g "
            "AND m.user_id = u.id) AS by_hand, EXISTS (SELECT 1 FROM user_group_directory gd WHERE gd.group_id = :g "
            "AND gd.directory_key = ANY(u.groups)) AS by_directory, "
            f"EXISTS (SELECT 1 FROM user_group_departments ga WHERE ga.group_id = :g AND lower(ga.department) = "
            f"lower({access.DEPARTMENT_SQL})) AS by_department, "
            "(:s = 'leser' OR u.role = :s) AS standard "  # Standardgruppe: wer am Konto so eingetragen ist
            "FROM users u WHERE u.active ORDER BY lower(u.plain_name)"),
            {"g": group_id, "s": group["system_key"]})).mappings().all()
        directory = await _directory_groups(request, conn) if not group["system_key"] else []
        linked = (await access.directory_links(conn, group_id)).get(group_id, [])
        own = (await access.group_departments(conn)).get(group_id, [])
        departments = (await audience.choices(conn))["abteilung"] if not group["system_key"] else []
        used = (await conn.execute(text(
            "SELECT right_key FROM right_grants WHERE kind = 'gruppe' AND value = :v ORDER BY 1"),
            {"v": str(group_id)})).scalars().all()
    labels = {key: label for key, _module, label in access.RIGHTS}
    return render(request, "access_group.html", {
        "group": group, "people": people, "directory": directory, "linked": linked,
        "own_departments": own, "departments": departments,
        "used": [labels.get(key) or f"Testbetrieb: {access.MODULE_LABELS.get(key[6:], key)}" for key in used],
    }, session=session, active="admin-access")


@router.post(GROUPS + "/{group_id:int}", dependencies=[Depends(csrf_protect)])
async def save_group(request: Request, group_id: int, name: str = Form(""), description: str = Form(""),
                     user: User = ADMIN):
    """Gruppen aus dem Verzeichnis: `directory_key` je Gruppe (mit `directory_label` an derselben Stelle als Name),
    dazu `directory_new`, was noch im Eingabefeld stand (ein Name aus der Auswahl oder ein Name aus dem Active
    Directory). Abteilungen: `department` je Abteilung, auch das Eingabefeld heißt so."""
    form = await request.form()
    members = [int(v) for v in form.getlist("members") if is_number(str(v))]
    keys = [str(v).strip() for v in form.getlist("directory_key")]
    labels = [str(v).strip() for v in form.getlist("directory_label")]
    typed = " ".join(str(form.get("directory_new") or "").split())
    departments = [str(v) for v in form.getlist("department")]
    name = " ".join(name.split())[:80]
    if not name:
        return redirect(f"{GROUPS}/{group_id}", error="Bitte einen Namen angeben.")
    try:
        async with request.app.state.engine.begin() as conn:
            group = await _group(conn, group_id)
            if group["system_key"]:
                # Standardgruppe: Name und Beschreibung. Wer dazugehört, steht am Konto (Benutzer) oder kommt aus dem
                # Verzeichnis (Anbindungen › Anmeldung)
                await conn.execute(text("UPDATE user_groups SET name = :n, description = :d WHERE id = :g"),
                                   {"n": name, "d": description.strip()[:300], "g": group_id})
                await audit.record(conn, "gruppe.geaendert", user, name, vorher=group["name"])
                request.app.state.group_labels = None  # der neue Name gilt ab der nächsten Seite überall
                log.info("Standardgruppe geändert", extra={"by": user.id, "group_id": group_id})
                return redirect(f"{PAGE}?ansicht=gruppen", ok="Gruppe gespeichert.")
            await conn.execute(text("UPDATE user_groups SET name = :n, description = :d WHERE id = :g"),
                               {"n": name, "d": description.strip()[:300], "g": group_id})
            entries = [(key, labels[i] if i < len(labels) else "") for i, key in enumerate(keys) if key]
            if typed or any(not label for _key, label in entries):
                # Namen nachschlagen: für Schlüssel ohne Namen (Schnittstelle) und für das, was im Feld stand
                known = await _directory_groups(request, conn)
                by_key = {g["key"]: g["label"] for g in known}
                by_label = {g["label"].lower(): g for g in known}
                entries = [(key, label or by_key.get(key.lower(), "")) for key, label in entries]
                if typed:
                    hit = by_label.get(typed.lower())
                    entries.append((hit["key"], hit["label"]) if hit else (typed, typed))
            linked = await access.set_directory(conn, group_id, entries)
            departments = await access.set_departments(conn, group_id, departments)
            await conn.execute(text("DELETE FROM user_group_members WHERE group_id = :g"), {"g": group_id})
            await conn.execute(text("INSERT INTO user_group_members (group_id, user_id) SELECT :g, id FROM users "
                                    "WHERE id = ANY(:ids)"), {"g": group_id, "ids": members})
            names = (await conn.execute(text("SELECT username FROM users WHERE id = ANY(:ids) ORDER BY 1"),
                                        {"ids": members})).scalars().all()
            await audit.record(conn, "gruppe.geaendert", user, name, mitglieder=list(names) or "keine",
                               verzeichnisgruppen=linked or "keine", abteilungen=departments or "keine")
    except IntegrityError:
        return redirect(f"{GROUPS}/{group_id}", error="Eine Gruppe mit diesem Namen gibt es schon.")
    log.info("Gruppe geändert", extra={"by": user.id, "group_id": group_id, "mitglieder": len(members)})
    return redirect(f"{PAGE}?ansicht=gruppen", ok="Gruppe gespeichert.")


@router.post(GROUPS + "/{group_id:int}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_group(request: Request, group_id: int, user: User = ADMIN):
    async with request.app.state.engine.begin() as conn:
        group = await _group(conn, group_id)
        if group["system_key"]:
            return redirect(f"{GROUPS}/{group_id}", error="Die Standardgruppen lassen sich umbenennen, aber nicht löschen.")
        await conn.execute(text("DELETE FROM right_grants WHERE kind = 'gruppe' AND value = :v"), {"v": str(group_id)})
        await audit.record(conn, "gruppe.geloescht", user, group["name"])
        await conn.execute(text("DELETE FROM user_groups WHERE id = :g"), {"g": group_id})
    log.info("Gruppe gelöscht", extra={"by": user.id, "group_id": group_id})
    return redirect(f"{PAGE}?ansicht=gruppen", ok="Gruppe gelöscht; ihre Rechte sind entzogen.")
