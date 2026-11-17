"""Design: Akzentfarbe, Farbe der Seitenleiste und Schriften, einstellbar unter Verwaltung › Design.

Aus der gewählten Akzentfarbe entstehen die abgeleiteten Farben für den hellen und den dunklen Modus so, dass
Schrift lesbar bleibt (Kontrast mindestens 4,5:1 nach WCAG). Es werden nur mitgelieferte Schriften und die
Schriften des Geräts angeboten; nichts wird aus dem Netz geladen.
"""

import re
from functools import lru_cache

HEX = re.compile(r"#[0-9a-fA-F]{6}")
DEFAULT_ACCENT, DEFAULT_SIDEBAR = "#7c3aed", "#1a1a2e"
WHITE, LIGHT_SURFACE, DARK_SURFACE, SIDEBAR_TEXT = "#ffffff", "#ffffff", "#16162a", "#cbd5e1"
FONTS = (("inter", "Inter"), ("grotesk", "Space Grotesk"), ("system", "Schrift des Geräts"),
         ("serif", "Serifenschrift des Geräts"))
HEADING_FONTS = (("mono", "JetBrains Mono"), ("grotesk", "Space Grotesk"), ("text", "wie der Text"))
FONT_STACKS = {
    "inter": '"Inter", ui-sans-serif, system-ui, sans-serif',
    "grotesk": '"Space Grotesk", "Inter", ui-sans-serif, system-ui, sans-serif',
    "system": 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif',
    "serif": 'Georgia, "Times New Roman", serif',
    "mono": '"JetBrains Mono", ui-monospace, SFMono-Regular, monospace',
}


def rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def to_hex(values: tuple[float, float, float]) -> str:
    return "#" + "".join(f"{max(0, min(255, round(v))):02x}" for v in values)


def mix(color: str, other: str, share: float) -> str:
    """`share` von `other` in `color` mischen (0: nur color, 1: nur other)."""
    a, b = rgb(color), rgb(other)
    return to_hex(tuple(x + (y - x) * share for x, y in zip(a, b, strict=True)))


def luminance(color: str) -> float:
    def channel(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(v) for v in rgb(color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def readable(color: str, on: str, toward: str, minimum: float = 4.5) -> str:
    """Die Farbe schrittweise Richtung `toward` (Schwarz oder Weiß) schieben, bis sie auf `on` lesbar ist."""
    for step in range(21):
        candidate = mix(color, toward, step / 20)
        if contrast(candidate, on) >= minimum:
            return candidate
    return toward


def problem(accent: str, sidebar: str) -> str:
    """Meldung, wenn eine der Farben nicht taugt; sonst leer."""
    for label, value in (("Akzentfarbe", accent), ("Seitenleiste", sidebar)):
        if value and not HEX.fullmatch(value):
            return f"{label}: Erwartet wird eine Farbe wie #7c3aed."
    if sidebar and contrast(SIDEBAR_TEXT, sidebar) < 4.5:
        return "Seitenleiste: Die Farbe ist zu hell; die Schrift der Seitenleiste ist hell."
    return ""


@lru_cache(maxsize=32)
def css(accent: str, sidebar: str, font: str, heading_font: str) -> str:
    """Die CSS-Variablen, die von der Vorgabe abweichen (für <style> im Seitenkopf); leer, wenn nichts abweicht."""
    light: list[str] = []
    dark: list[str] = []
    if HEX.fullmatch(accent or "") and accent.lower() != DEFAULT_ACCENT:
        button = readable(accent, WHITE, "#000000")  # weiße Schrift auf Schaltflächen
        light += [f"--nkc-accent:{button}", f"--nkc-accent-dark:{mix(button, '#000000', 0.18)}",
                  f"--nkc-link:{readable(accent, LIGHT_SURFACE, '#000000', 5.5)}",
                  f"--nkc-accent-surface:{mix(accent, LIGHT_SURFACE, 0.9)}"]
        dark += [f"--nkc-link:{readable(accent, DARK_SURFACE, '#ffffff', 5.5)}",
                 f"--nkc-accent-surface:{mix(accent, DARK_SURFACE, 0.75)}"]
    if HEX.fullmatch(sidebar or "") and sidebar.lower() != DEFAULT_SIDEBAR:
        light += [f"--nkc-sidebar:{sidebar.lower()}", f"--nkc-sidebar-active:{mix(sidebar, WHITE, 0.12)}",
                  f"--nkc-sidebar-line:{mix(sidebar, WHITE, 0.24)}"]
    if font in FONT_STACKS and font != "inter":
        light.append(f"--nkc-font:{FONT_STACKS[font]}")
    if heading_font != "mono":
        stack = FONT_STACKS["grotesk"] if heading_font == "grotesk" else "var(--nkc-font)"
        light.append(f"--nkc-font-heading:{stack}")
    out = ":root{" + ";".join(light) + "}" if light else ""
    if dark:
        out += '@media screen{:root[data-theme="dark"]{' + ";".join(dark) + "}}"  # Druck und PDF bleiben hell
    return out


def css_for(settings) -> str:
    return css(settings.design_accent, settings.design_sidebar, settings.design_font, settings.design_heading_font)
