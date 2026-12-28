"""Dateien in Blöcke (Überschriften, Absätze, Tabellen) mit Seitenzahlen zerlegen.

TXT und MD werden direkt gelesen. Alle anderen Formate laufen durch Docling;
Docling wird erst beim ersten Bedarf importiert, weil der Import und das Laden
der Modelle teuer sind und die Tests ohne Docling auskommen sollen.
"""

import codecs
import logging
import re
from collections.abc import Iterable, Iterator
from pathlib import Path

from indexer.chunk import Block

log = logging.getLogger("kc.indexer.parse")

PLAIN_TEXT_EXTS = {".txt", ".md"}

# Sehr große Textdateien (Exporte, Protokolle mit hunderten Megabyte) werden Stück für Stück gelesen: Ein Absatz
# ohne Leerzeile, eine Tabelle oder eine Zeile ohne Ende darf nicht als Ganzes im Speicher liegen und nicht als
# Ganzes gezählt werden. Über diesen Längen wird an einer Zeilengrenze geschnitten; der Text bleibt vollständig.
BLOCK_MAX_CHARS = 20_000
LINE_MAX_CHARS = 20_000

# Nur der Anfang ist ein Muster, das Ende schneidet heading() ab: „(.+?)\s*#*\s*$“ brauchte für eine Überschrift mit
# einigen tausend Leerzeichen Minuten bis Stunden und hielt den Leseprozess fest (B-81).
_HEADING = re.compile(r"^(#{1,6})\s+(\S.*)$")
_FENCE = re.compile(r"^\s*(```|~~~)")
_TABLE_SEPARATOR = re.compile(r"^\|?\s*:?-{2,}")  # für Zeilen ohne Leerraum am Anfang
_SENTENCE_ENDS = (".", "!", "?", "…", ":", ";")
_NOT_CP1252 = (b"\x81", b"\x8d", b"\x8f", b"\x90", b"\x9d")  # diese Bytes belegt Windows-1252 nicht


def _text_encoding(path: Path) -> tuple[str, str]:
    """Kodierung einer Textdatei: UTF-16, wenn sie mit dessen Kennung beginnt (Editor unter Windows „Unicode“,
    Ausgaben der PowerShell); sonst UTF-8, sonst Windows-1252, sonst UTF-8 mit Ersatzzeichen. Geprüft wird die
    ganze Datei in Stücken, ohne sie im Speicher zu halten."""
    utf8 = codecs.getincrementaldecoder("utf-8")()
    is_utf8 = is_cp1252 = True
    with path.open("rb") as source:
        if source.read(2) in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE):
            return "utf-16", "replace"
        source.seek(0)
        while (is_utf8 or is_cp1252) and (block := source.read(1 << 20)):
            if is_utf8:
                try:
                    utf8.decode(block)
                except UnicodeDecodeError:
                    is_utf8 = False
            if is_cp1252 and any(byte in block for byte in _NOT_CP1252):
                is_cp1252 = False
    if is_utf8:
        try:
            utf8.decode(b"", final=True)
        except UnicodeDecodeError:
            is_utf8 = False
    if is_utf8:
        return "utf-8-sig", "strict"
    return ("cp1252", "strict") if is_cp1252 else ("utf-8", "replace")


def heading(line: str) -> tuple[int, str] | None:
    """Ebene und Titel einer Markdown-Überschrift („## Titel“, auch „## Titel ##“), sonst None."""
    found = _HEADING.match(line)
    if found is None:
        return None
    title = found.group(2).rstrip()
    return len(found.group(1)), title.rstrip("#").rstrip() or title[:1]


def read_text_lines(path: Path) -> Iterator[str]:
    """Die Zeilen einer Textdatei, eine nach der anderen. Eine Zeile über LINE_MAX_CHARS kommt in Stücken, die an
    einem Leerzeichen enden."""
    encoding, errors = _text_encoding(path)
    with path.open(encoding=encoding, errors=errors) as source:
        rest = ""
        while piece := source.readline(LINE_MAX_CHARS):
            rest += piece
            if piece.endswith("\n") or len(piece) < LINE_MAX_CHARS:  # Zeile zu Ende (oder die Datei)
                yield from rest.splitlines()  # auch an Seitenvorschub und den übrigen Zeilentrennern
                rest = ""
                continue
            cut = max(rest.rfind(" "), rest.rfind("\t"))
            head, rest = (rest[:cut], rest[cut + 1:]) if cut > 0 else (rest, "")
            yield from head.splitlines()
        yield from rest.splitlines()


def blocks_from_lines(lines: Iterable[str], page: int | None = None) -> Iterator[Block]:
    """Markdown grob in Überschriften, Absätze und Tabellen zerlegen, Block für Block."""
    paragraph: list[str] = []
    table: list[str] = []
    size = table_size = 0  # Zeichen im offenen Absatz und in der offenen Tabelle
    table_head = 0  # so viele Zeilen der offenen Tabelle sind der wiederholte Kopf
    in_fence = False

    def flush_paragraph() -> Iterator[Block]:
        nonlocal size
        if paragraph:
            yield Block("text", "\n".join(paragraph), page=page)
            paragraph.clear()
            size = 0

    def flush_table(more: bool = False) -> Iterator[Block]:
        """more: Die Tabelle geht weiter; der nächste Block beginnt wieder mit ihrem Kopf."""
        nonlocal table_size, table_head
        if len(table) > table_head:
            yield Block("table", "\n".join(table), page=page)
        head = table[:2] if more and len(table) > 1 and _TABLE_SEPARATOR.match(table[1]) else []
        table[:] = head
        table_head = len(head)
        table_size = sum(len(line) for line in head)

    for line in lines:
        if _FENCE.match(line):
            yield from flush_table()
            paragraph.append(line)
            in_fence = not in_fence
            if not in_fence:
                yield from flush_paragraph()
            continue
        if in_fence:
            paragraph.append(line)
            size += len(line)
            if size >= BLOCK_MAX_CHARS:
                yield from flush_paragraph()
            continue
        if line.lstrip().startswith("|"):
            yield from flush_paragraph()
            table.append(line.strip())
            table_size += len(line)
            if table_size >= BLOCK_MAX_CHARS and len(table) > table_head:
                yield from flush_table(more=True)
            continue
        yield from flush_table()
        title = heading(line)
        if title:
            yield from flush_paragraph()
            yield Block("heading", title[1], level=title[0], page=page)
        elif not line.strip():
            yield from flush_paragraph()
        else:
            paragraph.append(line.rstrip())
            size += len(line)
            # Absatz ohne Leerzeile über viele Seiten: nach einem Satzende schneiden, spätestens bei der doppelten Länge
            if size >= BLOCK_MAX_CHARS and (size >= 2 * BLOCK_MAX_CHARS or paragraph[-1].endswith(_SENTENCE_ENDS)):
                yield from flush_paragraph()
    yield from flush_table()
    yield from flush_paragraph()


def markdown_to_blocks(markdown: str, page: int | None = None) -> list[Block]:
    return list(blocks_from_lines(markdown.splitlines(), page))


class DoclingParser:
    """Hält einen Docling-Konverter für den ganzen Indexlauf."""

    def __init__(self, artifacts_path: str | None, num_threads: int, timeout_s: float, ocr: bool,
                 ocr_langs: tuple[str, ...] = ("deu", "eng"), ocr_jobs: int = 4):
        from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        from docling.document_converter import DocumentConverter, PdfFormatOption

        from indexer.ocr import tesseract_options

        options = PdfPipelineOptions()
        options.artifacts_path = artifacts_path
        options.accelerator_options = AcceleratorOptions(num_threads=num_threads, device=AcceleratorDevice.CPU)
        options.document_timeout = timeout_s
        # OCR nur für Bildbereiche: Seiten mit Textebene werden nicht per OCR gelesen.
        options.do_ocr = ocr
        options.do_table_structure = True

        def converter(ocr_options):
            options.ocr_options = ocr_options
            made = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})
            made.initialize_pipeline(InputFormat.PDF)  # lädt die Modelle und zeigt, ob Docling die OCR-Variante annimmt
            return made

        # Mehrere Bildbereiche gleichzeitig, Tesseract je mit einem Rechen-Thread (indexer/ocr.py).
        try:
            self._converter = converter(tesseract_options(ocr_langs, ocr_jobs))
        except Exception:
            if ocr_jobs <= 1:
                raise
            log.warning("Texterkennung mehrerer Bildbereiche zugleich ist nicht verfügbar, es geht nacheinander weiter",
                        exc_info=True)
            self._converter = converter(tesseract_options(ocr_langs, 1))

    def parse(self, path: Path) -> list[Block]:
        from docling.datamodel.base_models import ConversionStatus
        from docling_core.types.doc import DocItemLabel, TableItem, TextItem

        result = self._converter.convert(path, raises_on_error=True)
        if result.status not in (ConversionStatus.SUCCESS, ConversionStatus.PARTIAL_SUCCESS):
            raise RuntimeError(f"Docling: {result.status.name}")
        document = result.document

        blocks: list[Block] = []
        for item, _level in document.iterate_items():
            page = item.prov[0].page_no if getattr(item, "prov", None) else None
            if isinstance(item, TableItem):
                text = item.export_to_markdown(doc=document)
                if text.strip():
                    blocks.append(Block("table", text, page=page))
            elif isinstance(item, TextItem):
                if item.label in (DocItemLabel.PAGE_HEADER, DocItemLabel.PAGE_FOOTER):
                    continue
                if item.label == DocItemLabel.TITLE:
                    blocks.append(Block("heading", item.text, level=1, page=page))
                elif item.label == DocItemLabel.SECTION_HEADER:
                    blocks.append(Block("heading", item.text, level=getattr(item, "level", 1) + 1, page=page))
                elif item.label == DocItemLabel.LIST_ITEM:
                    blocks.append(Block("text", f"- {item.text}", page=page))
                else:
                    blocks.append(Block("text", item.text, page=page))
        return _merge_list_items(blocks)


def _merge_list_items(blocks: list[Block]) -> list[Block]:
    """Aufeinanderfolgende Listenpunkte derselben Seite zu einem Absatz zusammenziehen."""
    merged: list[Block] = []
    for block in blocks:
        previous = merged[-1] if merged else None
        if (
            previous is not None
            and block.kind == "text"
            and previous.kind == "text"
            and block.text.startswith("- ")
            and previous.text.startswith("- ")
            and block.page == previous.page
        ):
            merged[-1] = Block("text", f"{previous.text}\n{block.text}", page=previous.page)
        else:
            merged.append(block)
    return merged
