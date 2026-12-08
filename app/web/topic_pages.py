"""Tätigkeitsfelder einer Person pflegen (C-146): die Person selbst (auch unter Mein Konto), ihre Führungskräfte und
Administratoren. Wer was darf, steht in app/topics.py."""

import logging
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request

from app import productindex, topics
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.web.common import redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.topics")
PAGE = "/taetigkeitsfelder"
READER = Depends(require("leser"))


def _back(target: str) -> str:
    """Zurück auf die Seite, von der die Person kam; nur Adressen dieser Anwendung."""
    return target if target.startswith("/") and not target.startswith("//") and "\\" not in target else "/konto"


async def _check(request: Request, user: User, email: str) -> str:
    """Name der Person; 404, wenn es sie nicht gibt, 403, wenn dieser Benutzer ihre Tätigkeitsfelder nicht pflegen darf."""
    email = email.strip().lower()
    async with request.app.state.engine.connect() as conn:
        name = await topics.person_name(conn, email) if email else None
        if name is None:
            raise HTTPException(404, "Diese Person gibt es nicht.")
        if not topics.may_edit(await topics.editable(conn, user), email):
            raise HTTPException(403, "Die Tätigkeitsfelder dieser Person pflegen sie selbst, ihre Führungskräfte "
                                     "und Administratoren.")
    return name


@router.get(PAGE)
async def edit_page(request: Request, email: str = "", zurueck: str = "", user: User = READER,
                    session: Session = Depends(current_session)):
    name = await _check(request, user, email)
    async with request.app.state.engine.connect() as conn:
        current = await topics.of(conn, email)
        own = await topics.own_email(conn, user.id) == email.strip().lower()
    return render(request, "topics.html", {
        "name": name, "email": email.strip().lower(), "topics": current, "own": own, "back": _back(zurueck),
        "max_topics": topics.MAX_TOPICS, "max_length": topics.MAX_LENGTH,
    }, session=session, active="account" if own else "")


@router.post(PAGE, dependencies=[Depends(csrf_protect)])
async def save(request: Request, email: str = Form(""), topic: list[str] = Form(default=[]), zurueck: str = Form(""),
               user: User = READER):
    await _check(request, user, email)
    chosen = topics.clean(topic)
    async with request.app.state.engine.begin() as conn:
        await topics.save(conn, email, chosen, user.id)
    log.info("Tätigkeitsfelder gespeichert", extra={"by": user.id, "count": len(chosen)})
    productindex.kick(request.app)
    return redirect(_back(zurueck), ok="Tätigkeitsfelder gespeichert.")


def edit_url(email: str, back: str) -> str:
    return f"{PAGE}?{urlencode({'email': email.lower(), 'zurueck': back})}"
