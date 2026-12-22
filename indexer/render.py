"""Dateien des Schwarzen Bretts in Seitenbilder umwandeln (C-236).

Die Anzeige des Bretts zeigt Dateien Seite für Seite als Bild: So braucht der Bildschirm nichts außer einem Browser,
und was er zeigt, sieht aus wie das Dokument. Die Anwendung legt die hochgeladene Datei unter UPLOAD_DIR ab und trägt
sie in `board_files` ein (state „wartet“); dieser Teil des Indexers wandelt sie um und legt die Bilder in
`board_file_pages` ab:

- **PDF**: jede Seite ein Bild.
- **Word, PowerPoint** (.docx, .doc, .pptx, .ppt): LibreOffice macht daraus ein PDF, dann wie PDF.
- **Excel** (.xlsx, .xls): jedes sichtbare Blatt eine Seite in der Größe seines Inhalts; mit `sheet` nur dieses
  Blatt, mit `cell_range` nur dieser Bereich (als Druckbereich, auf eine Seite gebracht und auf den Inhalt
  beschnitten).
- **Bilder** (.png, .jpg, .webp): eine Seite.

Zu jeder Seite entsteht eine kleine Vorschau für den Editor (`thumb`), zu Excel-Dateien der Anfang der Zellen jedes
Blatts (`board_files.cells`): Daran wählt man im Editor den Bereich mit der Maus.

Umgewandelt wird hier und nicht in der Anwendung, weil der Indexer ohnehin fremde Dateien liest und die Werkzeuge
dafür mitbringt; die Anwendung bleibt klein. LibreOffice läuft je Datei mit eigenem Profil und einer Zeitgrenze.
`python -m indexer.render` wandelt einmal um, was wartet, und endet.

Eine Datei darf nichts nachladen (B-67): Ein Dokument kann auf ein Bild außerhalb seiner selbst verweisen, auf eine
Datei oder eine Adresse im Netz. LibreOffice holte es beim Umwandeln – und der Indexer liest alle Freigaben. So
stünde die erste Seite einer fremden Datei auf dem Brett. Dagegen stehen drei Sperren, jede für sich ausreichend:
Der Inhalt muss zur Endung passen (`check_content`), aus Word-, Excel- und PowerPoint-Dateien des neuen Formats
kommen alle Verweise nach außen heraus (`without_external`), und das Profil von LibreOffice lädt keine Verweise,
führt keine Makros aus und erreicht das Netz nicht (`PROFILE`).
"""

import contextlib
import datetime
import io
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
import zipfile
import zlib
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import Engine

log = logging.getLogger("kc.indexer.render")

OFFICE = frozenset({"docx", "doc", "pptx", "ppt"})
PACKAGES = frozenset({"docx", "pptx", "xlsx"})  # Zip-Archive (Office Open XML)
LEGACY = frozenset({"doc", "ppt", "xls"})       # das alte Format von Word, PowerPoint und Excel
LEGACY_MAGIC = bytes.fromhex("d0cf11e0a1b11ae1")
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
NOWHERE = "about:blank"     # wohin ein Verweis nach außen nach dem Bereinigen zeigt
WRONG_CONTENT = "Der Inhalt der Datei passt nicht zu ihrer Endung."
# Einstellungen von LibreOffice für das Umwandeln (B-67): keine Verweise nachladen (weder aus Dateien noch aus dem
# Netz), keine Makros, und was doch ins Netz wollte, landet an einer Adresse, an der nichts antwortet.
_ITEM = '<item oor:path="/org.openoffice.{path}"><prop oor:name="{name}" oor:op="fuse"><value>{value}</value></prop></item>'
PROFILE = ('<?xml version="1.0" encoding="UTF-8"?>\n<oor:items xmlns:oor="http://openoffice.org/2001/registry" '
           'xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n'
           + "\n".join(_ITEM.format(path=path, name=name, value=value) for path, name, value in (
               ("Office.Common/Security/Scripting", "BlockUntrustedRefererLinks", "true"),
               ("Office.Common/Security/Scripting", "DisableMacrosExecution", "true"),
               ("Office.Common/Security/Scripting", "MacroSecurityLevel", "3"),
               ("Office.Writer/Content/Update", "Link", "0"),   # Verknüpfungen nie aktualisieren
               ("Office.Calc/Content/Update", "Link", "2"),     # ebenso (Calc zählt andersherum)
               ("Inet/Settings", "ooInetProxyType", "1"),
               ("Inet/Settings", "ooInetHTTPProxyName", "127.0.0.1"),
               ("Inet/Settings", "ooInetHTTPProxyPort", "9"),
               ("Inet/Settings", "ooInetHTTPSProxyName", "127.0.0.1"),
               ("Inet/Settings", "ooInetHTTPSProxyPort", "9"),
               ("Inet/Settings", "ooInetNoProxy", ""),
           )) + "\n</oor:items>\n")
SHEETS = frozenset({"xlsx", "xls"})
IMAGES = frozenset({"png", "jpg", "jpeg", "webp"})
EXTS = frozenset({"pdf"}) | OFFICE | SHEETS | IMAGES
LONG_EDGE = 2400            # Bildpunkte der längeren Kante: reicht für einen Bildschirm in 4K
MAX_SCALE = 6.0             # stärker wird eine kleine Seite nicht vergrößert (72 Punkte je Zoll mal 6)
MAX_PAGES = 300
QUALITY = 88                # WebP
CONVERT_TIMEOUT_S = 180
STALE_MINUTES = 15          # so lange „laeuft“ ohne Ergebnis: Der Indexer wurde dabei beendet, noch einmal
MAX_ATTEMPTS = 3            # so oft; danach gilt die Datei als nicht umwandelbar
MAX_UNZIPPED = 300 << 20    # ausgepackte Größe einer Excel-Datei (gegen Zip-Bomben)
PADDING = 4                 # Punkte Rand um einen beschnittenen Bereich
THUMB_EDGE = 480            # längere Kante der kleinen Vorschau im Editor
# Zellen zum Wählen eines Bereichs: so viel vom Anfang jedes Blatts merkt sich das Brett
CELL_ROWS, CELL_COLS, CELL_SHEETS, CELL_TEXT, CELL_BYTES = 200, 52, 30, 40, 600_000
RANGE = re.compile(r"^([A-Z]{1,3})([1-9][0-9]{0,6}):([A-Z]{1,3})([1-9][0-9]{0,6})$")
SINGLE_PAGE_SHEETS = 'pdf:calc_pdf_Export:{"SinglePageSheets":{"type":"boolean","value":"true"}}'
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
DOC_RELS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
# Reihenfolge der Elemente eines Blatts nach <pageSetup> (ECMA-376): Davor wird ein neues <pageSetup> eingefügt
AFTER_PAGE_SETUP = ("headerFooter", "rowBreaks", "colBreaks", "customProperties", "cellWatches", "ignoredErrors",
                    "smartTags", "drawing", "legacyDrawing", "legacyDrawingHF", "drawingHF", "picture", "oleObjects",
                    "controls", "webPublishItems", "tableParts", "extLst")


class RenderError(Exception):
    """Die Datei lässt sich nicht umwandeln; die Meldung ist für die Oberfläche bestimmt."""


def normal_range(value: str) -> str:
    """Bereich wie „b2:d6“ oder „$B$2:$D$6“ in der Form B2:D6; leer, wenn nichts angegeben ist."""
    cleaned = value.replace("$", "").replace(" ", "").upper()
    if not cleaned:
        return ""
    match = RANGE.match(cleaned)
    if not match:
        raise RenderError("Der Bereich hat die Form A1:F20.")
    return cleaned


def office_to(source: Path, work: Path, target: str, ext: str) -> Path:
    """LibreOffice wandelt `source` um (target: Filter für --convert-to); liefert die Datei mit der Endung `ext`."""
    out, profile = work / f"aus-{len(list(work.iterdir()))}", work / "profil"
    out.mkdir()
    (profile / "user").mkdir(parents=True, exist_ok=True)
    (profile / "user" / "registrymodifications.xcu").write_text(PROFILE, encoding="utf-8")
    env = {"HOME": str(work), "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "TMPDIR": str(work),
           # Zahlen und Daten ohne eigenes Format schreibt LibreOffice in dieser Sprache
           "LC_ALL": os.environ.get("BOARD_LOCALE", "de_DE.UTF-8"), "LANG": os.environ.get("BOARD_LOCALE", "de_DE.UTF-8")}
    command = ["soffice", "--headless", "--norestore", "--nolockcheck", "--nodefault", "--nologo",
               f"-env:UserInstallation={profile.as_uri()}", "--convert-to", target, "--outdir", str(out), str(source)]
    try:
        # eigene Prozessgruppe: soffice startet das eigentliche Programm als Kind, an der Zeitgrenze enden beide
        process = subprocess.Popen(command, env=env, cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=True)
    except FileNotFoundError:
        raise RenderError("Im Indexer fehlt LibreOffice: Word-, Excel- und PowerPoint-Dateien lassen sich nicht zeigen.") from None
    try:
        process.wait(timeout=CONVERT_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        raise RenderError("Das Umwandeln hat zu lange gedauert.") from None
    finally:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)  # auch was von einem beendeten soffice übrig ist
        with contextlib.suppress(Exception):
            process.wait(timeout=10)
    result = out / f"{source.stem}.{ext}"
    if not result.is_file() or result.stat().st_size == 0:
        raise RenderError("Die Datei lässt sich nicht umwandeln. Ist sie beschädigt oder mit einem Kennwort geschützt?")
    return result


def check_content(path: Path, ext: str) -> None:
    """Der Inhalt muss zur Endung passen (B-67): LibreOffice richtet sich nach dem Inhalt, nicht nach dem Namen. Eine
    Datei eines anderen Formats mit der Endung .docx käme sonst ungeprüft an `without_external` vorbei."""
    if ext in LEGACY:
        with path.open("rb") as handle:
            if handle.read(len(LEGACY_MAGIC)) != LEGACY_MAGIC:
                raise RenderError(WRONG_CONTENT)
    elif ext in PACKAGES:
        try:
            with zipfile.ZipFile(path) as archive:
                names = set(archive.namelist())
        except (zipfile.BadZipFile, OSError):
            raise RenderError(WRONG_CONTENT) from None
        part = {"docx": "word/", "pptx": "ppt/", "xlsx": "xl/"}[ext]
        if "[Content_Types].xml" not in names or not any(name.startswith(part) for name in names):
            raise RenderError(WRONG_CONTENT)


def without_external(source: Path, target: Path) -> Path:
    """Kopie einer Word-, Excel- oder PowerPoint-Datei (Office Open XML), in der kein Verweis mehr nach außen zeigt
    (B-67). Solche Verweise stehen in den Dateien `*.rels` mit TargetMode="External": verknüpfte Bilder, Objekte,
    Vorlagen, Daten anderer Arbeitsmappen – und Hyperlinks. Alle zeigen danach ins Leere, auch die Hyperlinks: Die
    Art eines Verweises nennt die Datei selbst, darauf ist kein Verlass, und auf dem Brett ist nichts anklickbar."""
    from lxml import etree

    archive = _zip(source, WRONG_CONTENT)
    try:
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as clean:
            for info in archive.infolist():
                try:
                    data = archive.read(info)
                except (zipfile.BadZipFile, zlib.error, OSError, RuntimeError, NotImplementedError):
                    raise RenderError(WRONG_CONTENT) from None  # beschädigt oder verschlüsselt
                if info.filename.lower().endswith(".rels"):
                    try:
                        root = etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True))
                    except etree.XMLSyntaxError:
                        raise RenderError(WRONG_CONTENT) from None
                    changed = False
                    for relation in root.iter(f"{{{REL_NS}}}Relationship"):
                        if (relation.get("TargetMode") or "").strip().lower() == "external":
                            relation.set("Target", NOWHERE)
                            changed = True
                    if changed:
                        data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
                clean.writestr(info.filename, data)
    finally:
        archive.close()
    return target


def _zip(path: Path, unreadable: str = "Die Excel-Datei lässt sich nicht lesen.") -> zipfile.ZipFile:
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError):
        raise RenderError(unreadable) from None
    if sum(info.file_size for info in archive.infolist()) > MAX_UNZIPPED:
        archive.close()
        raise RenderError("Die Datei ist ausgepackt zu groß.")
    return archive


def _workbook(archive: zipfile.ZipFile):
    from lxml import etree

    try:
        return etree.fromstring(archive.read("xl/workbook.xml"), etree.XMLParser(resolve_entities=False, no_network=True))
    except (KeyError, etree.XMLSyntaxError):
        raise RenderError("Die Excel-Datei lässt sich nicht lesen.") from None


def sheet_names(book: Path) -> list[tuple[str, bool]]:
    """Blätter einer .xlsx in ihrer Reihenfolge: (Name, versteckt)."""
    with _zip(book) as archive:
        root = _workbook(archive)
    return [(sheet.get("name", ""), sheet.get("state", "visible") != "visible")
            for sheet in root.iterfind(f"{{{MAIN}}}sheets/{{{MAIN}}}sheet")]


def with_print_area(book: Path, sheet: str, cell_range: str, target: Path) -> Path:
    """Kopie der .xlsx, die nur `cell_range` des Blatts `sheet` druckt, auf eine Seite gebracht: Druckbereich
    gesetzt, alle anderen Blätter versteckt, Seitenumbrüche und Kopfzeilen entfernt. Der Rest der Datei bleibt, wie
    er ist (Diagramme, Formate)."""
    from lxml import etree

    start_col, start_row, end_col, end_row = RANGE.match(cell_range).groups()
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    with _zip(book) as archive:
        root = _workbook(archive)
        sheets = root.findall(f"{{{MAIN}}}sheets/{{{MAIN}}}sheet")
        index = next((i for i, s in enumerate(sheets) if s.get("name") == sheet), None)
        if index is None:
            raise RenderError(f"Das Blatt „{sheet}“ gibt es nicht.")
        for i, entry in enumerate(sheets):
            if i == index:
                entry.attrib.pop("state", None)
            else:
                entry.set("state", "hidden")
        for view in root.iterfind(f"{{{MAIN}}}bookViews/{{{MAIN}}}workbookView"):
            view.set("activeTab", str(index))
            view.set("firstSheet", str(index))
        names = root.find(f"{{{MAIN}}}definedNames")
        if names is None:
            names = etree.Element(f"{{{MAIN}}}definedNames")
            after = [e for e in root if etree.QName(e).localname in ("sheets", "functionGroups", "externalReferences")]
            after[-1].addnext(names)
        for name in names.findall(f"{{{MAIN}}}definedName"):
            if name.get("name") == "_xlnm.Print_Area" and name.get("localSheetId") == str(index):
                names.remove(name)
        area = etree.SubElement(names, f"{{{MAIN}}}definedName", name="_xlnm.Print_Area", localSheetId=str(index))
        quoted = sheet.replace("'", "''")
        area.text = f"'{quoted}'!${start_col}${start_row}:${end_col}${end_row}"

        rels = etree.fromstring(archive.read("xl/_rels/workbook.xml.rels"), parser)
        wanted = sheets[index].get(f"{{{DOC_RELS}}}id")
        part = next((r.get("Target") for r in rels.iterfind(f"{{{RELS}}}Relationship") if r.get("Id") == wanted), None)
        if not part:
            raise RenderError("Die Excel-Datei lässt sich nicht lesen.")
        part = part.lstrip("/") if part.startswith("/") else f"xl/{part}"
        try:
            page = etree.fromstring(archive.read(part), parser)
        except (KeyError, etree.XMLSyntaxError):
            raise RenderError("Die Excel-Datei lässt sich nicht lesen.") from None
        _fit_to_one_page(page)

        changed = {"xl/workbook.xml": root, part: page}
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
            for info in archive.infolist():
                data = (etree.tostring(changed[info.filename], xml_declaration=True, encoding="UTF-8", standalone=True)
                        if info.filename in changed else archive.read(info.filename))
                out.writestr(info.filename, data)
    return target


def _fit_to_one_page(page) -> None:
    from lxml import etree

    def local(element) -> str:
        return etree.QName(element).localname if isinstance(element.tag, str) else ""

    for element in list(page):
        if local(element) in ("rowBreaks", "colBreaks", "headerFooter"):
            page.remove(element)
    properties = next((e for e in page if local(e) == "sheetPr"), None)
    if properties is None:
        properties = etree.Element(f"{{{MAIN}}}sheetPr")
        page.insert(0, properties)
    fit = next((e for e in properties if local(e) == "pageSetUpPr"), None)
    if fit is None:
        fit = etree.SubElement(properties, f"{{{MAIN}}}pageSetUpPr")
    fit.set("fitToPage", "1")
    setup = next((e for e in page if local(e) == "pageSetup"), None)
    if setup is None:
        setup = etree.Element(f"{{{MAIN}}}pageSetup")
        margins = next((e for e in page if local(e) == "pageMargins"), None)
        later = next((e for e in page if local(e) in AFTER_PAGE_SETUP), None)
        if margins is not None:
            margins.addnext(setup)
        elif later is not None:
            later.addprevious(setup)
        else:
            page.append(setup)
    setup.attrib.pop("scale", None)
    setup.set("fitToWidth", "1")
    setup.set("fitToHeight", "1")
    setup.set("orientation", "landscape")


def thumbnail(image: bytes) -> bytes | None:
    """Kleines Bild einer Seite für den Editor (Vorschau in der Aufteilung und unter der Datei)."""
    from PIL import Image

    try:
        with Image.open(io.BytesIO(image)) as opened:
            small = opened.convert("RGB")
            small.thumbnail((THUMB_EDGE, THUMB_EDGE))
            buffer = io.BytesIO()
            small.save(buffer, "WEBP", quality=72, method=4)
            return buffer.getvalue()
    except (OSError, ValueError):
        return None


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "WAHR" if value else "FALSCH"
    if isinstance(value, float):
        value = f"{value:.10g}".replace(".", ",")
    elif isinstance(value, datetime.datetime):
        value = value.strftime("%d.%m.%Y" if (value.hour, value.minute, value.second) == (0, 0, 0) else "%d.%m.%Y %H:%M")
    elif isinstance(value, datetime.date):
        value = value.strftime("%d.%m.%Y")
    return " ".join(str(value).split())[:CELL_TEXT]


def sheet_cells(book: Path, sheets: list[str]) -> list[dict]:
    """Der Anfang jedes sichtbaren Blatts als Text: Daran wählt man im Editor den Bereich. Je Blatt
    {"name", "rows": Zeilen ab A1, "more": es gibt mehr, als hier steht}. Leer, wenn sich die Datei so nicht lesen
    lässt; den Bereich gibt man dann von Hand ein."""
    import openpyxl

    out, size = [], 0
    try:
        workbook = openpyxl.load_workbook(book, read_only=True, data_only=True)
    except Exception:  # openpyxl kennt viele eigene Fehler; die Umwandlung selbst hängt nicht daran
        return []
    try:
        for name in sheets[:CELL_SHEETS]:
            if name not in workbook.sheetnames:
                continue
            page = workbook[name]
            rows, more = [], False
            for number, row in enumerate(page.iter_rows(max_row=CELL_ROWS + 1, max_col=CELL_COLS + 1, values_only=True)):
                if number >= CELL_ROWS:
                    more = more or any(value is not None for value in row)
                    break
                more = more or (len(row) > CELL_COLS and row[CELL_COLS] is not None)
                rows.append([_cell(value) for value in row[:CELL_COLS]])
            while rows and not any(rows[-1]):
                rows.pop()
            width = max((max((i + 1 for i, value in enumerate(row) if value), default=0) for row in rows), default=0)
            rows = [row[:width] + [""] * (width - len(row)) for row in rows]
            size += sum(len(value) + 3 for row in rows for value in row)
            if size > CELL_BYTES:
                break
            out.append({"name": name, "rows": rows, "more": more})
    except Exception:
        return out
    finally:
        workbook.close()
    return out


def _webp(image) -> tuple[bytes, int, int]:
    buffer = io.BytesIO()
    image.save(buffer, "WEBP", quality=QUALITY, method=4)
    return buffer.getvalue(), image.width, image.height


def image_page(source: Path) -> list[tuple[bytes, int, int]]:
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(source) as opened:
            image = ImageOps.exif_transpose(opened)
            image.load()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise RenderError("Das Bild lässt sich nicht lesen.") from None
    if image.mode in ("RGBA", "LA", "P"):  # durchsichtige Stellen werden weiß
        image = image.convert("RGBA")
        white = Image.new("RGB", image.size, "white")
        white.paste(image, mask=image.getchannel("A"))
        image = white
    else:
        image = image.convert("RGB")
    image.thumbnail((LONG_EDGE, LONG_EDGE))
    return [_webp(image)]


def pdf_pages(pdf: Path, picks: list[int] | None = None, crop: bool = False) -> list[tuple[bytes, int, int]]:
    """Seiten eines PDF als Bilder. `picks`: nur diese Seiten (ab 0), in dieser Reihenfolge. `crop`: auf den Inhalt
    beschneiden (weißen Rand weg); eine ganz weiße Seite entfällt dann."""
    import pypdfium2
    from PIL import Image, ImageChops

    try:
        document = pypdfium2.PdfDocument(str(pdf))
    except pypdfium2.PdfiumError:
        raise RenderError("Das PDF lässt sich nicht lesen. Ist es mit einem Kennwort geschützt?") from None
    try:
        numbers = list(range(len(document))) if picks is None else picks
        if len(numbers) > MAX_PAGES:
            raise RenderError(f"Die Datei hat {len(numbers)} Seiten; das Brett zeigt höchstens {MAX_PAGES}.")
        pages = []
        for number in numbers:
            page = document[number]
            width, height = page.get_size()
            if width < 2 or height < 2:  # leeres Blatt einer Excel-Datei
                continue
            cut = (0.0, 0.0, 0.0, 0.0)
            if crop:
                low = page.render(scale=1).to_pil().convert("RGB")
                box = ImageChops.difference(low, Image.new("RGB", low.size, "white")).getbbox()
                if box is None:
                    continue
                left, top = max(0, box[0] - PADDING), max(0, box[1] - PADDING)
                right, bottom = min(low.width, box[2] + PADDING), min(low.height, box[3] + PADDING)
                factor_x, factor_y = width / low.width, height / low.height
                cut = (left * factor_x, (low.height - bottom) * factor_y, (low.width - right) * factor_x, top * factor_y)
                width, height = (right - left) * factor_x, (bottom - top) * factor_y
            scale = min(MAX_SCALE, LONG_EDGE / max(width, height))
            image = page.render(scale=scale, crop=cut).to_pil().convert("RGB")
            pages.append(_webp(image))
        return pages
    finally:
        document.close()


def render(source: Path, ext: str, sheet: str, cell_range: str, work: Path) -> tuple[list[tuple[bytes, int, int]], list[str], list[dict]]:
    """Seitenbilder einer Datei (WebP, Breite, Höhe) und, bei Excel, die Namen der sichtbaren Blätter und der
    Anfang ihrer Zellen (sheet_cells)."""
    if ext not in EXTS:
        raise RenderError("Diese Art von Datei zeigt das Brett nicht.")
    original = work / f"quelle.{ext}"
    check_content(source, ext)
    if ext in PACKAGES:  # ohne Verweise nach außen (B-67)
        without_external(source, original)
    else:
        shutil.copyfile(source, original)
    sheets: list[str] = []
    cells: list[dict] = []
    if ext in IMAGES:
        pages = image_page(original)
    elif ext == "pdf":
        pages = pdf_pages(original)
    elif ext in SHEETS:
        book = original if ext == "xlsx" else office_to(original, work, "xlsx", "xlsx")
        names = sheet_names(book)
        sheets = [name for name, hidden in names if not hidden]
        if not sheets:
            raise RenderError("Die Excel-Datei hat kein sichtbares Blatt.")
        if sheet and sheet not in sheets:
            raise RenderError(f"Das Blatt „{sheet}“ gibt es nicht.")
        cells = sheet_cells(book, sheets)
        if cell_range:
            prepared = with_print_area(book, sheet or sheets[0], cell_range, work / "bereich.xlsx")
            pages = pdf_pages(office_to(prepared, work, "pdf", "pdf"), crop=True)
            if not pages:
                raise RenderError("Der Bereich ist leer.")
        else:
            pdf = office_to(book, work, SINGLE_PAGE_SHEETS, "pdf")
            picks = [i for i, (name, hidden) in enumerate(names) if not hidden and (not sheet or name == sheet)]
            pages = pdf_pages(pdf, picks if _page_count(pdf) == len(names) else None)
            if not pages:
                raise RenderError("Das Blatt ist leer." if sheet else "Die Excel-Datei ist leer.")
    else:
        pages = pdf_pages(office_to(original, work, "pdf", "pdf"))
    if not pages:
        raise RenderError("Die Datei hat keine Seite.")
    return pages, sheets, cells


def _page_count(pdf: Path) -> int:
    import pypdfium2

    document = pypdfium2.PdfDocument(str(pdf))
    try:
        return len(document)
    finally:
        document.close()


# Dauer der Seite: nie kürzer, als ihr längstes mehrseitiges Dokument braucht (Sekunden je Seite mal Seiten)
RAISE_SLIDES = """
    UPDATE board_slides s SET seconds = LEAST(n.need, 604800), updated_at = now()
    FROM (SELECT w.slide_id, max(w.page_seconds * f.pages) AS need FROM board_windows w
          JOIN board_files f ON f.id = w.file_id WHERE w.kind = 'datei' AND f.state = 'fertig' AND f.pages > 1
          GROUP BY w.slide_id) n
    WHERE n.slide_id = s.id AND s.seconds < n.need
"""


def run_one(engine: Engine, upload_dir: str) -> bool:
    """Die nächste wartende Datei umwandeln. False: Es wartet nichts."""
    with engine.begin() as conn:
        # Bricht der Indexer an einer Datei mehrmals ab (sie bringt eine Bibliothek zu Fall oder braucht zu viel
        # Speicher), käme sie sonst alle paar Minuten wieder und risse ihn jedes Mal mit (B-78)
        conn.execute(text(
            "UPDATE board_files SET state = 'fehler', error = :e, claimed_at = NULL WHERE state = 'laeuft' "
            "AND claimed_at < now() - make_interval(mins => :stale) AND attempts >= :max"),
            {"stale": STALE_MINUTES, "max": MAX_ATTEMPTS, "e": "Die Datei lässt sich nicht umwandeln: Der Versuch brach mehrmals ab."})
        job = conn.execute(text(
            "UPDATE board_files SET state = 'laeuft', claimed_at = now(), error = '', attempts = attempts + 1 WHERE id = ("
            "SELECT id FROM board_files WHERE state = 'wartet' OR (state = 'laeuft' AND claimed_at < now() - "
            "make_interval(mins => :stale)) ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED) "
            "RETURNING id, name, ext, storage_key, sheet, cell_range"), {"stale": STALE_MINUTES}).mappings().one_or_none()
    if job is None:
        return False
    started = time.monotonic()
    work = Path(tempfile.mkdtemp(prefix="kc-brett-"))
    pages, sheets, cells, error = [], [], [], ""
    try:
        base = Path(upload_dir).resolve()
        source = (base / job["storage_key"]).resolve()
        if base not in source.parents or not source.is_file():
            raise RenderError("Die Datei liegt nicht mehr in der Ablage.")
        pages, sheets, cells = render(source, job["ext"], job["sheet"], job["cell_range"], work)
    except RenderError as exc:
        error = str(exc)
    except Exception as exc:  # die Datei bringt eine der Bibliotheken zu Fall: Das Brett bleibt heil
        log.warning("Datei des Bretts nicht umgewandelt", extra={"datei": job["id"], "error_type": type(exc).__name__})
        error = "Die Datei lässt sich nicht umwandeln."
    finally:
        shutil.rmtree(work, ignore_errors=True)
    same = "id = :id AND state = 'laeuft' AND storage_key = :key AND sheet = :sheet AND cell_range = :range"
    marks = {"id": job["id"], "key": job["storage_key"], "sheet": job["sheet"], "range": job["cell_range"]}
    with engine.begin() as conn:
        if error:
            conn.execute(text(f"UPDATE board_files SET state = 'fehler', error = :e, claimed_at = NULL WHERE {same}"),
                         {**marks, "e": error[:500]})
            log.info("Datei des Bretts nicht umgewandelt", extra={"datei": job["id"], "grund": error})
            return True
        # wurde inzwischen ein anderes Blatt gewählt oder die Datei ersetzt, gilt dieses Ergebnis nicht mehr
        done = conn.execute(text(
            f"UPDATE board_files SET state = 'fertig', pages = :n, sheets = CAST(:sheets AS jsonb), "
            f"cells = CAST(:cells AS jsonb), revision = revision + 1, claimed_at = NULL, attempts = 0 WHERE {same}"),
            {**marks, "n": len(pages), "sheets": json.dumps(sheets), "cells": json.dumps(cells)}).rowcount
        if done:
            conn.execute(text("DELETE FROM board_file_pages WHERE file_id = :id"), {"id": job["id"]})
            for number, (image, width, height) in enumerate(pages, 1):
                conn.execute(text("INSERT INTO board_file_pages (file_id, page, image, width, height, thumb) "
                                  "VALUES (:f, :p, :i, :w, :h, :t)"),
                             {"f": job["id"], "p": number, "i": image, "w": width, "h": height,
                              "t": thumbnail(image)})
            conn.execute(text(RAISE_SLIDES))
    log.info("Datei des Bretts umgewandelt", extra={"datei": job["id"], "seiten": len(pages), "gilt": bool(done),
                                                    "sekunden": round(time.monotonic() - started, 1)})
    return True


def lane(engine: Engine, upload_dir: str, stop, poll_seconds: float = 2.0) -> None:
    """Eigene Spur neben dem Lesen der Dokumente: Eine Datei des Bretts wartet nicht hinter einem Abgleich."""
    while not stop.requested:
        try:
            worked = run_one(engine, upload_dir)
        except Exception as exc:  # z. B. Datenbank kurz nicht erreichbar
            log.warning("Umwandeln für das Brett pausiert", extra={"error_type": type(exc).__name__})
            stop.wait(30)
            continue
        if not worked:
            time.sleep(poll_seconds)


if __name__ == "__main__":
    from sqlalchemy import create_engine

    from indexer.config import IndexerSettings

    _settings = IndexerSettings()
    _engine = create_engine(_settings.database_url, pool_pre_ping=True, hide_parameters=True)
    _count = 0
    while run_one(_engine, _settings.upload_dir):
        _count += 1
    print(f"{_count} Datei(en) umgewandelt")
