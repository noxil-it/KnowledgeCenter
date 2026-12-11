"""HTML-Teil der E-Mails (C-171): der fertige Text der E-Mail im Aussehen der Anwendung.

Jede E-Mail geht als multipart/alternative hinaus: der Text, wie er aus der Vorlage kommt (app/mailtemplates.py),
und daraus dieses HTML. Das HTML entsteht aus dem Text, damit beide immer dasselbe sagen und eigene Vorlagen ohne
HTML-Kenntnisse auskommen:

- Absätze trennt eine Leerzeile, Zeilenumbrüche bleiben.
- Der erste Absatz wird Überschrift, wenn er eine Zeile ist und im Betreff vorkommt (Vorgabe: „{mitteilung}“).
- Ein Absatz, der nur aus einer Adresse in der Anwendung besteht, davor höchstens eine kurze Beschriftung mit
  Doppelpunkt („Zur Anwendung: https://…“), wird eine Schaltfläche. Andere Adressen werden Verweise.
- Der Schluss für alle E-Mails (Einstellung mail_footer, C-174) steht klein unter dem Kasten, ohne Auszeichnung.
- **fett**, *kursiv* und Zeilen mit „- “ (Aufzählung) werden formatiert (mailtemplates.runs, C-173).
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
from app.mailtemplates import BULLET, PLACEHOLDER, footer_text, plain, runs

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
EDIT_ROOT = "kc-edit"  # bearbeitbarer Inhalt in editor()
FOOTER_ROOT = "kc-footer"  # bearbeitbarer Schluss in editor()
CARET = "\u200b"  # Platz für die Schreibmarke hinter einer Marke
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


def _links(text: str, palette: dict[str, str], highlight: str) -> str:
    """Ein Stück Text als HTML: maskiert, Adressen als Verweise."""
    out, pos = [], 0
    for match in URL.finditer(text):
        url, rest = _split_url(match.group(0))
        out.append(_mark(escape(text[pos:match.start()]), highlight, palette))
        out.append(f'<a href="{escape(url)}" style="color:{palette["link"]};text-decoration:underline;">'
                   f"{escape(url)}</a>{escape(rest)}")
        pos = match.end()
    out.append(_mark(escape(text[pos:]), highlight, palette))
    return "".join(out)


def _line(line: str, palette: dict[str, str], highlight: str) -> str:
    """Eine Zeile mit Auszeichnung (mailtemplates.runs): fett und kursiv, sonst wie _links."""
    out = []
    for chunk, bold, italic in runs(line):
        html = _links(chunk, palette, highlight)
        if italic:
            html = f"<em>{html}</em>"
        if bold:
            html = f"<strong>{html}</strong>"
        out.append(html)
    return "".join(out)


def _inline(text: str, palette: dict[str, str], highlight: str) -> str:
    """Zeilen eines Absatzes als HTML, getrennt durch <br>."""
    return "<br>".join(_line(line, palette, highlight) for line in text.split("\n"))


def _groups(paragraph: str) -> list[tuple[bool, list[str]]]:
    """Die Zeilen eines Absatzes in Gruppen: (Aufzählung?, Zeilen ohne Strich)."""
    groups: list[tuple[bool, list[str]]] = []
    for line in paragraph.split("\n"):
        bullet = line.startswith(BULLET)
        text = line[len(BULLET):] if bullet else line
        if groups and groups[-1][0] == bullet:
            groups[-1][1].append(text)
        else:
            groups.append((bullet, [text]))
    return groups


def _block(paragraph: str, palette: dict[str, str], highlight: str, font: str) -> str:
    """Ein Absatz als <p>, Aufzählungen darin als <ul>."""
    out = []
    for bullet, lines in _groups(paragraph):
        if bullet:
            items = "".join(f'<li style="margin:0 0 4px 0;">{_line(line, palette, highlight)}</li>' for line in lines)
            out.append(f'<ul style="margin:0 0 16px 0;padding:0 0 0 22px;font-family:{font};font-size:15px;'
                       f'line-height:1.55;color:{palette["fg"]};">{items}</ul>')
        else:
            out.append(f'<p style="margin:0 0 16px 0;font-family:{font};font-size:15px;line-height:1.55;'
                       f'color:{palette["fg"]};">{_inline(chr(10).join(lines), palette, highlight)}</p>')
    return "".join(out)


def _is_heading(index: int, paragraph: str, subject: str) -> bool:
    text = plain(paragraph).strip()
    return index == 0 and "\n" not in paragraph and bool(text) and text in subject


def roles(text: str, subject: str, base_url: str) -> list[str]:
    """Rolle jedes Absatzes einer Vorlage: „h“ Überschrift, „btn“ Schaltfläche, sonst leer.
    Für die Bearbeitung in der Mail (C-173); {link} steht dabei für eine Adresse in der Anwendung."""
    base = base_url.strip().rstrip("/")
    out = []
    for index, paragraph in enumerate(_paragraphs(text)):
        if _is_heading(index, paragraph, subject):
            out.append("h")
        elif base and _button_parts(plain(paragraph).replace("{link}", base + "/x"), base):
            out.append("btn")
        else:
            out.append("")
    return out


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


def _footer(footer: str, palette: dict[str, str]) -> str:
    """Der Schluss als HTML: maskiert, Adressen als Verweise, Zeilen getrennt durch <br>; keine Auszeichnung."""
    lines = footer_text(footer).split("\n")
    return f'<p style="margin:0;">{"<br>".join(_links(line, palette, "") for line in lines)}</p>' if lines[0] else ""


def render(text: str, subject: str, settings, *, highlight: str = "", with_logo: bool = False,
           preview: bool = False, footer: str | None = None) -> str:
    """Das HTML zur E-Mail mit diesem Text und Betreff; settings liefern Design, Adresse der Anwendung und den Schluss
    (footer: ein anderer Schluss, für die Vorschau). with_logo: Das Logo steht als Inline-Anhang LOGO_CID in derselben
    E-Mail. preview: für die Vorschau in der Verwaltung (C-172) das Logo aus der Anwendung statt aus dem Anhang,
    Verweise öffnen ein neues Fenster."""
    palette = design.mail_palette_for(settings)
    font = design.MAIL_FONTS.get(getattr(settings, "design_font", ""), design.MAIL_FONTS["inter"])
    paragraphs = _paragraphs(text)
    parts = []
    preheader = ""
    for index, paragraph in enumerate(paragraphs):
        if _is_heading(index, paragraph, subject):
            parts.append(f'<h1 style="margin:0 0 16px 0;font-family:{font};font-size:21px;line-height:1.3;font-weight:700;'
                         f'color:{palette["fg"]};">{_line(paragraph.strip(), palette, highlight)}</h1>')
            continue
        button = _button_parts(plain(paragraph), settings.app_base_url)
        if button:
            above, label, url = button
            if above:
                parts.append(_block(above, palette, highlight, font))
            parts.append(_button(label, url, palette, font))
            continue
        preheader = preheader or " ".join(plain(paragraph).split())
        parts.append(_block(paragraph, palette, highlight, font))
    if highlight:
        preheader = ""  # der Code gehört nicht in die Vorschau der Postfachliste
    footer_html = _footer(settings.mail_footer if footer is None else footer, palette)
    logo_src = PREVIEW_LOGO if preview else f"cid:{LOGO_CID}" if with_logo else ""
    return _document("".join(parts), footer_html, subject, palette, font, logo_src, preheader,
                     '<base target="_blank">' if preview else "")


def _chips(text: str) -> str:
    """Text für die Bearbeitung: maskiert, Platzhalter als nicht bearbeitbare Marken."""
    out, pos = [], 0
    for match in PLACEHOLDER.finditer(text):
        name = match.group(1)
        out.append(escape(text[pos:match.start()]))
        # dahinter ein unsichtbares Zeichen: sonst findet die Schreibmarke hinter einer Marke am Zeilenende keinen
        # Platz und springt in den nächsten Absatz (die Seite entfernt es beim Zurücklesen)
        out.append(f'<span class="kc-ph" contenteditable="false" data-ph="{escape(name)}">{{{escape(name)}}}</span>'
                   f"{CARET}")
        pos = match.end()
    out.append(escape(text[pos:]))
    return "".join(out)


def _edit_line(line: str) -> str:
    out = []
    for chunk, bold, italic in runs(line):
        html = _chips(chunk)
        if italic:
            html = f"<i>{html}</i>"
        if bold:
            html = f"<b>{html}</b>"
        out.append(html)
    return "".join(out)


def editor(text: str, subject: str, settings) -> str:
    """Die Mail zum Bearbeiten in der Verwaltung (C-173): Kopf und Farben wie beim Versand, der Inhalt bearbeitbar
    (contenteditable, ohne Skript in der Seite), Platzhalter als Marken; darunter der Schluss für alle E-Mails, als
    reiner Text bearbeitbar (C-174). Die Seite liest beides als Text zurück (kcMailTemplate in app.js); HTML wird nie
    gespeichert."""
    palette = design.mail_palette_for(settings)
    font = design.MAIL_FONTS.get(getattr(settings, "design_font", ""), design.MAIL_FONTS["inter"])
    paragraphs = _paragraphs(text)
    classes = {"h": ' class="kc-h"', "btn": ' class="kc-btn"', "": ""}
    blocks = []
    for paragraph, role in zip(paragraphs, roles(text, subject, settings.app_base_url), strict=True):
        for bullet, lines in _groups(paragraph):
            if bullet:
                blocks.append("<ul>" + "".join(f"<li>{_edit_line(line)}</li>" for line in lines) + "</ul>")
            else:
                blocks.append(f"<p{classes[role]}>" + "<br>".join(_edit_line(line) for line in lines) + "</p>")
    fg, size = palette["fg"], "font-size:15px;line-height:1.55;"
    style = f"""<style>
#{EDIT_ROOT}{{outline:none;min-height:120px;color:{fg};{size}}}
#{EDIT_ROOT} p{{margin:0 0 16px 0;}}
#{EDIT_ROOT} ul{{margin:0 0 16px 0;padding:0 0 0 22px;}}
#{EDIT_ROOT} li{{margin:0 0 4px 0;}}
#{EDIT_ROOT} .kc-h{{font-size:21px;line-height:1.3;font-weight:700;}}
#{EDIT_ROOT} .kc-btn{{display:table;margin:8px 0 20px 0;padding:11px 22px;border-radius:6px;font-weight:600;
  background:{palette['button']};color:{palette['on_button']};}}
.kc-ph{{display:inline-block;padding:0 5px;border-radius:4px;background:{palette['accent_surface']};
  color:{palette['link']};font:600 0.86em Consolas,'Courier New',monospace;white-space:nowrap;cursor:default;}}
.kc-btn .kc-ph{{background:rgba(255,255,255,0.22);color:inherit;}}
#{FOOTER_ROOT}{{outline:none;min-height:1.5em;white-space:pre-wrap;}}
#{FOOTER_ROOT}:hover,#{FOOTER_ROOT}:focus{{outline:1px dashed {palette['muted']};outline-offset:4px;}}
#{FOOTER_ROOT}:empty::before{{content:attr(data-leer);font-style:italic;}}
</style>"""
    content = f'<div id="{EDIT_ROOT}" contenteditable="true" spellcheck="true">{"".join(blocks) or "<p><br></p>"}</div>'
    footer_html = (f'<div id="{FOOTER_ROOT}" contenteditable="plaintext-only" spellcheck="true" '
                   f'data-leer="Kein Schluss">{escape(footer_text(settings.mail_footer))}</div>')
    return _document(content, footer_html, subject, palette, font, PREVIEW_LOGO, "", style)


def _document(content: str, footer_html: str, subject: str, palette: dict[str, str], font: str, logo_src: str,
              preheader: str, head: str) -> str:
    sidebar = palette["sidebar"]
    return f"""<!DOCTYPE html>
<html lang="de">
<head>
{head}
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
{content}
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
