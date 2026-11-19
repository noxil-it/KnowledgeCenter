"""Dateneigentümer: Orte (Verzeichnisse, SharePoint-Seiten, Teams, Gruppen) mit ihren Eigentümern lesen, eintragen
und ändern. Bei Orten aus Microsoft 365 bleiben Name, Art und Adresse, wie der Abgleich sie liefert; ergänzen
lassen sich Eigentümer von Hand, Bemerkung und Ausblenden."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import text
from starlette.datastructures import FormData

from app import audit, owners
from app.api.v1.common import PREFIX, Body, changed, items
from app.auth.deps import require
from app.auth.service import User
from app.web import owner_pages as pages

router = APIRouter(prefix=f"{PREFIX}/owners", tags=["Dateneigentümer"])
READER = Depends(require("leser"))
EDITOR = Depends(require("owners.edit"))
Kind = Literal["verzeichnis", "sharepoint", "team", "gruppe"]


class Owner(Body):
    name: str
    email: str = ""
    phone: str = ""


class LocationIn(Body):
    name: str
    kind: Kind = "verzeichnis"
    path: str = ""
    note: str = ""
    hidden: bool = False
    owners: list[Owner] = []


class LocationChange(Body):
    name: str | None = None
    kind: Kind | None = None
    path: str | None = None
    note: str | None = None
    hidden: bool | None = None
    owners: list[Owner] | None = None  # ersetzt die von Hand eingetragenen Eigentümer


def _out(row: dict) -> dict:
    return {"id": row["id"], "source": row["source"], "kind": row["kind"], "name": row["name"], "path": row["path"],
            "note": row["note"], "hidden": row["hidden"],
            "owners": [{key: o[key] for key in ("name", "email", "phone", "mobile", "source")} for o in row["owners"]]}


async def _rows(request: Request, user: User) -> list[dict]:
    """Die Einträge, wie die Liste sie zeigt; ausgeblendete nur für die, die eintragen dürfen."""
    async with request.app.state.engine.connect() as conn:
        rows = await owners.list_rows(conn, request.app.state.settings, editor=False)
    return [r for r in rows if not r["hidden"] or user.can("owners.edit")]


async def _one(request: Request, location_id: int, user: User) -> dict:
    row = next((r for r in await _rows(request, user) if r["id"] == location_id), None)
    if row is None:
        raise HTTPException(404, "Diesen Eintrag gibt es nicht.")
    return _out(row)


def _checked(values: dict, people: list[dict]) -> tuple[dict, list[dict]]:
    """Dieselbe Prüfung wie das Formular der Oberfläche."""
    form = FormData([("kind", values["kind"]), ("name", values["name"]), ("path", values["path"]),
                     ("note", values["note"]), *([("hidden", "on")] if values["hidden"] else []),
                     *[pair for o in people for pair in (("owner_name", o["name"]), ("owner_email", o["email"]),
                                                         ("owner_phone", o["phone"]))]])
    try:
        return pages._values(form), pages._owners(form)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


async def _save(request: Request, location_id: int | None, values: dict, people: list[dict], user: User) -> int:
    values, people = _checked(values, people)
    async with request.app.state.engine.begin() as conn:
        saved = await owners.save(conn, location_id, values, people, user.id)
        if saved is None:
            raise HTTPException(404, "Diesen Eintrag gibt es nicht.")
        name = (await conn.execute(text("SELECT name FROM data_locations WHERE id = :l"), {"l": saved})).scalar_one()
        await audit.record(conn, "dateneigentuemer.geaendert", user, name, eigentuemer=[p["name"] for p in people],
                           ausgeblendet=values["hidden"] or None)
    return saved


@router.get("", summary="Dateneigentümer lesen")
async def list_locations(request: Request, q: str = "", kind: Kind | None = None, user: User = READER):
    """`q` sucht in Ort, Adresse, Bemerkung und Eigentümern; `kind` grenzt auf eine Art ein."""
    words = q.lower().split()
    return items([_out(r) for r in await _rows(request, user)
                  if (kind is None or r["kind"] == kind) and all(w in r["text"] for w in words)])


@router.get("/{location_id}", summary="Einen Ort mit seinen Eigentümern lesen")
async def get_location(request: Request, location_id: int, user: User = READER):
    return await _one(request, location_id, user)


@router.post("", status_code=201, summary="Ort mit Eigentümern eintragen")
async def create_location(request: Request, body: LocationIn, user: User = EDITOR):
    values = body.model_dump()
    return await _one(request, await _save(request, None, values, values.pop("owners"), user), user)


@router.patch("/{location_id}", summary="Ort oder Eigentümer ändern")
@router.put("/{location_id}", include_in_schema=False)
async def update_location(request: Request, location_id: int, body: LocationChange, user: User = EDITOR):
    """Nur die angegebenen Felder ändern sich; `owners` ersetzt alle von Hand eingetragenen Eigentümer."""
    current = await _one(request, location_id, user)
    values = {**current, **changed(body)}
    if body.owners is not None:
        people = values["owners"]
    else:  # die von Hand eingetragenen bleiben, wie sie gespeichert sind (ohne die Nummern aus der Telefonliste)
        async with request.app.state.engine.connect() as conn:
            people = [o for o in (await owners.load(conn, location_id))["owners"] if o["source"] == "hand"]
    await _save(request, location_id, values, people, user)
    return await _one(request, location_id, user)


@router.delete("/{location_id}", status_code=204, summary="Von Hand eingetragenen Ort löschen")
async def delete_location(request: Request, location_id: int, user: User = EDITOR):
    async with request.app.state.engine.begin() as conn:
        name = (await conn.execute(text("DELETE FROM data_locations WHERE id = :l AND source = 'hand' RETURNING name"),
                                   {"l": location_id})).scalar_one_or_none()
        if name is None:
            raise HTTPException(404, "Diesen Eintrag gibt es nicht oder er kommt aus Microsoft 365.")
        await audit.record(conn, "dateneigentuemer.geloescht", user, name)
