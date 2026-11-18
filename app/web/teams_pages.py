"""Verwaltung › Anbindungen › Teams-Kanäle: anlegen, ändern, löschen, Testnachricht (C-32)."""

import logging

from fastapi import APIRouter, Depends, Request
from sqlalchemy import text

from app import audit, teams
from app.auth.deps import csrf_protect, require
from app.auth.service import User
from app.connections import connection_url
from app.web.common import redirect

router = APIRouter(include_in_schema=False)
ADMIN = Depends(require("admin"))
BACK = connection_url("teams")
log = logging.getLogger("kc.teams")


async def _form(request: Request) -> tuple[str, str, list[str], bool]:
    form = await request.form()
    return (str(form.get("name", "")), str(form.get("url", "")), [str(t) for t in form.getlist("topics")],
            form.get("restricted") == "on")


@router.post("/verwaltung/teams", dependencies=[Depends(csrf_protect)])
async def add_channel(request: Request, user: User = ADMIN):
    name, url, topics, restricted = await _form(request)
    try:
        async with request.app.state.engine.begin() as conn:
            await teams.add_channel(conn, request.app.state.box, name, url, topics, restricted)
            await audit.record(conn, "kanal.angelegt", user, name.strip(), themen=[teams.TOPICS[t] for t in topics
                                                                                   if t in teams.TOPICS],
                               eingeschraenkte_zielgruppen=restricted)
    except teams.TeamsError as exc:
        return redirect(BACK, error=str(exc))
    return redirect(BACK, ok=f"Kanal „{name.strip()}“ angelegt. „Testnachricht“ prüft die Adresse.")


@router.post("/verwaltung/teams/{channel_id:int}", dependencies=[Depends(csrf_protect)])
async def update_channel(request: Request, channel_id: int, user: User = ADMIN):
    name, url, topics, restricted = await _form(request)
    try:
        async with request.app.state.engine.begin() as conn:
            await teams.update_channel(conn, request.app.state.box, channel_id, name, url, topics, restricted)
            await audit.record(conn, "kanal.geaendert", user, name.strip(), themen=[teams.TOPICS[t] for t in topics
                                                                                    if t in teams.TOPICS],
                               eingeschraenkte_zielgruppen=restricted, neue_adresse=bool(url.strip()))
    except teams.TeamsError as exc:
        return redirect(BACK, error=str(exc))
    return redirect(BACK, ok="Kanal gespeichert.")


@router.post("/verwaltung/teams/{channel_id:int}/loeschen", dependencies=[Depends(csrf_protect)])
async def delete_channel(request: Request, channel_id: int, user: User = ADMIN):
    async with request.app.state.engine.begin() as conn:
        name = (await conn.execute(text("DELETE FROM teams_channels WHERE id = :id RETURNING name"),
                                   {"id": channel_id})).scalar_one_or_none()
        if name is not None:
            await audit.record(conn, "kanal.geloescht", user, name)
    return redirect(BACK, ok="Kanal gelöscht." if name else None)


@router.post("/verwaltung/teams/{channel_id:int}/test", dependencies=[Depends(csrf_protect)])
async def test_channel(request: Request, channel_id: int, user: User = ADMIN):
    try:
        message = await teams.test_message(request.app, channel_id)
    except (RuntimeError, teams.TeamsError) as exc:
        return redirect(BACK, error=f"Testnachricht nicht angekommen: {exc}")
    return redirect(BACK, ok=message)
