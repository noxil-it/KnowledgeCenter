"""Stufe einer Quelle und ihrer Dateien: wie tief eine Freigabe erschlossen wird.

titel     nur Dateiname und Ort sind bekannt; die Datei wird nicht gelesen
volltext  die Datei wird gelesen und ist über ihren Inhalt zu finden; keine Vektoren, keine Quelle für die KI
ki        wie volltext, dazu Bedeutungssuche und Antworten der KI

Die Quelle hat eine Stufe für alles, was in ihr liegt. Regeln heben ausgewählte Dateien auf eine höhere Stufe:
ein Ordner mit Dateimuster (auch alle Unterordner) oder einzelne Dateien. Eine Regel senkt nie.
"""

import re
from dataclasses import dataclass
from fnmatch import translate

TITLE, FULLTEXT, AI = "titel", "volltext", "ki"
DEPTHS = (TITLE, FULLTEXT, AI)
RANK = {depth: rank for rank, depth in enumerate(DEPTHS)}
LABELS = {TITLE: "nur Titel", FULLTEXT: "Volltext", AI: "Volltext und KI"}

FOLDER, FILE = "ordner", "datei"
PATH_MAX = 1000


@dataclass(frozen=True)
class Rule:
    kind: str  # ordner | datei
    folder: str  # ordner: Ordner relativ zur Quelle ("" = die ganze Quelle); datei: Pfad der Datei
    pattern: str  # ordner: Muster für den Dateinamen, mehrere mit Komma ("*.pdf, *.docx"); leer = alle
    depth: str


def clean_path(value: str) -> str:
    """Pfad relativ zur Quelle, mit "/", ohne Schrägstriche am Rand. Unter Windows kopierte Pfade gelten auch."""
    parts = [part.strip() for part in value.replace("\\", "/").split("/")]
    return "/".join(part for part in parts if part and part != ".")[:PATH_MAX]


def clean_patterns(value: str) -> str:
    """Muster für Dateinamen, mit Komma getrennt; "pdf" und ".pdf" gelten als "*.pdf"."""
    patterns = []
    for raw in value.replace(";", ",").split(","):
        pattern = raw.strip()
        if not pattern or "/" in pattern or "\\" in pattern:
            continue
        if re.fullmatch(r"\.?\w{1,8}", pattern):
            pattern = "*." + pattern.lstrip(".")
        patterns.append(pattern)
    return ", ".join(dict.fromkeys(patterns))[:300]


class Matcher:
    """Stufe je Pfad aus der Stufe der Quelle und ihren Regeln. Groß- und Kleinschreibung zählt nicht."""

    def __init__(self, base: str, rules: list[Rule]):
        self.base = base
        self._files: dict[str, int] = {}
        self._folders: list[tuple[str, re.Pattern | None, int]] = []
        for rule in rules:
            rank = RANK[rule.depth]
            if rank <= RANK[base]:
                continue  # hebt nichts
            if rule.kind == FILE:
                key = rule.folder.lower()
                self._files[key] = max(rank, self._files.get(key, 0))
                continue
            patterns = [p.strip().lower() for p in rule.pattern.split(",") if p.strip()]
            names = re.compile("|".join(translate(p) for p in patterns)) if patterns else None
            self._folders.append((rule.folder.lower() + "/" if rule.folder else "", names, rank))

    @property
    def lifts(self) -> bool:
        """Hebt irgendeine Regel etwas über die Stufe der Quelle?"""
        return bool(self._files or self._folders)

    def depth(self, path: str) -> str:
        low = path.lower()
        rank = max(RANK[self.base], self._files.get(low, 0))
        if self._folders and rank < RANK[AI]:
            name = low.rsplit("/", 1)[-1]
            for prefix, names, rule_rank in self._folders:
                if rule_rank > rank and low.startswith(prefix) and (names is None or names.match(name)):
                    rank = rule_rank
        return DEPTHS[rank]
