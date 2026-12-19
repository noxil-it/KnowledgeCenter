"""Englische Oberfläche (C-64): Sprache wählen und die Vorlagen übersetzen.

Die Vorlagen bleiben deutsch. Für Englisch lädt eine zweite Jinja-Umgebung dieselben Dateien und ersetzt beim Laden
die festen Texte durch ihre Übersetzung aus dem Katalog (app/i18n_en.py):

- Text zwischen den Elementen und in den Attributen placeholder, title, aria-label, alt, data-frage und data-frage-<wert>;
- Zeichenketten in Jinja-Ausdrücken, die angezeigt werden (`{{ "Eintragen" if … else "Bearbeiten" }}`), soweit sie
  wie Anzeigetext aussehen: Schlüssel wie "offen" oder "admin" bleiben, wie sie sind, damit Vergleiche und
  Formularwerte gelten.

Was aus der Datenbank oder aus dem Programm kommt (eingegebene Inhalte, Namen), fasst das nicht an: Es steht in den
Vorlagen als Ausdruck, nicht als fester Text. Texte aus dem Programm übersetzt `t()` dort, wo sie auf die Seite
gehen (Seitenleiste, Meldungen nach einem Formular, Fehlerseiten, Filter `| t` in den Vorlagen); ihr Katalog ist
app/i18n_en_programm.py. Was im Katalog fehlt, bleibt deutsch.
"""

import re
from collections.abc import Callable
from functools import lru_cache

from jinja2 import BaseLoader, Environment, TemplateNotFound

LANGS = (("de", "Deutsch"), ("en", "English"))
LANG_KEYS = {key for key, _label in LANGS}
COOKIE = "kc_lang"

_JINJA = re.compile(r"\{#.*?#\}|\{%.*?%\}|\{\{.*?\}\}", re.S)
_MARK = re.compile(r"\x00(\d+)\x00")
_ATTRS = re.compile(r'\b(placeholder|title|aria-label|alt|data-frage(?:-[a-z]+)?)="([^"]*)"')
# Alpine: Texte, die das Skript der Seite einsetzt (x-text, gebundene Attribute), stehen als '…' im Ausdruck
_JS_ATTRS = re.compile(r'(x-text|:placeholder|:title|:aria-label)="([^"]*)"')
_JS_LITERAL = re.compile(r"'((?:[^'\\\n]|\\.)*)'")
_LITERAL = re.compile(r'"((?:[^"\\\n]|\\.)*)"|\'((?:[^\'\\\n]|\\.)*)\'')
_KEYLIKE = re.compile(r"[a-z0-9_.\-/#?=&:%+ ]*")  # klein, ohne Umlaute: Schlüssel, Klassen, Adressen
_EDGE = " \t\r\n·›:–-()…,.?!|/+*„“\"'←→✓"
Lookup = Callable[[str], str | None]


def pick(accept_language: str, chosen: str = "") -> str:
    """Sprache der Oberfläche: die gewählte, sonst die erste bekannte des Browsers, sonst Deutsch."""
    if chosen in LANG_KEYS:
        return chosen
    ranked = []
    for part in (accept_language or "").split(","):
        tag, _, quality = part.strip().partition(";q=")
        try:
            weight = float(quality) if quality else 1.0
        except ValueError:
            weight = 0.0
        if tag:
            ranked.append((-weight, len(ranked), tag.lower().split("-")[0]))
    return next((lang for _w, _i, lang in sorted(ranked) if lang in LANG_KEYS), "de")


def _piece(text: str, lookup: Lookup) -> str:
    """Ein Stück festen Texts übersetzen; Leerraum und Satzzeichen am Rand bleiben stehen. Steht das Stück samt
    seinen Randzeichen im Katalog („+ Termin“), gilt dieser Eintrag: So lässt sich ein Wort, das allein etwas
    anderes heißt, an einer Stelle anders übersetzen."""
    core = text.strip(_EDGE)
    if len(core) < 2 or not re.search(r"[A-Za-zÄÖÜäöüß]{2}", core):
        return text
    whole = text.strip()
    if whole != core:
        found = lookup(" ".join(whole.split()))
        if found is not None:
            return text.replace(whole, found, 1)
    start = text.index(core)
    normal = " ".join(core.split())
    found = lookup(normal)
    if found is None:
        return text
    return text[:start] + found + text[start + len(core):]


def _fragments(text: str, lookup: Lookup) -> str:
    """Text mit Platzhaltern für Jinja: jedes Stück dazwischen einzeln übersetzen."""
    parts = re.split(r"(\x00\d+\x00)", text)
    return "".join(part if _MARK.fullmatch(part) else _piece(part, lookup) for part in parts)


def _display_like(value: str) -> bool:
    return len(value) >= 2 and not _KEYLIKE.fullmatch(value) and bool(re.search(r"[A-Za-zÄÖÜäöüß]{2}", value))


def _literals(token: str, lookup: Lookup) -> str:
    """Zeichenketten in einem Jinja-Ausdruck übersetzen, wenn sie Anzeigetext sind und nicht verglichen werden."""
    if token.startswith("{#"):
        return token

    def swap(match: re.Match) -> str:
        value = match.group(1) if match.group(1) is not None else match.group(2)
        before = token[:match.start()].rstrip()
        after = token[match.end():].lstrip()
        if (not _display_like(value) or before.endswith(("==", "!=", " in", "[", "import", "extends", "include", "from"))
                or after.startswith(("==", "!=", "in ", "]"))):
            return match.group(0)
        found = _piece(value, lookup)
        if found == value:
            return match.group(0)
        quote = match.group(0)[0]
        return quote + found.replace("\\", "\\\\").replace(quote, "\\" + quote) + quote

    return _LITERAL.sub(swap, token)


def _js_literals(expression: str, lookup: Lookup) -> str:
    """Anzeigetexte in einem Alpine-Ausdruck übersetzen; verglichene Werte und Schlüssel bleiben."""

    def swap(match: re.Match) -> str:
        value = match.group(1)
        before = expression[:match.start()].rstrip()
        after = expression[match.end():].lstrip()
        if (not _display_like(value) or before.endswith(("===", "==", "!==", "!=", "[", "(")) or after.startswith(("===", "==", "!=", "]"))
                or "'" in (found := _piece(value, lookup)) or '"' in found or found == value):
            return match.group(0)
        return f"'{found}'"

    return _JS_LITERAL.sub(swap, expression)


def _tag_end(source: str, start: int) -> int:
    """Ende eines Elements ab `<`; `>` innerhalb von Anführungszeichen (Alpine-Ausdrücke) zählt nicht."""
    quote = ""
    for index in range(start + 1, len(source)):
        char = source[index]
        if quote:
            if char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == ">":
            return index
    return len(source) - 1


def translate_source(source: str, lookup: Lookup) -> str:
    """Quelltext einer Vorlage mit übersetzten festen Texten. `lookup` liefert die Übersetzung oder None."""
    tokens: list[str] = []

    def keep(match: re.Match) -> str:
        tokens.append(_literals(match.group(0), lookup))
        return f"\x00{len(tokens) - 1}\x00"

    marked = _JINJA.sub(keep, source)
    out: list[str] = []
    index, size = 0, len(marked)
    while index < size:
        if marked[index] == "<" and index + 1 < size and (marked[index + 1].isalpha() or marked[index + 1] in "/!"):
            end = _tag_end(marked, index)
            tag = marked[index:end + 1]
            tag = _ATTRS.sub(lambda m: f'{m.group(1)}="{_fragments(m.group(2), lookup)}"', tag)
            out.append(_JS_ATTRS.sub(lambda m: f'{m.group(1)}="{_js_literals(m.group(2), lookup)}"', tag))
            index = end + 1
            name = re.match(r"<(script|style)\b", tag, re.I)
            if name:  # Inhalt von Skripten und Stilen bleibt, wie er ist
                close = re.search(rf"</{name.group(1)}\s*>", marked[index:], re.I)
                stop = index + close.start() if close else size
                out.append(marked[index:stop])
                index = stop
        else:
            stop = index + 1
            while stop < size and not (marked[stop] == "<" and stop + 1 < size
                                       and (marked[stop + 1].isalpha() or marked[stop + 1] in "/!")):
                stop += 1
            out.append(_fragments(marked[index:stop], lookup))
            index = stop
    return _MARK.sub(lambda m: tokens[int(m.group(1))], "".join(out))


class TranslatingLoader(BaseLoader):
    """Lädt die Vorlagen der deutschen Umgebung und übersetzt ihren Quelltext."""

    def __init__(self, inner: BaseLoader, lookup: Lookup):
        self.inner, self.lookup = inner, lookup

    def get_source(self, environment: Environment, template: str):
        if self.inner is None:
            raise TemplateNotFound(template)
        source, filename, uptodate = self.inner.get_source(environment, template)
        return translate_source(source, self.lookup), filename, uptodate


_PLACE = re.compile(r"\{(\d*)(t?)\}")
_GROUP = re.compile(r"\\(\d)")
_SENTENCES = re.compile(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ0-9„“(])")


def _compile(german: str, english: str) -> tuple[re.Pattern, str, frozenset[int]]:
    """Eine Meldung mit wechselnden Teilen (app/i18n_en_programm.py): `{}` wird zur Gruppe, die Übersetzung nennt
    die Gruppen der Reihe nach (`{}`), nach Nummer (`{2}`) oder lässt sie selbst übersetzen (`{t}`, `{2t}`)."""
    pattern = re.compile("(.*)".join(re.escape(part) for part in german.split("{}")))
    translated: set[int] = set()
    count = 0

    def number(match: re.Match) -> str:
        nonlocal count
        count += 1
        index = int(match.group(1)) if match.group(1) else count
        if match.group(2):
            translated.add(index)
        return f"\\{index}"

    return pattern, _PLACE.sub(number, english), frozenset(translated)


@lru_cache(maxsize=1)
def catalog() -> tuple[dict[str, str], tuple]:
    """Feste Texte und Muster (regulärer Ausdruck, Ersetzung mit \\1 …, Gruppen, die selbst übersetzt werden)."""
    from app import i18n_en, i18n_en_programm

    texts = {**i18n_en.TEXTS, **i18n_en_programm.TEXTS}
    patterns = tuple((pattern, replacement, frozenset()) for pattern, replacement in i18n_en.PATTERNS)
    return texts, patterns + tuple(_compile(german, english) for german, english in i18n_en_programm.PATTERNS)


def lookup_en(text: str) -> str | None:
    texts, _patterns = catalog()
    return texts.get(text)


def _whole(text: str) -> str | None:
    """Einen Text als Ganzes: genau wie im Katalog, ohne Satzzeichen am Rand oder nach einem Muster."""
    texts, patterns = catalog()
    normal = " ".join(text.split())
    found = texts.get(normal)
    if found is not None:
        return found
    piece = _piece(text, texts.get)  # „Gespeichert.“ steht im Katalog ohne den Punkt
    if piece != text:
        return piece
    for pattern, replacement, translated in patterns:
        match = pattern.fullmatch(normal)
        if match:
            groups = [_translate(group) if index in translated else group
                      for index, group in enumerate(match.groups(), 1)]
            result = _GROUP.sub(lambda g, groups=groups: groups[int(g.group(1)) - 1], replacement)
            if result != normal:  # ein allgemeines Muster, das nichts übersetzt hat, zählt nicht
                return result
    return None


@lru_cache(maxsize=4096)
def _translate(text: str) -> str:
    texts, _patterns = catalog()
    found = texts.get(" ".join(text.split()))
    if found is not None:
        return found
    parts = _SENTENCES.split(text)  # zusammengesetzte Meldung: Satz für Satz
    done = [_whole(part) for part in parts] if len(parts) > 1 else []
    if done and all(part is not None for part in done):  # vor den Mustern: Die reichen sonst über Satzgrenzen
        return " ".join(done)
    found = _whole(text)
    if found is not None:
        return found
    if any(part is not None for part in done):
        return " ".join(part if new is None else new for part, new in zip(parts, done, strict=True))
    return text


def known(text: str) -> bool:
    """Ob der Katalog diesen Text kennt (für die Prüfung auf Lücken)."""
    return _whole(text) is not None or all(_whole(part) is not None for part in _SENTENCES.split(text))


def t(text, lang: str = "en"):
    """Text aus dem Programm übersetzen (Seitenleiste, Meldungen): genau wie im Katalog oder nach einem Muster mit
    Platzhaltern, eine zusammengesetzte Meldung Satz für Satz. Unbekanntes und alles, was kein Text ist, bleibt,
    wie es ist."""
    if lang != "en" or not isinstance(text, str) or not text:
        return text
    return _translate(text)


def audit_key(key: str) -> str:
    """Name einer Angabe in den Einzelheiten des Protokolls."""
    from app.i18n_en_programm import AUDIT_KEYS

    return AUDIT_KEYS.get(key, key)


@lru_cache(maxsize=1)
def js_texts() -> dict[str, str]:
    """Texte, die das Skript der Seiten einsetzt (app.js, kcText), mit ihrer Übersetzung."""
    from app.i18n_en_programm import JS

    return {text: _translate(text) for text in JS}
