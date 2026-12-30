"""Vergleiche der Bedingungen: am Schritt eines Ablaufs (app/flows.py, C-273–C-275) und an einer Frage, die nur
erscheint, wenn eine andere passend beantwortet ist (app/forms.py, C-276; die Seite rechnet dort mit: kcMet in
app.js). Was nicht dasteht, ist leer: „ist nicht“ und „ist Nein“ treffen zu, alles andere nicht. Bei mehreren
Werten (Frage mit mehreren Antworten, Gruppen) zählt, ob einer davon der Wert ist.

Ein Datum (C-282) steht als JJJJ-MM-TT da; „ab“ und „unter“ („vor dem“) vergleichen dann Tage statt Zahlen, „ist“
den Tag. Getippt gilt auch TT.MM.JJJJ.

Mehrere Bedingungen sind mit „alle“ oder „eine“ verknüpft; ein Eintrag der Liste kann selbst eine Gruppe sein
({match, conditions}, C-284) – so entsteht „A und (B oder C)“. Eine Gruppe in einer Gruppe gibt es nicht."""

import re
from datetime import date
from decimal import Decimal, InvalidOperation

_DAY = re.compile(r"(\d{4})-(\d{2})-(\d{2})|(\d{1,2})\.(\d{1,2})\.(\d{4})")


def day(value) -> date | None:
    """Das Datum, wenn der Wert eines ist (JJJJ-MM-TT oder TT.MM.JJJJ); sonst None."""
    found = _DAY.fullmatch(value.strip()) if isinstance(value, str) else None
    if not found:
        return None
    year, month, number = found.group(1, 2, 3) if found.group(1) else found.group(6, 5, 4)
    try:
        return date(int(year), int(month), int(number))
    except ValueError:
        return None


def number(value) -> Decimal | None:
    try:
        return Decimal(str(value).strip().replace(",", ".")) if value is not None and not isinstance(value, bool) else None
    except InvalidOperation:
        return None


def same(actual, value: str, *, numeric: bool = True) -> bool:
    """Gleich, ohne auf Groß und Klein oder Leerzeichen zu achten; numeric: Zahlen nach ihrem Wert („4“ ist „4,0“)."""
    if (found := day(actual)) is not None and (wanted := day(value)) is not None:
        return found == wanted
    found, wanted = (number(actual), number(value)) if numeric else (None, None)
    if found is not None and wanted is not None:
        return found == wanted
    return " ".join(str(actual if actual is not None else "").split()).casefold() == " ".join(value.split()).casefold()


def met(actual, op: str, value: str, *, numeric: bool = True) -> bool:
    if op in ("ja", "nein"):
        return (actual is True or actual == "ja") == (op == "ja")
    if isinstance(actual, list):
        return op in ("ist", "nicht", "enthaelt") and any(same(v, value, numeric=numeric) for v in actual) == (op != "nicht")
    if op in ("ab", "unter"):
        found, limit = day(actual), day(value)
        if found is None or limit is None:
            found, limit = number(actual), number(value)
        return found is not None and limit is not None and ((found >= limit) == (op == "ab"))
    if op == "enthaelt":
        return value.casefold() in str(actual if actual is not None else "").casefold()
    return same(actual, value, numeric=numeric) == (op == "ist")


def flat(listed) -> list[dict]:
    """Die einzelnen Bedingungen einer Liste, auch die aus ihren Gruppen."""
    return [c for entry in listed for c in (entry["conditions"] if "conditions" in entry else [entry])]


def together(listed, match: str, holds) -> bool:
    """Trifft die Liste zu? match: alle oder eine; holds(Bedingung) sagt es für die einzelne. Eine Gruppe zählt
    wie eine Bedingung: mit ihrer eigenen Verknüpfung. Eine leere Liste trifft zu."""
    met = [together(entry["conditions"], entry["match"], holds) if "conditions" in entry else holds(entry)
           for entry in listed]
    return (any(met) if match == "eine" else all(met)) if met else True
