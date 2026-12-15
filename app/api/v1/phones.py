"""Telefonliste lesen und Einträge von Hand pflegen. Einträge aus Microsoft 365 oder Active Directory ändert nur
das Verzeichnis; die Schnittstelle liefert sie, schreibt sie aber nicht."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request

from app import phones, topics
from app.api.v1.common import PREFIX, Body, call_page, changed, items
from app.auth.deps import require
from app.auth.service import User
from app.web import phone_pages as pages

router = APIRouter(prefix=f"{PREFIX}/phones", tags=["Telefonliste"])
READER = Depends(require("leser"))
EDITOR = Depends(require("phones.edit"))
FIELDS = ("kind", "name", "honorific", "title", "company", "department", "location", "landline", "mobile", "speed_dial", "fax",
          "email")


class EntryIn(Body):
    name: str
    kind: Literal["person", "raum", "funktion"] = "person"
    honorific: str = ""
    title: str = ""
    company: str = ""
    department: str = ""
    location: str = ""
    landline: str = ""
    mobile: str = ""
    speed_dial: str = ""
    fax: str = ""
    email: str = ""


class EntryChange(Body):
    name: str | None = None
    kind: Literal["person", "raum", "funktion"] | None = None
    honorific: str | None = None
    title: str | None = None
    company: str | None = None
    department: str | None = None
    location: str | None = None
    landline: str | None = None
    mobile: str | None = None
    speed_dial: str | None = None
    fax: str | None = None
    email: str | None = None


def _out(row: dict) -> dict:
    return {"id": row["id"], **{key: row[key] for key in FIELDS}, "extension": row["ext"], "source": row["source"],
            "editable": row["hand"], "topics": row["topics"]}


async def _rows(request: Request, user: User) -> list[dict]:
    async with request.app.state.engine.connect() as conn:
        return await phones.list_rows(conn, request.app.state.settings, user.id, with_topics=user.sees(topics.MODULE))


async def _one(request: Request, entry_id: int, user: User) -> dict:
    row = next((r for r in await _rows(request, user) if r["id"] == entry_id), None)
    if row is None:
        raise HTTPException(404, "Diesen Eintrag gibt es nicht.")
    return _out(row)


@router.get("", summary="Telefonliste lesen")
async def list_entries(request: Request, q: str = "", source: Literal["", "m365", "ldap", "hand"] = "",
                       user: User = READER):
    """`q` sucht in Name, Funktion, Firma, Abteilung, Standort, Kurzwahl, Nummern und Tätigkeitsfeldern; `source`
    grenzt auf eine Herkunft ein. `topics` sind die Tätigkeitsfelder der Person (lesen; pflegen nur in der Oberfläche; leer, wenn das
    Modul „Tätigkeitsfelder“ für das Konto des Schlüssels zu ist)."""
    words = q.lower().split()
    rows = [r for r in await _rows(request, user)
            if (not source or r["source"] == source) and all(w in r["text"] for w in words)]
    return items([_out(r) for r in phones.sort_rows(rows, "name", False)])


@router.get("/{entry_id}", summary="Einen Eintrag lesen")
async def get_entry(request: Request, entry_id: int, user: User = READER):
    return await _one(request, entry_id, user)


@router.post("", status_code=201, summary="Eintrag von Hand anlegen")
async def create_entry(request: Request, body: EntryIn, user: User = EDITOR):
    done = await call_page(pages.save_entry, request, user, body.model_dump())
    return await _one(request, done.number(r"eintrag=(\d+)"), user)


@router.patch("/{entry_id}", summary="Eintrag von Hand ändern")
@router.put("/{entry_id}", include_in_schema=False)
async def update_entry(request: Request, entry_id: int, body: EntryChange, user: User = EDITOR):
    current = await _one(request, entry_id, user)
    values = {**{k: current[k] for k in FIELDS}, **changed(body)}
    await call_page(pages.save_entry, request, user, values, entry_id=entry_id)
    return await _one(request, entry_id, user)


@router.delete("/{entry_id}", status_code=204, summary="Eintrag von Hand löschen")
async def delete_entry(request: Request, entry_id: int, user: User = EDITOR):
    await call_page(pages.delete_entry, request, user, entry_id=entry_id)
