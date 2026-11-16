# Intranet

Die Seitenleiste hat drei Gruppen: **Intranet** (Start, Bereiche, Formulare, Telefonliste, Mitteilungen),
**Wissen** (Fragen & Suchen, Dokumente, Organigramm, Prozesse, Überprüfungen) und **System** (Verwaltung, nur für
Administratoren). Die Suche liegt unter `/suchen`, die Startseite unter `/`.

## Abteilung und Standort einer Person

Was die Startseite zeigt, richtet sich nach Abteilung und Standort der angemeldeten Person. Beides kommt aus dem
Organigramm, sonst aus der Telefonliste; zugeordnet wird über die E-Mail-Adresse des Kontos (Mein Konto). Ohne
Treffer sieht die Person alles, was an alle gerichtet ist.

## Startseite

- **Suchfeld**: übergibt die Frage an „Fragen & Suchen“.
- **Offene Formulare**: laufende Formulare, die die Person noch nicht beantwortet hat.
- **Überprüfungen**: die eigenen fälligen und überfälligen Überprüfungen.
- **Neu in Ihren Bereichen**: Seiten, die in den letzten 14 Tagen geändert wurden, aus den Bereichen, die die
  Person lesen darf.
- **Systemstatus**: „Alle Systeme verfügbar“ oder „Störung“ mit einem Hinweis, etwa zu einer geplanten
  Wartung. Administratoren ändern ihn direkt in der Karte; darunter steht, wer ihn wann gesetzt hat.
- **Nachrichten**: Redakteure und Administratoren schreiben Nachrichten an alle, an eine Abteilung oder an einen
  Standort. Jede Nachricht zeigt, für wen sie gilt. Mit „Lesebestätigung erforderlich“ bekommt sie den Knopf
  „Gelesen bestätigen“; Verfasser und Administratoren sehen, wie viele bestätigt haben. Ein Verweis führt auf
  eine Seite der Anwendung (`/…`) oder eine Adresse im Netz (`https://…`). Mit „Anzeigen bis“ verschwindet die
  Nachricht nach dem Datum. Ändern und löschen kann, wer sie geschrieben hat, und jeder Administrator. Die
  Auswahl „Alle Zielgruppen“ (ab Redakteur) zeigt auch Nachrichten, die an andere gerichtet sind.
- **Ihre Anwendungen**: Kacheln öffnen eine Adresse in einem neuen Tab. Unter „Anpassen“ ergänzt jede Person
  eigene Kacheln; Administratoren geben dort Kacheln für alle oder für eine Abteilung vor.
- **Telefonliste**: Suchfeld und die eigenen Favoriten.
- **Neu im Team**: Personen, die in den letzten 30 Tagen neu in die Telefonliste gekommen sind (nicht beim
  ersten Abgleich).

Termine aus dem Kalender zeigt die Startseite nicht: Dafür müsste die Anwendung die Kalender aller Postfächer
lesen dürfen.

## Telefonliste

Einträge kommen aus drei Quellen, erkennbar an der Marke in der Liste:

| Quelle | Felder | Pflege |
|---|---|---|
| Microsoft 365 (M365) | `businessPhones`, `mobilePhone` | im Benutzerkonto |
| Active Directory (AD) | `telephoneNumber`, `mobile`, `ipPhone` | im Active Directory |
| Manuell | Person ohne Konto, Raum oder Funktionsnummer | in der Anwendung, ab Redakteur |

Aus beiden Verzeichnissen kommen außerdem Name, Position, Abteilung, Standort und E-Mail-Adresse.
Eingeschaltet werden die Quellen unter **Verwaltung › Telefonliste**; die Verbindungen selbst stehen unter
Anbindungen (Microsoft 365, Active Directory). Beide Quellen können gleichzeitig laufen. Steht ein Konto in
beiden (gleiche E-Mail-Adresse), erscheint es einmal: Es gilt der Eintrag der bevorzugten Quelle, leere Felder
füllt die andere. Abgeglichen wird im eingestellten Abstand (Vorgabe: alle 24 Stunden) und auf Knopfdruck.

Nicht übernommen werden deaktivierte Konten, Gäste, Konten ohne dienstliche Nummer und die Mitglieder der
Ausschlussgruppe. Private Nummern (`homePhone`) liest der Abgleich nie. Ist eine Ausschlussgruppe eingetragen,
aber in keiner Quelle zu finden, bricht der Abgleich ab und ändert nichts. Liefern die Verzeichnisse keine
Nummern, bleibt der Bestand ebenfalls stehen. Einträge von Hand fasst der Abgleich nicht an.

**Durchwahl**: die letzten Ziffern der Festnetznummer; die Länge (1 bis 6, Vorgabe 3) stellt die Verwaltung ein
und zeigt eine Vorschau. Wahlweise gilt das Feld `ipPhone` aus dem Active Directory, wo es gepflegt ist. Die
Liste ist nach Durchwahl sortiert (als Zahl), Einträge ohne Festnetz stehen am Ende; umstellbar auf Name oder
Abteilung, auf Wunsch gruppiert nach Standort.

**Liste**: Das Suchfeld filtert sofort über Name, Position, Abteilung, Standort, Durchwahl und Nummern. Ein Klick
auf einen Namen zeigt die Details mit Anrufen (`tel:`), vCard, Verweis ins Organigramm und Favorit. Beim Öffnen
ist der eigene Eintrag gewählt. „Drucken / PDF“ druckt die Liste ohne Bedienelemente und mit Festnetznummer.

**Datenschutz**: Mitarbeitende blenden ihre Mobilnummer unter „Mein Konto“ aus (abschaltbar). Das Drucken lässt
sich abschalten.

## Zielgruppen

Formulare und die Rechte der Bereiche richten sich an eine Liste aus Einträgen: **Alle**, eine **Abteilung**,
ein **Standort**, eine **Gruppe** aus dem Verzeichnis (Name der Gruppe, wie ihn die Anmeldung über Microsoft 365
oder Active Directory liefert) oder einzelne **Benutzer**. Es zählen nur aktive Konten der Anwendung. Abteilung
und Standort ergeben sich wie oben über die E-Mail-Adresse; wer dort nicht gefunden wird, ist nur über „Alle“,
eine Gruppe oder als Benutzer erreichbar.

## Formulare

Redakteure und Administratoren legen Formulare an; ausfüllen kann jede Person, an die eines gerichtet ist.

**Baukasten**: Titel, Einleitung und beliebig viele Fragen. Fragetypen: Auswahl (einfach oder mehrfach, auf
Wunsch mit „Sonstiges“ und Textfeld), Text, Bewertung 1–5, Ja / Nein, Datum und Abschnitt (Zwischenüberschrift).
Fragen lassen sich verschieben, duplizieren, löschen und als Pflichtfrage kennzeichnen. Rechts stehen Empfänger,
Frist, Erinnerung, „Anonym auswerten“ und „Als Nachricht auf der Startseite“.

**Ablauf**: Ein Formular ist zuerst **Entwurf** und nur für die Person sichtbar, die es bearbeitet. „Senden“
speichert, prüft (mindestens eine Frage, mindestens ein Empfänger, Frist nicht in der Vergangenheit) und
verschickt an jeden Empfänger eine Mitteilung; mit eingerichtetem E-Mail-Versand kommt sie auch per E-Mail. Ab
dann **läuft** es, und Fragen, Empfänger und Anonymität stehen fest; Titel, Frist und Erinnerung bleiben
änderbar. Es **endet** mit „Beenden“ oder am Tag nach der Frist. Die Erinnerung geht einmal, die gewählte Zahl
von Tagen vor der Frist, an alle, die noch nicht geantwortet haben; „Erinnerung senden“ tut dasselbe sofort.

**Ausfüllen**: Unter Formulare › „Für mich“ und auf der Startseite stehen die offenen Formulare. Jede Person
antwortet einmal; eine abgesendete Antwort lässt sich nicht ändern.

**Auswertung**: Unter „Antworten“ sehen die Person, der das Formular gehört, und Administratoren den Rücklauf
(„41 von 74“), je Frage Balken mit Anzahl (Bewertung mit Durchschnitt) und die Texte. „Als Excel-Tabelle (CSV)“
lädt eine Zeile je Antwort herunter (Semikolon-getrennt, öffnet in Excel).

**Anonym**: An der Antwort steht kein Benutzer und nur der Tag, nicht die Uhrzeit. Wer geantwortet hat, wird
getrennt davon festgehalten (für Rücklauf und Erinnerung). Ergebnisse und Export gibt es erst ab 5 Antworten.

**Vorlagen**: „Als Vorlage speichern“ legt eine Kopie mit allen Fragen unter „Vorlagen“ ab; „Verwenden“
beginnt daraus ein neues Formular. Vorlagen sehen alle Redakteure.

Nicht enthalten: Datei-Upload als Fragetyp, Ablage der Antworten auf einem Laufwerk (die Freigaben sind nur
lesend eingebunden) und die KI-Funktionen aus dem Entwurf (Fragen vorschlagen, Freitexte zusammenfassen).

## Bereiche

Ein Bereich sammelt Seiten zu einer Abteilung oder einem Thema. Administratoren legen Bereiche an und stellen
unter „Einstellungen“ Name, Beschreibung und die beiden Rechte ein:

- **Lesen**: wer den Bereich und seine Seiten sieht, kommentiert, beobachtet und bestätigt.
- **Bearbeiten**: wer zusätzlich Seiten anlegt, ändert, verschiebt und löscht, Aufgaben und Verknüpfungen pflegt.
  Wer bearbeiten darf, darf auch lesen.

Beide Rechte sind Zielgruppen (siehe oben). Die Rolle spielt dabei keine Rolle: Auch ein Leser bearbeitet, wenn
er unter „Bearbeiten“ steht. Administratoren dürfen in jedem Bereich alles. Wer kein Leserecht hat, für den gibt
es den Bereich nicht, weder in der Liste noch über die Adresse noch in der Suche.

**Seiten** liegen im Bereich als Baum; „Liegt unter“ ordnet eine Seite ein. Der Text nutzt eine kleine
Auszeichnung, HTML wird nicht ausgeführt:

| Eingabe | Ergebnis |
|---|---|
| `# Titel`, `## Titel`, `### Titel` | Überschriften; die ersten beiden Ebenen stehen unter „Auf dieser Seite“ |
| `- Punkt` | Aufzählung |
| `1. Punkt` | nummerierte Liste |
| `**fett**`, `*kursiv*`, `` `Code` `` | Hervorhebungen |
| `[Text](https://…)`, `[Text](/dokumente)` | Verweis nach außen (neuer Tab) oder in die Anwendung |

**Versionen**: Jede Änderung an Titel oder Text ergibt eine Version mit Verfasser und Zeitpunkt. „Versionen“
zeigt die Liste; eine alte Version lässt sich ansehen und von Bearbeitern wiederherstellen (das ergibt wieder
eine neue Version).

**Beobachten**: Wer eine Seite beobachtet, bekommt eine Mitteilung, wenn sie geändert oder kommentiert wird.

**Lesebestätigung**: Mit „Lesebestätigung erforderlich“ (wahlweise „Lesen bis“) zeigt die Seite den Knopf
„Als gelesen bestätigen“. Bearbeiter sehen, wie viele der Leseberechtigten bestätigt haben. „Bestätigungen neu
anfordern“ setzt sie beim Speichern zurück, etwa nach einer inhaltlichen Änderung.

**Aufgaben** stehen an der Seite, mit zuständiger Person und Termin. Die zuständige Person bekommt eine
Mitteilung und hakt die Aufgabe selbst ab; Bearbeiter können alle Aufgaben abhaken und löschen.

**Dateien**: Dokumente aus der Ablage, den Freigaben und Microsoft 365 lassen sich über ihren Dateinamen an die
Seite hängen. Verknüpft wird das Dokument selbst, keine Kopie: Es öffnet sich immer der aktuelle Stand. Jede
Person sieht nur die Dateien, die sie auch unter Dokumente findet.

**Verknüpft**: Prozesse und Formulare, die zur Seite gehören.

**Kommentare** schreibt jeder Leseberechtigte; löschen kann, wer den Kommentar geschrieben hat oder die Seite
bearbeiten darf.

**Als Nachricht auf der Startseite**: legt beim Speichern eine Nachricht mit Verweis auf die Seite an, für die
Abteilungen und Standorte, die den Bereich lesen dürfen (oder für alle).

**Suche**: Jede Seite steht als Treffer der Quelle „Bereiche“ in „Fragen & Suchen“ und ist Quelle für die KI,
jeweils nur für Personen mit Leserecht im Bereich. Ein Klick auf den Treffer öffnet die Seite.

Nicht enthalten: „Seite zusammenfassen“ und „Frage zu dieser Seite“ aus dem Entwurf (KI-Funktionen), Teilen
einzelner Seiten an Personen ohne Leserecht und Erwähnungen mit @ in Kommentaren.
