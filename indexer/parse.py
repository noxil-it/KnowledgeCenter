"""Dateien in Blöcke (Überschriften, Absätze, Tabellen) mit Seitenzahlen zerlegen.

TXT und MD werden direkt gelesen. Alle anderen Formate laufen durch Docling;
Docling wird erst beim ersten Bedarf importiert, weil der Import und das Laden
der Modelle teuer sind und die Tests ohne Docling auskommen sollen.
"""

import re
from pathlib import Path

from indexer.chunk import Block

PLAIN_TEXT_EXTS = {".txt", ".md"}

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")


def read_text_file(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def markdown_to_blocks(markdown: str, page: int | None = None) -> list[Block]:
    """Markdown grob in Überschriften, Absätze und Tabellen zerlegen."""
    blocks: list[Block] = []
    paragraph: list[str] = []
    table: list[str] = []
    in_fence = False

    def flush_paragraph() -> None:
        if paragraph:
            blocks.append(Block("text", "\n".join(paragraph), page=page))
            paragraph.clear()

    def flush_table() -> None:
        if table:
            blocks.append(Block("table", "\n".join(table), page=page))
            table.clear()

    for line in markdown.splitlines():
        if _FENCE.match(line):
            flush_table()
            paragraph.append(line)
            in_fence = not in_fence
            if not in_fence:
                flush_paragraph()
            continue
        if in_fence:
            paragraph.append(line)
            continue
        if line.lstrip().startswith("|"):
            flush_paragraph()
            table.append(line.strip())
            continue
        flush_table()
        heading = _HEADING.match(line)
        if heading:
            flush_paragraph()
            blocks.append(Block("heading", heading.group(2), level=len(heading.group(1)), page=page))
        elif not line.strip():
            flush_paragraph()
        else:
            paragraph.append(line.rstrip())
    flush_table()
    flush_paragraph()
    return blocks


class DoclingParser:
    """Hält einen Docling-Konverter für den ganzen Indexlauf."""

    def __init__(self, artifacts_path: str | None, num_threads: int, timeout_s: float, ocr: bool,
                 ocr_langs: tuple[str, ...] = ("deu", "eng")):
        from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions, TesseractCliOcrOptions
        from docling.document_converter import DocumentConverter, PdfFormatOption

        options = PdfPipelineOptions()
        options.artifacts_path = artifacts_path
        options.accelerator_options = AcceleratorOptions(num_threads=num_threads, device=AcceleratorDevice.CPU)
        options.document_timeout = timeout_s
        # OCR nur für Bildbereiche: Seiten mit Textebene werden nicht per OCR gelesen.
        options.do_ocr = ocr
        options.ocr_options = TesseractCliOcrOptions(lang=list(ocr_langs))
        options.do_table_structure = True
        self._converter = DocumentConverter(
            format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
        )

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
