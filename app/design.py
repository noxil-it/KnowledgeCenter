"""Design: Akzentfarbe, Farbe der Schaltflächen, Farbe der Seitenleiste und Schriften (Verwaltung › Design).

Aus drei Farben entstehen alle Töne für den hellen und den dunklen Modus:

- Akzentfarbe: Verweise, Markierungen und ihre zarte Fläche.
- Schaltflächen (leer: wie die Akzentfarbe): gefüllte Flächen. Ihre Schrift ist weiß oder dunkel, je nachdem,
  was lesbar ist; eine helle Farbe bleibt also hell.
- Seitenleiste: die Seitenleiste und im dunklen Modus die Farbfamilie der Karten und Linien.

Was eingestellt ist, wird so gezeigt: Seitenleiste und Schaltflächen haben in beiden Modi die gewählte Farbe.
Angepasst wird nur, wo Schrift sonst nicht lesbar wäre (Verweise, mittlere Töne unter weißer Schrift) oder eine
Schaltfläche auf der dunklen Karte verschwände.

Schrift bleibt lesbar (Kontrast mindestens 4,5:1 nach WCAG). Es werden nur mitgelieferte Schriften und die
Schriften des Geräts angeboten; nichts wird aus dem Netz geladen.
"""

import colorsys
import re
from functools import lru_cache

HEX = re.compile(r"#[0-9a-fA-F]{6}")
DEFAULT_ACCENT, DEFAULT_SIDEBAR = "#7c3aed", "#1a1a2e"
WHITE, BLACK, LIGHT_SURFACE, SIDEBAR_TEXT = "#ffffff", "#000000", "#ffffff", "#cbd5e1"
DARK_SURFACE, DARK_LINE = "#16162a", "#2d2d5e"  # Karten und Linien im dunklen Modus (Vorgabe)
SURFACE_SATURATION, LINE_SATURATION = 0.75, 0.5  # so kräftig dürfen sie bei eigener Seitenleiste höchstens sein
DARK_TEXT = "#0f172a"  # Schrift auf hellen Schaltflächen
VISIBLE = 2.0  # Kontrast, ab dem sich eine Schaltfläche von der dunklen Karte abhebt; darunter wird sie aufgehellt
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


def readable(color: str, on: str, toward: str, minimum: float = 4.5, steps: int = 20) -> str:
    """Die Farbe schrittweise Richtung `toward` (Schwarz oder Weiß) schieben, bis sie auf `on` lesbar ist."""
    for step in range(steps + 1):
        candidate = mix(color, toward, step / steps)
        if contrast(candidate, on) >= minimum:
            return candidate
    return toward


def lighter(color: str, on: str, minimum: float) -> str:
    """Die Farbe aufhellen, bis sie auf der dunklen Fläche `on` den Kontrast erreicht. Anders als das Mischen mit
    Weiß behält das den Farbton und die Sättigung: Ein dunkles Blau wird ein helles Blau, kein Graublau."""
    hue, lightness, saturation = colorsys.rgb_to_hls(*(v / 255 for v in rgb(color)))
    for step in range(51):
        candidate = to_hex(tuple(v * 255 for v in colorsys.hls_to_rgb(hue, lightness + (1 - lightness) * step / 50,
                                                                      saturation)))
        if contrast(candidate, on) >= minimum:
            return candidate
    return WHITE


def tone(color: str, like: str, limit: float) -> str:
    """Der Farbton von `color` mit der Helligkeit von `like`. Die Sättigung bleibt die von `color` (höchstens
    `limit`): Neben einer kräftigen Seitenleiste wirkt eine blasse Karte grau."""
    hue, _, saturation = colorsys.rgb_to_hls(*(v / 255 for v in rgb(color)))
    _, lightness, _ = colorsys.rgb_to_hls(*(v / 255 for v in rgb(like)))
    return to_hex(tuple(v * 255 for v in colorsys.hls_to_rgb(hue, lightness, min(saturation, limit))))


def fill(color: str, surface: str) -> tuple[str, str, str]:
    """Gefüllte Fläche auf `surface`: (Farbe, Farbe unter dem Mauszeiger, Schrift darauf).

    Eine helle Farbe bleibt hell und bekommt dunkle Schrift. Eine mittlere wird etwas abgedunkelt, bis weiße
    Schrift lesbar ist. Verschwände sie auf einer dunklen Fläche, wird sie aufgehellt.
    """
    if luminance(surface) < 0.2 and contrast(color, surface) < VISIBLE:
        color = lighter(color, surface, VISIBLE)
    if contrast(color, WHITE) < 3:
        return color, mix(color, BLACK, 0.1), DARK_TEXT
    color = readable(color, WHITE, BLACK, steps=50)
    return color, mix(color, BLACK, 0.18), WHITE


def link(accent: str, surface: str) -> tuple[str, str]:
    """Verweisfarbe und zarte Akzentfläche auf `surface`: Die Verweisfarbe ist auf beiden lesbar."""
    if luminance(surface) < 0.2:
        color = lighter(accent, surface, 5.5)
        soft = mix(color, surface, 0.85)
        return lighter(color, soft, 4.5), soft
    soft = mix(accent, surface, 0.9)
    return readable(readable(accent, surface, BLACK, 5.5), soft, BLACK, steps=50), soft


def problem(accent: str, button: str, sidebar: str) -> str:
    """Meldung, wenn eine der Farben nicht taugt; sonst leer."""
    for label, value in (("Akzentfarbe", accent), ("Schaltflächen", button), ("Seitenleiste", sidebar)):
        if value and not HEX.fullmatch(value):
            return f"{label}: Erwartet wird eine Farbe wie #7c3aed."
    if sidebar and contrast(SIDEBAR_TEXT, sidebar) < 4.5:
        return "Seitenleiste: Die Farbe ist zu hell; die Schrift der Seitenleiste ist hell."
    return ""


def sidebar_vars(color: str) -> list[str]:
    return [f"--nkc-sidebar:{color}", f"--nkc-sidebar-active:{mix(color, WHITE, 0.12)}",
            f"--nkc-sidebar-line:{mix(color, WHITE, 0.24)}", f"--nkc-sidebar-soft:{mix(color, WHITE, 0.7)}"]


@lru_cache(maxsize=32)
def css(accent: str, button: str, sidebar: str, font: str, heading_font: str) -> str:
    """Die CSS-Variablen, die von der Vorgabe abweichen (für <style> im Seitenkopf); leer, wenn nichts abweicht."""
    accent = accent.lower() if HEX.fullmatch(accent or "") and accent.lower() != DEFAULT_ACCENT else ""
    button = button.lower() if HEX.fullmatch(button or "") else ""
    sidebar = sidebar.lower() if HEX.fullmatch(sidebar or "") and sidebar.lower() != DEFAULT_SIDEBAR else ""
    light: list[str] = []
    dark: list[str] = []
    dark_surface = tone(sidebar, DARK_SURFACE, SURFACE_SATURATION) if sidebar else DARK_SURFACE
    if sidebar:
        light += sidebar_vars(sidebar)
        # dunkel: Karten fast im Ton der Seitenleiste (wie in der Vorgabe), Linien heller in derselben Farbe
        dark += [f"--nkc-surface:{dark_surface}", f"--nkc-line:{tone(sidebar, DARK_LINE, LINE_SATURATION)}"]
    if accent:
        color, soft = link(accent, LIGHT_SURFACE)
        light += [f"--nkc-link:{color}", f"--nkc-accent-surface:{soft}"]
        color, soft = link(accent, dark_surface)
        dark += [f"--nkc-link:{color}", f"--nkc-accent-surface:{soft}"]
    if button or accent:
        names = ("--nkc-accent", "--nkc-accent-dark", "--nkc-on-accent")
        on_light = fill(button or accent, LIGHT_SURFACE)
        on_dark = fill(button or accent, dark_surface)
        light += [f"{name}:{value}" for name, value in zip(names, on_light, strict=True)]
        if on_dark != on_light:
            dark += [f"{name}:{value}" for name, value in zip(names, on_dark, strict=True)]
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
    return css(settings.design_accent, settings.design_button, settings.design_sidebar, settings.design_font,
               settings.design_heading_font)


# Töne der hellen Seite in der Vorgabe (wie in input.css). Eine Fläche um den Kasten gibt es in E-Mails nicht: Sie
# steht auf dem Hintergrund des Mailprogramms (im dunklen Modus färbte es das Grau der Seite blau).
PAGE_FG, PAGE_MUTED, PAGE_LINE = "#1a1a2e", "#5a6078", "#e2e5ee"
DEFAULT_LINK, DEFAULT_ACCENT_SURFACE, DEFAULT_SIDEBAR_SOFT = "#6b21a8", "#f3ebff", "#a5b4fc"


@lru_cache(maxsize=32)
def mail_palette(accent: str, button: str, sidebar: str) -> dict[str, str]:
    """Farben für HTML-E-Mails (app/mailhtml.py) aus denselben Einstellungen und mit denselben Regeln wie css() im
    hellen Modus. Ungültiges und Leeres gilt als Vorgabe."""
    accent = accent.lower() if HEX.fullmatch(accent or "") and accent.lower() != DEFAULT_ACCENT else ""
    button = button.lower() if HEX.fullmatch(button or "") else ""
    sidebar = sidebar.lower() if HEX.fullmatch(sidebar or "") and sidebar.lower() != DEFAULT_SIDEBAR else ""
    palette = {"surface": LIGHT_SURFACE, "fg": PAGE_FG, "muted": PAGE_MUTED, "line": PAGE_LINE,
               "accent": accent or DEFAULT_ACCENT, "link": DEFAULT_LINK, "accent_surface": DEFAULT_ACCENT_SURFACE,
               "button": DEFAULT_ACCENT, "on_button": WHITE, "sidebar": sidebar or DEFAULT_SIDEBAR,
               "sidebar_text": "#f1f5f9", "sidebar_soft": mix(sidebar, WHITE, 0.7) if sidebar else DEFAULT_SIDEBAR_SOFT}
    if accent:
        palette["link"], palette["accent_surface"] = link(accent, LIGHT_SURFACE)
    if button or accent:
        palette["button"], _, palette["on_button"] = fill(button or accent, LIGHT_SURFACE)
    return palette


def mail_palette_for(settings) -> dict[str, str]:
    return mail_palette(settings.design_accent, settings.design_button, settings.design_sidebar)


# In E-Mails gibt es keine mitgelieferten Schriften: die gewählte zuerst, dann was auf den Geräten sicher ist.
# Nur einfache Anführungszeichen: Die Angabe steht in style="…" (C-171, doppelte beendeten das Attribut).
MAIL_FONTS = {
    "serif": "Georgia, 'Times New Roman', serif",
    "system": "-apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif",
    "inter": "Inter, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif",
    "grotesk": "'Space Grotesk', Inter, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif",
}
MAIL_BRAND_FONT = "'Space Grotesk', " + MAIL_FONTS["system"]  # Schriftzug wie --font-brand der Seite
