"""HTML-Teil der E-Mails (C-171): der fertige Text der E-Mail im Aussehen der Anwendung.

Jede E-Mail geht als multipart/alternative hinaus: der Text, wie er aus der Vorlage kommt (app/mailtemplates.py),
und daraus dieses HTML. Das HTML entsteht aus dem Text, damit beide immer dasselbe sagen und eigene Vorlagen ohne
HTML-Kenntnisse auskommen:

- Absätze trennt eine Leerzeile, Zeilenumbrüche bleiben.
- Der erste Absatz wird Überschrift, wenn er eine Zeile ist und im Betreff vorkommt (Vorgabe: „{mitteilung}“).
- Ein Absatz, der nur aus einer Adresse in der Anwendung besteht, davor höchstens eine kurze Beschriftung mit
  Doppelpunkt („Zur Anwendung: https://…“), wird eine Schaltfläche. Andere Adressen werden Verweise.
- Die Schlusszeile (mailtemplates.FOOTER) steht klein unter dem Kasten.
- Im Kopf steht das Logo der Anwendung als eingebettetes Bild (Inline-Anhang mit Content-ID, LOGO_CID; den Anhang
  hängt notify.build_message an). Ohne Bild steht im Kasten des Logos der kurze Alt-Text „KC“, daneben der
  Schriftzug; länger passt nicht in 36 Pixel.

Alles aus dem Text wird maskiert: Vorlagen und eingesetzte Werte kommen von Anwendern. Farben und Schrift kommen
aus Verwaltung › Design (design.mail_palette). Mailtauglich heißt: Tabellen, Stile im Element, keine Bilder aus dem
Netz und keine data:-Adressen, kein Skript, für Outlook eine feste Breite und eine sichere Schrift.
"""

import re
from functools import cache
from html import escape
from pathlib import Path

from app import design
from app.mailtemplates import FOOTER

WIDTH = 600
RADIUS = 8  # ein Kasten mit einem Rand um Kopf, Linie und Inhalt; die Zellen innen 1 Pixel weniger rund
LABEL_MAX = 40  # längere Beschriftungen bleiben Text über der Schaltfläche
BUTTON_LABEL = "Öffnen"
URL = re.compile(r"https?://[^\s<>\"']+")
TRAILING = ".,;:!?)»“"
SAFE_FONT = '"Segoe UI", Arial, sans-serif'
LOGO_PATH = Path(__file__).resolve().parent / "web" / "static" / "img" / "logo-96.png"
LOGO_CID = "kc-logo@knowledgecenter"  # ohne spitze Klammern; im HTML als cid:…
PREVIEW_LOGO = "/static/img/logo-96.png"  # dieselbe Datei, wie die Seitenleiste sie lädt
LOGO_SIZE, LOGO_ALT = 36, "KC"  # Alt-Text: muss in den Kasten des Bildes passen


@cache
def logo() -> bytes:
    """Das Logo der Seitenleiste (96 Pixel, gezeigt in 36)."""
    return LOGO_PATH.read_bytes()


def _paragraphs(text: str) -> list[str]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out, current = [], []
    for line in lines:
        if line.strip():
            current.append(line.rstrip())
        elif current:
            out.append("\n".join(current))
            current = []
    if current:
        out.append("\n".join(current))
    return out


def _split_url(match: str) -> tuple[str, str]:
    """Satzzeichen am Ende gehören nicht zur Adresse."""
    url = match.rstrip(TRAILING)
    return url, match[len(url):]


def _inline(text: str, palette: dict[str, str], highlight: str) -> str:
    """Ein Absatz als HTML: maskiert, Adressen als Verweise, Zeilenumbrüche als <br>."""
    out, pos = [], 0
    for match in URL.finditer(text):
        url, rest = _split_url(match.group(0))
        out.append(_mark(escape(text[pos:match.start()]), highlight, palette))
        out.append(f'<a href="{escape(url)}" style="color:{palette["link"]};text-decoration:underline;">'
                   f"{escape(url)}</a>{escape(rest)}")
        pos = match.end()
    out.append(_mark(escape(text[pos:]), highlight, palette))
    return "".join(out).replace("\n", "<br>")


def _mark(escaped: str, highlight: str, palette: dict[str, str]) -> str:
    """Den hervorgehobenen Wert (Code der Anmeldung) groß und gesperrt zeigen."""
    if not highlight:
        return escaped
    value = escape(highlight)
    return escaped.replace(value, (
        f'<span style="display:inline-block;padding:6px 12px;margin:4px 0;background:{palette["accent_surface"]};'
        f'color:{palette["fg"]};border-radius:6px;font-family:Consolas,\'Courier New\',monospace;font-size:24px;'
        f'font-weight:700;letter-spacing:4px;">{value}</span>'))


def _button(label: str, url: str, palette: dict[str, str], font: str) -> str:
    """Schaltfläche, die auch Outlook zeigt: Farbe an der Zelle, nicht nur am Verweis."""
    color, on = palette["button"], palette["on_button"]
    return (
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:8px 0 20px 0;">'
        f'<tr><td align="center" bgcolor="{color}" style="background:{color};border-radius:6px;padding:11px 22px;">'
        f'<a href="{escape(url)}" style="font-family:{font};color:{on};text-decoration:none;font-weight:600;'
        f'font-size:15px;display:inline-block;">{escape(label)}</a></td></tr></table>')


def _button_parts(paragraph: str, base_url: str) -> tuple[str, str, str] | None:
    """(Text darüber, Beschriftung, Adresse), wenn der Absatz eine Schaltfläche wird; sonst None."""
    base = base_url.strip().rstrip("/")
    if not base or "\n" in paragraph:
        return None
    label, _, rest = paragraph.rpartition(" ")
    url, tail = _split_url(rest.strip())
    if tail or not URL.fullmatch(url) or not (url == base or url.startswith(base + "/")):
        return None
    label = label.strip().rstrip(":").strip()
    if len(label) > LABEL_MAX:
        return label, BUTTON_LABEL, url
    return "", label or BUTTON_LABEL, url


def _brand(palette: dict[str, str], logo_src: str) -> str:
    """Kopf: Logo und Schriftzug wie in der Seitenleiste (zwei Zeilen, Knowledge fett, Center in der zarten Farbe),
    nebeneinander in Zellen (Outlook kennt kein Flex)."""
    font = design.MAIL_BRAND_FONT
    wordmark = (f'<span style="font-family:{font};font-weight:700;color:{palette["sidebar_text"]};">Knowledge</span>'
                f'<br><span style="font-family:{font};font-weight:400;color:{palette["sidebar_soft"]};">Center</span>')
    cell = f'font-family:{font};font-size:18px;line-height:18px;'
    if not logo_src:
        return f'<div style="{cell}">{wordmark}</div>'
    image = (f'<img src="{escape(logo_src)}" width="{LOGO_SIZE}" height="{LOGO_SIZE}" alt="{LOGO_ALT}" '
             f'style="display:block;width:{LOGO_SIZE}px;height:{LOGO_SIZE}px;border:0;outline:none;'
             f'color:{palette["sidebar_text"]};font-size:13px;line-height:{LOGO_SIZE}px;font-weight:700;'
             f'text-align:center;">')
    return ('<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>'
            f'<td valign="middle" style="padding:0 12px 0 0;">{image}</td>'
            f'<td valign="middle" style="{cell}">{wordmark}</td></tr></table>')


def render(text: str, subject: str, settings, *, highlight: str = "", with_logo: bool = False,
           preview: bool = False) -> str:
    """Das HTML zur E-Mail mit diesem Text und Betreff; settings liefern Design und Adresse der Anwendung.
    with_logo: Das Logo steht als Inline-Anhang LOGO_CID in derselben E-Mail. preview: für die Vorschau in der
    Verwaltung (C-172) das Logo aus der Anwendung statt aus dem Anhang, Verweise öffnen ein neues Fenster."""
    logo_src = PREVIEW_LOGO if preview else f"cid:{LOGO_CID}" if with_logo else ""
    palette = design.mail_palette_for(settings)
    font = design.MAIL_FONTS.get(getattr(settings, "design_font", ""), design.MAIL_FONTS["inter"])
    paragraphs = _paragraphs(text)
    footer = [p for p in paragraphs if p.strip() == FOOTER]
    paragraphs = [p for p in paragraphs if p.strip() != FOOTER]
    p_style = f"margin:0 0 16px 0;font-family:{font};font-size:15px;line-height:1.55;color:{palette['fg']};"
    parts = []
    preheader = ""
    for index, paragraph in enumerate(paragraphs):
        if index == 0 and "\n" not in paragraph and paragraph.strip() and paragraph.strip() in subject:
            parts.append(f'<h1 style="margin:0 0 16px 0;font-family:{font};font-size:21px;line-height:1.3;font-weight:700;'
                         f'color:{palette["fg"]};">{_inline(paragraph.strip(), palette, highlight)}</h1>')
            continue
        button = _button_parts(paragraph, settings.app_base_url)
        if button:
            above, label, url = button
            if above:
                parts.append(f'<p style="{p_style}">{_inline(above, palette, highlight)}</p>')
            parts.append(_button(label, url, palette, font))
            continue
        preheader = preheader or " ".join(paragraph.split())
        parts.append(f'<p style="{p_style}">{_inline(paragraph, palette, highlight)}</p>')
    if highlight:
        preheader = ""  # der Code gehört nicht in die Vorschau der Postfachliste
    footer_html = "".join(f'<p style="margin:0;">{_inline(p, palette, "")}</p>' for p in footer)
    sidebar = palette["sidebar"]
    return f"""<!DOCTYPE html>
<html lang="de">
<head>
{'<base target="_blank">' if preview else ''}
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<meta name="supported-color-schemes" content="light">
<title>{escape(subject)}</title>
<!--[if mso]><style>body,table,td,p,a,h1,span{{font-family:{SAFE_FONT} !important;}}</style><![endif]-->
</head>
<body style="margin:0;padding:0;font-family:{font};-webkit-text-size-adjust:100%;">
<div style="display:none;max-height:0;overflow:hidden;mso-hide:all;">{escape(preheader[:140])}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
<tr><td align="center" style="padding:24px 12px;">
<!--[if mso]><table role="presentation" width="{WIDTH}" cellpadding="0" cellspacing="0" border="0"><tr><td><![endif]-->
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width:100%;max-width:{WIDTH}px;font-family:{font};border:1px solid {palette['line']};border-radius:{RADIUS}px;border-collapse:separate;overflow:hidden;">
<tr><td bgcolor="{sidebar}" style="background:{sidebar};padding:16px 28px;border-radius:{RADIUS - 1}px {RADIUS - 1}px 0 0;">
{_brand(palette, logo_src)}
</td></tr>
<tr><td bgcolor="{palette['accent']}" style="background:{palette['accent']};height:4px;line-height:4px;font-size:4px;">&nbsp;</td></tr>
<tr><td bgcolor="{palette['surface']}" style="background:{palette['surface']};padding:28px 28px 12px 28px;border-radius:0 0 {RADIUS - 1}px {RADIUS - 1}px;">
{''.join(parts)}
</td></tr>
</table>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width:100%;max-width:{WIDTH}px;">
<tr><td style="padding:16px 28px;font-family:{font};font-size:12px;line-height:1.5;color:{palette['muted']};">{footer_html}</td></tr>
</table>
<!--[if mso]></td></tr></table><![endif]-->
</td></tr>
</table>
</body>
</html>
"""
