"""Zellen für CSV-Dateien, die in einer Tabellenkalkulation geöffnet werden."""


def cell(value) -> str:
    """Text einer Zelle. Was wie eine Formel beginnt, bekommt ein Hochkomma davor: Excel und andere rechnen sonst
    einen Eintrag wie „=HYPERLINK(…)“ aus, den jemand von außen eingeschleust hat (Benutzername, Antwort, Name)."""
    text = ", ".join(str(v) for v in value) if isinstance(value, list | tuple) else "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text
