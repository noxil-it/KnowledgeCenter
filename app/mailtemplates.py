"""E-Mail-Vorlagen (C-100): Betreff und Text der E-Mail zu einer Mitteilung, je Ereignis anpassbar.

Jede Mitteilung gehört zu einem Ereignis (EVENTS): ihre Art (`notifications.kind`) oder, wo eine Art mehrere
Ereignisse deckt, der Schlüssel in `notifications.template` (Störungen: Ausfall, Wartung, behoben …). Beim Versand
gilt die eigene Vorlage des Ereignisses, sonst die allgemeine Vorlage, sonst die eingebaute Vorgabe.

Platzhalter stehen in geschweiften Klammern ({system}). Immer bekannt sind COMMON; manche Ereignisse bringen eigene
mit (Event.fields), ihre Werte legt die auslösende Stelle an der Mitteilung ab (`notifications.data`). Eine Zeile der
Vorlage, deren Platzhalter alle leer sind, entfällt („Ende: {ende}“ bei einer Störung ohne Ende).

Der Text kennt eine einfache Auszeichnung (C-173): **fett**, *kursiv* und Zeilen mit „- “ als Aufzählung. Ein
Backslash nimmt einem Zeichen diese Bedeutung (\\*, \\\\, \\- am Zeilenanfang); eingesetzte Werte werden so maskiert,
damit ein Sternchen im Titel einer Mitteilung nichts formatiert. Der Text-Teil der E-Mail ist der Text ohne
Auszeichnung (plain), den HTML-Teil baut app/mailhtml.py.

Der Schluss steht nicht in der Vorlage: Er gilt für alle E-Mails (Einstellung mail_footer, C-174) und wird beim
Versand angehängt (notify.build_message), im Text-Teil als letzter Absatz, im HTML klein unter dem Kasten.

Die Mitteilung in der Anwendung und die Karten in Teams-Kanälen bleiben, wie sie sind.
"""

import re
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

GENERAL = "allgemein"
SUBJECT_MAX, BODY_MAX = 200, 5000
PLACEHOLDER = re.compile(r"\{([A-Za-z_]+)\}")

DEFAULT_SUBJECT = "KnowledgeCenter: {mitteilung}"
FOOTER = "Diese Nachricht kommt vom NOXIL KnowledgeCenter."  # Vorgabe für den Schluss (config.mail_footer)

# Platzhalter jeder Vorlage: (Name, Bedeutung)
COMMON = (
    ("mitteilung", "Titel der Mitteilung"),
    ("text", "Text der Mitteilung"),
    ("link", "Adresse in der Anwendung"),
    ("empfaenger", "Name der Person, die die E-Mail bekommt"),
)
COMMON_NAMES = frozenset(name for name, _ in COMMON)
SAMPLE_RECIPIENT = "Erika Muster"


class TemplateError(ValueError):
    """Vorlage nicht speicherbar, mit einer Meldung für die Oberfläche."""


@dataclass(frozen=True)
class Event:
    """Ein Ereignis, zu dem Mitteilungen entstehen. title, text und link sind Beispiele für die Vorschau; fields
    nennt die eigenen Platzhalter: (Name, Bedeutung, Beispiel)."""

    key: str
    group: str
    label: str
    title: str
    text: str = ""
    link: str = "/mitteilungen"
    fields: tuple[tuple[str, str, str], ...] = ()

    @property
    def placeholders(self) -> tuple[tuple[str, str], ...]:
        return COMMON + tuple((name, meaning) for name, meaning, _ in self.fields)


def _incident(kind: str, title: str, start: str, end: str = "", duration: str = "") -> tuple[tuple[str, str, str], ...]:
    return (
        ("system", "Name des Systems", "Mailserver"),
        ("kategorie", "Kategorie des Systems", "Kommunikation"),
        ("art", "Ausfall, Störung oder Wartung", kind),
        ("titel", "Titel der Störung oder Wartung", title),
        ("beschreibung", "Hinweis für die Benutzer", "Senden und Empfangen ist in dieser Zeit nicht möglich."),
        ("beginn", "Beginn mit Datum und Uhrzeit", start),
        ("ende", "Ende mit Datum und Uhrzeit, leer solange offen", end),
        ("dauer", "Dauer von Beginn bis Ende, leer solange offen", duration),
    )


_IT, _NEWS, _FORMS, _SPACES = "IT-Infrastruktur", "Nachrichten", "Umfragen und Anträge", "Bereiche"
_REVIEWS, _ACKS, _ADMIN = "Überprüfungen", "Kenntnisnahme", "Verwaltung"
_IT_LINK = "/it-infrastruktur/stoerung/1/ansehen"
_PERMREQ, _PERMREQ_LINK = "Berechtigungsanträge", "/berechtigungsantraege/1"
_PERMREQ_FIELDS = (("person", "Für wen beantragt wird", "Erika Muster"),
                   ("antragsteller", "Wer den Antrag gestellt hat", "Max Beispiel"))
_DOCUMENT = ("dokument", "Name des Dokuments", "Reisekostenrichtlinie.pdf")

EVENTS: dict[str, Event] = {event.key: event for event in (
    Event(GENERAL, "", "Allgemeine Vorlage", "Neue Nachricht: Sommerfest",
          "Am 12.06. ab 16 Uhr auf dem Hof.", "/nachrichten/1"),
    Event("it_ausfall", _IT, "Ausfall", "Ausfall: Mailserver – Kein Versand",
          "Beginn 03.12.2026 09:15. Senden und Empfangen ist in dieser Zeit nicht möglich.", _IT_LINK,
          _incident("Ausfall", "Kein Versand", "03.12.2026 09:15")),
    Event("it_beeintraechtigung", _IT, "Störung", "Störung: Mailserver – Langsame Zustellung",
          "Beginn 03.12.2026 09:15. Senden und Empfangen ist in dieser Zeit nicht möglich.", _IT_LINK,
          _incident("Störung", "Langsame Zustellung", "03.12.2026 09:15")),
    Event("it_wartung", _IT, "Wartung angekündigt", "Wartung: Mailserver – Update",
          "Beginn 05.12.2026 18:00, Ende 05.12.2026 20:00. Senden und Empfangen ist in dieser Zeit nicht möglich.",
          _IT_LINK, _incident("Wartung", "Update", "05.12.2026 18:00", "05.12.2026 20:00", "2 h")),
    Event("it_behoben", _IT, "Störung behoben", "Behoben: Mailserver – Kein Versand",
          "Beginn 03.12.2026 09:15, Ende 03.12.2026 10:40. Senden und Empfangen ist in dieser Zeit nicht möglich.",
          _IT_LINK, _incident("Ausfall", "Kein Versand", "03.12.2026 09:15", "03.12.2026 10:40", "1 h 25 min")),
    Event("it_wartung_beendet", _IT, "Wartung beendet", "Behoben: Mailserver – Update",
          "Beginn 05.12.2026 18:00, Ende 05.12.2026 19:30. Senden und Empfangen ist in dieser Zeit nicht möglich.",
          _IT_LINK, _incident("Wartung", "Update", "05.12.2026 18:00", "05.12.2026 19:30", "1 h 30 min")),
    Event("it_pruefung", _IT, "Automatische Prüfung (an die IT)", "System nicht erreichbar: Mailserver",
          "mail.example.org:25: keine Antwort", "/it-infrastruktur/stoerung/1"),
    Event("it_meldung", _IT, "Gemeldete Störung", "Störung gemeldet: Drucker im 2. Stock druckt nicht",
          "Von Erika Muster.", "/it-infrastruktur#meldungen"),
    Event("news", _NEWS, "Neue Nachricht", "Neue Nachricht: Sommerfest", "Am 12.06. ab 16 Uhr auf dem Hof.",
          "/nachrichten/1", (("titel", "Titel der Nachricht", "Sommerfest"),
                             ("autor", "Wer die Nachricht veröffentlicht hat", "Max Beispiel"))),
    Event("news_comment", _NEWS, "Kommentar zu einer Nachricht", "Kommentar zu: Sommerfest",
          "Erika Muster: Ich bringe einen Salat mit.", "/nachrichten/1#kommentare",
          (("titel", "Titel der Nachricht", "Sommerfest"), ("autor", "Wer kommentiert hat", "Erika Muster"))),
    Event("form_new", _FORMS, "Neue Umfrage, neues Antragsformular", "Neue Umfrage: Kantine",
          "Fünf kurze Fragen. Bitte bis 15.12.2026 ausfüllen.", "/formulare/1",
          (("formular", "Titel der Umfrage", "Kantine"),
           ("beschreibung", "Einleitung der Umfrage", "Fünf kurze Fragen."),
           ("frist", "Frist, leer ohne Frist", "15.12.2026"))),
    Event("form_reminder", _FORMS, "Erinnerung an eine Umfrage", "Erinnerung: Kantine",
          "Fünf kurze Fragen. Bitte bis 15.12.2026 ausfüllen.", "/formulare/1",
          (("formular", "Titel der Umfrage", "Kantine"),
           ("beschreibung", "Einleitung der Umfrage", "Fünf kurze Fragen."),
           ("frist", "Frist, leer ohne Frist", "15.12.2026"))),
    Event("antrag_neu", _FORMS, "Antrag zu genehmigen", "Antrag zu genehmigen: Urlaubsantrag", "Von Erika Muster.",
          "/formulare/antrag/1"),
    Event("antrag_entschieden", _FORMS, "Antrag entschieden", "Antrag genehmigt: Urlaubsantrag", "Von Max Beispiel.",
          "/formulare/antrag/1"),
    Event("antrag_kenntnis", _FORMS, "Antrag zur Kenntnis", "Antrag zur Kenntnis: Urlaubsantrag",
          "Genehmigung: genehmigt von Max Beispiel. Antrag von Erika Muster.", "/formulare/antrag/1"),
    Event("antrag_bereit", _FORMS, "Antrag: zur Abholung bereit", "Zur Abholung bereit: Arbeitsmittel bestellen",
          "Bereit: Headset, 2 × Bildschirm.\nAbholung am Empfang.\nVon Max Beispiel.", "/formulare/antrag/1"),
    Event("page_changed", _SPACES, "Seite geändert", "Seite geändert: Onboarding", "von Max Beispiel",
          "/bereiche/seite/1"),
    Event("page_comment", _SPACES, "Kommentar zu einer Seite", "Kommentar zu: Onboarding",
          "Max Beispiel: Der Abschnitt zu den Schlüsseln fehlt noch.", "/bereiche/seite/1#kommentare"),
    Event("page_task", _SPACES, "Aufgabe auf einer Seite", "Aufgabe: Schlüsselliste ergänzen",
          "Seite Onboarding, bis 15.12.2026", "/bereiche/seite/1"),
    Event("review_assigned", _REVIEWS, "Zuständigkeit für eine Überprüfung",
          "Sie sind verantwortlich für die Überprüfung von „Reisekostenrichtlinie.pdf“",
          "Nächster Termin: 01.04.2027, danach alle 12 Monate. Eingetragen von Max Beispiel.", "/ueberpruefungen"),
    Event("review_checked", _REVIEWS, "Rückmeldung zur Prüfung",
          "Max Beispiel schlägt Änderungen an „Reisekostenrichtlinie.pdf“ vor",
          "Abschnitt 3 nennt noch den alten Höchstsatz.", "/ueberpruefungen/dokument/1"),
    Event("review_draft", _REVIEWS, "Neuer Entwurf zur Prüfung", "Neuer Entwurf zu „Reisekostenrichtlinie.pdf“",
          "Max Beispiel hat Fassung 3 als Entwurf hochgeladen. Bitte arbeiten Sie auf diesem Stand weiter.",
          "/ueberpruefungen/dokument/1", (_DOCUMENT,)),
    Event("review_due", _REVIEWS, "Überprüfung fällig", "Überprüfung fällig: „Reisekostenrichtlinie.pdf“",
          "Fällig am 15.12.2026.", "/ueberpruefungen", (_DOCUMENT, ("faellig", "Termin der Überprüfung", "15.12.2026"))),
    Event("review_overdue", _REVIEWS, "Überprüfung überfällig", "Überprüfung überfällig: „Reisekostenrichtlinie.pdf“",
          "War fällig am 15.11.2026.", "/ueberpruefungen", (_DOCUMENT, ("faellig", "Termin der Überprüfung", "15.11.2026"))),
    Event("dokument_entwurf", "Ablage", "Neue Fassung wartet auf Freigabe",
          "Neue Fassung wartet auf Freigabe: „Reisekostenrichtlinie.pdf“",
          "Die Datei wurde auf der Freigabe „Laufwerk Personal“ geändert. Veröffentlicht bleibt die bisherige Fassung, "
          "bis Sie Fassung 3 freigeben oder verwerfen.", "/dokumente", (_DOCUMENT,)),
    Event("kenntnisnahme", _ACKS, "Kenntnisnahme verlangt", "Bitte zur Kenntnis nehmen: Brandschutzordnung",
          "Bis 15.12.2026. Bitte vor der Unterweisung lesen.", "/kenntnisnahme",
          (("titel", "Dokument oder Prozess", "Brandschutzordnung"), ("frist", "Frist, leer ohne Frist", "15.12.2026"),
           ("hinweis", "Hinweis der anfordernden Person", "Bitte vor der Unterweisung lesen."))),
    Event("kenntnisnahme_erinnerung", _ACKS, "Erinnerung an eine Kenntnisnahme", "Kenntnisnahme offen: Brandschutzordnung",
          "Fällig war der 15.12.2026.", "/kenntnisnahme",
          (("titel", "Dokument oder Prozess", "Brandschutzordnung"), ("frist", "Frist, leer ohne Frist", "15.12.2026"))),
    Event("massnahme", "Maßnahmen", "Maßnahme (neu, fällig, Stand geändert)", "Neue Maßnahme: Notfallplan aktualisieren",
          "Bis 15.12.2026. Von Max Beispiel.", "/massnahmen"),
    Event("rezertifizierung", "Dateneigentümer", "Zugriffe prüfen", "Zugriffe prüfen: Laufwerk Personal",
          "Bitte bestätigen Sie als Dateneigentümer, dass die Zugriffe stimmen.", "/dateneigentuemer"),
    Event("berechtigungsantrag", _PERMREQ, "Antrag zu entscheiden",
          "Berechtigungsantrag für Erika Muster: 2 Gruppen zu entscheiden", "Von Max Beispiel.", _PERMREQ_LINK, _PERMREQ_FIELDS),
    Event("berechtigungsantrag_umsetzen", _PERMREQ, "Antrag umzusetzen (an die IT)",
          "Berechtigungsantrag umzusetzen: Erika Muster", "2 Gruppen genehmigt von Max Beispiel.", _PERMREQ_LINK,
          _PERMREQ_FIELDS),
    Event("berechtigungsantrag_neuer_benutzer", _PERMREQ, "Neuen Benutzer anlegen (an die IT)",
          "Neuen Benutzer anlegen: Erika Muster", "Funktion: Sachbearbeitung\nPostfach anlegen: ja\nVon Max Beispiel.",
          _PERMREQ_LINK, _PERMREQ_FIELDS),
    Event("berechtigungsantrag_abgelehnt", _PERMREQ, "Antrag abgelehnt", "Berechtigungsantrag für Erika Muster abgelehnt",
          "Laufwerk Einkauf lesen: abgelehnt – kein Bedarf", _PERMREQ_LINK, _PERMREQ_FIELDS),
    Event("berechtigungsantrag_umgesetzt", _PERMREQ, "Berechtigungen umgesetzt",
          "Berechtigungen für Erika Muster umgesetzt", "Umgesetzt: Laufwerk Einkauf lesen.", _PERMREQ_LINK, _PERMREQ_FIELDS),
    Event("berechtigungsantrag_zurueckgezogen", _PERMREQ, "Antrag zurückgezogen",
          "Berechtigungsantrag für Erika Muster zurückgezogen", "Von Max Beispiel.", _PERMREQ_LINK, _PERMREQ_FIELDS),
    Event("berechtigungsantrag_erinnerung", _PERMREQ, "Erinnerung an einen Antrag",
          "Erinnerung: Berechtigungsantrag für Erika Muster wartet auf Ihre Entscheidung",
          "2 Gruppen, gestellt am 01.12.2026 von Max Beispiel.", _PERMREQ_LINK, _PERMREQ_FIELDS),
    Event("sicherung", _ADMIN, "Sicherung und Wartung", "Automatische Sicherung fehlgeschlagen",
          "Kein Platz im Ordner der Sicherungen.", "/verwaltung/wartung"),
    Event("m365", _ADMIN, "Microsoft 365: Schlüssel läuft ab", "Der Schlüssel für Microsoft 365 läuft in 14 Tagen ab",
          "Unter Anbindungen › Anmeldung „Schlüssel erneuern“ wählen.", "/verwaltung/anbindungen?tab=anmeldung"),
    Event("virus", _ADMIN, "Schadsoftware abgewiesen", "Schadsoftware abgewiesen: rechnung.docm",
          "Gefunden: Eicar-Test-Signature. Hochgeladen von Erika Muster. Die Datei wurde nicht gespeichert.", ""),
    Event("lizenz", _ADMIN, "Lizenz läuft ab", "Die Lizenz läuft in 14 Tagen ab", "Bitte einen neuen Schlüssel eintragen.",
          "/lizenz"),
    Event("test", _ADMIN, "Testmitteilung", "Testmitteilung",
          "Wenn Sie diese Nachricht bekommen, ist der Versand richtig eingerichtet.", "/mitteilungen"),
)}


def default_body(base_url: str) -> str:
    """Eingebaute Vorgabe für den Text. Ohne Adresse der Anwendung nennt sie den Weg statt eines Links."""
    link_line = "Zur Anwendung: {link}" if base_url.strip() else "In der Anwendung unter: {link}"
    return "\n\n".join(("{mitteilung}", "{text}", link_line))


def event_for(kind: str, template: str = "") -> Event:
    """Das Ereignis einer Mitteilung; Unbekanntes (ältere Mitteilungen, neue Arten ohne Eintrag) gilt als allgemein."""
    return EVENTS.get(template) or EVENTS.get(kind) or EVENTS[GENERAL]


def unknown(event: Event, *sources: str) -> list[str]:
    """Platzhalter in den Texten, die das Ereignis nicht kennt, in der Reihenfolge ihres Auftretens."""
    allowed = {name for name, _ in event.placeholders}
    found: dict[str, None] = {}
    for source in sources:
        for match in PLACEHOLDER.finditer(source):
            if match.group(1).lower() not in allowed:
                found[match.group(0)] = None
    return list(found)


def clean(key: str, subject: str, body: str) -> tuple[str, str]:
    """Betreff und Text aus dem Formular prüfen."""
    event = EVENTS.get(key)
    if event is None:
        raise TemplateError("Diese Vorlage gibt es nicht.")
    subject = " ".join(subject.split())
    body = "\n".join(line.rstrip() for line in body.replace("\r\n", "\n").replace("\r", "\n").split("\n")).strip()
    if not subject or not body:
        raise TemplateError("Bitte Betreff und Text angeben.")
    if len(subject) > SUBJECT_MAX or len(body) > BODY_MAX:
        raise TemplateError(f"Der Betreff darf höchstens {SUBJECT_MAX}, der Text höchstens {BODY_MAX} Zeichen haben.")
    wrong = unknown(event, subject, body)
    if wrong:
        raise TemplateError(f"Unbekannte Platzhalter: {', '.join(wrong)}")
    return subject, body


ESCAPABLE = "\\*-"
BULLET = "- "


def escape_value(value: str) -> str:
    """Einen Wert so maskieren, dass die Auszeichnung ihn nicht formatiert."""
    value = value.replace("\\", "\\\\").replace("*", "\\*")
    return "\n".join("\\" + line if line.startswith(BULLET) else line for line in value.split("\n"))


def runs(line: str) -> list[tuple[str, bool, bool]]:
    """Eine Zeile als Stücke (Text, fett, kursiv). Ein Zeichen ohne Gegenstück in der Zeile bleibt Text."""
    tokens: list[list[str]] = []  # [Art, Zeichen]: t Text, b **, i *
    i = 0
    while i < len(line):
        if line[i] == "\\" and i + 1 < len(line) and line[i + 1] in ESCAPABLE:
            tokens.append(["t", line[i + 1]])
            i += 2
        elif line.startswith("**", i):
            tokens.append(["b", "**"])
            i += 2
        elif line[i] == "*":
            tokens.append(["i", "*"])
            i += 1
        else:
            tokens.append(["t", line[i]])
            i += 1
    for kind in "bi":
        marks = [token for token in tokens if token[0] == kind]
        if len(marks) % 2:
            marks[-1][0] = "t"
    out: list[tuple[str, bool, bool]] = []
    bold = italic = False
    for kind, char in tokens:
        if kind == "b":
            bold = not bold
        elif kind == "i":
            italic = not italic
        elif out and out[-1][1:] == (bold, italic):
            out[-1] = (out[-1][0] + char, bold, italic)
        else:
            out.append((char, bold, italic))
    return out


def plain(text: str) -> str:
    """Der Text ohne Auszeichnung (Text-Teil der E-Mail); Aufzählungen behalten ihren Strich."""
    lines = []
    for line in text.split("\n"):
        bullet = line.startswith(BULLET)
        body = line[len(BULLET):] if bullet else line
        lines.append((BULLET if bullet else "") + "".join(chunk for chunk, _, _ in runs(body)))
    return "\n".join(lines)


def footer_text(value: str) -> str:
    """Der Schluss, wie er gilt: Zeilen ohne Leerraum am Rand, leere Zeilen entfallen."""
    return "\n".join(line.strip() for line in value.replace("\r", "\n").split("\n") if line.strip())


def with_footer(plain_text: str, footer: str) -> str:
    """Text-Teil der E-Mail: der Text ohne Auszeichnung, dahinter der Schluss als eigener Absatz."""
    footer = footer_text(footer)
    return f"{plain_text}\n\n{footer}" if footer and plain_text else footer or plain_text


def fill(template: str, values: dict[str, str], *, markup: bool = False) -> str:
    """Platzhalter einsetzen. Eine Zeile, deren Platzhalter alle leer sind, entfällt; mehrere Leerzeilen der Vorlage
    hintereinander werden zu einer. Was in den Werten steht, bleibt, wie es ist; mit markup maskiert, damit es die
    Auszeichnung des Texts nicht auslöst."""
    lines: list[str | None] = []  # None: Leerzeile der Vorlage
    for line in template.split("\n"):
        names = [match.group(1).lower() for match in PLACEHOLDER.finditer(line)]
        known = [name for name in names if name in values]
        if known and not any(values[name].strip() for name in known):
            continue
        filled = PLACEHOLDER.sub(lambda m: _value(values, m, markup), line)
        lines.append(filled if line.strip() else None)
    out: list[str] = []
    for line in lines:
        if line is None and (not out or out[-1] == ""):
            continue
        out.append(line or "")
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out)


def _value(values: dict[str, str], match: re.Match, markup: bool) -> str:
    value = values.get(match.group(1).lower())
    if value is None:
        return match.group(0)
    return escape_value(value) if markup else value


def effective(stored: dict[str, tuple[str, str]], key: str, base_url: str) -> tuple[str, str, str]:
    """Betreff und Text, die für das Ereignis gelten, und woher: „eigen“, „allgemein“ oder „vorgabe“."""
    if key in stored:
        return (*stored[key], "eigen")
    if GENERAL in stored:
        return (*stored[GENERAL], "allgemein")
    return DEFAULT_SUBJECT, default_body(base_url), "vorgabe"


def render(stored: dict[str, tuple[str, str]], base_url: str, *, kind: str, template: str = "", title: str,
           body: str = "", link: str | None = None, recipient: str = "", data: dict | None = None,
           draft: tuple[str, str] | None = None) -> tuple[str, str]:
    """Betreff und Text der E-Mail zu einer Mitteilung. draft: diese Vorlage statt der gespeicherten (Vorschau)."""
    event = event_for(kind, template)
    base = base_url.strip().rstrip("/")
    values = {name: str(value) for name, value in (data or {}).items()
              if name in {field for field, _, _ in event.fields} and value is not None}
    values |= {name: "" for name, _, _ in event.fields if name not in values}
    values |= {"mitteilung": title, "text": body, "link": f"{base}{link}" if link else "", "empfaenger": recipient}
    subject_template, body_template = draft or effective(stored, event.key, base)[:2]
    subject = " ".join(fill(subject_template, values).split())[:SUBJECT_MAX]
    text_ = fill(body_template, values, markup=True)
    if not subject:
        subject = " ".join(fill(DEFAULT_SUBJECT, values).split())[:SUBJECT_MAX]
    if not text_.strip():
        text_ = fill(default_body(base), values, markup=True)
    return subject, text_


def preview(stored: dict[str, tuple[str, str]], base_url: str, key: str,
            draft: tuple[str, str] | None = None) -> tuple[str, str]:
    """Die Vorlage des Ereignisses mit Beispielwerten."""
    event = EVENTS[key]
    return render(stored, base_url, kind=event.key, title=event.title, body=event.text,
                  link=event.link or None, recipient=SAMPLE_RECIPIENT,
                  data={name: sample for name, _, sample in event.fields}, draft=draft)


async def stored_templates(conn: AsyncConnection) -> dict[str, tuple[str, str]]:
    """Die angepassten Vorlagen: Ereignis -> (Betreff, Text)."""
    rows = await conn.execute(text("SELECT key, subject, body FROM mail_templates"))
    return {row.key: (row.subject, row.body) for row in rows if row.key in EVENTS}


async def save(conn: AsyncConnection, key: str, subject: str, body: str) -> None:
    subject, body = clean(key, subject, body)
    await conn.execute(text(
        "INSERT INTO mail_templates (key, subject, body) VALUES (:k, :s, :b) ON CONFLICT (key) DO UPDATE "
        "SET subject = EXCLUDED.subject, body = EXCLUDED.body, updated_at = now()"), {"k": key, "s": subject, "b": body})


async def reset(conn: AsyncConnection, key: str) -> bool:
    """Eigene Vorlage entfernen; danach gilt wieder die allgemeine Vorlage oder die Vorgabe."""
    return bool((await conn.execute(text("DELETE FROM mail_templates WHERE key = :k"), {"k": key})).rowcount)
