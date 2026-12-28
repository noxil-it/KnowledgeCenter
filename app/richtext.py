"""Seitentext der Bereiche: eine kleine, sichere Auszeichnung statt HTML.

Alles wird zuerst maskiert; danach entstehen nur die hier erzeugten Elemente. Unterstützt: Überschriften (`#`,
`##`, `###`), Listen (`- ` und `1. `), Absätze, **fett**, *kursiv*, `Code`, Verweise `[Text](https://…)` oder
`[Text](/pfad)` und nackte Adressen.
"""

import re
from html import escape

from markupsafe import Markup

_LINK = re.compile(r"\[([^\]\n]{1,200})\]\(((?:https?://|/(?!/))[^\s)]{1,500})\)")
_URL = re.compile(r"(?<![\"'>=\w/])(https?://[^\s<]{3,500}[^\s<.,;:!?)\]])")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
# Kursiv: *so*. Anfang und Ende je für sich gesucht und in _italic() gepaart: Als ein Muster („Anfang(.+?)Ende“)
# suchte jeder Stern ohne Gegenstück bis ans Zeilenende, eine Zeile aus 100.000 Zeichen brauchte 25 Sekunden (B-82).
_ITALIC_START = re.compile(r"(?<![*\w])\*(?!\s)")
_ITALIC_END = re.compile(r"(?<!\s)\*(?![*\w])")
_CODE = re.compile(r"`([^`\n]+)`")
_HEADING = re.compile(r"^(#{1,3})\s+(.+)$")
_BULLET = re.compile(r"^[-*]\s+(.+)$")
_NUMBER = re.compile(r"^\d{1,3}[.)]\s+(.+)$")


def _anchor(target: str) -> str:
    attrs = "" if target.startswith("/") else ' target="_blank" rel="noopener noreferrer"'
    return f'<a href="{target}"{attrs}>'


def _italic(text: str) -> str:
    """*kursiv* als <em>: vom Stern vor einem Wort bis zum nächsten Stern hinter einem Wort."""
    ends = [found.start() for found in _ITALIC_END.finditer(text)]
    out: list[str] = []
    done = nth = 0  # bis hierhin ist die Zeile übernommen; das nächste Ende, das noch infrage kommt
    for found in _ITALIC_START.finditer(text):
        start = found.start()
        if start < done:  # liegt in dem, was schon kursiv ist
            continue
        while nth < len(ends) and ends[nth] < start + 2:  # dazwischen steht mindestens ein Zeichen
            nth += 1
        if nth == len(ends):
            break
        end = ends[nth]
        out += (text[done:start], "<em>", text[start + 1:end], "</em>")
        done = end + 1
    out.append(text[done:])
    return "".join(out)


def _inline(text: str) -> str:
    """Eine Zeile: maskieren, dann Code, Verweise, fett und kursiv."""
    parts: list[str] = []

    def keep(html: str) -> str:
        parts.append(html)
        return f"\x00{len(parts) - 1}\x00"

    out = escape(text, quote=True)
    out = _CODE.sub(lambda m: keep(f"<code>{m.group(1)}</code>"), out)
    out = _LINK.sub(lambda m: keep(f"{_anchor(m.group(2))}{m.group(1)}</a>"), out)
    out = _URL.sub(lambda m: keep(f"{_anchor(m.group(1))}{m.group(1)}</a>"), out)
    out = _BOLD.sub(r"<strong>\1</strong>", out)
    out = _italic(out)
    return re.sub(r"\x00(\d+)\x00", lambda m: parts[int(m.group(1))], out)


def slug(title: str, used: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", title.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
                  .replace("ß", "ss")).strip("-") or "abschnitt"
    candidate, n = base, 2
    while candidate in used:
        candidate, n = f"{base}-{n}", n + 1
    used.add(candidate)
    return candidate


def render(source: str) -> tuple[Markup, list[tuple[str, str]]]:
    """Liefert das HTML und das Inhaltsverzeichnis (Anker, Titel) aus den Überschriften der ersten beiden Ebenen."""
    html: list[str] = []
    toc: list[tuple[str, str]] = []
    used: set[str] = set()
    paragraph: list[str] = []
    list_tag = ""

    def close() -> None:
        nonlocal list_tag
        if paragraph:
            html.append("<p>" + "<br>".join(paragraph) + "</p>")
            paragraph.clear()
        if list_tag:
            html.append(f"</{list_tag}>")
            list_tag = ""

    for raw in source.replace("\r\n", "\n").replace("\x00", "").split("\n"):
        line = raw.strip()
        heading, bullet, number = _HEADING.match(line), _BULLET.match(line), _NUMBER.match(line)
        if not line:
            close()
        elif heading:
            close()
            level = len(heading.group(1)) + 1  # die Seite selbst trägt die erste Ebene
            anchor = slug(heading.group(2), used)
            if level <= 3:
                toc.append((anchor, heading.group(2)))
            html.append(f'<h{level} id="{anchor}">{_inline(heading.group(2))}</h{level}>')
        elif bullet or number:
            tag = "ul" if bullet else "ol"
            if list_tag != tag:
                close()
                html.append(f"<{tag}>")
                list_tag = tag
            html.append(f"<li>{_inline((bullet or number).group(1))}</li>")
        else:
            if list_tag:
                close()
            paragraph.append(_inline(line))
    close()
    return Markup("\n".join(html)), toc


def sections(title: str, source: str) -> list[tuple[str, str]]:
    """Für die Suche: der Text in Abschnitten je Überschrift (Überschrift, Text ohne Auszeichnung)."""
    found: list[tuple[str, list[str]]] = [(title, [])]
    for raw in source.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        heading = _HEADING.match(line)
        if heading:
            found.append((heading.group(2), []))
        elif line:
            plain = _LINK.sub(r"\1", line)
            found[-1][1].append(re.sub(r"[*`]", "", re.sub(r"^[-*]\s+", "", plain)))
    return [(heading, "\n".join(lines)) for heading, lines in found if lines] or [(title, title)]


def plain(source: str, limit: int = 0) -> str:
    """Der Text ohne Auszeichnung in einer Zeile, auf Wunsch gekürzt (für Listen und Mitteilungen)."""
    words = []
    for raw in source.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        heading = _HEADING.match(line)
        line = heading.group(2) if heading else re.sub(r"^(?:[-*]|\d{1,3}[.)])\s+", "", line)
        if line:
            words.append(re.sub(r"[*`]", "", _LINK.sub(r"\1", line)))
    text_ = " · ".join(words)
    return text_ if not limit or len(text_) <= limit else text_[:limit].rsplit(" ", 1)[0] + " …"
