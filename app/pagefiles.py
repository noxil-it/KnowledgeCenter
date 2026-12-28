"""Dateien als Inhalt einer Seite der Bereiche (C-45): PDF, Word (.docx) oder Excel (.xlsx) statt Text.

Die Datei liegt wie die Dateien der Ablage unter UPLOAD_DIR. Beim Hochladen entsteht daraus, was die Seite zeigt und
was die Suche findet:

- **PDF** zeigt der Browser selbst (eingebettet); für die Suche wird der Text gelesen (ohne Texterkennung).
- **Word** wird zu HTML (Überschriften, Listen, Tabellen, Bilder) und durch einen Filter geschickt, der nur harmlose
  Elemente durchlässt.
- **Excel** wird je sichtbarem Blatt zu einer Tabelle mit den Werten, wie Excel sie zuletzt berechnet hat.

Alles hier läuft ohne Datenbank und ohne Netz, damit es sich in einem eigenen Faden ausführen lässt.
"""

import html
import re
import zipfile
from datetime import date, datetime, time
from html.parser import HTMLParser
from pathlib import Path

from app.digits import is_number

EXTS = frozenset({"pdf", "docx", "xlsx"})
MEDIA = {"pdf": "application/pdf",
         "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
         "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
KIND_LABELS = {"pdf": "PDF", "docx": "Word", "xlsx": "Excel"}
MAX_HTML = 8 << 20          # größer wird das HTML einer Word-Datei nicht; sonst entfallen die Bilder
MAX_TEXT = 2_000_000        # Zeichen für die Suche
MAX_UNZIPPED = 300 << 20    # ausgepackte Größe einer Word- oder Excel-Datei (gegen Zip-Bomben)
MAX_ROWS, MAX_COLS = 1000, 60  # je Blatt einer Excel-Datei
MAX_PDF_PAGES = 400         # so viele Seiten eines PDF liest die Suche
CHUNK = 1600                # Zeichen je Abschnitt für die Suche


class Unreadable(Exception):
    """Die Datei lässt sich nicht lesen; die Meldung ist für die Oberfläche bestimmt."""


def convert(path: Path, ext: str) -> tuple[str, str]:
    """Liefert (HTML zum Anzeigen, Text für die Suche). PDF: kein HTML, das zeigt der Browser."""
    try:
        if ext == "pdf":
            return "", _pdf_text(path)
        with zipfile.ZipFile(path) as archive:
            if sum(info.file_size for info in archive.infolist()) > MAX_UNZIPPED:
                raise Unreadable("Die Datei ist ausgepackt zu groß.")
        if ext == "docx":
            shown = _docx_html(path)
            return shown, plain_text(shown)
        return _xlsx(path)
    except Unreadable:
        raise
    except Exception as exc:  # beschädigt, kennwortgeschützt, falsche Endung
        raise Unreadable(f"Die Datei lässt sich nicht als {KIND_LABELS.get(ext, ext)} lesen "
                         f"({type(exc).__name__}).") from exc


# --- PDF ----------------------------------------------------------------------------------------------

def _pdf_text(path: Path) -> str:
    with path.open("rb") as handle:
        if handle.read(5) != b"%PDF-":
            raise Unreadable("Die Datei ist kein PDF.")
    try:  # der Text ist nur für die Suche: Lässt er sich nicht lesen (verschlüsselt, nur Bilder), bleibt er leer
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        if reader.is_encrypted and not reader.decrypt(""):
            return ""
        parts, size = [], 0
        for page in reader.pages[:MAX_PDF_PAGES]:
            found = (page.extract_text() or "").strip()
            if found:
                parts.append(found)
                size += len(found)
            if size > MAX_TEXT:
                break
        return "\n\n".join(parts)[:MAX_TEXT]
    except Exception:
        return ""


# --- Word ---------------------------------------------------------------------------------------------

_TAGS = {"p", "br", "strong", "em", "b", "i", "u", "s", "sup", "sub", "ul", "ol", "li", "table", "thead", "tbody",
         "tr", "td", "th", "a", "img", "blockquote", "pre", "code", "h2", "h3", "h4"}
_VOID = {"br", "img"}
# die Seite hat schon ihre Überschrift: Die der Datei rücken eine Ebene tiefer
_HEADINGS = {"h1": "h2", "h2": "h3", "h3": "h4", "h4": "h4", "h5": "h4", "h6": "h4"}
_IMAGE = re.compile(r"data:image/(png|jpeg|gif|webp);base64,[A-Za-z0-9+/=\s]+", re.ASCII)
_BLOCKS = {"p", "br", "li", "tr", "h2", "h3", "h4", "table", "blockquote", "pre"}


class _Clean(HTMLParser):
    """Lässt nur die Elemente und Angaben aus _TAGS durch; alles andere fällt weg, Text bleibt als Text."""

    def __init__(self, images: bool):
        super().__init__(convert_charrefs=True)
        self.images, self.out = images, []

    def handle_starttag(self, tag, attrs):
        tag = _HEADINGS.get(tag, tag)
        if tag not in _TAGS:
            return
        given, keep = dict(attrs), ""
        if tag == "a":
            target = (given.get("href") or "").strip()
            if target.lower().startswith(("https://", "http://", "mailto:")):
                keep = f' href="{html.escape(target, quote=True)}" target="_blank" rel="noopener noreferrer"'
        elif tag == "img":
            source = (given.get("src") or "").strip()
            if not (self.images and _IMAGE.fullmatch(source)):
                return
            keep = f' src="{html.escape(source, quote=True)}" alt="{html.escape(given.get("alt") or "", quote=True)}"'
        elif tag in ("td", "th"):
            keep = "".join(f' {name}="{given[name]}"' for name in ("colspan", "rowspan") if is_number(given.get(name) or ""))
        self.out.append(f"<{tag}{keep}>")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        tag = _HEADINGS.get(tag, tag)
        if tag in _TAGS and tag not in _VOID:
            self.out.append(f"</{tag}>")

    def handle_data(self, data):
        self.out.append(html.escape(data, quote=False))


def clean_html(source: str, images: bool = True) -> str:
    parser = _Clean(images)
    parser.feed(source)
    parser.close()
    return "".join(parser.out)


def _docx_html(path: Path) -> str:
    import mammoth

    with path.open("rb") as handle:
        raw = mammoth.convert_to_html(handle).value
    shown = clean_html(raw)
    return shown if len(shown) <= MAX_HTML else clean_html(raw, images=False)[:MAX_HTML]


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []

    def handle_starttag(self, tag, attrs):
        if tag in _BLOCKS:
            self.out.append("\n")
        elif tag in ("td", "th"):
            self.out.append(" ")

    def handle_endtag(self, tag):
        if tag in _BLOCKS:
            self.out.append("\n")

    def handle_data(self, data):
        self.out.append(data)


def plain_text(source: str) -> str:
    """Der Text eines HTML-Stücks für die Suche: Absätze als Zeilen, ohne Auszeichnung."""
    parser = _Text()
    parser.feed(source)
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.out).split("\n"))
    return "\n".join(line for line in lines if line)[:MAX_TEXT]


# --- Excel --------------------------------------------------------------------------------------------

def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "WAHR" if value else "FALSCH"
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y") if value.time() == time(0) else value.strftime("%d.%m.%Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%d.%m.%Y")
    if isinstance(value, time):
        return value.strftime("%H:%M")
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() and abs(value) < 1e15 else f"{value:.10g}".replace(".", ",")
    return " ".join(str(value).split())[:2000]


def _xlsx(path: Path) -> tuple[str, str]:
    from openpyxl import load_workbook

    book = load_workbook(str(path), read_only=True, data_only=True)
    shown, lines = [], []
    try:
        for sheet in book.worksheets:
            if sheet.sheet_state != "visible":
                continue
            rows, cut = [], False
            for number, row in enumerate(sheet.iter_rows(values_only=True)):
                if number >= MAX_ROWS:
                    cut = True
                    break
                rows.append([_cell(value) for value in row[:MAX_COLS]])
            while rows and not any(rows[-1]):  # leere Zeilen am Ende
                rows.pop()
            width = max((max((i + 1 for i, v in enumerate(r) if v), default=0) for r in rows), default=0)
            if not width:
                continue
            rows = [(r + [""] * width)[:width] for r in rows]
            title = html.escape(sheet.title, quote=False)
            body = "".join("<tr>" + "".join(f"<{'th' if n == 0 else 'td'}>{html.escape(v, quote=False)}</{'th' if n == 0 else 'td'}>"
                                            for v in row) + "</tr>" for n, row in enumerate(rows))
            note = f"<p>Gezeigt sind die ersten {MAX_ROWS} Zeilen.</p>" if cut else ""
            shown.append(f'<h2>{title}</h2><div class="sheet"><table>{body}</table></div>{note}')
            lines.append(sheet.title)
            lines += [" | ".join(v for v in row if v) for row in rows if any(row)]
    finally:
        book.close()
    if not shown:
        raise Unreadable("Die Datei enthält kein Blatt mit Inhalt.")
    return "".join(shown), "\n".join(lines)[:MAX_TEXT]


# --- Suche --------------------------------------------------------------------------------------------

def chunks(text: str) -> list[str]:
    """Der Text in Abschnitten für die Suche: ganze Absätze, je Abschnitt rund CHUNK Zeichen."""
    found, current, size = [], [], 0
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        if size + len(line) > CHUNK and current:
            found.append("\n".join(current))
            current, size = [], 0
        while len(line) > CHUNK:  # ein überlanger Absatz
            found.append(line[:CHUNK])
            line = line[CHUNK:]
        if size + len(line) > CHUNK and current:
            found.append("\n".join(current))
            current, size = [], 0
        current.append(line)
        size += len(line) + 1
    if current:
        found.append("\n".join(current))
    return found
