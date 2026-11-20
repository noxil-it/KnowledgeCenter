"""Abschnitte (Chunks) aus den Blöcken eines Dokuments bilden.

Reine Logik ohne Abhängigkeiten: Der Token-Zähler wird hereingereicht, damit die
Tests ohne Tokenizer laufen und der Worker den Tokenizer des Embedding-Modells
verwenden kann.
"""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass

TokenCounter = Callable[[str], int]

_SENTENCE_END = re.compile(r"(?<=[.!?…:;])\s+")
_TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{2,}")
_CELL_BORDER = re.compile(r"(?<!\\)\|")


@dataclass(frozen=True)
class Block:
    """Ein Strukturelement aus dem Parser."""

    kind: str  # "heading" | "text" | "table"
    text: str
    level: int = 0  # nur bei heading: 1 = oberste Ebene
    page: int | None = None


@dataclass(frozen=True)
class Chunk:
    ord: int
    heading_path: str | None
    page: int | None
    text: str
    token_count: int


@dataclass(frozen=True)
class _Piece:
    text: str
    tokens: int
    page: int | None
    is_table: bool = False
    carried: bool = False  # Überlappung aus dem vorigen Abschnitt


def _split_chars(word: str, limit: int, count: TokenCounter) -> list[str]:
    """Zeichenkette ohne Leerzeichen, die allein zu lang ist (Schlüssel, kodierte Blöcke, Füllzeichen): in Stücke
    schneiden, die passen."""
    parts, rest = [], word
    while rest and count(rest) > limit:
        size = max(1, len(rest) * limit // count(rest))
        while size > 1 and count(rest[:size]) > limit:
            size = max(1, size * 3 // 4)
        parts.append(rest[:size])
        rest = rest[size:]
    if rest:
        parts.append(rest)
    return parts


def _split_words(text: str, limit: int, count: TokenCounter) -> list[str]:
    parts, current = [], []
    for word in text.split():
        if current and count(" ".join([*current, word])) > limit:
            parts.append(" ".join(current))
            current = []
        if not current and count(word) > limit:
            *full, word = _split_chars(word, limit, count)
            parts.extend(full)
        current.append(word)
    if current:
        parts.append(" ".join(current))
    return parts


def _split_text(text: str, limit: int, count: TokenCounter) -> list[str]:
    """Zu langen Absatz an Satzgrenzen teilen, notfalls an Wortgrenzen."""
    if count(text) <= limit:
        return [text]
    parts, current = [], ""
    for sentence in _SENTENCE_END.split(text):
        if count(sentence) > limit:
            if current:
                parts.append(current)
                current = ""
            parts.extend(_split_words(sentence, limit, count))
            continue
        candidate = f"{current} {sentence}" if current else sentence
        if count(candidate) > limit:
            parts.append(current)
            current = sentence
        else:
            current = candidate
    if current:
        parts.append(current)
    return parts


def _cells(line: str) -> list[str]:
    """Zellen einer Tabellenzeile in Markdown, ohne Füllzeichen."""
    inner = line.strip()
    inner = inner[1:] if inner.startswith("|") else inner
    inner = inner[:-1] if inner.endswith("|") and not inner.endswith("\\|") else inner
    return [" ".join(cell.replace("\\|", "|").split()) for cell in _CELL_BORDER.split(inner)]


def _row(cells: list[str]) -> str:
    return "| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |"


def _compact_table(text: str) -> tuple[list[str], list[str]]:
    """Tabelle ohne Füllzeichen: Kopfzellen (leer, wenn sie keinen Kopf hat) und die Zeilen.

    Exportierte Tabellen füllen jede Spalte mit Leerzeichen und Strichen auf die Breite der längsten Zelle auf.
    Eine einzige lange Zelle bläht dann jede Zeile auf Tausende Zeichen auf, die nichts sagen.
    """
    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) > 1 and _TABLE_SEPARATOR.match(lines[1]):
        return _cells(lines[0]), [_row(_cells(line)) for line in lines[2:]]
    return [], [_row(_cells(line)) for line in lines]


def _split_row(header: list[str], row: str, limit: int, count: TokenCounter) -> list[str]:
    """Zeile, die schon allein nicht passt (lange Zelle): je Zelle „Spalte: Wert“, die lange an Wortgrenzen geteilt."""
    cells = _cells(row)
    names = header if len(header) == len(cells) else [""] * len(cells)
    parts, current = [], []
    for pair in (f"{name}: {cell}" if name else cell for name, cell in zip(names, cells, strict=True) if cell):
        if count(pair) > limit or (current and count("\n".join([*current, pair])) > limit):
            if current:
                parts.append("\n".join(current))
            current = []
        if count(pair) > limit:
            parts.extend(_split_words(pair, limit, count))
        else:
            current.append(pair)
    if current:
        parts.append("\n".join(current))
    return parts


def _split_table(text: str, limit: int, count: TokenCounter) -> list[str]:
    """Tabelle möglichst ganz lassen; ist sie zu groß, zeilenweise teilen und den Kopf wiederholen."""
    header, rows = _compact_table(text)
    head = [_row(header), "|" + "---|" * len(header)] if header else []
    whole = "\n".join([*head, *rows])
    if count(whole) <= limit:
        return [whole] if whole else []
    parts, current = [], list(head)

    def close() -> None:
        nonlocal current
        if len(current) > len(head):
            parts.append("\n".join(current))
        current = list(head)

    for row in rows:
        if count("\n".join([*head, row])) > limit:
            close()
            parts.extend(_split_row(header, row, limit, count))
            continue
        if len(current) > len(head) and count("\n".join([*current, row])) > limit:
            close()
        current.append(row)
    close()
    if not parts and head:  # nur ein Kopf, und der passt nicht
        parts = _split_text(" | ".join(cell for cell in header if cell), limit, count)
    return parts


def _overlap_tail(pieces: list[_Piece], overlap_tokens: int, count: TokenCounter) -> _Piece | None:
    """Die letzten Sätze des Abschnitts, höchstens overlap_tokens lang. Tabellen werden nicht überlappt."""
    if overlap_tokens <= 0 or not pieces or pieces[-1].is_table:
        return None
    last = pieces[-1]
    tail: list[str] = []
    for sentence in reversed(_SENTENCE_END.split(last.text)):
        candidate = " ".join([sentence, *tail])
        if count(candidate) > overlap_tokens:
            break
        tail.insert(0, sentence)
    if not tail:
        return None
    text = " ".join(tail)
    if text == last.text:  # der ganze letzte Absatz würde wiederholt
        return None
    return _Piece(text=text, tokens=count(text), page=last.page, carried=True)


def chunk_blocks(
    blocks: Iterable[Block],
    count_tokens: TokenCounter,
    max_tokens: int = 420,
    min_tokens: int = 120,
    overlap_tokens: int = 50,
) -> list[Chunk]:
    """Blöcke zu Abschnitten von höchstens max_tokens packen.

    - Getrennt wird an Überschriften und Absätzen. Ein Abschnitt unter min_tokens wird
      nicht an der nächsten Überschrift abgeschlossen, sondern läuft weiter; die
      Überschrift steht dann im Text.
    - heading_path und Seite gehören zum ersten Block des Abschnitts.
    - Aufeinanderfolgende Abschnitte desselben Kapitels überlappen um etwa overlap_tokens.
    """
    piece_limit = max_tokens - overlap_tokens
    chunks: list[Chunk] = []
    headings: list[tuple[int, str]] = []
    buffer: list[_Piece] = []
    buffer_path: str | None = None

    def fresh_tokens() -> int:
        return sum(p.tokens for p in buffer if not p.carried)

    def flush(keep_overlap: bool) -> None:
        nonlocal buffer
        if not any(not p.carried for p in buffer):
            buffer = []
            return
        text = "\n\n".join(p.text for p in buffer)
        page = next((p.page for p in buffer if not p.carried), buffer[0].page)
        chunks.append(Chunk(len(chunks), buffer_path, page, text, count_tokens(text)))
        tail = _overlap_tail(buffer, overlap_tokens, count_tokens) if keep_overlap else None
        buffer = [tail] if tail else []

    def add(piece: _Piece) -> None:
        nonlocal buffer_path
        if buffer and sum(p.tokens for p in buffer) + piece.tokens > max_tokens:
            flush(keep_overlap=True)
        if not any(not p.carried for p in buffer):
            buffer_path = " > ".join(title for _, title in headings) or None
        buffer.append(piece)

    for block in blocks:
        text = block.text.strip()
        if not text:
            continue
        if block.kind == "heading":
            level = block.level or 1
            small = 0 < fresh_tokens() < min_tokens
            if not small:
                flush(keep_overlap=False)
            while headings and headings[-1][0] >= level:
                headings.pop()
            headings.append((level, text))
            if small:  # kleiner Abschnitt läuft weiter, Überschrift bleibt sichtbar
                add(_Piece(text=text, tokens=count_tokens(text), page=block.page))
            continue
        is_table = block.kind == "table"
        splitter = _split_table if is_table else _split_text
        for part in splitter(text, piece_limit, count_tokens):
            add(_Piece(text=part, tokens=count_tokens(part), page=block.page, is_table=is_table))

    flush(keep_overlap=False)
    return chunks
