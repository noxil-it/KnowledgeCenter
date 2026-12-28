"""Abschnitte (Chunks) aus den Blöcken eines Dokuments bilden.

Reine Logik ohne Abhängigkeiten: Der Token-Zähler wird hereingereicht, damit die
Tests ohne Tokenizer laufen und der Worker den Tokenizer des Embedding-Modells
verwenden kann.
"""

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from functools import lru_cache
from itertools import islice

TokenCounter = Callable[[str], int]

_SENTENCE_END = re.compile(r"(?<=[.!?…:;])\s+")
_TABLE_SEPARATOR = re.compile(r"^\|?\s*:?-{2,}")  # für Zeilen ohne Leerraum am Anfang
_CELL_BORDER = re.compile(r"(?<!\\)\|")
_WORD = re.compile(r"\S+")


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


def _surely_over(text: str, limit: int) -> bool:
    """Mehr Wörter als limit: Dann sind es auch mehr Token, ohne zu zählen. Ein Text von vielen Megabyte (Absatz
    ohne Leerzeile, Tabelle mit hunderttausend Zeilen) wird so nie als Ganzes gezählt – das kostete ein Vielfaches
    seiner Größe an Arbeitsspeicher."""
    return sum(1 for _ in islice(_WORD.finditer(text), limit + 1)) > limit


def _fits(text: str, limit: int, count: TokenCounter) -> bool:
    return not _surely_over(text, limit) and count(text) <= limit


def _split_chars(word: str, limit: int, count: TokenCounter) -> list[str]:
    """Zeichenkette ohne Leerzeichen, die allein zu lang ist (Schlüssel, kodierte Blöcke, Füllzeichen): in Stücke
    schneiden, die passen."""
    parts, rest = [], word
    while rest and (tokens := count(rest)) > limit:
        size = max(1, len(rest) * limit // tokens)
        while size > 1 and count(rest[:size]) > limit:
            size = max(1, size * 3 // 4)
        parts.append(rest[:size])
        rest = rest[size:]
    if rest:
        parts.append(rest)
    return parts


def _run_end(items: list[str], start: int, limit: int, count: TokenCounter, join: Callable[[list[str]], str],
             guess: int) -> int:
    """Wie viele Stücke ab start zusammen noch passen: das größte end mit count(join(items[start:end])) <= limit,
    mindestens start + 1 (das erste Stück prüft der Aufrufer).

    Dasselbe Ergebnis wie Stück für Stück anzuhängen und jedes Mal neu zu zählen, aber mit wenigen Zählungen je
    Teil statt einer je Stück: Geschätzt wird aus dem Verhältnis der letzten Zählung, gezählt wird genau. Bei
    Texten aus sehr vielen kurzen Zeilen oder Wörtern wurde sonst das Vielfache des Textes gezählt.
    guess: so viele Stücke hatte der vorige Teil."""
    fits, over = start + 1, len(items) + 1  # fits passt, over passt nicht mehr
    probe = start + max(2, guess)
    while over - fits > 1:
        probe = min(max(probe, fits + 1), over - 1)
        run = join(items[start:probe])
        if _surely_over(run, limit):
            over, probe = probe, start + (probe - start) // 2
            continue
        tokens = count(run)
        if tokens <= limit:
            fits = probe
        else:
            over = probe
        probe = start + (probe - start) * limit // max(tokens, 1)
    return fits


def _split_words(text: str, limit: int, count: TokenCounter) -> list[str]:
    words = text.split()
    parts: list[str] = []
    start, guess = 0, limit // 2
    while start < len(words):
        if count(words[start]) > limit:
            *full, words[start] = _split_chars(words[start], limit, count)
            parts.extend(full)
        end = _run_end(words, start, limit, count, " ".join, guess)
        parts.append(" ".join(words[start:end]))
        guess, start = end - start, end
    return parts


def _split_text(text: str, limit: int, count: TokenCounter) -> list[str]:
    """Zu langen Absatz an Satzgrenzen teilen, notfalls an Wortgrenzen."""
    if _fits(text, limit, count):
        return [text]
    sentences = _SENTENCE_END.split(text)
    parts: list[str] = []
    start, guess = 0, 8
    while start < len(sentences):
        if not _fits(sentences[start], limit, count):
            parts.extend(_split_words(sentences[start], limit, count))
            start += 1
            continue
        end = _run_end(sentences, start, limit, count, " ".join, guess)
        parts.append(" ".join(sentences[start:end]))
        guess, start = end - start, end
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
    if len(lines) > 1 and _TABLE_SEPARATOR.match(lines[1].lstrip()):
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
    if _fits(whole, limit, count):
        return [whole] if whole else []
    parts: list[str] = []

    def with_head(run: list[str]) -> str:
        return "\n".join([*head, *run])

    start, guess = 0, 8
    while start < len(rows):
        if not _fits(with_head([rows[start]]), limit, count):
            parts.extend(_split_row(header, rows[start], limit, count))
            start += 1
            continue
        end = _run_end(rows, start, limit, count, with_head, guess)
        parts.append(with_head(rows[start:end]))
        guess, start = end - start, end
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
    """Alle Abschnitte auf einmal (siehe iter_chunks)."""
    return list(iter_chunks(blocks, count_tokens, max_tokens, min_tokens, overlap_tokens))


def iter_chunks(
    blocks: Iterable[Block],
    count_tokens: TokenCounter,
    max_tokens: int = 420,
    min_tokens: int = 120,
    overlap_tokens: int = 50,
) -> Iterator[Chunk]:
    """Blöcke zu Abschnitten von höchstens max_tokens packen, einer nach dem anderen: Bei sehr großen Dateien
    liegen weder alle Blöcke noch alle Abschnitte zugleich im Speicher.

    - Getrennt wird an Überschriften und Absätzen. Ein Abschnitt unter min_tokens wird
      nicht an der nächsten Überschrift abgeschlossen, sondern läuft weiter; die
      Überschrift steht dann im Text.
    - heading_path und Seite gehören zum ersten Block des Abschnitts.
    - Aufeinanderfolgende Abschnitte desselben Kapitels überlappen um etwa overlap_tokens.
    """
    piece_limit = max_tokens - overlap_tokens
    count_tokens = lru_cache(maxsize=16)(count_tokens)  # ein Teil wird beim Teilen und gleich danach noch einmal gezählt
    done: list[Chunk] = []  # fertige Abschnitte, bis sie abgegeben sind
    made = 0
    headings: list[tuple[int, str]] = []
    buffer: list[_Piece] = []
    buffer_path: str | None = None

    def fresh_tokens() -> int:
        return sum(p.tokens for p in buffer if not p.carried)

    def flush(keep_overlap: bool) -> None:
        nonlocal buffer, made
        if not any(not p.carried for p in buffer):
            buffer = []
            return
        text = "\n\n".join(p.text for p in buffer)
        page = next((p.page for p in buffer if not p.carried), buffer[0].page)
        done.append(Chunk(made, buffer_path, page, text, count_tokens(text)))
        made += 1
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
        else:
            is_table = block.kind == "table"
            splitter = _split_table if is_table else _split_text
            for part in splitter(text, piece_limit, count_tokens):
                add(_Piece(text=part, tokens=count_tokens(part), page=block.page, is_table=is_table))
        yield from done
        done.clear()

    flush(keep_overlap=False)
    yield from done
