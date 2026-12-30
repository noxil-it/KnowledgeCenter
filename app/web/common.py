"""Gemeinsames für die serverseitig gerenderten Seiten: Vorlagen, Filter, Meldungen, Weiterleitungen."""

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import quote, unquote

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from markupsafe import Markup
from pydantic import BeforeValidator

from app import catalogs, design, i18n, titles
from app.auth.deps import SIGNED_IN_COOKIE
from app.auth.service import ROLE_LABELS, ROLES, Session
from app.connections import TABS


def _blank_as(default):
    return BeforeValidator(lambda value: default if isinstance(value, str) and not value.strip() else value)


# Zahlen aus der Adresse (?abteilung=7). Ein leerer Wert (?abteilung=), wie ihn eine Auswahl mit „Abteilung …“ oder
# „ohne Vorlage“ beim Absenden schickt, zählt wie nicht angegeben statt als Fehler.
OptInt = Annotated[int | None, _blank_as(None)]
IntOrZero = Annotated[int, _blank_as(0)]

WEB_DIR = Path(__file__).parent


def local_target(target: str | None, fallback: str = "/") -> str:
    """Ziel innerhalb der Anwendung, sonst fallback: für jede Adresse, die aus der Anfrage kommt und als Verweis
    oder Weiterleitung zurückgeht. Browser lesen einen Rückstrich wie einen Schrägstrich und streichen Tab und
    Zeilenumbruch aus Adressen: Schrägstrich, Tab, Schrägstrich ist für sie der Anfang einer fremden Adresse (B-62)."""
    target = target or ""
    if (target.startswith("/") and not target.startswith("//") and "\\" not in target
            and not any(ch < " " or ch == "\x7f" for ch in target)):
        return target
    return fallback


STATIC_DIR = WEB_DIR / "static"
STATIC_VERSION = str(int(time.time()))  # hängt an den Asset-URLs, damit Browser nach einem Update neu laden
FLASH_COOKIE = "kc_flash"

templates = Jinja2Templates(directory=WEB_DIR / "templates")


def format_filesize(size: int | None) -> str:
    if size is None:
        return "–"
    for unit, factor in (("GB", 1 << 30), ("MB", 1 << 20), ("KB", 1 << 10)):
        if size >= factor:
            return f"{size / factor:.1f}".replace(".", ",") + f" {unit}"
    return f"{size} Bytes"


def format_datetime(value: datetime | None) -> str:
    return value.astimezone().strftime("%d.%m.%Y %H:%M") if value else "–"


BADGE_CLASSES = {"pdf": "badge-pdf", "xlsx": "badge-sheet", "docx": "badge-doc", "pptx": "badge-slide"}
STATUS_LABELS = {"pending": "wird indexiert", "ok": "durchsuchbar", "error": "Fehler", "skipped": "ohne Text"}


def _initials(name: str | None) -> str:
    """Anfangsbuchstaben des ersten und letzten Namensteils (Kreis im Benutzerbereich der Seitenleiste), ohne Titel."""
    parts = [p for p in titles.bare((name or "").replace(",", " ")).split() if p[:1].isalpha()]
    return "".join(p[0] for p in (parts[:1] + parts[-1:] if len(parts) > 1 else parts)).upper() or "?"


templates.env.filters["dt"] = format_datetime
templates.env.filters["date"] = lambda value: value.astimezone().strftime("%d.%m.%Y") if value else "–"
templates.env.filters["filesize"] = format_filesize
templates.env.filters["isodate"] = lambda value: f"{value[8:10]}.{value[5:7]}.{value[:4]}" if value and len(value) >= 10 else "–"
templates.env.filters["thousands"] = lambda value: f"{value:,}".replace(",", ".")
templates.env.filters["initials"] = _initials
templates.env.filters["money"] = catalogs.money  # Betrag in Cent, Währung: 1.234,50 €
templates.env.filters["fieldvalue"] = catalogs.field_text  # Wert eines eigenen Katalog-Felds (C-272)
templates.env.globals["badge_class"] = lambda ext: f"badge-ext {BADGE_CLASSES.get(ext, '')}".strip()  # Dateiendung: bleibt groß
templates.env.globals["role_labels"] = ROLE_LABELS
templates.env.globals["roles"] = ROLES
templates.env.globals["status_labels"] = STATUS_LABELS
# Reiter innerhalb der Verwaltung (Makro tab_bar in _tabs.html): Anbindungen, Benutzer und Rechte
templates.env.globals["connection_tabs"] = tuple((tab.key, tab.url, tab.title) for tab in TABS)
templates.env.globals["account_tabs"] = (
    ("benutzer", "/verwaltung/benutzer", "Benutzer"), ("gruppen", "/verwaltung/berechtigungen?ansicht=gruppen", "Gruppen"),
    ("rechte", "/verwaltung/berechtigungen", "Rechte"), ("module", "/verwaltung/berechtigungen?ansicht=module", "Module"),
    ("api", "/verwaltung/api-schluessel", "API-Schlüssel"))
# Unterpunkte der Verwaltung in der Seitenleiste: (Schlüssel, Adresse, Beschriftung, weitere Seiten des Punkts)
templates.env.globals["admin_nav"] = (
    ("admin", "/verwaltung", "Übersicht", ()),
    ("admin-users", "/verwaltung/benutzer", "Benutzer und Rechte", ("admin-access",)),
    ("admin-connections", "/verwaltung/anbindungen", "Anbindungen", ("admin-phones",)),
    ("admin-design", "/verwaltung/design", "Design", ()),
    ("admin-maintenance", "/verwaltung/wartung", "Wartung", ()),
    ("admin-audit", "/verwaltung/protokoll", "Protokoll", ()),
    ("admin-license", "/lizenz", "Lizenz", ()),
)


# Seitenleiste: Gruppe -> (Schlüssel, Adresse, Beschriftung, Modul)
NAV = (
    ("Intranet", (("start", "/", "Start", None), ("news", "/nachrichten", "Nachrichten", "nachrichten"),
                  ("board", "/brett", "Schwarzes Brett", "brett"),
                  ("spaces", "/bereiche", "Bereiche", "bereiche"), ("forms", "/umfragen", "Umfragen", "umfragen"),
                  ("requests", "/antraege", "Anträge", "antraege"),
                  ("phones", "/telefonliste", "Telefonliste", "telefonliste"),
                  ("owners", "/dateneigentuemer", "Dateneigentümer", "dateneigentuemer"),
                  ("permreq", "/berechtigungsantraege", "Berechtigungsanträge", "berechtigungsantraege"),
                  ("it", "/it-infrastruktur", "IT-Infrastruktur", "it"),
                  ("notifications", "/mitteilungen", "Mitteilungen", None))),
    ("Wissen", (("search", "/suchen", "Fragen & Suchen", "suche"), ("files", "/dokumente", "Dokumente", "dokumente"),
                ("org", "/organigramm", "Organigramm", "organigramm"), ("processes", "/prozesse", "Prozesse", "prozesse"),
                ("reviews", "/ueberpruefungen", "Überprüfungen", "ueberpruefungen"),
                ("acks", "/kenntnisnahme", "Kenntnisnahme", "kenntnisnahme"),
                ("actions", "/massnahmen", "Maßnahmen", "massnahmen"))),
)


# Englische Oberfläche (app/i18n.py): dieselben Vorlagen, beim Laden übersetzt; Filter und Werte wie die deutsche
templates_en = Jinja2Templates(directory=WEB_DIR / "templates")
templates_en.env.loader = i18n.TranslatingLoader(templates.env.loader, i18n.lookup_en)
templates_en.env.filters.update(templates.env.filters)
templates_en.env.globals.update(templates.env.globals)
templates.env.filters["t"] = lambda value: value
templates_en.env.filters["t"] = i18n.t
templates_en.env.filters["money"] = lambda cents, currency="": catalogs.money(cents, currency, english=True)
templates_en.env.filters["fieldvalue"] = lambda field: catalogs.field_text(field, english=True)
templates_en.env.globals["js_texts"] = i18n.js_texts()  # Texte, die app.js selbst einsetzt (base.html)
for _name in ("connection_tabs", "account_tabs", "admin_nav"):  # (Schlüssel, Adresse, Beschriftung, …)
    templates_en.env.globals[_name] = tuple((item[0], item[1], i18n.t(item[2]), *item[3:])
                                            for item in templates.env.globals[_name])


def language(request: Request, session: Session | None = None) -> str:
    """Sprache dieser Anfrage: am Konto gewählt, sonst im Browser gemerkt (Cookie), sonst die des Browsers."""
    chosen = session.user.lang if session else ""
    return i18n.pick(request.headers.get("accept-language", ""), chosen or request.cookies.get(i18n.COOKIE, ""))


def user_language(request: Request, user) -> str:
    """Sprache für eine Antwort ohne Seite (JSON, CSV): wie language, mit dem Konto statt der Sitzung."""
    return i18n.pick(request.headers.get("accept-language", ""),
                     (user.lang if user is not None else "") or request.cookies.get(i18n.COOKIE, ""))


def checks_response(request: Request, user, checks: list[dict]) -> JSONResponse:
    """Ergebnis von „Verbindung testen“ (Beschriftung, in Ordnung, Meldung) in der Sprache der Person."""
    lang = user_language(request, user)
    return JSONResponse({"checks": [{**check, "label": i18n.t(check["label"], lang),
                                     "message": i18n.t(check["message"], lang)} for check in checks]})


def templates_for(request: Request, session: Session | None = None) -> Jinja2Templates:
    return templates_en if language(request, session) == "en" else templates


def nav_for(session: Session | None) -> list[tuple[str, list[tuple[str, str, str]]]]:
    """Die Reiter, die diese Person sieht: Das Modul muss für sie offen sein; IT-Infrastruktur braucht das Recht
    dazu, Überprüfungen zeigt sich nur, wer damit zu tun hat (verantwortlich, Prüfer oder mit dem Recht, sie
    einzurichten)."""
    if session is None:
        return []
    user = session.user
    groups = []
    for label, items in NAV:
        shown = [(key, href, text_) for key, href, text_, module in items
                 if (module is None or user.sees(module))
                 and (key != "it" or user.can("it.view"))
                 and (key != "reviews" or session.has_reviews or user.can("docs.responsible"))]
        if shown:
            groups.append((label, shown))
    return groups


def render(request: Request, name: str, context: dict | None = None, *, session: Session | None = None,
           active: str = "", status_code: int = 200, fresh: bool = False) -> HTMLResponse:
    """Seite rendern. Eine wartende Meldung (siehe redirect) wird angezeigt und danach verworfen.

    `fresh`: Der Browser hebt die Seite nicht auf und lädt sie beim Zurückgehen neu (Seiten, deren Stand sich durch
    einen Klick weiter ändert, etwa „Neu“ bei Nachrichten)."""
    flash = None
    raw = request.cookies.get(FLASH_COOKIE)
    if raw:
        try:
            flash = json.loads(unquote(raw))
        except ValueError:
            flash = None
    lang = language(request, session)
    nav_groups = nav_for(session)
    if lang == "en":
        nav_groups = [(i18n.t(label), [(key, href, i18n.t(text_)) for key, href, text_ in items])
                      for label, items in nav_groups]
        if flash and isinstance(flash.get("text"), str):
            flash = {**flash, "text": i18n.t(flash["text"])}
    values = {
        "lang": lang, "languages": i18n.LANGS,
        "active": active, "v": STATIC_VERSION, "version": request.app.state.version if session else "", "flash": flash,
        "user": session.user if session else None, "csrf_token": session.csrf_token if session else "",
        "unread": session.unread if session else 0,
        "news_unread": session.news_unread if session else 0,
        "design_css": Markup(design.css_for(request.app.state.settings)),
        "theme_color": request.app.state.settings.design_sidebar or design.DEFAULT_SIDEBAR,
        "theme_pref": session.user.theme if session else "",  # leer: der Browser nimmt seine gemerkte Wahl
        "nav_groups": nav_groups,
        # Namen der Standardgruppen (Leser, Redakteure, Administratoren), wie die Verwaltung sie genannt hat
        "role_labels": getattr(request.app.state, "group_labels", None) or ROLE_LABELS,
        "fresh": fresh,
        **(context or {}),
    }
    chosen = templates_en if lang == "en" else templates
    response = chosen.TemplateResponse(request, name, values, status_code=status_code)
    if raw:
        response.delete_cookie(FLASH_COOKIE)
    if fresh:
        response.headers["Cache-Control"] = "no-store"
    if session is not None and request.cookies.get(SIGNED_IN_COOKIE) != "1":
        # Sitzung von vor 0.152.0 oder der Merker wurde gelöscht: nachtragen (B-77)
        settings = request.app.state.settings
        response.set_cookie(SIGNED_IN_COOKIE, "1", max_age=settings.session_hours * 3600, samesite="lax",
                            secure=settings.cookie_secure)
    return response


def redirect(url: str, *, ok: str | None = None, error: str | None = None, new_id: int | None = None) -> RedirectResponse:
    """Nach einem Formular zurück auf eine Seite (POST-Redirect-GET), optional mit einer Meldung. `new_id`: Nummer
    dessen, was eben angelegt wurde, wenn die Adresse sie nicht nennt; die Schnittstelle (app/api/v1) antwortet damit."""
    response = RedirectResponse(url, status_code=303)
    response.flash = {"kind": "ok" if ok else "error", "text": ok or error} if ok or error else None
    response.new_id = new_id
    if ok or error:
        value = quote(json.dumps({"kind": "ok" if ok else "error", "text": ok or error}))
        response.set_cookie(FLASH_COOKIE, value, max_age=60, httponly=True, samesite="lax")
    return response
