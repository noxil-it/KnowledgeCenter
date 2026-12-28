"""Zahlen aus Formularen, Adressen und Verzeichnissen erkennen (B-83).

`str.isdigit()` nimmt jedes Zeichen an, das Unicode als Ziffer führt: auch „²“, an dem `int()` scheitert, und Ziffern
anderer Schriften („٣“), die `hmac.compare_digest` ablehnt. Beides endete als Fehler 500. Eine Zahl ist hier nur, was
aus 0–9 besteht und in 64 Bit passt: Danach gelingt `int()` immer, und die Datenbank nimmt den Wert als Zahl an.
"""

MAX_DIGITS = 18


def is_number(value: str) -> bool:
    return 0 < len(value) <= MAX_DIGITS and value.isascii() and value.isdigit()
