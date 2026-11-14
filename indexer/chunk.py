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


def _split_words(text: str, limit: int, count: TokenCounter) -> list[str]:
    parts, current = [], []
    for word in text.split():
        if current and count(" ".join([*current, word])) > limit:
            parts.append(" ".join(current))
            current = []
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


def _split_table(text: str, limit: int, count: TokenCounter) -> list[str]:
    """Tabelle möglichst ganz lassen; ist sie zu groß, zeilenweise teilen und den Kopf wiederholen."""
    if count(text) <= limit:
        return [text]
    lines = text.splitlines()
    header = lines[:2] if len(lines) > 2 and _TABLE_SEPARATOR.match(lines[1]) else []
    rows = lines[len(header):]
    parts, current = [], list(header)
    for row in rows:
        if len(current) > len(header) and count("\n".join([*current, row])) > limit:
            parts.append("\n".join(current))
            current = list(header)
        current.append(row)
    if len(current) > len(header):
        parts.append("\n".join(current))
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
