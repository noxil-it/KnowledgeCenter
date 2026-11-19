"""Gemeinsames für die Schnittstelle /api/v1.

Die Schnittstelle hat keine eigenen Regeln. Lesen geht über dieselben Funktionen wie die Seiten; Schreiben ruft, wo
es eine Seite der Oberfläche dafür gibt, deren Funktion auf (`call_page`). Damit gelten Prüfungen, Rechte,
Benachrichtigungen und Protokoll für einen API-Schlüssel genau wie für einen Benutzer am Bildschirm, und eine
Änderung an der Oberfläche gilt von selbst auch hier.
"""

import inspect
import re
from dataclasses import dataclass
from datetime import date, datetime

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict
from pydantic.fields import FieldInfo
from starlette.datastructures import FormData

from app.auth.deps import Forbidden
from app.auth.service import User

PREFIX = "/api/v1"


class Body(BaseModel):
    """Grundlage der Anfragen: unbekannte Felder sind ein Fehler, damit ein Tippfehler nicht still verloren geht."""
    model_config = ConfigDict(extra="forbid")


class Target(Body):
    """Eintrag einer Zielgruppe: alle, eine Abteilung, ein Standort, eine Gruppe oder ein Benutzer (Nummer)."""
    kind: str
    value: str = ""


def changed(body: BaseModel, *exclude: str) -> dict:
    """Die Felder, die die Anfrage nennt (PATCH: nur sie ändern sich). Was darin verschachtelt ist, kommt
    vollständig, mit den Vorgaben der nicht genannten Angaben."""
    full = body.model_dump()
    return {key: full[key] for key in body.model_fields_set if key not in exclude}


def on(flag: bool | None) -> str:
    """Ankreuzfeld, wie ein Formular es schickt."""
    return "on" if flag else ""


def iso(value: date | datetime | None) -> str:
    return value.isoformat() if value else ""


def day(value: str, what: str) -> date | None:
    """Datum aus der Adresse (?from=2026-01-01)."""
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        raise HTTPException(400, f"{what} ist kein gültiges Datum (JJJJ-MM-TT).") from None


def items(rows: list) -> dict:
    return {"count": len(rows), "items": rows}


class FormRequest:
    """Die Anfrage, wie eine Seite sie erwartet: mit den Angaben als abgesendetes Formular."""

    def __init__(self, request: Request, values: dict):
        self._request = request
        pairs = []
        for key, value in values.items():
            pairs.extend((key, str(v)) for v in (value if isinstance(value, list | tuple) else [value]))
        self._form = FormData(pairs)

    async def form(self) -> FormData:
        return self._form

    def __getattr__(self, name: str):
        return getattr(self._request, name)


@dataclass
class Done:
    """Was die Seite geantwortet hat: wohin sie weiterleitet und ihre Meldung."""
    location: str
    message: str
    new_id: int | None = None

    def number(self, pattern: str = "") -> int:
        """Nummer dessen, was die Seite angelegt hat: wie sie sie nennt, sonst aus der Adresse, auf die sie nach dem
        Speichern weiterleitet."""
        if self.new_id is not None:
            return self.new_id
        found = re.search(pattern, self.location) if pattern else None
        if found is None:
            raise HTTPException(500, "Gespeichert, aber die Nummer des Eintrags ließ sich nicht ermitteln.")
        return int(found.group(1))


def may(user: User, need: str) -> bool:
    return user.can(need) if "." in need else user.has(need)


async def call_page(handler, request: Request, user: User, values: dict | None = None, **path) -> Done:
    """Die Funktion einer Seite der Oberfläche mit diesen Angaben aufrufen, als hätte der Benutzer ihr Formular
    abgesendet. `values` sind die Formularfelder (Text; Ankreuzfelder mit `on()`; Listen als Liste), `path` die Teile
    der Adresse. Verlangt wird zusätzlich, was die Seite selbst verlangt: Ein Schlüssel darf über die Schnittstelle
    nie mehr als sein Konto an der Oberfläche. Lehnt die Seite die Angaben ab, wird daraus 400 mit ihrer Meldung."""
    values = {key: value for key, value in (values or {}).items() if value is not None}
    signature = inspect.signature(handler)
    guard = getattr(signature.parameters["user"].default, "dependency", None)
    if not may(user, guard.need):
        raise Forbidden
    kwargs = {}
    for name, parameter in signature.parameters.items():
        if name == "request":
            kwargs[name] = FormRequest(request, values)
        elif name == "user":
            kwargs[name] = user
        elif name in path:
            kwargs[name] = path[name]
        elif name in values:
            value = values[name]
            kwargs[name] = int(value) if parameter.annotation is int else value
        elif isinstance(parameter.default, FieldInfo):  # Form(""), File(None): die Vorgabe des Formularfelds
            kwargs[name] = parameter.default.default
        else:
            kwargs[name] = parameter.default
    response = await handler(**kwargs)
    flash = getattr(response, "flash", None) or {}
    if flash.get("kind") == "error":
        raise HTTPException(400, flash["text"])
    return Done(response.headers.get("location", ""), flash.get("text", ""), getattr(response, "new_id", None))
