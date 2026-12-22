"""Schwarzes Brett als Anzeige (C-234–C-236): Seiten, die nacheinander gezeigt werden – im Reiter und, ohne
Anmeldung, auf Bildschirmen.

- Eine **Seite** (`board_slides`) ist eine Darstellung mit eigener Dauer. Sie besteht aus **Fenstern**
  (`board_windows`): Rechtecken in Prozent der Fläche, frei angeordnet. Die Seiten laufen in ihrer Reihenfolge und
  beginnen danach von vorn; eine Seite lässt sich abschalten und auf einen Zeitraum begrenzen.
- Ein Fenster zeigt eine **Datei** (PDF, Word, Excel, PowerPoint, Bild), eine **Webseite** oder einen **Text**.
  Der Editor lädt eine Datei sofort hoch (`add_file`); sie gehört erst mit dem Speichern der Seite zu ihrem Fenster.
  Was nie gespeichert wird, räumt `purge` nach einem Tag weg.
  Dateien wandelt der Indexer in Seitenbilder um (`board_files`, `board_file_pages`; siehe indexer/render.py);
  mehrseitige blättern mit eigener Dauer je Seite (`page_seconds`). Bei Excel lässt sich ein Blatt oder ein Bereich
  wählen.
- **Dauer**: Eine Seite steht nie kürzer, als ihr längstes mehrseitiges Dokument braucht (Sekunden je Seite mal
  Seiten). Wer kürzer einträgt, bekommt die Dauer angehoben; kommt die Seitenzahl erst mit dem Umwandeln, hebt der
  Indexer an.
- Die **Anzeige ohne Anmeldung** gibt es nur, solange eine Adresse erzeugt ist (`board_displays`): Sie enthält ein
  Kennzeichen, das sich nicht raten lässt, und lässt sich neu erzeugen oder abschalten.

Verwalten darf, wer das Recht `board.edit` hat; alle anderen, für die das Modul offen ist, sehen das Brett.
"""

import hashlib
import json
import re
import secrets
from datetime import date
from urllib.parse import urlsplit

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

PAGE = "/brett"
PUBLIC = "/anzeige"
MODULE = "brett"
RIGHT = "board.edit"
KINDS = (("datei", "Datei"), ("web", "Webseite"), ("text", "Text"), ("leer", "Leer"))
KIND_KEYS = frozenset(key for key, _label in KINDS)
SHEET_EXTS = frozenset({"xlsx", "xls"})
IMAGE_EXTS = frozenset({"png", "jpg", "jpeg", "webp"})
EXTS = frozenset({"pdf", "docx", "doc", "pptx", "ppt"}) | SHEET_EXTS | IMAGE_EXTS
EXT_LABELS = {"pdf": "PDF", "docx": "Word", "doc": "Word", "pptx": "PowerPoint", "ppt": "PowerPoint", "xlsx": "Excel",
              "xls": "Excel", "png": "Bild", "jpg": "Bild", "jpeg": "Bild", "webp": "Bild"}
SECONDS = 20                       # Dauer einer neuen Seite
SECONDS_MIN, SECONDS_MAX = 5, 604800
PAGE_SECONDS = 10                  # Dauer je Seite eines Dokuments
PAGE_SECONDS_MIN, PAGE_SECONDS_MAX = 3, 600
WINDOWS_MAX = 12
SIDE_MIN = 5                       # Prozent: kleiner wird kein Fenster
RANGE = re.compile(r"^[A-Z]{1,3}[1-9][0-9]{0,6}:[A-Z]{1,3}[1-9][0-9]{0,6}$")
# Aufteilungen zum Anklicken: Schlüssel, Name, Fenster als (x, y, Breite, Höhe) in Prozent. Sie sind nur ein Anfang:
# Jedes Fenster lässt sich danach frei verschieben und ziehen.
THIRD, TWO_THIRDS = 33.33, 66.67
LAYOUTS = (
    ("ganz", "Vollbild", ((0, 0, 100, 100),)),
    ("links-rechts", "Links und rechts", ((0, 0, 50, 100), (50, 0, 50, 100))),
    ("links-breit", "Links breit", ((0, 0, TWO_THIRDS, 100), (TWO_THIRDS, 0, THIRD, 100))),
    ("rechts-breit", "Rechts breit", ((0, 0, THIRD, 100), (THIRD, 0, TWO_THIRDS, 100))),
    ("oben-unten", "Oben und unten", ((0, 0, 100, 50), (0, 50, 100, 50))),
    ("drei", "Drei Spalten", ((0, 0, THIRD, 100), (THIRD, 0, THIRD, 100), (66.66, 0, 33.34, 100))),
    ("vier", "Vier Ecken", ((0, 0, 50, 50), (50, 0, 50, 50), (0, 50, 50, 50), (50, 50, 50, 50))),
    ("gross-zwei", "Groß und zwei daneben", ((0, 0, TWO_THIRDS, 100), (TWO_THIRDS, 0, THIRD, 50), (TWO_THIRDS, 50, THIRD, 50))),
    ("kopf-zwei", "Oben breit, unten zwei", ((0, 0, 100, 50), (0, 50, 50, 50), (50, 50, 50, 50))),
)


class BoardError(ValueError):
    """Ungültige Eingabe, mit einer Meldung für die Oberfläche."""


def normal_range(value: str) -> str:
    """Bereich einer Excel-Datei in der Form B2:D6 („b2:d6“ und „$B$2:$D$6“ gelten auch); leer bleibt leer."""
    cleaned = value.replace("$", "").replace(" ", "").upper()
    if cleaned and not RANGE.match(cleaned):
        raise BoardError("Der Bereich hat die Form A1:F20.")
    return cleaned


def normal_url(value: str) -> str:
    """Adresse einer Webseite; ohne „https://“ davor wird es ergänzt. Anderes als http und https gilt nicht."""
    url = value.strip()
    wrong = BoardError("Die Adresse der Webseite beginnt mit https:// oder http://.")
    if "://" not in url:
        if not url or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:(?!\d)", url):  # „javascript:…“, „mailto:…“; „host:8080“ gilt
            raise wrong
        url = "https://" + url
    try:
        parts = urlsplit(url)
        _port = parts.port  # eine unlesbare Portnummer fällt hier auf
    except ValueError:
        raise wrong from None
    if parts.scheme not in ("http", "https") or not parts.hostname or len(url) > 2000 or any(c.isspace() for c in url):
        raise wrong
    return url


def need(windows: list[dict]) -> tuple[int, dict | None]:
    """So lange muss die Seite mindestens stehen, und welches Fenster das verlangt: Sekunden je Seite mal Seiten des
    längsten mehrseitigen Dokuments. (0, None), wenn kein Dokument mehrere Seiten hat."""
    longest, cause = 0, None
    for window in windows:
        if window["kind"] == "datei" and (window.get("pages") or 0) > 1:
            total = window["page_seconds"] * window["pages"]
            if total > longest:
                longest, cause = total, window
    return longest, cause


def _status(slide: dict, today: date) -> str:
    if not slide["active"]:
        return "aus"
    if slide["show_from"] and slide["show_from"] > today:
        return "geplant"
    if slide["show_until"] and slide["show_until"] < today:
        return "abgelaufen"
    return "an"


_WINDOWS = (
    "SELECT w.id, w.slide_id, w.position, w.x, w.y, w.w, w.h, w.kind, w.file_id, w.url, w.title, w.body, "
    "w.page_seconds, f.name, f.ext, f.state, f.error, f.pages, f.sheets, f.revision, f.sheet, f.cell_range, f.size "
    "FROM board_windows w LEFT JOIN board_files f ON f.id = w.file_id")


def _window(row) -> dict:
    window = dict(row)
    for side in ("x", "y", "w", "h"):
        window[side] = float(window[side])
    window["sheets"] = window["sheets"] or []
    return window


async def slides(conn: AsyncConnection, *, shown_only: bool = False, slide_id: int | None = None) -> list[dict]:
    """Seiten in ihrer Reihenfolge, jede mit ihren Fenstern, dem Stand („an“, „aus“, „geplant“, „abgelaufen“) und
    der Dauer, die sie mindestens braucht. `shown_only`: nur, was das Brett heute zeigt."""
    today = date.today()
    where = "WHERE s.id = :id" if slide_id is not None else ""
    rows = [dict(r) for r in (await conn.execute(text(
        f"SELECT s.id, s.title, s.position, s.seconds, s.active, s.show_from, s.show_until, s.updated_at "
        f"FROM board_slides s {where} ORDER BY s.position, s.id"), {"id": slide_id} if slide_id is not None else {})).mappings()]
    windows: dict[int, list[dict]] = {}
    scope = "WHERE w.slide_id = :id" if slide_id is not None else ""
    for row in (await conn.execute(text(f"{_WINDOWS} {scope} ORDER BY w.slide_id, w.position, w.id"),
                                   {"id": slide_id} if slide_id is not None else {})).mappings():
        windows.setdefault(row["slide_id"], []).append(_window(row))
    result = []
    for number, slide in enumerate(rows, 1):
        slide["windows"] = windows.get(slide["id"], [])
        slide["status"] = _status(slide, today)
        slide["need"], _cause = need(slide["windows"])
        slide["label"] = slide["title"] or f"Seite {number}"
        slide["number"] = number
        if not shown_only or slide["status"] == "an":
            result.append(slide)
    return result


def playlist(shown: list[dict], images: str) -> dict:
    """Was die Anzeige abspielt. `images`: Anfang der Adresse der Seitenbilder (Reiter oder Anzeige ohne Anmeldung).
    `version` ändert sich mit jedem Inhalt; daran merkt eine laufende Anzeige, dass sie neu laden soll."""
    out = []
    for slide in shown:
        windows = []
        for window in slide["windows"]:
            entry = {side: window[side] for side in ("x", "y", "w", "h")}
            if window["kind"] == "datei" and window["file_id"] and window["pages"]:
                entry.update(kind="datei", seconds=window["page_seconds"], pages=[
                    f"{images}/{window['file_id']}/{window['revision']}/{page}" for page in range(1, window["pages"] + 1)])
            elif window["kind"] == "web" and window["url"]:
                entry.update(kind="web", url=window["url"])
            elif window["kind"] == "text" and (window["title"] or window["body"]):
                entry.update(kind="text", title=window["title"], body=window["body"])
            else:
                continue
            windows.append(entry)
        if windows:
            out.append({"id": slide["id"], "seconds": max(slide["seconds"], slide["need"]), "windows": windows})
    version = hashlib.sha256(json.dumps(out, sort_keys=True).encode()).hexdigest()[:16]
    return {"version": version, "slides": out}


async def create_slide(conn: AsyncConnection, user_id: int) -> int:
    slide_id = (await conn.execute(text(
        "INSERT INTO board_slides (position, seconds, updated_by) "
        "SELECT coalesce(max(position), 0) + 1, :s, :u FROM board_slides RETURNING id"),
        {"s": SECONDS, "u": user_id})).scalar_one()
    await conn.execute(text("INSERT INTO board_windows (slide_id, position, x, y, w, h) VALUES (:s, 1, 0, 0, 100, 100)"),
                       {"s": slide_id})
    return slide_id


def _rect(item: dict) -> dict:
    try:
        x, y, w, h = (round(float(item[side]), 2) for side in ("x", "y", "w", "h"))
    except (KeyError, TypeError, ValueError):
        raise BoardError("Die Aufteilung ist nicht lesbar.") from None
    if not (0 <= x <= 100 and 0 <= y <= 100 and w >= SIDE_MIN and h >= SIDE_MIN and x + w <= 100.01 and y + h <= 100.01):
        raise BoardError("Ein Fenster liegt außerhalb der Fläche oder ist zu klein.")
    return {"x": x, "y": y, "w": min(w, 100 - x), "h": min(h, 100 - y)}


def _seconds(value, lowest: int, highest: int, what: str) -> int:
    try:
        number = int(str(value).strip())
    except ValueError:
        raise BoardError(f"{what}: bitte ganze Sekunden angeben.") from None
    if not lowest <= number <= highest:
        raise BoardError(f"{what}: zwischen {lowest} und {highest} Sekunden.")
    return number


async def save_slide(conn: AsyncConnection, slide_id: int, user_id: int, *, title: str, seconds, active: bool,
                     show_from: date | None, show_until: date | None, windows: list[dict]) -> dict:
    """Seite mit ihren Fenstern speichern. Jedes Fenster: Rechteck, `kind` und die Angaben dazu; `id` für ein
    bestehendes; für eine neue Datei `file` (Nummer einer hochgeladenen, die noch in keinem Fenster steckt) oder
    `upload` (Speicherort, Name, Größe, Endung).

    Liefert {"seconds": gespeicherte Dauer, "raised": angehoben wegen (Fenster) oder None, "removed": Speicherorte
    ersetzter und entfernter Dateien – die löscht, wer aufruft, nach dem Abschluss}."""
    if not windows:
        raise BoardError("Eine Seite hat mindestens ein Fenster.")
    if len(windows) > WINDOWS_MAX:
        raise BoardError(f"Eine Seite hat höchstens {WINDOWS_MAX} Fenster.")
    if show_from and show_until and show_until < show_from:
        raise BoardError("„Zeigen bis“ liegt vor „Zeigen ab“.")
    wanted = _seconds(seconds, SECONDS_MIN, SECONDS_MAX, "Dauer der Seite")
    existing = {r["id"]: dict(r) for r in (await conn.execute(text(
        f"{_WINDOWS} WHERE w.slide_id = :s"), {"s": slide_id})).mappings()}
    removed: list[str] = []

    async def drop_file(file_id: int | None) -> None:
        if file_id:
            key = (await conn.execute(text("DELETE FROM board_files WHERE id = :f RETURNING storage_key"),
                                      {"f": file_id})).scalar_one_or_none()
            if key:
                removed.append(key)

    kept: set[int] = set()
    for position, item in enumerate(windows, 1):
        rect = _rect(item)
        kind = item.get("kind") if item.get("kind") in KIND_KEYS else "leer"
        old = existing.get(item.get("id")) if isinstance(item.get("id"), int) else None
        number = f"Fenster {position}"
        values = {"url": "", "title": "", "body": "", "page_seconds": old["page_seconds"] if old else PAGE_SECONDS,
                  "file_id": None}
        upload = item.get("upload")
        if kind == "datei":
            values["page_seconds"] = _seconds(item.get("page_seconds", PAGE_SECONDS), PAGE_SECONDS_MIN, PAGE_SECONDS_MAX,
                                              f"{number}, Dauer je Seite")
            ext = upload[3] if upload else (old or {}).get("ext")
            sheet = " ".join(str(item.get("sheet", "")).split())[:200] if ext in SHEET_EXTS else ""
            cell_range = normal_range(str(item.get("cell_range", ""))) if ext in SHEET_EXTS else ""
            if upload:
                key, name, size, ext = upload
                values["file_id"] = (await conn.execute(text(
                    "INSERT INTO board_files (name, ext, storage_key, size, sheet, cell_range) "
                    "VALUES (:n, :e, :k, :s, :sheet, :range) RETURNING id"),
                    {"n": name, "e": ext, "k": key, "s": size, "sheet": sheet, "range": cell_range})).scalar_one()
                await drop_file(old["file_id"] if old else None)
            elif isinstance(item.get("file"), int) and item["file"] != (old or {}).get("file_id"):
                # im Editor hochgeladen (oder ein anderer Ausschnitt derselben Excel-Datei): gehört noch keinem Fenster
                free = (await conn.execute(text(
                    "SELECT f.id FROM board_files f WHERE f.id = :f AND NOT EXISTS "
                    "(SELECT 1 FROM board_windows w WHERE w.file_id = f.id) FOR UPDATE OF f"), {"f": item["file"]})).scalar_one_or_none()
                if free is None:
                    raise BoardError(f"{number}: Bitte eine Datei wählen.")
                values["file_id"] = free
                await drop_file(old["file_id"] if old else None)
            elif old and old["file_id"]:
                values["file_id"] = old["file_id"]
                if (sheet, cell_range) != (old["sheet"], old["cell_range"]):  # anderes Blatt, anderer Bereich: neu umwandeln
                    await conn.execute(text(
                        "UPDATE board_files SET sheet = :sheet, cell_range = :range, state = 'wartet', error = '', attempts = 0 "
                        "WHERE id = :f"), {"sheet": sheet, "range": cell_range, "f": old["file_id"]})
            else:
                raise BoardError(f"{number}: Bitte eine Datei wählen.")
        else:
            await drop_file(old["file_id"] if old else None)
            if kind == "web":
                values["url"] = normal_url(str(item.get("url", "")))
            elif kind == "text":
                values["title"] = " ".join(str(item.get("title", "")).split())[:200]
                values["body"] = str(item.get("body", "")).replace("\r\n", "\n").strip()[:4000]
                if not values["title"] and not values["body"]:
                    raise BoardError(f"{number}: Bitte einen Text eingeben.")
        row = {**rect, **values, "kind": kind, "p": position, "s": slide_id}
        if old:
            kept.add(old["id"])
            await conn.execute(text(
                "UPDATE board_windows SET position = :p, x = :x, y = :y, w = :w, h = :h, kind = :kind, file_id = :file_id, "
                "url = :url, title = :title, body = :body, page_seconds = :page_seconds WHERE id = :id"),
                {**row, "id": old["id"]})
        else:
            await conn.execute(text(
                "INSERT INTO board_windows (slide_id, position, x, y, w, h, kind, file_id, url, title, body, page_seconds) "
                "VALUES (:s, :p, :x, :y, :w, :h, :kind, :file_id, :url, :title, :body, :page_seconds)"), row)
    for window_id, old in existing.items():
        if window_id not in kept:
            await conn.execute(text("DELETE FROM board_windows WHERE id = :w"), {"w": window_id})
            await drop_file(old["file_id"])

    saved = (await slides(conn, slide_id=slide_id))
    lowest, cause = need(saved[0]["windows"]) if saved else (0, None)
    final = min(max(wanted, lowest), SECONDS_MAX)
    await conn.execute(text(
        "UPDATE board_slides SET title = :t, seconds = :sec, active = :a, show_from = :f, show_until = :u, "
        "updated_at = now(), updated_by = :by WHERE id = :s"),
        {"t": " ".join(title.split())[:200], "sec": final, "a": active, "f": show_from, "u": show_until,
         "by": user_id, "s": slide_id})
    return {"seconds": final, "raised": cause if final > wanted else None, "removed": removed}


async def delete_slide(conn: AsyncConnection, slide_id: int) -> list[str]:
    """Seite samt Fenstern und Dateien löschen; liefert die Speicherorte der Dateien."""
    keys = list((await conn.execute(text(
        "DELETE FROM board_files WHERE id IN (SELECT file_id FROM board_windows WHERE slide_id = :s) "
        "RETURNING storage_key"), {"s": slide_id})).scalars())
    await conn.execute(text("DELETE FROM board_slides WHERE id = :s"), {"s": slide_id})
    return keys


async def move_slide(conn: AsyncConnection, slide_id: int, step: int) -> None:
    """Seite in der Reihenfolge um einen Platz nach vorn (-1) oder hinten (+1)."""
    order = list((await conn.execute(text("SELECT id FROM board_slides ORDER BY position, id"))).scalars())
    if slide_id not in order:
        return
    index = order.index(slide_id)
    target = index + (1 if step > 0 else -1)
    if 0 <= target < len(order):
        order[index], order[target] = order[target], order[index]
    for position, entry in enumerate(order, 1):
        await conn.execute(text("UPDATE board_slides SET position = :p WHERE id = :s AND position <> :p"),
                           {"p": position, "s": entry})


async def page_image(conn: AsyncConnection, file_id: int, page: int, *, small: bool = False,
                     pending: bool = False) -> bytes | None:
    """Bild einer Seite. `small`: die kleine Vorschau (gibt es sie nicht, das große). `pending`: auch von einer
    Datei, die noch in keinem Fenster steckt (im Editor hochgeladen, die Seite noch nicht gespeichert)."""
    image = (await conn.execute(text(
        f"SELECT {'coalesce(p.thumb, p.image)' if small else 'p.image'} FROM board_file_pages p "
        "WHERE p.file_id = :f AND p.page = :p AND (:pending OR EXISTS "
        "(SELECT 1 FROM board_windows w WHERE w.file_id = p.file_id))"),
        {"f": file_id, "p": page, "pending": pending})).scalar_one_or_none()
    return bytes(image) if image is not None else None


# --- Dateien im Editor: hochgeladen wird sofort, ins Fenster kommt die Datei mit dem Speichern der Seite ---

_FILE = ("SELECT f.id AS file_id, f.name, f.ext, f.size, f.state, f.error, f.pages, f.sheets, f.revision, f.sheet, "
         "f.cell_range, f.storage_key FROM board_files f")


def _file(row) -> dict:
    entry = dict(row)
    entry["sheets"] = entry["sheets"] or []
    return entry


async def add_file(conn: AsyncConnection, *, name: str, ext: str, key: str, size: int, sheet: str = "",
                   cell_range: str = "", like: int | None = None) -> dict:
    """Hochgeladene Datei eintragen; der Indexer wandelt sie gleich um. `like` nennt die Datei, von der diese eine
    Kopie mit anderem Blatt oder Bereich ist: Blätter und Zellen sind dieselben und stehen dem Editor sofort bereit."""
    file_id = (await conn.execute(text(
        "INSERT INTO board_files (name, ext, storage_key, size, sheet, cell_range) "
        "VALUES (:n, :e, :k, :s, :sheet, :range) RETURNING id"),
        {"n": name, "e": ext, "k": key, "s": size, "sheet": sheet, "range": cell_range})).scalar_one()
    if like is not None:
        await conn.execute(text("UPDATE board_files f SET sheets = s.sheets, cells = s.cells FROM board_files s "
                                "WHERE f.id = :f AND s.id = :s"), {"f": file_id, "s": like})
    return await file(conn, file_id)


async def file(conn: AsyncConnection, file_id: int) -> dict | None:
    row = (await conn.execute(text(f"{_FILE} WHERE f.id = :f"), {"f": file_id})).mappings().one_or_none()
    return _file(row) if row else None


async def files(conn: AsyncConnection, ids: list[int]) -> list[dict]:
    rows = (await conn.execute(text(f"{_FILE} WHERE f.id = ANY(:ids) ORDER BY f.id"), {"ids": ids})).mappings().all()
    return [_file(row) for row in rows]


async def drop_pending(conn: AsyncConnection, file_id: int) -> str | None:
    """Eine Datei wieder löschen, die noch in keinem Fenster steckt; liefert ihren Speicherort."""
    return (await conn.execute(text(
        "DELETE FROM board_files f WHERE f.id = :f AND NOT EXISTS (SELECT 1 FROM board_windows w WHERE w.file_id = f.id) "
        "RETURNING f.storage_key"), {"f": file_id})).scalar_one_or_none()


async def cells(conn: AsyncConnection, file_id: int) -> list[dict]:
    """Der Anfang der Zellen jedes Blatts (zum Wählen eines Bereichs); leer, solange die Datei umgewandelt wird."""
    return (await conn.execute(text("SELECT cells FROM board_files WHERE id = :f"), {"f": file_id})).scalar_one_or_none() or []


async def display(conn: AsyncConnection) -> dict | None:
    row = (await conn.execute(text("SELECT id, token, created_at FROM board_displays ORDER BY id LIMIT 1"))).mappings().one_or_none()
    return dict(row) if row else None


async def create_display(conn: AsyncConnection, user_id: int) -> str:
    """Neue Adresse der Anzeige; eine frühere gilt damit nicht mehr."""
    await conn.execute(text("DELETE FROM board_displays"))
    token = secrets.token_urlsafe(24)
    await conn.execute(text("INSERT INTO board_displays (token, created_by) VALUES (:t, :u)"), {"t": token, "u": user_id})
    return token


async def remove_display(conn: AsyncConnection) -> None:
    await conn.execute(text("DELETE FROM board_displays"))


async def display_open(conn: AsyncConnection, token: str) -> bool:
    """Gilt dieses Kennzeichen? Verglichen wird, ohne dass die Dauer etwas über das richtige verrät."""
    current = await display(conn)
    return bool(current) and secrets.compare_digest(current["token"].encode(), token.encode())


async def purge(conn: AsyncConnection) -> None:
    """Dateien, die zu keinem Fenster mehr gehören (ein Abbruch zwischen zwei Schritten): Zeile löschen. Die Datei
    selbst räumt „Verwaiste Dateien“ der Wartung weg."""
    await conn.execute(text(
        "DELETE FROM board_files f WHERE f.created_at < now() - interval '1 day' "
        "AND NOT EXISTS (SELECT 1 FROM board_windows w WHERE w.file_id = f.id)"))
