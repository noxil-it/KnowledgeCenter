# Intranet

Die Seitenleiste hat drei Gruppen: **Intranet** (Start, Nachrichten, Bereiche, Umfragen, Anträge, Telefonliste,
Dateneigentümer, IT-Infrastruktur, Mitteilungen), **Wissen** (Fragen & Suchen, Dokumente, Organigramm, Prozesse,
Überprüfungen; beschrieben in [WISSEN.md](WISSEN.md)) und **System** (Verwaltung, nur für Administratoren). Die
Suche liegt unter `/suchen`, die Startseite unter `/`.

Der Knopf neben dem Schriftzug klappt die Seitenleiste auf ihre Symbole zusammen; so bleibt mehr Platz für breite
Seiten (Organigramm, Tabellen, der Editor des Schwarzen Bretts). Eingeklappt nennt jeder Punkt seinen Namen, wenn
der Zeiger darüber steht, die Zähler für neue Nachrichten und Mitteilungen sitzen am Symbol. Ein Punkt mit
Unterpunkten (Verwaltung, Organisation) klappt die Leiste wieder auf. Der Browser merkt sich die Wahl; auf dem
Telefon ist die Seitenleiste ein Menü und nicht einklappbar.

Wo dieses Dokument „Redakteure“ nennt, ist die Vorgabe gemeint: Die Rechte dahinter lassen sich einzeln an
Gruppen und Benutzer vergeben, und jedes Modul lässt sich ausschalten ([BERECHTIGUNGEN.md](BERECHTIGUNGEN.md)).

## Hell und Dunkel

Unten in der Seitenleiste steht der Schalter für den Farbmodus mit drei Zuständen: **wie das System** (Vorgabe),
**Hell** und **Dunkel**; der gewählte ist hervorgehoben. „Wie das System“ folgt der Einstellung von
Betriebssystem bzw. Browser und wechselt sofort mit, wenn sie sich ändert. Die Wahl steht im Benutzerprofil und
gilt damit auf jedem Gerät; der Browser merkt sie sich zusätzlich, damit die Seite gleich im richtigen Modus
erscheint (auch die Anmeldeseite). Druck und PDF sind immer hell.

## Sprache

Die Oberfläche gibt es auf Deutsch und Englisch. Ohne eigene Wahl gilt die Sprache des Browsers (die erste, die
die Anwendung kennt, sonst Deutsch). Unter Mein Konto › „Sprache“ lässt sie sich fest wählen: Automatisch, Deutsch
oder English; die Wahl gilt am Konto auf jedem Gerät und, über einen Cookie, auch für die Anmeldeseite.

Übersetzt wird die Oberfläche: Navigation, Überschriften, Schaltflächen, Beschriftungen, Hinweise. Was jemand
eingegeben hat, bleibt, wie es ist: Nachrichten, Seiten, Prozesse, Namen von Gruppen, Kategorien und Ordnern,
Dokumente und Suchtreffer. Deutsch bleiben außerdem vorerst:

- die meisten Meldungen nach einem Formular („… gespeichert“ und ähnliche einfache sind übersetzt) und
  Fehlermeldungen,
- Mitteilungen und E-Mails (sie gehen an viele Personen in einer Fassung),
- Datum und Zahlen (Schreibweise 19.11.2026, 1.234),
- Texte, die erst das Skript der Seite einsetzt (zum Beispiel in der Suche und im Organigramm), das Protokoll und
  die Schnittstelle.

Die Antwort der KI folgt der Sprache der Frage und der Dokumente, nicht der der Oberfläche.

## Abteilung und Standort einer Person

Was die Startseite zeigt, richtet sich nach Abteilung und Standort der angemeldeten Person. Beides kommt aus dem
Organigramm, sonst aus der Telefonliste; zugeordnet wird über die E-Mail-Adresse des Kontos. Sie kommt bei der Anmeldung aus dem
Verzeichnis; bei lokalen Konten wird sie unter Verwaltung › Benutzer und Rechte eingetragen. Die Adresse eines
Kontos aus Active Directory oder Microsoft 365 führt allein das Verzeichnis: Unter Mein Konto und unter Benutzer und
Rechte steht sie nur zur Ansicht, geändert wird sie im Verzeichnis (Einzelheiten in
[ANMELDUNG.md](ANMELDUNG.md#e-mail-adresse-aus-dem-verzeichnis)). Lokale Konten tragen ihre Adresse unter Mein Konto
selbst ein, mit ihrem Kennwort und nur eine, die zu keiner Person in Organigramm oder Telefonliste und zu keinem
anderen Konto gehört. Ohne Treffer sieht die Person alles, was an alle gerichtet ist.

Eine unter Mein Konto selbst eingetragene Adresse gilt für Mitteilungen, ordnet aber nichts zu: weder Abteilung und
Standort noch den eigenen Eintrag der Telefonliste, Tätigkeitsfelder oder die Rolle als Vorgesetzter, Eigentümer
einer Berechtigungsgruppe oder Dateneigentümer. Das gilt auch, wenn die Person später in Organigramm oder
Telefonliste eingetragen wird. Zugeordnet wird sie, sobald die Verwaltung die Adresse einträgt oder in Benutzer und
Rechte an der Zeile des Kontos „Adresse bestätigen“ anhakt und speichert. Administratoren mit lokalem Konto tragen
ihre eigene Adresse gültig ein.

## Startseite

Welche Felder die Startseite zeigt und wo sie stehen, legt ein Administrator direkt auf der Startseite fest
(siehe „Startseite bearbeiten“). Die Vorgabe:

- **Suchfeld**: übergibt die Frage an „Fragen & Suchen“.
- **Offene Umfragen**: laufende Umfragen, die die Person noch nicht beantwortet hat.
- **Überprüfungen**: die eigenen fälligen und überfälligen Überprüfungen.
- **Neu in Ihren Bereichen**: Seiten, die in den letzten 14 Tagen geändert wurden, aus den Bereichen, die die
  Person lesen darf.
- **Systemstatus**: „Alle Systeme verfügbar“ oder „Störung“ mit den betroffenen Systemen, dazu die nächsten
  Wartungen. Der Stand kommt aus der IT-Infrastruktur.
- **Nachrichten**: bis zu fünf Nachrichten; zuerst, was nicht untergehen darf (Wichtiges, Neues, offene
  Lesebestätigungen), dann das Neueste. Alles Weitere steht unter „Nachrichten“.
- **Ihre Anwendungen**: Kacheln öffnen eine Adresse in einem neuen Tab. Sie stehen als Liste aus Kürzel und Name,
  in der Seitenspalte untereinander, bei mehr Platz in mehreren Spalten. Sie gelten für alle oder für eine
  Abteilung; eigene Kacheln je Person gibt es nicht. Wer das Recht „Anwendungen der Startseite bearbeiten“ hat
  (Vorgabe: nur Administratoren), sieht „Anpassen“ und pflegt dort die Kacheln: hinzufügen, bearbeiten (Name,
  Hinweis, Adresse, Abteilung), mit den Pfeilen ordnen, entfernen. Die Reihenfolge gilt für alle.
  **Gruppen** fassen mehrere Verlinkungen zu einem Eintrag zusammen (zum Beispiel ein System mit Portal und
  Abnahme): Die Gruppe steht wie eine Kachel in der Liste und klappt mit einem Klick ihre Verlinkungen unter
  sich auf; was offen ist, merkt sich der Browser. Unter „Anpassen“ legt „Gruppe hinzufügen“ sie an (Name,
  Hinweis, Abteilung – keine Adresse); eine Kachel kommt über das Feld „Gruppe“ oder „+ Verlinkung“ an der
  Gruppe hinein und über „Keine“ wieder heraus. Gruppen stehen nur ganz oben, nicht in einer Gruppe; die Pfeile
  ordnen die Verlinkungen innerhalb ihrer Gruppe. Eine Verlinkung sieht, wer die Gruppe und die Verlinkung
  sehen darf (Abteilung an beiden); eine Gruppe ohne sichtbare Verlinkung erscheint auf der Startseite nicht.
  Wird eine Gruppe entfernt, bleiben ihre Verlinkungen als einzelne Kacheln an ihrer Stelle stehen.
- **Telefonliste**: Suchfeld und die eigenen Favoriten.
- **Neu im Team**: Personen aus der Telefonliste, deren Eintrittsdatum höchstens 30 Tage zurückliegt. Liegt es in
  der Zukunft, erscheint die Person ab diesem Tag. Ohne Eintrittsdatum gilt niemand als neu: Wann das Konto
  angelegt wurde oder wann jemand eine Telefonnummer bekam, zählt nicht. Woher das Datum kommt, steht unter
  [Telefonliste](#telefonliste) (Eintrittsdatum). Einträge von Hand zählen nicht.
  Gibt es zu einer Person eine Nachricht mit ihrem Namen im Titel (so legt die Vorlage „Neueintritt: [Name]“ sie
  an), führt der Name dorthin; es zählt die neueste, die der Leser sehen darf.

- **Umfrage** (Seitenspalte, oben): die neueste laufende [Umfrage](#umfragen) aus einer einzigen Auswahlfrage zum
  Abstimmen; danach ihr Ergebnis, wenn die Umfrage es zeigt. Sonst erscheint das Feld nicht.
- **Schwarzes Brett** (nicht in der Vorgabe): das [Brett](#schwarzes-brett) selbst, Seite für Seite.

Umfrage und Schwarzes Brett sind Blöcke wie die Nachrichten: Sie stehen in der Haupt- oder
Seitenspalte, nicht in der Kartenzeile oben.

Termine zeigt die Anwendung nicht: Sie stehen im Kalender des Mailprogramms. Für die Anmeldung zu einer
Veranstaltung eignet sich eine Umfrage.

## Schnellzugriff

**Strg+K** (am Mac ⌘K), das Feld „Schnellzugriff“ oben in der Seitenleiste oder die Lupe in der Leiste auf dem
Telefon öffnen ein Fenster, das von überall zum Ziel führt: Ohne Eingabe stehen dort die Reiter der Anwendung; beim
Tippen kommen Personen der Telefonliste, Nachrichten, Seiten der Bereiche, Umfragen, Anträge, Prozesse und
Dokumente dazu, je Art die ersten fünf, deren Name alle eingegebenen Wörter enthält. Pfeiltasten wählen, Enter
öffnet, Escape schließt. Die letzte Zeile gibt die Eingabe an „Fragen & Suchen“ weiter.

Gefunden wird nur, was die Person auch sonst sieht: Zielgruppen von Nachrichten, Rechte an Quellen
und Dateien, abgeschaltete Module gelten wie in der Suche. Wer „Fragen & Suchen“ nicht sieht, findet im
Schnellzugriff Personen und Anzeigen, aber nichts aus dem Suchindex (Dokumente, Seiten, Prozesse,
Umfragen, Anträge, Nachrichten). Der Schnellzugriff sucht in Namen und Titeln, nicht im Inhalt; dafür ist „Fragen & Suchen“ da.

## Nachrichten

Nachrichten gehen an alle, an eine Abteilung oder an einen Standort; jede zeigt, für wen sie gilt. Damit nichts
untergeht:

- **Neu**: Eine Nachricht bleibt für eine Person „Neu“, bis sie sie geöffnet hat. Die Zahl der neuen Nachrichten
  steht in der Seitenleiste; „Alle als gelesen vermerken“ räumt auf. Geöffnete Nachrichten erscheinen auf der
  Startseite und unter Nachrichten leicht ausgegraut, eine mit Lesebestätigung erst, wenn sie bestätigt ist.
- **Wichtig**: Wichtige Nachrichten stehen in der Übersicht und auf der Startseite oben, bis sie ablaufen
  („Anzeigen bis“) oder die Markierung entfernt wird.
- **Lesebestätigung**: Mit „Lesebestätigung erforderlich“ bleibt die Nachricht unter „Bestätigung offen“, bis
  die Person „Gelesen bestätigen“ gewählt hat. Verfasser und Administratoren sehen, wie viele bestätigt haben.

- **Gefällt mir und Kommentare**: Unter jeder Nachricht kann, wer sie sieht, „Gefällt mir“ wählen und
  kommentieren; die Übersicht und die Startseite zeigen die Zahlen. Wer die Nachricht geschrieben hat, bekommt
  zu jedem Kommentar eine Mitteilung (je Person höchstens 30 Kommentare in einer Stunde). Den eigenen Kommentar löscht jeder selbst, jeden, wer Nachrichten
  schreiben darf. Abschalten: je Nachricht mit „Ohne „Gefällt mir“ und Kommentare“, für alle unter Verwaltung ›
  Anbindungen › Intranet.

Die Übersicht lässt sich auf Neu, Wichtig und „Bestätigung offen“ einschränken. Wer Nachrichten schreiben
darf, sieht zusätzlich „Alle Zielgruppen“ (auch Nachrichten an andere), „Geplant“ und „Vorlagen“.

**Schreiben** (Redakteure und Administratoren): Titel, Text mit derselben Auszeichnung wie in den Bereichen
(Überschriften, Listen, fett, Verweise), Zielgruppe, „Wichtig“, Lesebestätigung, „Anzeigen bis“ und ein
Verweis auf eine Seite der Anwendung (`/…`) oder ins Netz (`https://…`). Ändern und löschen kann jeder, der
Nachrichten schreiben darf.

**Später erscheinen lassen**: Mit „Erscheint am“ (Datum, Uhrzeit; ohne Uhrzeit 07:00) ist die Nachricht
**geplant**: Bis dahin sehen sie nur die, die Nachrichten schreiben dürfen, unter „Geplant“; dort lässt sie sich
ändern, verschieben oder – mit leerem Datum – sofort veröffentlichen. Zum Zeitpunkt erscheint sie von selbst
(geprüft wird jede Minute), trägt dann das Datum des Erscheinens und ist für alle „Neu“. Mit „Benutzer
benachrichtigen“ geht die Mitteilung erst beim Erscheinen hinaus. Eine erschienene Nachricht lässt sich nicht
wieder zurückstellen. Geplante Nachrichten stehen nicht in Suche und KI. Über die Schnittstelle lässt sich kein
Zeitpunkt setzen; sie gibt ihn als `publish_at` aus und lässt ihn bei Änderungen stehen.

**Vorlagen**: Beim Schreiben lässt sich oben eine Vorlage wählen; sie füllt Titel, Text und Einstellungen vor.
„Als Vorlage speichern“ legt den Stand des Formulars als neue Vorlage ab. Mitgeliefert sind Neueintritt,
Wartung, Veranstaltung und Neue Richtlinie; sie lassen sich ändern und löschen. Vorlagen sehen, verwenden und
ändern alle, die Nachrichten schreiben dürfen.

**Bilder**: Bis zu sechs Bilder je Nachricht (PNG, JPEG, GIF, WebP, je höchstens 5 MB), etwa das Foto zu einem
Neueintritts-Steckbrief. Das erste Bild steht neben dem Text und als Vorschau in der Übersicht, weitere darunter.
Bilder liegen in der Datenbank und sind nur für die Zielgruppe der Nachricht abrufbar.

**Benachrichtigen**: Mit „Benutzer benachrichtigen“ bekommt die Zielgruppe beim Speichern eine Mitteilung; ist
der E-Mail-Versand eingerichtet und im Konto eine Adresse hinterlegt, geht sie auch per E-Mail.

## Schwarzes Brett

Das Schwarze Brett ist eine Anzeige wie auf einem Bildschirm im Flur: **Seiten**, die nacheinander stehen, jede in
**Fenster** aufgeteilt, jedes Fenster mit einem Inhalt. Das Modul ist zuschaltbar und nach der Installation aus
(Verwaltung › Benutzer und Rechte › Module).

- **Ansehen** kann jede angemeldete Person, für die das Modul offen ist: Reiter „Schwarzes Brett“, mit Anhalten,
  Vor und Zurück und Vollbild. Die Startseite kann das Brett als Feld zeigen (über „+ Feld“).
- **Verwalten** kann, wer das Recht „Schwarzes Brett verwalten“ hat (Vorgabe: Redakteure): Knopf „Verwalten“ auf
  dem Brett. Alle anderen sehen nur den Inhalt.

### Seiten und Fenster

„+ Neue Seite“ öffnet den Editor.

- **Aufteilung**: eine der Vorgaben wählen (Vollbild, links und rechts, drei Spalten, vier Ecken …) und danach
  frei ändern: Fenster verschieben, an der Ecke ziehen, mit „+ Fenster“ ergänzen (höchstens 12). Mit den
  Pfeiltasten wandert das gewählte Fenster in Schritten, mit Umschalt ändert es seine Größe.
- **Inhalt je Fenster**:
  - **Datei**: PDF, Word, Excel, PowerPoint oder ein Bild (PNG, JPEG, WebP), bis zur Größe, die für das
    Hochladen eingestellt ist (`UPLOAD_MAX_MB`). Mehrseitige Dateien stehen Seite für Seite, mit eigenen
    „Sekunden je Seite“ (3 bis 600).
  - **Webseite**: eine Adresse mit `https://` oder `http://`.
  - **Text**: Überschrift und Text; die Schrift passt sich dem Fenster an.
- **Dauer der Seite** in Sekunden (5 Sekunden bis 7 Tage). Sie ist nie kürzer, als das längste Dokument der Seite
  braucht: Sekunden je Seite mal Anzahl der Seiten. Ein kleinerer Wert wird beim Speichern angehoben; das Feld
  nennt den Grund („mindestens 20 s: 4 Seiten × 5 s“). Wird ein Dokument später durch ein längeres ersetzt, wächst
  die Dauer mit.
- **Zeigen ab / Zeigen bis** und der Schalter **Seite zeigen** nehmen eine Seite vom Brett, ohne sie zu löschen.
- Die Reihenfolge der Seiten bestimmen die Pfeile in der Liste. „Vorschau“ im Editor zeigt die eine Seite, auch
  wenn sie nicht am Brett steht.

**Dateien im Editor**

- Eine Datei kommt in ein Fenster, indem man sie auf die Fläche „Datei hierher ziehen“ oder gleich auf das
  Fenster in der Aufteilung zieht, oder über „Datei auswählen“. Sie wird sofort hochgeladen (mit Fortschritt,
  „Abbrechen“ bricht ab) und umgewandelt; danach zeigt das Fenster die **Vorschau** jeder Seite, die Aufteilung
  die erste Seite. Ein Klick auf eine Vorschau öffnet die Seite groß.
- Am Brett ändert sich erst mit „Speichern“ etwas. Bis dahin steht an der Datei „noch nicht gespeichert“. Was
  hochgeladen und nie gespeichert wurde, räumt die Wartung nach einem Tag weg.
- „Ersetzen“ tauscht die Datei, „Herunterladen“ liefert sie, wie sie hochgeladen wurde, „Entfernen“ leert das
  Fenster.
- **Excel**: „Blatt“ wählt ein Blatt; ohne Wahl stehen alle sichtbaren Blätter mit Inhalt nacheinander. Einen
  **Bereich** gibt man ein (`A1:F20`) oder markiert ihn: „Markieren“ zeigt die Zellen des Blatts, mit gedrückter
  Maustaste über die Zellen ziehen, „Bereich übernehmen“. Die Vorschau zeigt gleich, was am Brett stehen wird.
  Gezeigt werden die ersten 200 Zeilen und 52 Spalten eines Blatts; ein Bereich dahinter wird eingegeben.

Dateien wandelt der Indexer in Bilder um (Office-Dateien über LibreOffice). Bis dahin steht am Fenster „wird
umgewandelt“, das dauert je Datei meist einige Sekunden; läuft der Indexer nicht, bleibt es dabei. Kann eine
Datei nicht gelesen werden (beschädigt, kennwortgeschützt, über 300 Seiten), nennt der Editor den Grund. Für die
Darstellung zählen die Schriften im Image des Indexers: Fehlt eine Schrift der Datei, steht eine ähnliche; wer es
genau braucht, lädt die Datei als PDF hoch.

Beim Umwandeln lädt LibreOffice nichts nach: keine verknüpften Bilder oder Daten, weder von einer Adresse im Netz
noch aus dem Dateisystem des Indexers, und führt keine Makros aus. Ein verknüpftes Bild bleibt auf der Seite leer;
wer es zeigen will, bettet es in die Datei ein. Der Inhalt muss zur Endung passen (eine umbenannte Datei wird
abgelehnt). Bricht das Umwandeln einer Datei dreimal ab, gibt der Indexer sie auf und der Editor nennt es; wer die
Datei noch einmal hochlädt, beginnt von vorn.

### Anzeige ohne Anmeldung

Für Bildschirme im Flur oder in der Kantine gibt es eine eigene Seite ohne Menü und ohne Anmeldung. Unter
„Verwalten“ › „Anzeige ohne Anmeldung“ erzeugt „Adresse erzeugen“ eine Adresse der Form
`https://…/anzeige/<Kennzeichen>`; der Browser des Bildschirms öffnet sie im Vollbild (Kiosk-Modus).

- Die Adresse ist nicht zu erraten, aber **wer sie kennt, sieht das Brett**. Auf das Brett gehört deshalb nichts,
  was nur ein Teil der Belegschaft sehen darf.
- „Neue Adresse“ macht die bisherige ungültig, „Abschalten“ nimmt die Anzeige ganz weg. Ohne erzeugte Adresse
  gibt es sie nicht.
- Sie zeigt nur etwas, solange das Modul für alle eingeschaltet ist („an“), und liefert nur die Seiten, die
  gerade am Brett stehen.
- Der Bildschirm holt sich Änderungen von selbst (alle 30 Sekunden) und lädt nach einem Update neu; er muss
  nicht angefasst werden. Fällt die Verbindung aus, läuft der zuletzt geladene Stand weiter.

### Grenzen

- **Webseiten**: Viele Seiten verbieten, in eine andere Seite eingebettet zu werden (`X-Frame-Options`,
  `frame-ancestors`); ihr Fenster bleibt dann leer. Läuft das KnowledgeCenter über HTTPS, zeigt der Browser
  keine Seiten mit `http://`. Seiten, die eine Anmeldung brauchen, zeigen auf einem Bildschirm ohne Sitzung ihre
  Anmeldeseite.
- Das Brett hat keine Zielgruppen und nur eine Folge von Seiten: Alle Bildschirme zeigen dasselbe.
- Videos und Ton spielt es nicht. Animationen und Übergänge aus PowerPoint entfallen, jede Folie ist ein Bild.
- In „Fragen & Suchen“ und im Schnellzugriff stehen die Inhalte des Bretts nicht.

## Telefonliste

Einträge kommen aus drei Quellen, erkennbar an der Marke in der Liste:

| Quelle | Felder | Pflege |
|---|---|---|
| Microsoft 365 (M365) | `businessPhones`, `mobilePhone`, `faxNumber` | im Benutzerkonto |
| Active Directory (AD) | `telephoneNumber`, `mobile`, `ipPhone`, `facsimileTelephoneNumber` | im Active Directory |
| Von Hand | Person ohne Konto, Raum oder Funktionsnummer | in der Anwendung, mit dem Recht „Telefonliste bearbeiten“ (Vorgabe: Redakteure) |

Aus beiden Verzeichnissen kommen außerdem Name, Position, Firma, Abteilung, Standort und E-Mail-Adresse.
Dazu liest der Abgleich das Eintrittsdatum (für „Neu im Team“ auf der Startseite).
Eingeschaltet werden die Quellen unter **Verwaltung › Anbindungen › Telefonliste**; die Verbindungen selbst stehen
auf dem Reiter Anmeldung (Microsoft 365, Active Directory). Beide Quellen können gleichzeitig laufen. Steht ein Konto in
beiden, erscheint es einmal: Es gilt der Eintrag der bevorzugten Quelle, leere Felder füllt die andere (siehe
[Dieselbe Person in beiden Verzeichnissen](#dieselbe-person-in-beiden-verzeichnissen)). Abgeglichen wird im Hintergrund im eingestellten Abstand (Verwaltung › Anbindungen › Telefonliste, Vorgabe: alle 15 Minuten;
0 schaltet das ab) und mit „Jetzt abgleichen“ sofort. Es läuft nie mehr als ein Abgleich zugleich: Der Knopf
wartet auf einen laufenden, der Plan überspringt ihn. Die Zeit unter der Überschrift nennt den letzten
erfolgreichen Abgleich. Schlägt einer fehl, bleibt die Liste, wie sie war; wer sie pflegen darf, sieht daneben
„letzter Versuch … fehlgeschlagen“ (Administratoren mit dem Grund, wenn sie mit der Maus darauf zeigen), und der
nächste Versuch kommt mit dem nächsten Abstand. Nach einem Neustart läuft der Plan von selbst weiter
(`app/syncjobs.py`).

### Dieselbe Person in beiden Verzeichnissen

Sind Microsoft 365 und Active Directory beide Quelle, steht jede Person nur einmal in der Liste. Dasselbe Konto
erkennt der Abgleich in dieser Reihenfolge:

1. an der Kennung aus dem Active Directory (`objectSid`; Microsoft 365 nennt sie bei Konten, die von dort
   kommen, als `onPremisesSecurityIdentifier`),
2. an der E-Mail-Adresse,
3. am Anmeldenamen (`userPrincipalName`), auch über Kreuz mit der E-Mail-Adresse.

So findet er die Person auch, wenn im Active Directory keine E-Mail-Adresse steht oder der Anmeldename dort
anders lautet (zum Beispiel auf `.local` endet). Nennen beide Verzeichnisse eine Kennung und sie ist verschieden,
sind es zwei Konten, auch bei gleicher Adresse. Ein weiteres Konto der nicht bevorzugten Quelle, das nur die
Adresse mit einer schon zusammengeführten Person teilt, kommt nicht in die Liste.

### Chat in Teams

Am Eintrag einer Person steht der Knopf **Teams-Chat**. Er öffnet in Teams den Chat mit ihr (in einem neuen
Fenster; besteht der Chat schon, öffnet Teams ihn). Den Knopf gibt es, wenn

- Microsoft 365 angebunden ist (Verwaltung › Anbindungen › Anmeldung) und
- die Person dort ein aktives Konto hat. Die Adresse für den Chat ist ihr Anmeldename in Microsoft 365.

| Quelle der Telefonliste | Knopf |
|---|---|
| Microsoft 365 | bei jedem Eintrag aus dem Verzeichnis |
| Active Directory und Microsoft 365 | bei allen, die ein Konto in Microsoft 365 haben, gleich aus welcher Quelle der Eintrag stammt |
| nur Active Directory, Microsoft 365 angebunden | wie oben: Der Abgleich liest dazu die Konten aus Microsoft 365 (ohne Nummern) und ordnet sie zu wie unter „Dieselbe Person in beiden Verzeichnissen“ |
| nur Active Directory, Microsoft 365 nicht angebunden | nie |

Einträge von Hand haben keinen Knopf, der eigene Eintrag auch nicht. Die Adresse trägt der Abgleich ein; nach
einem Update oder dem Anbinden von Microsoft 365 erscheint der Knopf also mit dem nächsten Abgleich. Antwortet
Microsoft bei „nur Active Directory“ nicht, läuft der Abgleich trotzdem und der Knopf bleibt, wie er war.
Abschalten: Verwaltung › Anbindungen › Telefonliste › **Chat in Teams anbieten**. Ob jemand Teams wirklich
nutzen darf (Lizenz), weiß die Anwendung nicht.

### Status aus Teams

Die Telefonliste kann am Bild einer Person ihren Status aus Microsoft Teams zeigen, in der Liste als Punkt (der Text
steht beim Überfahren) und in den Details mit Text. In der Vorgabe ist das **aus**.

| Punkt | Status in Teams |
|---|---|
| grün | Verfügbar |
| gelb | Abwesend, Bin gleich zurück |
| rot | Beschäftigt |
| rot mit Balken | Nicht stören, Präsentiert, Im Telefonat, In einer Besprechung |
| grauer Ring | Offline, Nicht im Büro (Abwesenheitsnotiz) |
| kein Punkt | Status unbekannt, kein Konto in Microsoft 365, Eintrag von Hand |

Einschalten:

1. Verwaltung › Anbindungen › Telefonliste › Datenschutz und Sichtbarkeit › **Status aus Teams anzeigen** ankreuzen und speichern.
2. Verwaltung › Anbindungen › Anmeldung › Microsoft 365 › **Schlüssel erneuern**. Das gibt der App-Registrierung das
   Recht `Presence.Read.All` (Anwendungsberechtigung, nur lesend). Die Einrichtung verlangt es nur, solange der
   Schalter an ist. Bei einer von Hand angelegten Registrierung das Recht im Entra-Portal hinzufügen und die
   Administratorzustimmung erteilen.

Fehlt das Recht, steht das in der Verwaltung unter dem Schalter; die Liste zeigt dann keinen Status. Die Anwendung
prüft das alle fünf Minuten neu, nach „Schlüssel erneuern“ sofort.

Wer einen Status bekommt: alle Einträge mit einem Konto in Microsoft 365, gleich aus welcher Quelle der Eintrag
stammt. Einträge aus dem Active Directory bekommen ihn über ihr Konto in Microsoft 365 (zugeordnet wie unter „Dieselbe
Person in beiden Verzeichnissen“), auch wenn das Active Directory die einzige Quelle der Liste ist; die Zuordnung
trägt der Abgleich ein, sie gilt also ab dem nächsten Abgleich. Das Active Directory selbst kennt keinen Status: Ohne
angebundenes Microsoft 365 gibt es keinen.

Was dahinter steht:

- Der Status wird **nicht gespeichert**, weder in der Datenbank noch im Suchindex. Er liegt höchstens 45 Sekunden im
  Arbeitsspeicher der Anwendung, damit viele offene Seiten zusammen nur eine Anfrage an Microsoft auslösen.
- Die offene Telefonliste fragt jede Minute nach, solange sie zu sehen ist. Der Punkt kann dem Status in Teams
  also bis zu rund zwei Minuten nachlaufen. Benachrichtigungen bei einem Wechsel gibt Microsoft einer Anwendung
  ohne angemeldete Person nicht.
- Gelesen werden nur Verfügbarkeit und Tätigkeit, keine Statusmeldung und kein Arbeitsort. Zu sehen ist, was
  Kolleginnen und Kollegen in Teams auch sehen.
- „Im Telefonat“ meint Anrufe in Teams, „In einer Besprechung“ kommt aus dem Kalender. Gespräche an einer
  Telefonanlage erscheinen nur, wenn die Anlage ihren Status an Teams meldet.
- Den Status sieht jede Person, die die Telefonliste sieht. Ob ein Anwesenheitsstatus im Betrieb gezeigt werden
  darf (Mitbestimmung, Datenschutz), entscheidet der Betreiber.

### Felder aus dem Verzeichnis

Titel, Position, Firma, Abteilung, Standort und Fax liest der Abgleich aus den üblichen Feldern. Wer diese Angaben woanders
pflegt, trägt unter **Verwaltung › Anbindungen › Telefonliste › Felder aus dem Verzeichnis** je Quelle ein anderes
Feld ein. Ein leeres Feld heißt: das übliche.

| Angabe | Microsoft 365 | Active Directory |
|---|---|---|
| Titel | – | `personalTitle` |
| Position | `jobTitle` | `title` |
| Abteilung | `department` | `department` |
| Standort | `officeLocation` | `physicalDeliveryOfficeName`, sonst `l` |
| Firma | `companyName` | `company` |
| Fax | `faxNumber` | `facsimileTelephoneNumber` |
| Kurzwahl | – | – |
| Eintrittsdatum | `employeeHireDate` | – |

**Titel** (Dr., Prof.): steht in Liste, Details, Favoriten auf der Startseite und vCard vor dem Namen; sortiert
wird nach dem Namen ohne Titel. Steht der Titel schon vorn im Anzeigenamen, erscheint er nicht doppelt. Im Active
Directory ist es `personalTitle` (in „Active Directory-Benutzer und -Computer“ nur über den Attribut-Editor). Microsoft
365 hat kein Feld dafür: Dort kommt der Titel nur aus einem eingetragenen Feld, zum Beispiel `extensionAttribute4`;
ohne Eintrag liest der Abgleich keinen. Steht ein Konto in beiden Verzeichnissen, gilt der Titel der bevorzugten
Quelle, sonst der der anderen. Das Organigramm liest den Titel aus demselben Feld; „Neu im Team“ zeigt ihn, und
Konten übernehmen ihn über ihre E-Mail-Adresse (siehe [ANMELDUNG.md](ANMELDUNG.md#titel-aus-dem-verzeichnis)).

**Kurzwahl**: Die Verzeichnisse kennen dafür kein eigenes Feld (im Active Directory gibt es auf dem Reiter
„Rufnummern“ nur Privat, Pager, Mobil, Fax, IP-Telefon und ihre „Weitere“-Felder). Die Kurzwahl kommt deshalb nur
aus einem eingetragenen Feld, zum Beispiel `extensionAttribute5`, `pager` oder einem eigenen Attribut; ohne
Eintrag liest der Abgleich keine. `ipPhone` eignet sich nur, wenn es nicht schon die Durchwahl liefert
(Einstellung „Durchwahl“).

**Eintrittsdatum**: Ab diesem Tag steht die Person 30 Tage lang unter „Neu im Team“ auf der Startseite. Wann das
Konto angelegt wurde, zählt nicht – Konten entstehen oft Wochen vor dem ersten Arbeitstag. Microsoft 365 hat dafür
`employeeHireDate` (gepflegt im Entra Admin Center in den Eigenschaften des Benutzers oder vom Personalsystem). Das Active Directory kennt kein solches Feld: Dort liest der Abgleich das Datum nur aus
einem eingetragenen Feld, zum Beispiel `extensionAttribute9`, als `04.01.2027` oder `2027-01-04`. Ohne Datum
erscheint die Person nicht unter „Neu im Team“. Steht ein Konto in beiden Verzeichnissen, gilt das Datum der
bevorzugten Quelle, sonst das der anderen.

- Eingetragen wird der Name des Feldes, wie das Verzeichnis ihn führt, zum Beispiel `city`, `employeeType`,
  `extensionAttribute3` oder `msDS-cloudExtensionAttribute1`. Groß- und Kleinschreibung spielt keine Rolle.
- Microsoft 365: Die fünfzehn Zusatzfelder aus dem Active Directory heißen dort
  `onPremisesExtensionAttributes.extensionAttribute1` bis `…15`; `extensionAttribute1` genügt als Eingabe.
  Eigene Erweiterungen stehen unter ihrem vollen Namen (`extension_<Kennung der App>_<Name>`).
- Ist ein Feld eingetragen, gilt nur dieses: Ist es bei einer Person leer, bleibt die Angabe leer; auf das
  übliche Feld fällt der Abgleich dann nicht zurück. Hat ein Feld mehrere Werte, zählt der erste.
- Kennt das Verzeichnis ein eingetragenes Feld nicht, bricht der Abgleich ab, nennt die eingetragenen Felder und
  ändert nichts. Das Active Directory meldet das nur, wenn die Anwendung sein Schema lesen darf; sonst bleibt die
  Angabe leer.
- Private Angaben und Kennwörter (`homePhone`, `homePostalAddress`, `userPassword` und ähnliche) lassen sich
  nicht eintragen.
- Die Änderung wirkt mit dem nächsten Abgleich. Einträge von Hand haben Titel, Firma, Fax und Kurzwahl als eigene
  Felder; als Nummer genügt dort auch ein Fax allein.

### Profilbilder aus dem Verzeichnis

Telefonliste und Organigramm können statt der Initialen das Profilbild der Person zeigen; eingeschaltet steht es
auch bei „Neu im Team“ auf der Startseite und in der Benutzerliste der Verwaltung (dort das Bild des Eintrags in
Telefonliste oder Organigramm, gefunden über die Kennung in Microsoft 365 oder die E-Mail-Adresse). Der Schalter steht unter
**Verwaltung › Anbindungen › Anmeldung › Benutzer aus dem Verzeichnis › „Profilbilder übernehmen“** und ist in der
Vorgabe aus (in `.env`: `DIRECTORY_PHOTOS`). Vor dem Einschalten ist zu klären, ob die Bilder der Beschäftigten im
Intranet gezeigt werden dürfen (Datenschutz, Betriebsrat).

- **Microsoft 365**: das Profilbild des Kontos, in der Größe 120 × 120 Pixel. Ein weiteres Recht braucht es nicht;
  „Mit Microsoft einrichten“ hat `User.Read.All` schon vergeben.
- **Active Directory**: das Feld `thumbnailPhoto` am Benutzer, gelesen über das LDAP-Dienstkonto. Viele
  Verzeichnisse pflegen es nicht; dann bleibt es bei den Initialen.
- Angenommen werden JPEG und PNG bis 512 KB. Die Bilder liegen in der Datenbank und gehören zum Teil
  „Organigramm“ der Sicherung.
- Geholt werden sie mit dem Abgleich von Telefonliste und Organigramm; nach dem Einschalten laufen beide gleich
  an. Je Konto sieht die Anwendung höchstens einmal in 20 Stunden nach, je Abgleich bei höchstens 300 Konten; der
  Rest folgt mit dem nächsten Abgleich. Ein neues Bild im Verzeichnis erscheint also spätestens am nächsten Tag.
- Abrufen kann ein Bild nur, wer angemeldet ist und die Seite sehen darf, auf der es steht (Telefonliste bzw.
  Organigramm). Die Schnittstelle gibt keine Bilder aus.
- Wer weder in der Telefonliste noch sichtbar im Organigramm steht (auch: dort ausgeblendet), verliert sein Bild
  beim nächsten Abgleich. **Ausschalten löscht alle Bilder sofort.**
- Schlägt das Abrufen fehl, gilt der Abgleich trotzdem als gelungen; die Bilder bleiben, wie sie waren.

### Spalten und leere Angaben

Welche Spalten die Liste zeigt und in welcher Reihenfolge, legt **Verwaltung › Anbindungen › Telefonliste ›
Spalten der Liste** für alle fest: ankreuzen und mit den Pfeilen ordnen. Zur Wahl stehen Durchwahl, Kurzwahl,
Name, Position, Firma, Abteilung, Standort, Festnetz, Mobil, Fax, E-Mail und Quelle; der Name steht immer in der
Liste. Vorgabe: Durchwahl, Kurzwahl, Name, Firma, Abteilung, Standort, Mobil, Fax, Quelle. Ist die Position keine
eigene Spalte, steht sie klein unter dem Namen. Wer die Spalten schon selbst gewählt hat, kreuzt Kurzwahl und Fax
dort an.

Leere Angaben erscheinen nicht: Eine gewählte Spalte, in der bei keinem Eintrag etwas steht, fehlt in der Liste
(zum Beispiel Firma, Kurzwahl oder Fax, solange sie nirgends gepflegt sind), leere Zellen bleiben leer, und die Details rechts
zeigen nur, was es zum Eintrag gibt. Im Ausdruck steht die Festnetznummer auch dann, wenn sie keine Spalte der
Liste ist; die Quelle wird nicht gedruckt.

Beim Suchen ist immer der erste Treffer gewählt, seine Details stehen rechts. Ohne Suche ist es der eigene
Eintrag.

### Einträge von Hand und Abgleich

Ein Eintrag von Hand steht nach dem Speichern sofort in der Liste, an seinem Platz in der Sortierung; ebenso
wirken Ändern und Löschen sofort. Ist eine Quelle gewählt, stößt jede dieser Änderungen den Abgleich im
Hintergrund an, ohne dass jemand darauf wartet. Eine offene Liste fragt den Stand nach (alle 30 Sekunden,
während eines Abgleichs alle 3 Sekunden) und übernimmt Einträge, Anzahl und Zeit von selbst, sobald sich etwas
geändert hat; Suche und Auswahl bleiben dabei stehen.

Nicht übernommen werden deaktivierte Konten, Gäste, Konten ohne dienstliche Nummer und die Mitglieder der
Ausschlussgruppe. Private Nummern (`homePhone`) liest der Abgleich nie. Ist eine Ausschlussgruppe eingetragen,
aber in keiner Quelle zu finden, bricht der Abgleich ab und ändert nichts. Liefern die Verzeichnisse keine
Nummern, bleibt der Bestand ebenfalls stehen. Einträge von Hand fasst der Abgleich nicht an.

**Durchwahl**: die letzten Ziffern der Festnetznummer; die Länge (1 bis 6, Vorgabe 3) stellt die Verwaltung ein
und zeigt eine Vorschau. Wahlweise gilt das Feld `ipPhone` aus dem Active Directory, wo es gepflegt ist. Die
Liste ist nach Durchwahl sortiert (als Zahl), Einträge ohne Festnetz stehen am Ende; umstellbar auf Name oder
Abteilung, auf Wunsch gruppiert nach Standort.

**Liste**: Das Suchfeld filtert sofort über Name, Position, Abteilung, Standort, Durchwahl, Nummern und
[Tätigkeitsfelder](#tätigkeitsfelder-und-anlaufstelle). Ein Klick
irgendwo in die Zeile zeigt die Details mit Anrufen (`tel:`), vCard, Verweis ins Organigramm und Favorit. „Anrufen“
wählt die Festnetznummer, ohne sie die Mobilnummer; Festnetz- und Mobilnummer in den Details sind selbst Verweise
(`tel:`), ein Klick wählt genau diese Nummer. Beim Öffnen
ist der eigene Eintrag gewählt. „Im Organigramm“ führt zur Stelle der Person in ihrer Abteilung (bei einer Position
oder der Geschäftsführung dorthin); zugeordnet wird über die E-Mail-Adresse, ohne Treffer über den Namen, wenn es ihn
im Organigramm genau einmal gibt. Wer dort nicht steht, hat den Knopf nicht. „Drucken / PDF“ druckt die Liste ohne Bedienelemente und mit Festnetznummer.
Favoriten gehören zum Konto. Active Directory und Microsoft 365 führen dieselbe Person ins selbe Konto; früher
entstandene doppelte Konten führt die Verwaltung zusammen, die Favoriten gehen mit ([ANMELDUNG.md](ANMELDUNG.md#ein-konto-je-person-active-directory-und-microsoft-365)).

**Datenschutz**: Mitarbeitende blenden ihre Mobilnummer unter „Mein Konto“ aus (abschaltbar). Das Drucken lässt
sich abschalten. Das Organigramm zeigt aus Microsoft 365 nur die dienstliche Nummer (`businessPhones`), nie die
Mobilnummer.

## Tätigkeitsfelder und Anlaufstelle

Eigenes Modul (Verwaltung › Benutzer und Rechte › Module: an, Testbetrieb, aus); im Testbetrieb nicht in Suche und
KI ([BERECHTIGUNGEN.md](BERECHTIGUNGEN.md#module)).

**Tätigkeitsfelder** sagen, wofür eine Person zuständig ist, etwa „Fuhrpark“, „Reisekosten“,
„Raumplanung“: eine freie Liste von Stichpunkten (höchstens 20, je bis 60 Zeichen; ein Semikolon trennt wie
ein neuer Stichpunkt). Sie hängen an der E-Mail-Adresse der Person und erscheinen überall, wo sie steht:

- in der **Telefonliste** in den Details des Eintrags; das Suchfeld der Liste findet sie mit,
- im **Organigramm** im Steckbrief bei der Person (Stelle, Position, „Personen direkt in der Abteilung“) und in der
  Ansicht Personen; deren Suche findet sie ebenfalls,
- in **Suche und KI** (siehe [QUELLEN.md](QUELLEN.md#angaben-aus-dem-produkt-nachrichten-telefonliste-organigramm-formulare-dateneigentümer-it)).

Pflegen dürfen sie

| Wer | Wo |
|---|---|
| die Person selbst (E-Mail-Adresse ihres Kontos) | Mein Konto › Meine Tätigkeitsfelder, oder „Tätigkeitsfelder bearbeiten“ an ihrem Eintrag |
| ihre Führungskräfte | „Tätigkeitsfelder bearbeiten“ in Telefonliste oder Organigramm |
| Administratoren | ebenda, für alle |

Führungskraft ist, wer laut Organigramm über der Person steht: ihre Vorgesetzten laut Verzeichnis (`manager`), Stufe
um Stufe, die Leitungen ihrer Abteilung und der Abteilungen darüber und die Geschäftsführung der Gesellschaft ihrer
Abteilung (dieselbe Regel wie bei der [Genehmigung von Anträgen](#anträge)). Zugeordnet wird über die E-Mail-Adresse;
eine Person ohne E-Mail-Adresse hat keine Tätigkeitsfelder. Eine leere Liste speichern löscht sie.

Die **Anlaufstelle** einer Abteilung ist ein Eintrag der Telefonliste, meist eine Funktion wie „IT-Support“. Sie wird
im Organigramm unter Abteilung › Bearbeiten › Anlaufstelle gewählt (Recht „Organigramm bearbeiten“), steht im
Steckbrief der Abteilung und gilt für ihre Unterabteilungen, solange die keine eigene haben. Im Index steht sie bei
jeder Person der Abteilung und im Abschnitt „Ansprechpartner“ der Abteilung: Auf „Ich habe eine Automatisierungsidee, an wen muss ich mich
wenden?“ nennt die KI die Person mit dem Tätigkeitsfeld „Automatisierungen“ und die Anlaufstelle ihrer Abteilung.

## Dateneigentümer

Der Reiter **Dateneigentümer** zeigt in einer Tabelle, wer für welchen Speicherort verantwortlich ist: je Ort
(Verzeichnis, SharePoint-Seite, Team, Microsoft-365-Gruppe) die Eigentümer mit E-Mail-Adresse und Telefonnummer.
Die Liste lässt sich durchsuchen (Ort oder Person) und nach Art filtern; „Ohne Dateneigentümer“ zeigt, wo noch
niemand eingetragen ist. Sehen dürfen sie alle Angemeldeten.

| Ort | Woher die Eigentümer kommen |
|---|---|
| Teams und Microsoft-365-Gruppen | Abgleich mit Microsoft 365: die Besitzer der Gruppe |
| SharePoint-Seiten ohne Gruppe (Kommunikationsseiten, Seiten privater Kanäle) | Die Seite kommt aus dem Abgleich, die Eigentümer trägt man von Hand ein: Microsoft Graph gibt die Besitzer solcher Seiten nicht heraus |
| Verzeichnisse des Dateiservers | von Hand |

**Abgleich mit Microsoft 365.** Eingeschaltet unter **Verwaltung › Anbindungen › Dateneigentümer**; er läuft
einmal täglich zur eingestellten Uhrzeit (Vorgabe 03:00) und mit „Jetzt abgleichen“ sofort. Voraussetzung ist die
eingerichtete Anbindung an Microsoft 365 ([ANMELDUNG.md](ANMELDUNG.md)); die Leserechte dafür (Gruppen, Seiten,
Benutzer) bringt die Einrichtung mit, sonst trägt „Schlüssel erneuern“ sie nach. Übernommen werden als Eigentümer nur
Benutzer mit aktivem Konto, mit E-Mail-Adresse, dienstlicher Festnetz- und Mobilnummer. Das OneDrive der Benutzer
steht nicht in der Liste (es gehört dem jeweiligen Benutzer). Was es in Microsoft 365 nicht mehr gibt, verschwindet
beim nächsten Abgleich; schlägt er fehl, bleibt alles, wie es war. Wird der Abgleich ausgeschaltet, bleiben die
Einträge auf dem letzten Stand stehen.

**Von Hand.** Wer „Dateneigentümer eintragen und bearbeiten“ darf (Vorgabe: nur Administratoren), legt mit
„+ Eintrag von Hand“ einen Ort an (Art, Name, Pfad oder Adresse, Hinweis) und trägt beliebig viele Eigentümer mit
Name, E-Mail und Telefon ein. Beim Tippen im Namensfeld erscheinen passende Personen der Telefonliste und der Konten;
wer eine wählt, übernimmt ihre E-Mail und ihr Telefon, auch anstelle der Angaben einer Person davor. Ein freier
Name bleibt möglich. Bleibt die Telefonnummer leer, zeigt die Liste die aus der Telefonliste (gleiche
E-Mail-Adresse) und bleibt so aktuell. An einem Ort aus Microsoft 365 lassen sich weitere Eigentümer und ein
Hinweis ergänzen oder der Ort ausblenden (etwa technische Seiten); das übersteht den Abgleich. Ausgeblendetes sehen
nur die, die eintragen dürfen, unter „Ausgeblendet“.

**Rang.** Die Reihenfolge der Eigentümer im Eintrag ist ihr Rang: Oben steht der 1. Dateneigentümer, darunter der
2. und so weiter. Belegt wird er im Eintrag mit den Pfeilen ↑ und ↓ je Zeile; die Liste zeigt die Eigentümer in
dieser Reihenfolge und schreibt bei mehreren die Nummer davor. An einem Ort aus Microsoft 365 stehen die Besitzer
aus Microsoft und die von Hand ergänzten in **einer** Reihenfolge: Die Besitzer lassen sich nicht ändern oder
entfernen, aber umstellen. Der Abgleich lässt den Rang, wie er ist; wer in Microsoft 365 neu Besitzer wird, kommt
ans Ende. Der Rang zählt bei den Berechtigungsanträgen: Mit dem Schalter „Dateneigentümer“ entscheidet der
1. Dateneigentümer des Orts.

**Verzeichnisse.** Windows kennt keine Angabe „Dateneigentümer“: Der NTFS-Besitzer eines Ordners ist, wer ihn
angelegt hat, in der Regel die Administratoren. Auslesen lässt sich deshalb nichts Verlässliches. Damit kein
Verzeichnis vergessen wird, stehen die eingebundenen Freigaben (Verwaltung › Anbindungen › Quellen) als
„Freigabe ohne Eintrag“ in der Liste, bis jemand sie einträgt. Diese Vorschläge sehen nur die, die eintragen
dürfen; ein eingetragenes Verzeichnis sehen alle, auch wenn die Freigabe selbst nur einer Gruppe offensteht.
Wird die Freigabe später entfernt, bleibt der Eintrag.

Eine Mobilnummer aus dem Verzeichnis oder der Telefonliste erscheint nicht, wenn die Person sie unter „Mein Konto“
ausgeblendet hat. Änderungen von Hand stehen im Protokoll der Verwaltung.

### Rezertifizierung der Zugriffe

Der Dateneigentümer bestätigt in einem festen Turnus, dass die Zugriffe auf seinen Ort geprüft sind und stimmen.
Die Anwendung prüft die Zugriffe nicht selbst; sie erinnert, hält fest, wer wann bestätigt hat, und zeigt, was
fällig ist.

- **Turnus**: Verwaltung › Anbindungen › Dateneigentümer › „Rezertifizierung der Zugriffe alle … Monate“ (0: aus,
  die Vorgabe nach der Installation). Am einzelnen Eintrag lässt sich ein eigener Turnus festlegen (leer: die
  Vorgabe, 0: dieser Ort nie).
- **Fällig** ist ein Ort, wenn seit der letzten Bestätigung der Turnus verstrichen ist; ohne Bestätigung zählt
  das Datum, an dem der Ort in die Liste kam. Beim ersten Einschalten sind ältere Orte deshalb sofort fällig.
- **Bestätigen**: Die Zeile des Orts zeigt den Stand und, für die eingetragenen Dateneigentümer, „Zugriffe
  bestätigen“ mit optionaler Bemerkung. Dateneigentümer und Konto gehören über die E-Mail-Adresse zusammen. Wer
  Dateneigentümer bearbeiten darf, bestätigt stellvertretend (etwa für Eigentümer ohne Konto). Der Filter
  „Rezertifizierung fällig“ zeigt den Eigentümern ihre fälligen Orte, den Bearbeitern alle.
- **Erinnerung**: Eigentümer mit Konto bekommen eine Mitteilung, sobald ihr Ort fällig ist, und danach alle zwei
  Wochen, bis bestätigt ist.
- **Nachweis**: Am Eintrag stehen die letzten Bestätigungen mit Datum, Person und Bemerkung; jede Bestätigung
  steht auch im Protokoll.

### Testzustand

Um Anträge zu erproben, lässt ein Administrator sie vorübergehend statt an die Dateneigentümer – und an die
Zuständigen aus eigenen Listen und Katalogen – an ein Konto gehen:
auf der Seite „Dateneigentümer“ unter **Testzustand** das Konto wählen und einschalten. Solange er gilt, steht es
oben auf der Seite, für alle sichtbar, mit dem Konto, dem Beginn und wer geschaltet hat; „Beenden“ schaltet ihn
wieder aus. Beides steht im Protokoll der Verwaltung.

- **Was er umleitet:** in Antragsformularen (Anträge) jeden Schritt, der an „Dateneigentümer“ oder „Zuständige
  aus der Auswahl“ geht: an die Dateneigentümer einer Gruppe aus dem Verzeichnis – auch wenn der Eigentümer kein
  Konto hat – und an die Zuständigen eines Eintrags aus einer eigenen Liste oder einem Katalog. Das gewählte Konto
  entscheidet an ihrer Stelle; die eigentlich Zuständigen sehen und entscheiden diese Anträge nicht. Ein Eintrag,
  für den niemand eingetragen ist, bleibt wie sonst bei der Person, der das Formular gehört.
- **Was bleibt:** Kein Eintrag ändert sich – weder abgeglichene noch von Hand eingetragene Dateneigentümer, weder
  auf dieser Seite noch an den Berechtigungsgruppen, noch die Zuständigen in Listen und Katalogen. Im Antrag steht weiter, wem eine Gruppe gehört. Mit dem Ende
  des Testzustands gilt deshalb sofort wieder jeder Eintrag, wie er steht.
- **Laufende Anträge:** Bei wem eine Position liegt, steht fest, sobald sie an ihren Schritt kommt. Was vor dem
  Einschalten schon bei einem Dateneigentümer lag, bleibt dort; was im Testzustand an das Konto ging, bleibt nach
  dem Beenden bei ihm, bis es entschieden oder der Antrag zurückgezogen ist.
- **Nicht betroffen:** Führungskraft, Stellen, Gruppen und Personen im Ablauf (etwa die Gruppe an einer
  Umsetzung), das Modul „Berechtigungsanträge“ und die Rezertifizierung.
- Wird das gewählte Konto gesperrt, vertritt es niemanden mehr: Dann gelten wieder die Zuständigen.

## Berechtigungsanträge

Das Modul **Berechtigungsanträge** ist zuschaltbar und nach der Installation aus (Verwaltung › Benutzer und Rechte ›
Module). Beantragt wird die Mitgliedschaft in einer Gruppe: im Active Directory, in Microsoft 365 oder in beidem.

Derselbe Ablauf lässt sich auch ohne dieses Modul als Antragsformular unter „Anträge“ bauen, nach eigenen Vorgaben
(Abschnitt „Anträge“, „Einen Berechtigungsantrag selbst bauen“); der Abgleich der Gruppen und seine Regeln unter
Anbindungen › Berechtigungsgruppen gelten für beides.

### Antrag stellen

Der Reiter **Berechtigungsanträge** zeigt „Meine Anträge“ (gestellte und solche, die für einen selbst sind) und
„Zu entscheiden“. Mit **+ Antrag** beantragt, wer „Berechtigungen beantragen“ darf (Vorgabe: alle), für sich oder
für eine andere Person:

- **Für wen:** eine Person aus dem Verzeichnis des Bereichs (Liste mit Abteilung und E-Mail-Adresse; Vorgabe: man
  selbst). Das Feld ist eine reine Auswahl: Ein Klick öffnet die Liste, Lostippen ersetzt den Namen, der dasteht,
  und filtert; Enter nimmt den ersten Treffer. Ebenso „Rechte wie“ und das Konto, das die IT zuordnet. Sind beide Bereiche eingeschaltet, wählt man zuerst den Bereich; ein Antrag gilt für einen.
- **Neuer Benutzer:** Gibt es die Person im Verzeichnis noch nicht, wählt man unter „Für wen“ **Neuer Benutzer**.
  An die Stelle der Person treten Vorname und Nachname und die weiteren Angaben, die das Haus eingestellt hat
  (Vorgabe: Funktion, Firma und „Postfach anlegen“; siehe „Angaben zu einem neuen Benutzer“). Einer neuen Person fehlt jede
  Gruppe; es steht also alles zur Wahl, was sich beantragen lässt. „Wie eine andere Person“ geht ebenso. Die IT
  bekommt mit dem Antrag die Mitteilung „Neuen Benutzer anlegen“ (siehe Umsetzung durch die IT).
- **Die Liste folgt der Wahl:** Sobald „Neuer Benutzer“ angekreuzt, eine andere Person, eine andere Art oder bei
  „Wie eine andere Person“ die Vorlage gewählt ist, lädt die Liste der Gruppen neu. Darunter steht also immer, was
  zu dieser Wahl gehört. Für einen neuen Benutzer steht die vollständige Liste schon da, bevor der Name
  eingetragen ist; Vorname und Nachname werden mit „Antrag stellen“ verlangt.
- **Einzelne Rechte:** Gruppen ankreuzen, mit Suchfeld. An jeder Gruppe steht, wer entscheidet. Gruppen aus dem
  Active Directory stehen als Baum nach ihren Organisationseinheiten unterhalb der gewählten (Anbindungen ›
  Berechtigungsanträge): Jede Einheit lässt sich auf- und zuklappen und nennt, wie viele Gruppen darunter liegen
  und wie viele davon gewählt sind. Gruppen unmittelbar in einer Einheit stehen vor ihren Unter-Einheiten; sortiert
  wird mit Zahlen als Zahlen (2 vor 10). Die Suche klappt auf, was passt, und blendet den Rest aus. Bei höchstens
  zwölf Gruppen steht alles aufgeklappt da. Gruppen aus Microsoft 365 stehen in Abschnitten.
- **Wie eine andere Person:** Es stehen die Gruppen zur Wahl, in denen die andere Person unmittelbar Mitglied ist;
  alle sind angekreuzt und lassen sich abwählen.
- Was die Person schon hat (auch über verschachtelte Gruppen), steht nicht zur Wahl; gelesen wird das beim Öffnen
  und noch einmal beim Absenden, frisch aus dem Verzeichnis. Ist es nicht erreichbar, gibt es eine Meldung und
  keinen Antrag. „Nie beantragbar“ fehlt immer, „Nicht zur Auswahl“ nur bei „Einzelne Rechte“. Begleitgruppen
  („Wird mit beantragt“) kommen von selbst dazu.

### Entscheiden

Jede Person, die über Gruppen des Antrags entscheidet, bekommt eine Mitteilung (in der Anwendung und per E-Mail)
mit Verweis auf den Antrag. Dort stehen Empfänger mit Funktion und Abteilung, Antragsteller, Begründung und alle
Gruppen mit ihrem Stand; bei den eigenen Gruppen „Genehmigen“ oder „Ablehnen“ mit Bemerkung, dazu „Alle genehmigen“
und „Alle ablehnen“. Entschieden wird angemeldet; einen Link, der ohne Anmeldung entscheidet, gibt es nicht.

- Wem die Gruppe gehört, der entscheidet auch über einen Antrag, den er selbst gestellt hat oder der für ihn ist.
- Eine Begleitgruppe hat keine eigene Entscheidung: Sie folgt der Gruppe, zu der sie gehört.
- Ist niemand zuständig, steht „IT“ an der Gruppe, und es entscheidet, wer Anträge verwalten darf.
- Ist alles abgelehnt, ist der Antrag abgeschlossen, und der Antragsteller bekommt eine Mitteilung mit den
  Bemerkungen. Genehmigtes wartet auf die Umsetzung durch die IT.
- Den Antrag sehen Antragsteller, Empfänger, die Entscheidenden und wer Anträge verwalten darf; für alle anderen
  gibt es ihn nicht. Der Antrag hält Namen, Eintrag und entscheidende Person vom Tag des Antrags fest und bleibt so
  lesbar, wenn eine Gruppe später umbenannt wird. Stellen und Entscheiden stehen im Protokoll der Verwaltung.

### Umsetzung durch die IT

Die Anwendung schreibt nicht ins Verzeichnis; das Dienstkonto braucht dort nur Leserechte. Wer
„Berechtigungsanträge umsetzen und verwalten“ darf (Vorgabe: nur Administratoren), sieht unter **Alle Anträge** jeden
Antrag, mit Suche (Person, Gruppe, Eigentümer) und den Ansichten Offen, Umzusetzen, Abgeschlossen, Zurückgezogen,
Alle. Sobald jemand etwas genehmigt, bekommt die IT eine Mitteilung.

- **Befehl kopieren:** Im Antrag steht für die genehmigten, noch nicht umgesetzten Gruppen ein PowerShell-Befehl,
  eine Zeile je Gruppe: im Active Directory `Add-ADGroupMember -Identity '<Eintrag der Gruppe>' -Members '<Eintrag
  der Person>'` (Modul ActiveDirectory), in Microsoft 365 `New-MgGroupMember -GroupId '<Nummer der Gruppe>'
  -DirectoryObjectId '<Nummer der Person>'` (Microsoft Graph PowerShell, Modul Microsoft.Graph.Groups, angemeldet
  mit `Connect-MgGraph -Scopes GroupMember.ReadWrite.All`). Die Werte stehen in einfachen Anführungszeichen;
  Anführungszeichen in Namen sind verdoppelt.
- **Neuer Benutzer – Konto zuordnen:** Ein Antrag für eine neue Person trägt in „Alle Anträge“ die Marke „Neuer
  Benutzer“, bis ihm ein Konto zugeordnet ist. Die IT legt das Konto im Verzeichnis an (die Anwendung tut das
  nicht) und wählt es im Antrag unter „Konto zuordnen“ aus der Liste der Personen des Bereichs. Steht ein eben
  angelegtes Konto noch nicht in der Liste, liest „Verzeichnis neu lesen“ Gruppen und Personen neu ein. Erst mit
  dem Konto gibt es den Befehl und „Als umgesetzt melden“; die Person sieht den Antrag dann unter „Meine Anträge“.
  Solange der Antrag offen ist, lässt sich die Zuordnung ändern; das Protokoll hält sie fest.
- **Als umgesetzt melden:** setzt die genehmigten Gruppen auf „umgesetzt“. Antragsteller und Empfänger bekommen
  eine Mitteilung mit dem, was umgesetzt und was nicht umgesetzt wurde. Steht nichts mehr aus, ist der Antrag
  abgeschlossen.
- **Streichen:** Eine einzelne Gruppe (ausstehend oder genehmigt) lässt sich mit Vermerk streichen; sie wird nicht
  umgesetzt, ihre Begleitgruppe auch nicht.
- **Zurückziehen:** Der Antragsteller und die IT können einen offenen Antrag zurückziehen. Was aussteht oder
  genehmigt ist, wird „zurückgezogen“; Umgesetztes und Abgelehntes bleibt stehen. Zieht die IT zurück, erfährt es
  der Antragsteller; war schon etwas genehmigt, erfährt es die IT.
- **Als CSV laden:** alle Anträge, eine Zeile je Gruppe, mit Stand, Entscheidung und Vermerken, dazu „Neuer
  Benutzer“ und dessen Angaben in einer Spalte.
- **Auswertung** (Knopf unter „Alle Anträge“): die Anträge eines Kalenderjahres in Zahlen – gezählt nach dem Tag,
  an dem sie gestellt wurden, mit ihrem heutigen Stand. Oben vier Kennzahlen (Anträge, beantragte Gruppen, Zeit bis
  zur Entscheidung, Zeit bis zur Umsetzung), darunter die Anträge je Monat als Säulen, der Anteil der Genehmigungen
  als Ring mit dem Stand der Gruppen, die häufigsten Gruppen und die Anträge nach Abteilung als Balken und eine
  Tabelle je Monat. **Drucken / PDF** macht daraus den Jahresbericht auf zwei Seiten. Zur Lesart:
  - Gezählt werden die gewählten Gruppen; Begleitgruppen, die nur mitlaufen, zählen nicht.
  - „Genehmigt“ ist jede Gruppe, über die positiv entschieden wurde – auch wenn sie danach gestrichen oder
    zurückgezogen wurde. Der Anteil bezieht sich auf die entschiedenen Gruppen.
  - Die Zeiten sind Mediane: vom Antrag bis zur Entscheidung über eine Gruppe und vom Antrag bis zu ihrer
    Umsetzung. Namen von Entscheidern stehen nicht in der Auswertung.
  - Abgeschlossene Anträge löscht die Aufbewahrung („Abgeschlossene Anträge löschen nach … Monaten“, Vorgabe 24,
    siehe unten); ältere Jahre werden dann lückenhaft. Wer Jahresberichte länger zurück braucht, druckt sie
    rechtzeitig oder hebt die Frist an.

### Angaben zu einem neuen Benutzer

Welche Angaben der Antrag zu einem neuen Benutzer abfragt, steht unter Verwaltung › Anbindungen ›
Berechtigungsanträge bei **Neuer Benutzer: weitere Angaben**. Vorname und Nachname stehen immer da; alles andere ist
eine Liste von Feldern:

| Je Feld | Bedeutung |
|---|---|
| Bezeichnung | Die Beschriftung im Antrag, höchstens 60 Zeichen, jede nur einmal. |
| Art | **Text** (eine Zeile), **Ja oder Nein** (Auswahl, Vorgabe Nein) oder **Datum**. |
| Pflicht | Ohne Eingabe gibt es keinen Antrag. Bei „Ja oder Nein“ ohne Bedeutung. |

- **+ Feld** legt ein Feld an, **Entfernen** blendet eines aus (auch die drei der Vorgabe), ↑ und ↓ ordnen; die
  Reihenfolge ist die im Antrag. Ohne Felder fragt der Antrag nur Vorname und Nachname.
- Der Antrag hält Bezeichnung und Wert vom Tag des Antrags fest. Sie stehen im Antrag, in der Mitteilung „Neuen
  Benutzer anlegen“ an die IT und in der CSV. Wer die Felder später ändert, ändert alte Anträge nicht.
- Leere, nicht verlangte Angaben stehen nicht im Antrag; ein Datum steht als 04.01.2027.
- In der Umgebung heißt die Einstellung `PERMREQ_NEW_FIELDS`, eine Zeile je Feld: `Bezeichnung | Art | pflicht`
  mit der Art `text`, `janein` oder `datum`.

### Erinnerungen und Aufbewahrung

- **Erinnern nach … Tagen** (Vorgabe 7, 0: aus): Steht eine Entscheidung so lange aus, wird erinnert, wer
  entscheiden muss; wartet Genehmigtes so lange auf die Umsetzung, wird die IT erinnert. Danach im selben Abstand
  wieder, nie zweimal am selben Tag. Der Antragsteller bekommt einmal den Stand seines Antrags.
- **Mitteilungen für alle abgeschaltet** (Verwaltung › Anbindungen › Mitteilungen, „Aus“): Auch dieses Modul meldet
  dann nichts, weder zu Antrag, Entscheidung und Umsetzung noch als Erinnerung. Die Anträge selbst laufen weiter;
  wer entscheiden muss, findet sie unter „Zu entscheiden“. Die Erinnerungen ruhen und kommen nach dem Einschalten.
- **Abgeschlossene Anträge löschen nach … Monaten** (Vorgabe 24, 0: nie): Die Wartung (Verwaltung › Sicherung und
  Wartung, „Optimieren“) löscht abgeschlossene und zurückgezogene Anträge, deren letzte Änderung so lange
  zurückliegt; das Protokoll hält die Zahl fest. Wer sie vorher behalten will, lädt sie als CSV.
- **E-Mail-Vorlagen:** Die Mitteilungen des Moduls (zu entscheiden, umzusetzen, neuen Benutzer anlegen, abgelehnt,
  umgesetzt, zurückgezogen, Erinnerung) stehen unter Verwaltung › Anbindungen › Mitteilungen › E-Mail-Vorlagen, mit den
  Platzhaltern `{person}` und `{antragsteller}`.

### Berechtigungsgruppen und wer entscheidet

Eingestellt unter **Verwaltung › Anbindungen › Berechtigungsgruppen**. Der Bereich gilt für die Antragsformulare
unter „Anträge“ und für das Modul Berechtigungsanträge; er wirkt auch, wenn das Modul aus ist. Bis 0.172.1 hieß er
„Berechtigungsanträge“; die alte Adresse des Reiters führt weiter hierher.

| Einstellung | Wirkung |
|---|---|
| Active Directory: Gruppen abgleichen | Gruppen aus dem Active Directory stehen in Anträgen zur Wahl. Setzt die Anbindung unter Anbindungen › Anmeldung voraus (Dienstkonto mit Leserecht). |
| Microsoft 365: Teams und Microsoft-365-Gruppen abgleichen | Teams und Microsoft-365-Gruppen stehen in Anträgen zur Wahl. Setzt die eingerichtete Anbindung an Microsoft 365 voraus ([ANMELDUNG.md](ANMELDUNG.md)) und gilt nur, wenn unter Anbindungen › Dateneigentümer auch „Teams, Gruppen und SharePoint-Seiten aus Microsoft 365 abgleichen“ eingeschaltet ist. Ist einer der beiden Schalter aus, fragt weder der Abgleich noch ein Antrag nach Gruppen aus Microsoft 365; was von dort gespeichert war, entfernt der nächste Abgleich. |
| Organisationseinheiten | Die Organisationseinheiten, in denen die Berechtigungsgruppen liegen, als Baum zum Auf- und Zuklappen und Ankreuzen; beliebig viele. Zur Wahl stehen die Organisationseinheiten der **ganzen Domäne**, nicht nur die unter der Suchbasis der Anmeldung: Die Gruppen liegen oft daneben. Unter **Weitere Einträge** steht, was das Verzeichnis nicht zur Auswahl gibt, je Zeile ein Eintrag (ein Container wie `CN=Users,DC=firma,DC=local`, eine andere Domäne, auf die das Dienstkonto zugreifen kann). Nichts gewählt: die Suchbasis der Anmeldung. Ist das Verzeichnis gerade nicht lesbar, steht dort ein Textfeld (ein Eintrag wie `OU=Gruppen,DC=firma,DC=local` je Zeile). Die Personen („Für wen“) kommen weiter aus der Suchbasis der Anmeldung. |
| Untergeordnete Organisationseinheiten einschließen | **An** (Vorgabe): Eine gewählte Organisationseinheit gilt mit allen darunter. Im Baum sind die untergeordneten dann angekreuzt und gesperrt; es genügt, die oberste zu wählen, und was später darunter angelegt wird, gehört von selbst dazu. **Aus**: Es zählen nur die Gruppen, die unmittelbar in einer gewählten Organisationseinheit liegen; jede untergeordnete wird eigens angekreuzt. Ein zugeklappter Zweig nennt, wie viele darunter gewählt sind. Der Schalter gilt auch für die „Weiteren Einträge“. |
| Wer entscheidet | **Verzeichnis** (Vorgabe): im Active Directory die Person aus „Verwaltet von“ (`managedBy`) der Gruppe, in Microsoft 365 der Besitzer der Gruppe. **Dateneigentümer**: der erste Eintrag am Ort der Gruppe in der Liste der Dateneigentümer. |
| Täglicher Abgleich | Uhrzeit, zu der Gruppen und Personen neu gelesen werden (Vorgabe 03:30); leer: nur mit „Jetzt abgleichen“. |
| Nicht zur Auswahl, Nie beantragbar, Wird mit beantragt, Anzeigename | Regeln für die Namen der Gruppen, unter „Erweitert“; Einzelheiten unter „Regeln für die Namen der Gruppen“. |

Darunter steht, solange das Modul Berechtigungsanträge eingeschaltet oder im Testbetrieb ist, der Bereich **Modul
Berechtigungsanträge** mit dem, was nur das Modul braucht:

| Einstellung | Wirkung |
|---|---|
| Neuer Benutzer: weitere Angaben | Was der Antrag zu einem neuen Benutzer außer Vorname und Nachname abfragt; Einzelheiten unter „Angaben zu einem neuen Benutzer“. |
| Erinnern nach … Tagen | Erinnerung an offene Anträge des Moduls; 0: aus. |
| Abgeschlossene Anträge löschen nach … Monaten | Löschfrist für Anträge des Moduls; 0: nie. |

Antragsformulare regeln dasselbe je Formular: eigene Fragen zur neuen Person, Erinnerung je Schritt, Löschfrist
am Formular.

Es entscheidet je Gruppe **eine** Person. Das Feld „Verwaltet von“ hält nur einen Eintrag; hat eine Gruppe in
Microsoft 365 mehrere Besitzer, gilt der erste nach dem Namen, am Ort der Dateneigentümer der erste der Liste.
Entscheiden kann die Person, wenn sie ein Konto mit derselben E-Mail-Adresse hat. Ein Besitzer in Microsoft 365
ohne Postfach hat keine E-Mail-Adresse: Für ihn steht der Anmeldename, und es entscheidet sein Konto aus
Microsoft 365. Steht bei einer Gruppe niemand, hat der Eintrag keine E-Mail-Adresse (etwa eine Gruppe in „Verwaltet
von“) oder die Person kein Konto, entscheidet, wer „Berechtigungsanträge umsetzen und verwalten“ darf.

Weil die Entscheidung an der Adresse des Kontos hängt, kann sich unter „Konto“ niemand die Adresse einer Person
aus dem Verzeichnis oder eines Eigentümers selbst eintragen; das ordnet die Verwaltung zu (Benutzer und Rechte).

#### Regeln für die Namen der Gruppen

Vier Felder unter „Erweitert“, alles ohne Groß- und Kleinschreibung; in den ersten drei je Zeile ein Eintrag. Geprüft wird der Name
der Gruppe im Verzeichnis, nicht der Anzeigename.

| Feld | Eintrag | Wirkung |
|---|---|---|
| Nicht zur Auswahl | Muster | Steht bei „Einzelne Rechte“ nicht zur Wahl. Bei „Wie eine andere Person“ kommt die Gruppe mit, wenn die andere Person sie hat. |
| Nie beantragbar | Muster | Kommt auf keinem Weg in einen Antrag, auch nicht bei „Wie eine andere Person“ und nicht als Begleitgruppe. |
| Wird mit beantragt | Endung | Eine Gruppe mit dieser Endung (etwa `_auflisten`) steht nicht zur Wahl und kommt von selbst dazu, wenn eine Gruppe mit demselben Namensanfang beantragt wird (verglichen wie bei den Orten: ohne Trennzeichen, an einer Wortgrenze); sie folgt deren Entscheidung. |
| Anzeigename | zwei Felder je Zeile: „Name im Verzeichnis“ und „Angezeigt als“ | Steht links der ganze Name einer Gruppe, heißt sie in der Anwendung wie rechts. Sonst wird der Teil des Namens ersetzt, in jeder Gruppe, die ihn enthält. Im Verzeichnis ändert sich nichts; der Name dort steht klein darunter. |

Beim Anzeigenamen legt „+ Zeile“ ein weiteres Paar an. Viele auf einmal: mehrere Zeilen kopieren und in ein Feld
einfügen, entweder zwei Spalten aus einer Tabelle oder je Zeile `alter Name => neuer Name`; jede Zeile wird ein Paar.

Ein **Muster** gilt für den ganzen Namen: `*` steht für beliebig viele Zeichen, `?` für eines, `[abc]` für eines
der genannten. So lassen sich die üblichen Arten von Filtern eintragen:

| Gemeint | Muster |
|---|---|
| genau dieser Name | `Austausch` |
| beginnt mit | `zz*` |
| endet mit | `*_verweigern` |
| enthält | `*Archiv*` |

Sind die Gruppen zum Auflisten der Ordner im Verzeichnis schon Mitglied der Lese- und Schreibgruppen oder umgekehrt
(die Berechtigung kommt also von selbst mit), gehören ihre Endungen als Muster (`*_auflisten`) unter „Nicht
zur Auswahl“. Müssen sie eigens vergeben werden, gehören die Endungen unter „Wird mit beantragt“. Nicht möglich
sind reguläre Ausdrücke und das Ausnehmen einer Organisationseinheit unterhalb einer gewählten; stattdessen die
Organisationseinheiten einzeln ankreuzen.

**Gruppen ansehen** (Verwaltung › Anbindungen › Berechtigungsgruppen) listet die gelesenen Gruppen mit Bereich,
Pfad und der Person, die entscheidet. Die Seite öffnet mit der Ansicht **Beantragbar**: was im Antrag unter
„Einzelne Rechte“ zur Wahl steht. Weitere Ansichten, jeweils mit der Zahl der Gruppen:

| Ansicht | Zeigt |
|---|---|
| Beantragbar | Gruppen, die im Antrag zur Wahl stehen (Vorgabe) |
| Alle | alle gelesenen Gruppen |
| Nicht zur Auswahl | durch ein Muster unter „Nicht zur Auswahl“ ausgenommen |
| Wird mit beantragt | Begleitgruppen (Endung unter „Wird mit beantragt“) |
| Nie beantragbar | durch ein Muster unter „Nie beantragbar“ gesperrt |
| Ohne Eigentümer | niemand eingetragen oder ohne E-Mail-Adresse: Es entscheidet, wer Anträge verwaltet |
| Eigentümer ohne Konto | der Eigentümer hat kein Konto mit seiner E-Mail-Adresse |
| Ohne Ort | nur mit dem Schalter „Dateneigentümer“: Gruppen aus dem Active Directory, die zu keinem Ort gehören |

Das **Suchfeld** grenzt nach Gruppe (Name im Verzeichnis und Anzeigename), Beschreibung, Pfad oder Ort und nach
der Person ein, die entscheidet; mehrere Wörter müssen alle vorkommen. Sind Active Directory und Microsoft 365
eingeschaltet, lässt sich zusätzlich der Bereich wählen. Suche, Bereich und Ansicht gelten zusammen; die Zahlen an
den Ansichten zählen innerhalb von Suche und Bereich. Der Abgleich übernimmt nur, was er vollständig lesen konnte: Schlägt er fehl, bleibt alles, wie
es war. Gruppen, die es nicht mehr gibt, verschwinden, ebenso die eines ausgeschalteten Bereichs.

**Mit dem Schalter „Dateneigentümer“.** Gruppen aus Microsoft 365 gehören zu ihrem Ort aus dem Abgleich der
Dateneigentümer. Gruppen aus dem Active Directory ordnet man am Ort zu (Dateneigentümer › Eintrag bearbeiten ›
Berechtigungsgruppen): einzeln, oder über den **Namensanfang der Gruppen**. Mit Namensanfang gehören alle Gruppen
dazu, deren Name so beginnt, auch später angelegte. Die Liste der Dateneigentümer zeigt am Ort die Zahl seiner
Gruppen. So wird verglichen:

- **Ohne Trennzeichen, an einer Wortgrenze.** Es zählen nur Buchstaben und Ziffern, ohne Groß- und
  Kleinschreibung: `Einkauf-Archiv`, `Einkauf > Archiv`, `Einkauf\Archiv` und `EinkaufArchiv` sind derselbe Anfang.
  Er muss an einer Wortgrenze der Gruppe enden, also vor einem Zeichen, das weder Buchstabe noch Ziffer ist, oder
  vor einem Großbuchstaben nach einem kleinen: `Einkauf_Alt` passt auf `Einkauf_Alt_lesen` und `EinkaufAltLesen`,
  nicht auf `Einkauf_Altbau_lesen`. Welche Trennzeichen ein Haus verwendet, spielt keine Rolle.
- **Der längste Anfang gilt.** Hat ein Unterverzeichnis einen eigenen Eintrag, gehören seine Gruppen zu ihm; alle
  übrigen bleiben beim Verzeichnis darüber. Eine einzeln zugeordnete Gruppe geht allem vor.
- **Muster statt Anfang.** Steht im Feld ein `*` oder `?`, gilt der Eintrag als Muster für den ganzen Namen (wie
  in den Regeln): `*_Einkauf_*` oder `R-?-Einkauf*`. So lassen sich auch Gruppen zuordnen, deren Name nicht mit
  dem Ort beginnt. Passen Anfang und Muster, gilt, was mehr Buchstaben und Ziffern festlegt.
- **Name im Verzeichnis und Anzeigename.** Heißt die Gruppe im Verzeichnis `VK_lesen` und in der Anwendung
  `Verkauf_lesen`, gehört sie zum Ort mit dem Anfang `VK` ebenso wie zu `Verkauf`.

Bleibt der Namensanfang an einem von Hand eingetragenen **Verzeichnis** leer, gilt sein Name als Namensanfang und
sein Pfad, auch ab jedem Ordner darin: Das Verzeichnis „Einkauf > Archiv“ mit dem Pfad `Einkauf\Archiv` oder
`\\server\daten\Einkauf\Archiv` bekommt von selbst `Einkauf_Archiv_lesen`. Ein Anfang aus Name oder Pfad zählt
nur, wenn er auf genau ein Verzeichnis zeigt: Gibt es zwei Ordner „Archiv“, entscheidet der Name „Archiv“ allein
nichts. Heißen die Gruppen anders als das Verzeichnis, trägt man den Namensanfang ein; er ersetzt dann Name und
Pfad. Für SharePoint-Seiten, Teams und Gruppen aus Microsoft 365 gilt das nicht.

Im Antrag steht unter jeder Gruppe, wer entscheidet. „IT“ steht dort, wenn die Gruppe zu keinem Ort gehört, der Ort
keinen Eigentümer hat oder der 1. Dateneigentümer kein Konto mit seiner E-Mail-Adresse in der Anwendung hat. Welcher
Fall es ist, zeigt „Gruppen ansehen“ („kein Ort“, „niemand eingetragen“, „kein Konto“).

## Zielgruppen

Umfragen, Antragsformulare und die Rechte der Bereiche richten sich an eine Liste aus Einträgen: **Alle**, eine **Abteilung**,
ein **Standort**, eine **Gruppe** aus dem Verzeichnis (Name der Gruppe, wie ihn die Anmeldung über Microsoft 365
oder Active Directory liefert) oder einzelne **Benutzer**. Es zählen nur aktive Konten der Anwendung. Abteilung
und Standort ergeben sich wie oben über die E-Mail-Adresse; wer dort nicht gefunden wird, ist nur über „Alle“,
eine Gruppe oder als Benutzer erreichbar.

## Umfragen

Befragungen an Benutzer, Abteilungen, Standorte oder Gruppen, von der schnellen Abstimmung mit einer Frage bis zur
Mitarbeiterbefragung. Redakteure und Administratoren legen Umfragen an; ausfüllen kann jede Person, an die eine
gerichtet ist. Anträge mit Genehmigung haben ihren eigenen Reiter ([Anträge](#anträge)).

**Baukasten**: Titel, Einleitung und beliebig viele Fragen. Fragetypen: Auswahl (einfach oder mehrfach, auf
Wunsch mit „Sonstiges“ und Textfeld), Text, Bewertung 1–5, Ja / Nein, Datum und Abschnitt (Zwischenüberschrift).
Fragen lassen sich verschieben, duplizieren, löschen und als Pflichtfrage kennzeichnen.

**Frage erscheint nur, wenn …**: Ab der zweiten Frage steht an jeder Frage „Erscheint: immer / wenn“. Mit „wenn“
hängt sie an der Antwort auf eine Frage, die **davor** steht – möglich bei Auswahl (ist, ist nicht), Auswahl
mehrfach (enthält, enthält nicht), Ja / Nein, Bewertung (ab, unter, ist), Text (ist, ist nicht, enthält) und Datum
(ab dem, vor dem, ist am – mit einem festen Tag); im Antragsformular auch bei einer Frage „Person“ mit „Neue
Person möglich“ (ist eine neue Person, ist keine neue Person).
Beispiel: „Kennzeichen“ erscheint, wenn „Verkehrsmittel“ ist „Auto“. Das gilt auch für Abschnitte, und ebenso in
Antragsformularen.

- Beim Ausfüllen erscheint und verschwindet die Frage sofort. Eine Frage, die nicht erscheint, ist keine Pflicht,
  und sie hat keine Antwort – auch dann nicht, wenn vorher schon etwas eingetragen war.
- Hängt eine Frage allein an einer, die selbst nicht erscheint, erscheint sie auch nicht.
- Verglichen wird ohne Rücksicht auf Groß- und Kleinschreibung. „Sonstiges“ mit eigenem Text ist kein Wert der
  Auswahl.
- Im Baukasten hängt die Bedingung an ihrer Frage und wandert beim Verschieben mit. Steht die Frage nicht mehr
  davor (gelöscht, nach hinten verschoben) oder gibt es die genannte Option nicht mehr, bleibt das Feld leer, und
  das Formular lässt sich erst wieder speichern, wenn die Bedingung stimmt oder auf „immer“ steht.
- Die Vorschau zeigt alle Fragen und nennt an jeder ihre Bedingung („Erscheint nur, wenn …“).
- Mit „+ Bedingung“ bekommt eine Frage bis zu sechs Bedingungen. Ab der zweiten steht daneben die Verknüpfung:
  **alle Bedingungen** (und) oder **eine der Bedingungen** (oder). Beispiel: „Hotel“ erscheint, wenn
  „Dienstreise“ ist Ja *und* „Tage“ ab 2; „Hinweis“ erscheint, wenn „Womit“ ist „Auto“ *oder* „Womit“ ist
  „Flug“. Eine Bedingung auf eine Frage, die selbst nicht erscheint, trifft nicht zu – mit „eine der Bedingungen“
  kann die Frage über eine andere Bedingung trotzdem erscheinen. Wer die letzte Bedingung entfernt, stellt die
  Frage zurück auf „immer“.
- Mit „+ Gruppe“ steht an der Stelle einer Bedingung eine Gruppe aus bis zu sechs Bedingungen mit eigener
  Verknüpfung. So entsteht „A und (B oder C)“: oben „alle Bedingungen“, in der Gruppe „eine der Bedingungen“ –
  etwa „Hotel“ erscheint, wenn „Dienstreise“ ist Ja *und* („Tage“ ab 2 *oder* „Womit“ ist „Flug“). Die Vorschau
  setzt die Gruppe in Klammern. Eine Gruppe in einer Gruppe gibt es nicht.
- Nach einer Person oder einer Auswahl mit Zuständigen lässt sich nicht fragen.

Rechts stehen Empfänger,
Frist, Erinnerung, „Anonym auswerten“, „Ergebnis nach dem Antworten zeigen“ und „Als Nachricht auf der Startseite“
(nur mit dem Recht „Nachrichten erstellen“).

**Ablauf**: Eine Umfrage ist zuerst **Entwurf** und nur für die Person sichtbar, die sie bearbeitet. „Senden“
speichert, prüft (mindestens eine Frage, mindestens ein Empfänger, Frist nicht in der Vergangenheit) und
verschickt an jeden Empfänger eine Mitteilung; mit eingerichtetem E-Mail-Versand kommt sie auch per E-Mail. Ab
dann **läuft** sie, und Fragen, Empfänger, Anonymität und „Ergebnis zeigen“ stehen fest; Titel, Frist und
Erinnerung bleiben änderbar. Sie **endet** mit „Beenden“ oder am Tag nach der Frist. Die Erinnerung geht einmal,
die gewählte Zahl von Tagen vor der Frist, an alle, die noch nicht geantwortet haben; „Erinnerung senden“ tut
dasselbe sofort.

**Ausfüllen**: Unter Umfragen › „Für mich“ und auf der Startseite stehen die offenen Umfragen. Jede Person
antwortet einmal; eine abgesendete Antwort lässt sich nicht ändern.

**Auf der Startseite abstimmen**: Besteht eine Umfrage aus einer einzigen Auswahlfrage (einfach, mehrfach oder
Ja / Nein, ohne „Sonstiges“), zeigt das Feld „Umfrage“ der Startseite sie zum Abstimmen mit einem Klick.

**Ergebnis für Teilnehmende**: Mit „Ergebnis nach dem Antworten zeigen“ sieht, wer geantwortet hat, je
Auswahlfrage die Anteile und die Zahl der Antworten, nach dem Ende alle Empfänger: Auswahl als Balken, Ja / Nein
als Ring, Bewertung als fünf Säulen mit dem Durchschnitt. Texte, Datumsangaben, „Sonstiges“ und Namen zeigt das Ergebnis nie; bei anonymen Umfragen erscheint es
erst ab 5 Antworten. Ohne die Einstellung sieht nur, wem die Umfrage gehört, die Auswertung.

**Auswertung**: Unter „Antworten“ sehen die Person, der die Umfrage gehört, und Administratoren den Rücklauf
(„41 von 74“, als Ring), je Frage die Anzahl der Antworten und die Texte: Auswahl als Balken, Ja / Nein als Ring,
Bewertung als fünf Säulen mit dem Durchschnitt als gestrichelter Linie. Unter dem Rücklauf zeigt eine Linie, wie
er über die Tage gewachsen ist, bis zur Frist, wenn sie noch kommt; beim Überfahren und mit den Pfeiltasten nennt
sie je Tag den Stand und die neuen Antworten (höchstens die letzten 180 Tage). Bei anonymen Umfragen gibt es
diesen Verlauf nicht: Zusammen mit der Reihenfolge der Texte ließe der Tag auf die Person schließen. „Als Excel-Tabelle (CSV)“
lädt eine Zeile je Antwort herunter (Semikolon-getrennt, öffnet in Excel).

**Anonym**: An der Antwort steht kein Benutzer und nur der Tag, nicht die Uhrzeit. Wer geantwortet hat, wird
getrennt davon festgehalten (für Rücklauf und Erinnerung). Ergebnisse und Export gibt es erst ab 5 Antworten.
Solange die Umfrage läuft, kommen weitere Antworten in Fünferschritten dazu (5, 10, 15 …) – eine einzelne neue
Antwort ließe sich sonst der Person zuordnen, die gerade geantwortet hat; nach dem Schließen stehen alle da. Seite,
Export und Schnittstelle zeigen die Antworten in einer festen Reihenfolge, die nichts über den Eingang sagt.

**Vorlagen**: „Als Vorlage speichern“ legt eine Kopie mit allen Fragen unter „Vorlagen“ ab; „Verwenden“
beginnt daraus eine neue Umfrage. Vorlagen sehen alle Redakteure.

## Anträge

Anträge mit Genehmigung und Umsetzung (Urlaub, Beschaffung, Zugriff, Berechtigungen). Wer Umfragen anlegen darf,
legt unter Anträge › „+ Neues Antragsformular“ das Formular dazu an, im selben Baukasten wie eine Umfrage; ob etwas
Umfrage oder Antragsformular ist, steht mit dem Anlegen fest. Ein Antrag lässt sich mehrfach stellen (je Formular
höchstens 20 an einem Tag) und ist nie anonym. Die Ansicht „Anträge“ zeigt jeder Person „Antrag stellen“ (die
Antragsformulare, die an sie gerichtet sind), „Zu genehmigen“, „Umzusetzen“ und „Zu ergänzen“. Die Ansicht
**Meine Anträge** daneben führt, was eine Person gestellt hat und was für sie gestellt wurde: Antrag, für wen,
wann gestellt, bei wem er liegt und sein Stand. Die Marken darüber grenzen auf einen Stand ein, „Ältere Anträge“
blättert weiter (50 je Seite).
Wer Antragsformulare anlegt, findet sie unter „Antragsformulare“ und Vorlagen unter „Vorlagen“; wer Kataloge
pflegen darf (ein eigenes Recht, siehe „Kataloge“ weiter unten), findet sie unter „Kataloge“.

Nach dem Absenden geht der Antrag durch seinen Ablauf: Wer am ersten Schritt zuständig ist, bekommt eine
Mitteilung und findet ihn unter „Zu genehmigen“, „Umzusetzen“ oder „Zu ergänzen“. Die antragstellende Person sieht unter „Meine
Anträge“, wie es steht und bei wem der Antrag liegt, und bekommt das Ergebnis als Mitteilung. Solange der Antrag
offen ist, kann sie ihn zurückziehen – ebenso, wem das Antragsformular gehört, und wer umsetzt, wenn der Schritt es
erlaubt (siehe „Umsetzung“ unten). Ist der Antrag für eine andere Person gestellt und steht an der Frage „Sieht
den Antrag“, findet auch sie ihn unter „Meine Anträge“ (mit „gestellt von …“) und bekommt dieselben Mitteilungen
zum Ergebnis. Ohne diesen Schalter erfährt die Person von dem Antrag nichts.

### Ablauf

Den Ablauf legt das Antragsformular im Baukasten im Abschnitt „Ablauf“ fest, unter den Fragen über die ganze
Breite: bis zu acht Schritte in fester Reihenfolge, jeder als Zeile mit seinen Einstellungen. Ein neues
Antragsformular beginnt mit einem Schritt (Genehmigung durch die Führungskraft). Vier Arten von Schritten:

- **Genehmigung**: Wer zuständig ist, genehmigt oder lehnt ab, wahlweise mit Bemerkung. Genehmigt geht es an den
  nächsten Schritt, abgelehnt endet es dort. Mehrere Genehmigungen hintereinander sind möglich (etwa erst die
  Führungskraft, dann die Geschäftsführung). Statt zu entscheiden, lässt sich die antragstellende Person etwas
  fragen (siehe „Rückfrage beim Entscheiden“).
- **Umsetzung**: Wer zuständig ist, erledigt das Genehmigte und meldet es als umgesetzt, wahlweise mit Vermerk.
  Was sich nicht umsetzen lässt, streicht er mit Begründung. Mit **„Darf den Antrag zurückziehen“** am Schritt
  kann, wer dort zuständig ist, den ganzen Antrag zurückziehen, solange etwas davon bei ihm liegt (Vorgabe: aus) –
  etwa wenn sich ein Antrag erledigt hat. Wer ihn gestellt hat und bei wem sonst noch etwas lag, erfährt es.
- **Kenntnisnahme**: Wer dort eingetragen ist, bekommt eine Mitteilung und sieht den Antrag von da an. Der Antrag
  wartet nicht, er geht sofort an den nächsten Schritt. Am Anfang des Ablaufs erfährt jemand, dass ein Antrag
  gestellt wurde; nach einer Genehmigung, dass sie erteilt ist. Hat der Schritt eine eigene Bezeichnung, ist sie
  der Betreff der Mitteilung („Neues Konto anlegen: Berechtigung“), sonst heißt sie „Antrag zur Kenntnis“.
- **Rückfrage**: Der Antrag geht an die antragstellende Person zurück. Sie sieht den Text des Schritts („Was zu
  ergänzen ist“), trägt ihre Ergänzung ein und sendet sie; damit geht der Antrag an den nächsten Schritt. Die
  Ergänzung steht am Antrag bei den Antworten. Unter Anträge steht ein solcher Antrag bei „Zu ergänzen“. Gibt es
  das Konto der antragstellenden Person nicht mehr, wird der Schritt übersprungen.

Der Antrag heißt danach „umgesetzt“ (der Ablauf hat eine Umsetzung), „genehmigt“ (es kam durch, der Ablauf hat
keine Umsetzung), „abgelehnt“ oder „zurückgezogen“. Der „Verlauf“ am Antrag zeigt, wer wann was getan hat. Zum
Senden braucht der Ablauf mindestens eine Genehmigung oder eine Umsetzung.

**Zuständig** sind an einem Schritt beliebig viele Einträge (bis zu sechs), auch gemischt – etwa die Führungskraft
und dazu die Gruppe „Personal“. Der Antrag liegt bei allen, die die Einträge zusammen meinen. Jeder Eintrag ist
einer von diesen:

- **Führungskraft** (Vorgabe): die nächste vorgesetzte Person mit Genehmigungsrecht, unabhängig von der
  Gesellschaft. Das Genehmigungsrecht steht im Organigramm an der Person (Abteilung öffnen, in der Liste der
  Personen „darf genehmigen“; mit dem Recht „Organigramm bearbeiten“). Gesucht wird vom Nächsten zum Entferntesten:
  die Vorgesetzten laut Verzeichnis, dann die Leitungen der eigenen Abteilung und der Abteilungen darüber, dann die
  Geschäftsführung der Gesellschaft. Es zählt die erste Person mit Genehmigungsrecht und eigenem Konto.
- **Stelle im Organigramm**: wer die genannte Stelle (etwa „Geschäftsführung“) in der Gesellschaft der
  antragstellenden Person hat – ein Antrag aus der einen Gesellschaft geht nie an die Stelle einer anderen. Als
  Stelle zählen der Titel an der Leitung einer Gesellschaft (Organigramm › Gesellschaft › Leitung) und die Stelle
  an der Person; Groß- und Kleinschreibung spielt keine Rolle. Das Genehmigungsrecht der Führungskräfte braucht es
  hier nicht.
- **Bestimmte Person**: je Gesellschaft ein Konto, dazu eines für „Alle übrigen“ (Gesellschaften ohne Eintrag und
  Personen, die keiner Gesellschaft zugeordnet sind). Für mehrere Personen mehrere Einträge.
- **Gruppe**: die Mitglieder einer Gruppe der Anwendung (Benutzer und Rechte › Gruppen), etwa „IT“.
- **Dateneigentümer** bzw. **Zuständige aus der Auswahl** (Genehmigung und Kenntnisnahme): wer zu den gewählten
  Einträgen der Frage „Auswahl mit Zuständigen“ im selben Formular gehört. Jeder dort gewählte Eintrag ist eine
  Position des Antrags, und jede Position geht an ihre eigene Person. Die Wahl heißt nach dem, was die Frage
  anbietet: **„Dateneigentümer“** bei Gruppen aus dem Verzeichnis, **„Zuständige aus „Welche Software““** bei
  einer eigenen Liste (mit dem Namen der Frage). Unter der Wahl steht, zu welcher Frage sie gehört. Fehlt eine
  solche Frage, steht das am Eintrag, und das Formular lässt sich nicht senden. Woher die Dateneigentümer und die
  Zuständigen kommen, steht unter „Datengrundlage“ weiter unten.

**Zustimmung** (nur Genehmigung): „Eine Zustimmung genügt“ (Vorgabe) – wer zuerst entscheidet, entscheidet. Oder
„Alle müssen zustimmen“: Der Antrag bleibt am Schritt, bis alle zugestimmt haben, bei denen er liegt; am Antrag
steht, wer schon zugestimmt hat und wer fehlt. Eine einzige Ablehnung beendet ihn sofort.

**Schritt gilt** (Genehmigung, Umsetzung und Kenntnisnahme): *immer*, *wenn* oder *sonst*.

- **wenn**: Der Schritt gilt nur, wenn seine Bedingungen zutreffen. Eine Bedingung fragt nach der **Summe des
  Antrags** oder nach der Position: **Bezeichnung**, **Rubrik**, **Einzelpreis**, **Menge** oder einem **eigenen
  Feld** des Katalogs, aus dem das Formular fragt (siehe „Kataloge“) – oder nach der **Antwort** auf eine andere
  Frage des Formulars („Antwort: Dringend“; möglich bei Auswahl einfach und mehrfach, Ja / Nein, Bewertung und
  Text und Datum; bei einer Frage „Person“ mit „Neue Person möglich“: „ist eine neue Person“, „ist keine neue
  Person“) – oder nach der **antragstellenden Person**: ihrer Abteilung, ihrem Standort, ihren Gruppen („ist
  in“, „ist nicht in“), ihrer Funktion, ihren Vorgesetzten, ihrer Firma. Verglichen wird je nach Art: Beträge und
  Zahlen mit „ab“ und „unter“ („ab“ schließt den Wert ein), ein Datum mit „ab dem“, „vor dem“ und „ist am“ („ab
  dem“ schließt den Tag ein), Text mit „ist“, „ist nicht“ und „enthält“ (Groß- und Kleinschreibung zählt nicht),
  eine Auswahl mit „ist“ und „ist nicht“, eine Auswahl mit mehreren Antworten mit „enthält“ und „enthält nicht“,
  Ja / Nein mit „ist Ja“ und „ist Nein“.
  Bei mehreren Bedingungen: „alle Bedingungen“ oder „eine der Bedingungen“. Mit **„+ Gruppe“** steht an der
  Stelle einer Bedingung eine Gruppe aus bis zu sechs Bedingungen mit eigener Verknüpfung – so entsteht „A und (B
  oder C)“: oben „alle Bedingungen“, in der Gruppe „eine der Bedingungen“. Eine Gruppe in einer Gruppe gibt es
  nicht.
- **sonst**: Der Schritt gilt, wenn der Schritt davor für die Position nicht galt. Mehrere „sonst“ hintereinander
  bilden eine Kette: Es gilt der erste Schritt, dessen Bedingungen zutreffen – ein „sonst“ kann eigene tragen
  („sonst, wenn“), das letzte ohne Bedingung fängt den Rest. „Sonst“ braucht davor einen Schritt mit Bedingung.

Beispiele: die Geschäftsleitung genehmigt *wenn* Summe des Antrags ab 1.000 €; die IT setzt um *wenn* „Art“ ist
„Gerät“, *sonst* der Einkauf; eine Kenntnisnahme an die Ausgabe *wenn* „Leihgabe“ ist Ja; eine zweite Genehmigung
*wenn* „Antwort: Dringend“ ist Ja; die Geschäftsleitung *wenn* „Antwort: Dringend“ ist Ja *und* (Summe des Antrags
ab 500 € *oder* Abteilung ist „Vertrieb“); die Personalabteilung *wenn* „Antwort: Beginn“ vor dem 01.02.2027.

- Geprüft wird je Position, in dem Augenblick, in dem sie an den Schritt kommt. Gilt er für sie nicht, geht sie an
  ihm vorbei zum nächsten; im Verlauf steht „entfällt“ mit dem Schritt und den Positionen. Was schon am Schritt
  liegt, bleibt dort.
- Für die Summe zählt, wie sie dann am Antrag steht: Menge × Preis aller Positionen, ohne Abgelehntes und
  Gestrichenes. Lehnt die Führungskraft in derselben Entscheidung das Notebook ab und genehmigt die Maus, zählt
  für die Maus nur noch die Maus. Fragt ein Formular aus Katalogen mit verschiedenen Währungen, zählt die größte
  Summe.
- Für die eigenen Felder zählt, was beim Absenden am Eintrag stand. Was an einer Position nicht steht (ein leeres
  Feld, eine Position, die nicht aus dem Katalog kommt), ist leer: „ist nicht“ und „ist Nein“ treffen zu, alles
  andere nicht.
- Eine Bedingung mit Summe oder Einzelpreis braucht im Formular einen Katalog mit Preisen, eine mit einem eigenen
  Feld den Katalog, der es hat – sonst lässt sich das Formular nicht senden. Wird das Feld später am Katalog
  gelöscht oder werden die Preise ausgeschaltet, trifft die Bedingung nicht mehr zu.
- Gilt für einen Antrag kein Schritt, ist er mit dem Absenden genehmigt. Eine Position, für die keine Umsetzung
  galt, endet als genehmigt, nicht als umgesetzt.
- Eine Antwort gilt für jede Position des Antrags gleich. Eine nicht beantwortete Frage ist leer; „Sonstiges“
  mit eigenem Text ist kein Wert der Auswahl. Die Bedingung hängt an ihrer Frage: Wird die Frage im Entwurf
  verschoben oder umbenannt, bleibt sie; wird sie gelöscht, steht an der Bedingung „Frage fehlt im Formular“, und
  das Formular lässt sich so nicht senden.
- Abteilung und Standort der antragstellenden Person kommen aus dem Organigramm, sonst aus der Telefonliste
  (zugeordnet über die E-Mail-Adresse des Kontos, wie bei den Zielgruppen); als Gruppe zählen die Gruppen der
  Anwendung und die aus Microsoft 365 oder Active Directory. Ist die Abteilung oder der Standort nicht bekannt,
  ist die Angabe leer („ist nicht“ trifft zu). Es zählt der Stand in dem Augenblick, in dem der Antrag an den
  Schritt kommt.
- **Funktion** ist die Stelle der Person im Organigramm (an der Person eingetragen oder aus dem Verzeichnis),
  **Firma** ihre Gesellschaft (wie sie sich ergibt, steht weiter unten; ohne Gesellschaft der Firmenname aus dem
  Verzeichnis). **Vorgesetzte** sind alle Vorgesetzten der Person, von der nächsten bis zur Geschäftsführung, in
  derselben Reihenfolge wie bei „Führungskraft“ – „Vorgesetzte enthält Erika Muster“ trifft also auf alle zu, die
  irgendwo unter ihr stehen. Steht die Person nicht im Organigramm, kommen Funktion und Firma aus der
  Telefonliste, Vorgesetzte kennt die Anwendung dann nicht. Der Baukasten schlägt die bekannten Werte vor.
- Ein **Datum** vergleicht nach Tagen, mit einem festen Tag. Einen Abstand zu heute („in weniger als 14 Tagen“)
  gibt es nicht.
- Eine Rückfrage gilt immer.

**Einstellungen je Schritt** (nicht an einer Kenntnisnahme):

- **Bezeichnung**: wie der Schritt am Antrag und im Verlauf heißt; leer heißt er wie seine Art.
- **Hinweis für Zuständige**: ein Text, den am Antrag sieht, wer an diesem Schritt handelt (etwa „Bitte das Budget
  prüfen“). An einer Rückfrage ist es der Text, der sagt, was zu ergänzen ist.
- **Knöpfe**: eigene Beschriftungen statt „Genehmigen“ und „Ablehnen“, „Als umgesetzt melden“ oder „Ergänzung
  senden“ (etwa „Freigeben“ und „Zurückweisen“).
- **Erinnerung**: Liegt etwas so viele Tage unbewegt an diesem Schritt (1, 2, 3, 7 oder 14), bekommt eine
  Mitteilung, bei wem es liegt – danach im selben Abstand wieder. Vorgabe: keine.
- **Frist**: so viele Tage nach der Ankunft am Schritt (1, 2, 3, 5, 7, 14 oder 30). Am Antrag steht die Frist mit
  ihrem Datum. Ist sie überschritten, steht dort „überfällig seit“, unter Anträge „Frist überschritten“, und
  einmal bekommen eine Mitteilung, bei wem der Antrag liegt und wem das Antragsformular gehört. Der Antrag bleibt
  am Schritt.
- **Nach der Frist** (nur Genehmigung mit Frist): „nur melden“ (Vorgabe), „genehmigen“ oder „ablehnen“. Mit einer
  der beiden entscheidet die Anwendung am Tag nach der Frist von selbst: Genehmigt geht es an den
  nächsten Schritt, abgelehnt endet es. Am Antrag steht die Frist mit „danach von selbst genehmigt“ bzw.
  „abgelehnt“, an der Entscheidung „automatisch“ und „Frist abgelaufen“; bei wem der Antrag lag, bekommt eine
  Mitteilung, die antragstellende Person das Ergebnis wie sonst. Das gilt auch, wenn bei „Alle müssen zustimmen“
  erst ein Teil zugestimmt hat. Solange eine Rückfrage offen ist, wartet die Frist. Die Hintergrundschleife prüft
  es im Takt der Mitteilungen (`NOTIFY_INTERVAL_MINUTES`) – auch, wenn Mitteilungen abgeschaltet sind.
- **Ablehnen nur mit Bemerkung** (nur Genehmigung): Eine Ablehnung ohne Bemerkung nimmt die Anwendung nicht an.
- **Zustände je Position** (nur Umsetzung): eigene Zwischenstände in der Reihenfolge, in der eine Position sie
  durchläuft – etwa „bestellt“, „geliefert“, „geprüft“ (bis zu 8). Mit dem Haken „Mitteilung“ lässt sich, was so
  steht, der antragstellenden Person mitteilen; daneben steht der Betreff dieser Mitteilung, frei benannt (etwa
  „Zur Abholung bereit“ oder „Zugang eingerichtet“; leer heißt sie wie der Zustand). Siehe „Zustände und
  Mitteilung“.
- **Ergebnis geht auch an**: Wer hier steht (Gruppe, bestimmte Person, Stelle, Führungskraft), bekommt eine
  Mitteilung, sobald der Schritt erledigt ist (genehmigt, abgelehnt, umgesetzt, ergänzt), und sieht den Antrag.
  Die antragstellende Person erfährt das Ergebnis des Antrags ohnehin.

**Zustände und Mitteilung**: Hat eine Umsetzung Zustände, steht in ihrer Karte am Antrag jede Position in einer
eigenen Zeile – mit einem Auswahlfeld für ihren Zustand und einem Haken. Wer umsetzt, wählt je Position und drückt:

- **Zustände speichern**: gibt jeder Position den Zustand, der in ihrer Zeile gewählt ist – in beliebiger
  Reihenfolge, auch zurück (etwa von „geprüft“ auf „geliefert“), mit „–“ wieder keinen. Der Zustand steht mit Name
  und Zeit an der Position und im Verlauf (ein Eintrag je Zustand, mit den Positionen, die ihn bekommen haben);
  die antragstellende Person sieht ihn in ihrem Antrag. Eine Mitteilung entsteht dabei nicht. Auch die beiden
  anderen Knöpfe der Karte speichern, was gewählt ist.
- **Mitteilung senden**: schickt der antragstellenden Person (und der Person, für die der Antrag gestellt ist,
  wenn sie ihn sieht) eine Mitteilung mit den Positionen, die in einem
  Zustand mit Mitteilung stehen und noch nicht gemeldet sind. Sie heißt, wie der Zustand es vorgibt („Zur Abholung
  bereit: Arbeitsmittel bestellen“); stehen Positionen in Zuständen mit verschiedenem Betreff, geht je Betreff
  eine hinaus. Der Vermerk steht dabei (etwa wo und wann abzuholen ist). Die Zahl am Knopf sagt, wie viele
  Positionen es sind, und folgt der Wahl in der Karte. Ein zweiter Druck meldet nur, was seither dazugekommen ist;
  bekommt eine Position einen neuen Zustand, gilt sie wieder als nicht gemeldet. Von selbst geht diese Mitteilung
  nie hinaus, und nicht, solange Mitteilungen abgeschaltet sind.
- **Als umgesetzt melden** (oder wie der Knopf am Schritt heißt, etwa „Als ausgegeben melden“): meldet die
  Positionen mit Haken; der Rest bleibt am Schritt, die antragstellende Person erfährt den Zwischenstand. Mit
  Zuständen ist nichts vorgewählt, ohne Zustände alles – dort bleibt es bei einem Klick für alles.

Die Zustände lassen sich auch am gesendeten Formular ändern. Eine Position behält den Namen, den ihr Zustand beim
Setzen hatte; mitteilen lässt sie sich nur, solange es diesen Zustand am Schritt mit Haken gibt. Den Text der
E-Mail ändert die Vorlage „Antrag: Mitteilung zum Zustand“.

**Rückfrage beim Entscheiden**: Wer an einer Genehmigung entscheidet, kann stattdessen die antragstellende Person
etwas fragen – am Antrag mit „Rückfrage stellen“ (die Bemerkung ist die Frage), bei mehreren Positionen je Position
mit der Wahl „Rückfrage“. Einen eigenen Schritt braucht es dafür nicht. Die Position bleibt an ihrem Schritt und
liegt solange bei der antragstellenden Person: Sie bekommt eine Mitteilung, findet den Antrag unter „Zu ergänzen“
(unter „Meine Anträge“ steht „Rückfrage an Sie“), liest die Frage am Antrag und antwortet mit „Ergänzung senden“.
Danach liegt die Position wieder bei den Zuständigen; wer gefragt hat und bei wem sie liegt, bekommt eine
Mitteilung; die Frage steht im Verlauf, die Antwort als „Ergänzung“ bei den Antworten. Die Frist des Schritts ruht, solange die
Rückfrage offen ist, und beginnt mit der Antwort neu; die Erinnerung geht in dieser Zeit an die antragstellende
Person. Entscheiden lässt sich auch ohne Antwort – die Rückfrage ist damit erledigt. Zum eigenen Antrag fragt
niemand sich selbst.

Zu welcher Gesellschaft jemand gehört, ergibt sich aus dem Organigramm: aus der Abteilung der Person (oder einer
darüber), sonst aus der Gesellschaft, die sie leitet, sonst aus dem Firmennamen im Verzeichnis, sonst aus der
Domain der E-Mail-Adresse (Organigramm › Gesellschaft › Domains). Person im Organigramm und Konto gehören über die
E-Mail-Adresse zusammen.

- **Findet sich niemand** (keine Führungskraft mit Genehmigungsrecht, Stelle in der Gesellschaft nicht besetzt,
  Gruppe leer, Eintrag ohne Zuständigen), handelt, wem das Antragsformular gehört, oder ein Administrator.
- **Liegt eine Genehmigung bei jemandem**, entscheidet nur diese Person – auch ein Administrator nicht an ihrer
  Stelle. Zum Erproben eines Ablaufs gibt es den Testzustand der Dateneigentümer (siehe
  „Dateneigentümer“, „Testzustand“). Administratoren und wem das Antragsformular gehört, können den Antrag lesen und zurückziehen. Eine
  Umsetzung oder Rückfrage, die bei jemandem liegt, kann daneben auch ein Administrator erledigen.
- **Den eigenen Antrag** genehmigt niemand selbst – mit einer Ausnahme: Wem ein Eintrag gehört, der entscheidet
  darüber auch dann, wenn er ihn selbst beantragt. Umsetzen darf, wer zuständig ist, auch den eigenen.
- **Nach dem Senden** stehen Zahl und Art der Schritte fest wie die Fragen. Wer zuständig ist und die
  Einstellungen der Schritte lassen sich weiter ändern; das gilt für alles, was danach an den Schritt kommt.
- **Wer den Antrag sieht**: wer ihn gestellt hat, für wen er gestellt ist (an einer Frage „Person“ mit „Sieht
  den Antrag“), wem das Antragsformular gehört, bei wem er liegt oder lag,
  wer daran gehandelt hat, wer an einer Kenntnisnahme oder unter „Ergebnis geht auch an“ steht, wer am Formular
  unter „Einsicht in alle Anträge“ steht (siehe „Auswertung, Einsicht und Aufbewahrung“), und Administratoren.
- **Mitteilungen**: „Antrag zu genehmigen“ (auch: umzusetzen, zu ergänzen, Erinnerung, Frist überschritten),
  „Antrag entschieden“ (das Ergebnis an die antragstellende Person und an die Person, für die er gestellt ist,
  wenn sie ihn sieht), „Antrag zur Kenntnis“ (Kenntnisnahme und
  „Ergebnis geht auch an“) und „Antrag: Mitteilung zum Zustand“ (nur auf Knopfdruck, siehe „Zustände und
  Mitteilung“). Die E-Mail zu jeder dieser Arten lässt sich unter Verwaltung › Anbindungen › Mitteilungen ›
  E-Mail-Vorlagen anpassen. Ist der Antrag für jemand anderen gestellt, steht in der Mitteilung an die Zuständigen
  „Von … Für …“, bei einer neuen Person mit dem Zusatz „(neue Person)“.

### Person und Auswahl mit Zuständigen

Zwei Fragearten gibt es nur in Antragsformularen. Mit ihnen lässt sich auch ein Berechtigungsantrag selbst bauen
(siehe unten).

- **Person**: Der Antrag gilt für eine Person, als Vorgabe für die antragstellende. Zur Wahl stehen die
  Benutzerkonten der Anwendung oder die Personen aus dem Active Directory bzw. aus Microsoft 365. Mit „Neue
  Person möglich“ lässt sich auch jemand nennen, den es noch nicht gibt (Vorname und Nachname). Am Antrag stehen
  Name, Abteilung und Adresse, wie sie beim Absenden galten.
  - **Sieht den Antrag** (Vorgabe: aus): Die gewählte Person liest den Antrag, findet ihn unter „Meine Anträge“
    und bekommt die Mitteilungen zum Ergebnis, zu einem Zustand und zum Zurückziehen. Entscheiden, ändern oder
    zurückziehen kann sie nichts. Bei Personen aus dem Verzeichnis gilt das für das Konto der Anwendung mit
    derselben Adresse oder demselben Anmeldenamen; eine neue Person hat noch keines.
  - **Active Directory oder Microsoft 365**: Stehen beide Verzeichnisse zur Verfügung, lässt sich die Wahl dem
    Antrag überlassen. Wer ihn stellt, wählt dann erst das Verzeichnis und danach die Person daraus.
  - **Active Directory und Microsoft 365**: Ein Antrag gilt für beide Verzeichnisse. Jede Person steht einmal zur
    Wahl; ihre Konten in beiden Verzeichnissen ordnet die Anwendung einander zu – über die Kennung, mit der die
    Synchronisierung das Konto aus dem Active Directory nach Microsoft 365 abgleicht, sonst über dieselbe
    E-Mail-Adresse oder denselben Anmeldenamen. Die Kennung liest der Abgleich der Berechtigungsgruppen; bis zum
    ersten Abgleich nach dem Update gilt nur die Adresse. Eine neue Person bekommt ihr Konto im Active Directory
    zugeordnet.
  - **Neue Person als Bedingung**: Fragen, die nur für eine neue Person gelten (Eintrittsdatum, Funktion,
    Ausstattung), erscheinen mit „Erscheint: wenn … ist eine neue Person“. Ebenso lässt sich ein Schritt daran
    binden – etwa eine Kenntnisnahme an die IT mit der Bezeichnung „Neues Konto anlegen“.
- **Auswahl mit Zuständigen**: eine Mehrfachauswahl, in der jeder gewählte Eintrag eine eigene Position des
  Antrags wird. Jede Position geht für sich durch den Ablauf: Die eine ist schon genehmigt und wird umgesetzt,
  während die andere noch wartet; die eine wird abgelehnt, die andere nicht. Als Einträge dienen
  - eine **eigene Liste** (bis 200 Einträge, etwa Programme, Geräte, Schlüssel), je Eintrag mit einem Konto, das
    darüber entscheidet, oder
  - ein **Katalog**: Einträge mit Rubrik, Beschreibung und Zuständigen, die an einer Stelle gepflegt und in
    mehreren Antragsformularen verwendet werden (siehe „Kataloge“), oder
  - die **Gruppen aus dem Active Directory oder aus Microsoft 365**: der Bestand der Berechtigungsgruppen mit
    seinen Regeln (Bereiche, Anzeigename, nie beantragbar, Begleitgruppen) und den Dateneigentümern als
    Zuständigen. Zur Wahl steht, was die gewählte Person noch nicht hat; die Liste lädt neu, sobald die Person
    wechselt. Mit „Wie eine andere Person“ lassen sich stattdessen die Gruppen einer zweiten Person übernehmen.
    Ein Antrag fasst höchstens 200 Gruppen. Mit **„Gruppen: Active Directory oder Microsoft 365“** folgt die
    Auswahl dem Verzeichnis, das im Antrag an der Frage „Person“ davor gewählt ist; ein Antrag gilt für eines der
    beiden.

  Die Auswahl aus dem Verzeichnis gehört zur Frage „Person“ desselben Verzeichnisses im Formular; ohne sie gilt
  sie für die antragstellende Person. Damit ein Eintrag „Dateneigentümer“ oder „Zuständige aus …“ am Schritt etwas
  zu tun bekommt, braucht das Formular eine solche Auswahl.

**Datengrundlage:** Was sich wählen lässt und wer darüber entscheidet, steht an der Frage „Auswahl mit
Zuständigen“ unter „Einträge“:

| Einträge | Was zur Wahl steht | Wer entscheidet |
|---|---|---|
| Eigene Liste | was im Baukasten an der Frage eingetragen ist | das Konto, das dort neben dem Eintrag gewählt ist |
| Katalog: … | die eingeschalteten Einträge des Katalogs, nach Rubriken | das Konto am Eintrag, sonst das des Katalogs („Zuständig ohne Angabe am Eintrag“) |
| Gruppen: Active Directory | die abgeglichenen Gruppen der gewählten Organisationseinheiten | laut „Wer entscheidet“ unter Anbindungen › Berechtigungsgruppen: **Verzeichnis** – „Verwaltet von“ der Gruppe; **Dateneigentümer** – der erste Dateneigentümer des Ortes, zu dem die Gruppe über ihren Namen gehört |
| Gruppen: Microsoft 365 | Teams und Microsoft-365-Gruppen | **Verzeichnis** – der erste Besitzer der Gruppe; **Dateneigentümer** – der erste Dateneigentümer am Ort der Gruppe aus dem Abgleich |
| Gruppen: Active Directory oder Microsoft 365 | die Gruppen des Verzeichnisses, das im Antrag an der Frage „Person“ gewählt ist | wie beim gewählten Verzeichnis |
| Gruppen: Active Directory und Microsoft 365 | die Gruppen beider Verzeichnisse, unter je einer Überschrift – je Verzeichnis, was das Konto der Person dort noch nicht hat. Hat sie in einem kein Konto, steht von dort nichts zur Wahl, und die Liste sagt es. „Wie eine andere Person“ übernimmt deren Gruppen aus beiden | je Gruppe wie bei ihrem Verzeichnis |

Ein von Hand eingetragener Ort der Dateneigentümer (ein Verzeichnis auf einem Dateiserver) steht nicht selbst zur
Wahl: Beantragt werden Gruppen. Sein Dateneigentümer entscheidet über die Gruppen aus dem Active Directory, deren
Name zum Ort gehört („Namensanfang der Gruppen“ am Ort oder einzeln zugeordnet), wenn „Wer entscheidet“ auf
„Dateneigentümer“ steht.

Für Gruppen aus dem Active Directory nennt die Umsetzung die Befehle zum Kopieren (`Add-ADGroupMember`); für
Gruppen aus Microsoft 365 gibt es keinen Befehl. Die Anwendung selbst schreibt nicht ins Verzeichnis. Für eine neue Person ordnet, wer
umsetzt, erst das angelegte Konto zu („Konto zuordnen“, davor bei Bedarf „Verzeichnis neu lesen“); vorher lässt
sich nichts als umgesetzt melden. Zuordnen lässt es sich, sobald der Antrag gestellt ist – auch während die
Genehmigung noch läuft –, von allen, die an einer Umsetzung des Formulars zuständig sind, und von Administratoren.

Die Gruppen kommen aus dem Abgleich der Berechtigungsgruppen: Unter Anbindungen › Berechtigungsgruppen müssen der
Bereich (Active Directory, Microsoft 365) eingeschaltet und die Gruppen abgeglichen sein. Das Modul
„Berechtigungsanträge“ braucht es dafür nicht. Unter Anträge › Kataloge stehen die eingeschalteten Verzeichnisse
neben den eigenen Katalogen, mit der Zahl der Gruppen zur Wahl, dem letzten Abgleich und den Antragsformularen, die
sie verwenden; Administratoren kommen von dort und im Baukasten über „Gruppen ansehen“ zur Liste der Gruppen und
über „Gruppen aus dem Verzeichnis einrichten“ zu den Einstellungen. Ist der Bereich aus, steht an der Frage „Dieses
Verzeichnis ist nicht eingerichtet“, und der Antrag geht nicht ab.

### Kataloge

Ein Katalog ist eine Liste von Einträgen mit ihren Zuständigen, die einmal gepflegt und in beliebig vielen
Antragsformularen verwendet wird: Geräte und Programme der IT, Schlüssel, Büromaterial, die Artikel eines internen
Shops. Kataloge stehen unter Anträge › „Kataloge“; anlegen und ändern darf sie, wer das Recht **„Kataloge pflegen“**
hat (Benutzer und Rechte › Rechte, im Modul Anträge; jeder von ihnen jeden Katalog). Es ist ein eigenes Recht neben
„Antragsformulare erstellen“: So pflegt etwa der Einkauf den Katalog, ohne Formulare zu bauen, und wer Formulare
baut, wählt die Kataloge dort aus, ohne sie zu ändern. In der Vorgabe haben es die Redakteure; bei einem Update
bekommt es, wer bisher Antragsformulare erstellen durfte.

- **Katalog**: Name, Beschreibung und „Zuständig ohne Angabe am Eintrag“ – das Konto, das über alle Einträge
  entscheidet, an denen niemand steht.
- **Eintrag**: Bezeichnung, Rubrik (optional; gliedert die Auswahl im Antrag), Beschreibung (optional; steht im
  Antrag unter der Bezeichnung), „Zuständig“ (ein Konto) und der Schalter „Zur Wahl“. Ein ausgeschalteter Eintrag
  bleibt im Katalog, lässt sich aber nicht mehr beantragen. Die Reihenfolge der Einträge ist die im Antrag; eine
  Rubrik steht dort, wo ihr erster Eintrag steht. Ein Katalog fasst 500 Einträge.
- **+ Mehrere einfügen**: je Zeile ein Eintrag, etwa aus einer Tabelle kopiert; die Rubrik gilt für alle.
- **Im Antragsformular**: unter „+ Frage“ der Knopf „Auswahl aus Katalog“ – er legt eine Frage der Art „Auswahl
  mit Zuständigen“ an, im Feld „Datengrundlage“ unter der Frage steht der Katalog zur Wahl („Katalog:
  IT-Ausstattung“). Am Schritt des Ablaufs heißt die Wahl dann „Zuständige aus
  „<Frage>““. Am gesendeten Formular steht die Datengrundlage jeder Frage unter „Fragen des Formulars“, mit dem
  Verweis „Katalog öffnen“.
- **Im Antrag**: die Einträge nach Rubriken zum Ankreuzen, ab 13 Einträgen mit Suchfeld. Jeder gewählte Eintrag ist
  eine Position und geht an sein Konto. Steht weder am Eintrag noch am Katalog ein Konto (oder ist es nicht mehr
  aktiv), entscheidet, wem das Antragsformular gehört.
- **Änderungen am Katalog gelten sofort** in jedem Antragsformular, das ihn verwendet – auch in einem gesendeten,
  dessen Fragen sonst feststehen. Ein gestellter Antrag behält, was beim Absenden galt (Bezeichnung, Rubrik,
  Zuständige, Menge und Preis).
- **Löschen**: Ein Katalog, den ein Antragsformular verwendet, lässt sich nicht löschen; die Seite des Katalogs
  nennt die Formulare unter „Verwendet in“.

#### Felder der Einträge

Welche Angaben die Einträge eines Katalogs haben, legt der Katalog selbst fest: „+ Feld“ unter „Felder der
Einträge“, bis zu 15 je Katalog. Ein neuer Katalog hat keine Felder – nur Bezeichnung, Rubrik, Beschreibung und
Zuständig. Jedes Feld hat einen Namen und eine Art:

- **Text**, **Zahl** (getippt wie gewohnt: `12`, `12,5`, `1.234,5`), **Datum**, **Auswahl** (feste Werte, mit
  Komma getrennt) oder **Ja / Nein**.
- **Preis**, **Menge** und **Bild** – die Angaben für einen internen Shop (siehe unten). Jede dieser Arten gibt
  es je Katalog einmal; ist sie vergeben, steht sie an den anderen Feldern nicht mehr zur Wahl.
- **Im Antrag zeigen** (bei Text, Zahl, Datum, Auswahl, Ja / Nein): Der Wert steht im Antrag am Eintrag und an der
  Position („Art: Gerät · Laufzeit in Monaten: 12“). Ausgeschaltet steht das Feld nur im Katalog – für
  Bedingungen im Ablauf, etwa eine interne Einstufung. Preis, Menge und Bild stehen immer im Antrag.

Wird ein Feld gelöscht, sind seine Werte gelöscht – auch Preise, Höchstmengen und Bilder; wird die Art geändert,
sind die Werte des Felds geleert. Die Position eines gestellten Antrags behält, was beim Absenden am Eintrag
stand.

#### Preis, Menge und Bild

- **Preis**: ein Betrag je Eintrag (leer: ohne Preis). Am Feld steht die **Währung** des Katalogs (Vorgabe €).
  Getippt wird der Betrag wie gewohnt: `12`, `12,5`, `1.234,50`. Ob er netto oder brutto gemeint ist, sagt die
  Beschreibung des Katalogs oder des Eintrags; gerechnet wird nur Menge × Preis.
- **Menge**: Im Antrag steht an jedem gewählten Eintrag ein Feld für die Menge. Der Wert am Eintrag ist die
  Höchstmenge (leer: bis 999; 1: den Eintrag gibt es nur einmal, ohne Feld).
- **Bild**: ein Bild je Eintrag (PNG, JPEG, GIF, WebP). Die Seite verkleinert es vor dem Hochladen auf höchstens
  640 Pixel Kante; zum Eintrag gehört es mit dem Speichern. Bilder sieht jedes angemeldete Konto.

Der Name des Felds steht im Katalog über der Angabe („Monatspreis“ statt „Preis“).

Im Antrag stehen Bild und Preis am Eintrag, unter der Auswahl die **Summe** des Gewählten. Am gestellten Antrag
trägt jede Position Menge, Einzelpreis und Betrag, darunter die Summe – ohne das, was abgelehnt oder gestrichen
ist. Die Position behält Menge und Preis vom Absenden, auch wenn der Katalog sich danach ändert.

Eine Freigabe nach Betrag stellt der Ablauf des Antragsformulars ein: „Schritt gilt: wenn“ mit der Bedingung
„Summe des Antrags ab …“ (siehe „Ablauf“).

Mit Feldern der Arten Text, Zahl, Datum, Auswahl oder Ja / Nein steht jeder Eintrag als Karte; die Werte sind
weitere Felder darin. Auf diese Felder baut der Ablauf Bedingungen: „Schritt gilt: wenn / sonst“ (siehe „Ablauf“) –
bei einem Datum etwa „Verfügbar bis“ vor dem 01.03.2027.

Was ein Katalog nicht hat: Bestände, Kostenstellen und Budgets, Steuersätze, Staffelpreise und Varianten eines
Eintrags (Größe, Farbe) – dafür je Variante ein Eintrag.

### Auswertung, Einsicht und Aufbewahrung

Alle drei stellt jedes Antragsformular für sich ein, in der Karte „Gestellte Anträge“ unter dem Ablauf – auch nach
dem Senden. In der Vorgabe ist die Auswertung aus, Einsicht hat niemand weiter, gelöscht wird nie.

**Alle Anträge.** Die Liste aller Anträge eines Formulars – wer ihn gestellt hat, für wen, wann, bei wem er liegt,
sein Stand, neueste zuerst, nach Stand eingrenzbar – steht hinter „Alle Anträge“ in der Liste der Antragsformulare
und hinter „Alle Anträge“ oben am Formular (dort stehen auch Vorschau, Antworten und Auswertung). Jede Zeile
öffnet den Antrag.

- **Umzusetzen** zeigt die offenen Anträge, in denen Genehmigtes auf die Umsetzung wartet.
- Die **Suche** findet nach der antragstellenden Person, nach der Person, für die er gestellt ist, und nach den
  Positionen (Bezeichnung, Name im Verzeichnis, zuständige Person). Sie gilt zusammen mit der gewählten Ansicht.
- Die Spalte **Für** erscheint, sobald das Formular nach einer Person fragt; eine neue Person trägt die Marke
  „neu“, solange ihr das Konto fehlt „Konto fehlt“.
- **CSV** lädt, was die Liste gerade zeigt (Ansicht und Suche), mit einer Zeile je Position: Antrag, Datum, von
  wem und für wen, Stand, Position mit Menge und Preis, zuständig, Schritt, Zustand, wer wann entschieden und
  umgesetzt oder gestrichen hat, Bemerkung und Vermerk, dahinter die Antworten auf die übrigen Fragen. Höchstens
  50.000 Zeilen.

**Protokoll der Verwaltung.** Mit „Im Protokoll der Verwaltung festhalten“ (Vorgabe: aus) schreibt das Formular
seine Anträge ins Protokoll unter Verwaltung › Protokoll: gestellt (für wen, welche Positionen), entschieden
(genehmigt, abgelehnt, Bemerkung), Konto zugeordnet, umgesetzt, Position gestrichen, zurückgezogen – jeweils mit
der handelnden Person, dem Formular und der Nummer des Antrags. Antworten auf Freitextfragen stehen dort nicht.
Der Schalter gilt ab dem Umstellen; eine Vorlage nimmt ihn mit. Das Protokoll hat seine eigene Aufbewahrung und
bleibt, wenn alte Anträge nach der Löschfrist verschwinden.

**Einsicht in alle Anträge.** Wer hier steht, liest alle Anträge dieses Formulars und seine Auswertung, ohne dass
das Formular ihm gehört: eine Gruppe, eine Abteilung, ein Standort oder einzelne Benutzer (gewählt wie bei „Senden
an“, bis zu 20 Einträge). So sieht etwa die IT jeden Zugriffsantrag oder die Personalabteilung jeden Urlaubsantrag.
Unter Anträge steht das Formular dann im Abschnitt „Einsicht“ mit der Zahl der gestellten und der offenen Anträge.
Einsicht heißt lesen: Entscheiden und umsetzen kann nur, wer am Schritt zuständig ist; das Formular ändern, die
Zusammenfassung der Antworten und ihr Export bleiben bei dem, dem es gehört. Wird ein Eintrag entfernt, endet die
Einsicht sofort. Eine Vorlage nimmt die Einsicht nicht mit.

**Auswertung mit Jahresbericht.** Eingeschaltet steht am Formular und in der Liste der Antragsformulare der Knopf
„Auswertung“. Die Seite zeigt ein Kalenderjahr: Zahl der Anträge, Dauer bis zur Entscheidung und bis zur Umsetzung
(Median ab dem Antrag), Anträge je Monat, Anteil der Genehmigungen, Stand der Anträge und die Anträge nach
Abteilung; dazu eine Tabelle je Monat. **Drucken / PDF** macht daraus den Jahresbericht. Sehen kann sie, wem das
Formular gehört, wer dort Einsicht hat, und jeder Administrator. Zur Lesart:

- Ein Antrag zählt in dem Jahr und Monat, in dem er gestellt wurde, mit seinem Stand von heute.
- Hat das Formular eine Auswahl (Katalog, Gruppen), zählt die Seite auch die Positionen und nennt die häufigsten
  Einträge – nach Menge. Mit Preisen steht die Summe dabei, ohne Abgelehntes, Gestrichenes und Zurückgezogenes.
- Die Abteilung ist die der antragstellenden Person, wie sie heute eingetragen ist.
- Gelöschte Anträge fehlen. Wer Jahresberichte länger braucht, als das Formular Anträge aufbewahrt, druckt sie
  rechtzeitig; die Seite nennt die Frist.

**Abgeschlossene löschen.** Nie (Vorgabe) oder nach 3 oder 6 Monaten, 1, 2, 3, 5 oder 10 Jahren. Gelöscht wird
ein Antrag, der nicht mehr offen ist und an dem so lange nichts geschah – mit Antworten, Positionen und Verlauf.
Offene Anträge bleiben, gleich wie alt. Es löscht die Wartung (**Verwaltung › Wartung**, „Optimieren“, in der
Vorgabe einmal am Tag); das Protokoll nennt je Formular die Zahl. Eine kürzere Frist wirkt beim nächsten Lauf auch
auf Anträge, die schon länger abgeschlossen sind.

### Mitgelieferte Vorlagen

Unter Anträge › Vorlagen stehen zwei Vorlagen, die mit der Anwendung kommen. „Verwenden“ beginnt daraus ein
Antragsformular als Entwurf; die Vorlage selbst bleibt. Administratoren können sie ändern und löschen.

| Vorlage | Fragen | Ablauf |
|---|---|---|
| Berechtigung beantragen | Für wen (Person aus dem Verzeichnis, neue Person möglich, sieht den Antrag) · Eintritt am und Funktion, nur für eine neue Person · Welche Gruppen (aus dem Verzeichnis, „Wie eine andere Person“) · Begründung | Kenntnisnahme „Neues Konto anlegen“, nur für eine neue Person · Genehmigung durch die Dateneigentümer · Umsetzung mit „Darf den Antrag zurückziehen“. Protokoll und Auswertung sind an. |
| Ausstattung bestellen | Für wen (Konto der Anwendung, vorbelegt mit der eigenen Person; sieht den Antrag und erfährt mit, wenn etwas zur Abholung bereitliegt) · Was wird gebraucht (aus dem Katalog „Ausstattung (Beispiel)“) · Benötigt bis · Wofür | Freigabe durch die Führungskraft · Freigabe ab 1.000 €, sonst entfällt sie · Beschaffung und Ausgabe mit den Zuständen „bestellt“ und „geliefert“ (mit Mitteilung „Zur Abholung bereit“). Die Auswertung ist an. |

Vor dem Senden anzupassen:

- **Wer umsetzt und wer ab 1.000 € freigibt:** Die Vorlagen nennen dort die Gruppe „Administratoren“, weil es sie in
  jeder Installation gibt. Im Ablauf die eigene Gruppe oder Stelle eintragen (etwa die IT, den Einkauf, die
  Geschäftsleitung).
- **Verzeichnis:** „Berechtigung beantragen“ fragt beim Verwenden, was unter Anbindungen › Berechtigungsgruppen
  eingerichtet ist: Active Directory, Microsoft 365 oder beide in einem Antrag. Ist nichts eingerichtet, steht im
  Baukasten an beiden Fragen „Dieses Verzeichnis ist nicht eingerichtet“.
- **Katalog:** „Ausstattung (Beispiel)“ (Anträge › Kataloge) hat neun Einträge mit Beispielpreisen und keine
  Zuständigen. Einträge, Preise, Höchstmengen und Zuständige nach eigenem Bedarf ändern oder an der Frage einen
  eigenen Katalog wählen.
- **Senden an:** wer den Antrag stellen darf.

### Einen Berechtigungsantrag selbst bauen

Ein Antragsformular mit drei Fragen und zwei Schritten bildet den Ablauf des Moduls „Berechtigungsanträge“ nach:

1. Frage „Für wen“ – Art „Person“, Verzeichnis „Active Directory“, „Microsoft 365“ oder – sind beide
   eingerichtet – „Active Directory oder Microsoft 365“ (ein Antrag für eines der beiden) bzw. „Active Directory
   und Microsoft 365“ (ein Antrag für beide); dazu „Neue Person möglich“ und „Sieht den Antrag“.
2. Frage „Welche Gruppen“ – Art „Auswahl mit Zuständigen“, Einträge „Gruppen: …“ desselben Verzeichnisses, „Wie
   eine andere Person“ anbieten.
3. Frage „Begründung“ – Art „Text“. Angaben nur für neue Personen (Eintrittsdatum, Funktion) als weitere Fragen
   mit „Erscheint: wenn „Für wen“ ist eine neue Person“.
4. Ablauf: eine Kenntnisnahme an die Gruppe „IT“ mit der Bezeichnung „Neues Konto anlegen“, *wenn* „Antwort: Für
   wen“ ist eine neue Person; dann die Genehmigung durch „Dateneigentümer“ (so heißt die Wahl, sobald es die Frage
   mit Gruppen gibt); danach die Umsetzung durch die Gruppe „IT“, mit „Darf den Antrag zurückziehen“.
5. Unter „Gestellte Anträge“: „Im Protokoll der Verwaltung festhalten“, die Auswertung, die Löschfrist und unter
   „Einsicht in alle Anträge“, wer – wie im Modul die IT – alle Anträge sieht, durchsucht, als CSV lädt und
   auswertet (siehe „Auswertung, Einsicht und Aufbewahrung“).

Umsetzen kann im Antragsformular, wer am Schritt „Umsetzung“ zuständig ist. Anträge aus dem Modul
„Berechtigungsanträge“ gehen nicht in ein Antragsformular über; sie bleiben im Modul.

### Weiteres

- **Kenntnisnahme**: Die Frageart „Kenntnisnahme“ stellt einen Text ins Formular (Nutzungsbedingungen, Belehrung),
  den die Person mit „Gelesen und zur Kenntnis genommen“ bestätigt; ohne die Bestätigung geht das Formular nicht
  ab. Am Antrag steht die Bestätigung samt Text, wie er beim Absenden galt; die Fragen und damit der Text stehen fest,
  sobald das Formular gesendet ist. Die Frageart gibt es auch in Umfragen.

„Umfragen“ und „Anträge“ sind zwei Module (Benutzer und Rechte › Module): Jedes lässt sich für sich ein- und
ausschalten oder im Testbetrieb führen, und jedes hat sein Recht zum Erstellen („Umfragen erstellen und
veröffentlichen“, „Antragsformulare erstellen und veröffentlichen“). Ist eines aus, fehlen sein Reiter, seine
Formulare (auch über einen alten Verweis), seine Treffer in der Suche und bei den Umfragen die Felder der Startseite;
Formulare und Antworten bleiben gespeichert. Der Reiter „Berechtigungsanträge“ ist ein
eigenes Modul mit festem Ablauf für Mitgliedschaften in Gruppen des Verzeichnisses; derselbe Ablauf lässt sich
auch als Antragsformular bauen (oben, „Einen Berechtigungsantrag selbst bauen“).

Nicht enthalten: Datei-Upload als Fragetyp, Ablage der Antworten auf einem Laufwerk (die Freigaben sind nur
lesend eingebunden) und die KI-Funktionen aus dem Entwurf (Fragen vorschlagen, Freitexte zusammenfassen).

## Ablage oder Bereich?

Beides hält Wissen fest, aber auf verschiedene Art. Derselbe Inhalt gehört nur an eine der beiden Stellen:

| | Ablage (unter Dokumente) | Bereiche |
|---|---|---|
| Was | fertige **Dateien**: PDF, Word, Excel, PowerPoint | **Seiten**: in der Anwendung geschrieben oder aus einer Datei (PDF, Word, Excel), deren Inhalt die Seite zeigt |
| Wofür | verbindliche Dokumente, Formblätter, Verträge, alles mit festem Stand | Anleitungen, Regeln, Ansprechpartner, laufend gepflegter Text |
| Sichtbar für | alle Angemeldeten; ein Ordner lässt sich auf Abteilungen einschränken | wer im Bereich Leserecht hat |
| Stand | Ersetzen mit Versionsstand | Version bei jeder Änderung |
| Pflege | Überprüfung im Turnus mit verantwortlicher Person und Prüfenden | Lesebestätigung, Aufgaben, Kommentare |

Eine Seite **verknüpft** Dateien aus der Ablage, den Freigaben oder Microsoft 365 unter „Dateien“, statt ihren
Inhalt zu wiederholen: Die Seite erklärt und ordnet ein, die Datei bleibt an ihrem Ort und ist immer aktuell.
Beispiel: Die Reisekostenrichtlinie liegt als Datei in der Ablage und wird dort im Turnus überprüft; die Seite
„Reisekostenrichtlinie“ im Bereich Personal fasst zusammen, wen sie betrifft, und hängt die Datei an.

Eine **Seite aus einer Datei** passt, wenn der Inhalt im Bereich gelesen werden soll, mit dem Leserecht des
Bereichs, und keine Überprüfung im Turnus braucht: Die Seite zeigt den Inhalt der Datei, bewahrt aber nur die
jeweils aktuelle Datei auf. Was verbindlich ist und regelmäßig geprüft wird, gehört in die Ablage.

## Bereiche

Ein Bereich sammelt Seiten zu einer Abteilung oder einem Thema. Bereiche legt an, wer das Recht „Bereiche anlegen
und verwalten“ hat (Vorgabe: nur Administratoren; vergeben unter Verwaltung › Benutzer und Rechte › Rechte). Wer
anlegt, darf seinen Bereich bearbeiten und stellt unter „Einstellungen“ Name, Beschreibung und die beiden Rechte ein;
mit dem Recht verwaltet man die Bereiche, die man bearbeiten darf, Administratoren alle:

- **Lesen**: wer den Bereich und seine Seiten sieht, kommentiert, beobachtet und bestätigt.
- **Bearbeiten**: wer zusätzlich Seiten anlegt, ändert, verschiebt und löscht, Aufgaben und Verknüpfungen pflegt.
  Wer bearbeiten darf, darf auch lesen.

Beide Rechte sind Zielgruppen (siehe oben). Die Gruppe des Kontos spielt dabei keine Rolle: Auch ein Leser bearbeitet, wenn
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

**Beobachten**: Wer eine Seite beobachtet, bekommt eine Mitteilung, wenn sie geändert oder kommentiert wird –
solange die Person den Bereich lesen darf.

**Lesebestätigung**: Mit „Lesebestätigung erforderlich“ (wahlweise „Lesen bis“) zeigt die Seite den Knopf
„Als gelesen bestätigen“. Bearbeiter sehen, wie viele der Leseberechtigten bestätigt haben. „Bestätigungen neu
anfordern“ setzt sie beim Speichern zurück, etwa nach einer inhaltlichen Änderung.

**Aufgaben** stehen an der Seite, mit zuständiger Person und Termin. Die zuständige Person bekommt eine
Mitteilung und hakt die Aufgabe selbst ab; Bearbeiter können alle Aufgaben abhaken und löschen.

**Dateien**: Dokumente aus der Ablage, den Freigaben und Microsoft 365 lassen sich über ihren Dateinamen an die
Seite hängen. Verknüpft wird das Dokument selbst, keine Kopie: Es öffnet sich immer der aktuelle Stand. Jede
Person sieht nur die Dateien, die sie auch unter Dokumente findet.

**Verknüpft**: Prozesse sowie Umfragen und Antragsformulare, die zur Seite gehören. Zur Wahl stehen die, die die Person
selbst kennt (Empfänger, wer es angelegt hat, Administratoren); auf der Seite sieht ein verknüpftes Formular
ebenfalls nur, wer es kennt.

**Kommentare** schreibt jeder Leseberechtigte; löschen kann, wer den Kommentar geschrieben hat oder die Seite
bearbeiten darf.

**Datei statt Text**: Der Inhalt einer Seite ist entweder Text oder eine Datei: PDF, Word (.docx) oder Excel
(.xlsx), bis `UPLOAD_MAX_MB`. Der Titel ist in beiden Fällen Pflicht. Die Seite zeigt den Inhalt der Datei:

- **PDF** eingebettet in die Seite (Anzeige des Browsers), dazu „In neuem Tab öffnen“ und „Herunterladen“. Auf
  Handys zeigen manche Browser eingebettete PDF nicht; dort führt „In neuem Tab öffnen“ weiter.
- **Word** als Text mit Überschriften, Listen, Tabellen und Bildern. Kopf- und Fußzeilen, Spalten und das genaue
  Seitenbild gehen dabei verloren; wer es so braucht, lädt die Datei herunter oder nimmt ein PDF.
- **Excel** je sichtbarem Blatt als Tabelle mit den Werten, wie Excel sie zuletzt berechnet hat (höchstens 1.000
  Zeilen und 60 Spalten je Blatt; ausgeblendete Blätter fehlen).

Umgesetzt wird einmal beim Hochladen; Word-Inhalte gehen durch einen Filter, der nur harmlose Elemente durchlässt
(keine Skripte, Verweise nur auf http, https und mailto). Jede Datei wird wie in der Ablage auf Schadsoftware geprüft.
Die Suche findet den Text der Datei unter dem Titel der Seite, für alle, die den Bereich lesen dürfen; bei PDF den
enthaltenen Text der ersten 400 Seiten, ohne Texterkennung für gescannte Seiten. Eine neue Datei ergibt eine neue
Version; aufbewahrt wird nur die jeweils aktuelle Datei, die Versionsliste nennt die früheren beim Namen. Ältere
Formate (.doc, .xls) werden nicht angenommen. Die Dateien liegen im Ordner der Ablage und sind Teil der Sicherung.

**Dateien verknüpfen**: Unter „Dateien“ hängt man Dokumente aus der Ablage, den Freigaben und Microsoft 365 an eine
Seite. Das Feld sucht beim Tippen (alle eingegebenen Wörter müssen im Dateinamen stehen) und schlägt bis zu zwölf
Dokumente mit Quelle und Ordner vor; gewählt wird mit der Maus oder mit Pfeiltasten und Enter. Vorgeschlagen wird
nur, was die Person selbst finden darf, und nichts, was schon an der Seite hängt. Dasselbe Feld steht bei
Prozessen (am Prozess und an jedem Schritt) und im Organigramm (an der Abteilung); dort schlägt es nur Dokumente
der Ablage vor.

**Als Nachricht auf der Startseite**: legt beim Speichern eine Nachricht mit Verweis auf die Seite an, für die
Abteilungen und Standorte, die den Bereich lesen dürfen (oder für alle). Den Haken sieht nur, wer das Recht
„Nachrichten erstellen“ hat; das Bearbeiten im Bereich allein genügt dafür nicht.

**Suche**: Jede Seite steht als Treffer der Quelle „Bereiche“ in „Fragen & Suchen“ und ist Quelle für die KI,
jeweils nur für Personen mit Leserecht im Bereich. Ein Klick auf den Treffer öffnet die Seite.

Nicht enthalten: „Seite zusammenfassen“ und „Frage zu dieser Seite“ aus dem Entwurf (KI-Funktionen), Teilen
einzelner Seiten an Personen ohne Leserecht und Erwähnungen mit @ in Kommentaren.

## IT-Infrastruktur

Den Systemstatus auf der Startseite sehen alle. Den Reiter mit Ausfallzeiten und Verlauf sieht, wer das Recht
„IT-Infrastruktur ansehen“ hat; Systeme und Störungen pflegt, wer „Systeme, Störungen und Wartungen pflegen“
hat. In der Vorgabe haben beides nur Administratoren ([BERECHTIGUNGEN.md](BERECHTIGUNGEN.md)).

**Systeme** haben Name, Kategorie und Beschreibung. Ein System außer Betrieb bleibt mit seinem Verlauf stehen,
zählt aber nicht mehr in die Gesamtverfügbarkeit.

**Störungen und Wartungen** gehören zu einem System und haben Beginn und Ende; ohne Ende läuft der Eintrag noch.
„Behoben“ setzt das Ende auf jetzt. Es gibt drei Arten:

| Art | Bedeutung | zählt als Ausfallzeit |
|---|---|---|
| Ausfall | das System steht | ja |
| Störung | das System läuft eingeschränkt | nein |
| Wartung | geplante Arbeiten, auch im Voraus eingetragen | nein, wird getrennt ausgewiesen |

**Verfügbarkeit im Zeitraum**: Über dem Zeitstrahl und auf derselben Zeitachse zeigt ein Diagramm, wie sich die
Verfügbarkeit entwickelt hat. Jeder Punkt ist ein Tag (Mittelwert der Systeme in Betrieb), die Linie der Trend
(gewichtetes Mittel über sieben Tage um den Tag herum), das Band die Spanne zwischen dem System mit dem
niedrigsten und dem mit dem höchsten Trend. Darunter stehen als Balken die Stunden mit Ausfall oder Störung je Tag (über die
Systeme summiert; die Störung mindert die Verfügbarkeit nicht). Der Zeiger
oder die Pfeiltasten nennen die Werte eines Tages. Ab gut vier Monaten fasst das Diagramm je Woche zusammen, ab
gut zwei Jahren je vier Wochen. Ist ein System gewählt, zeigt es nur dieses, ohne Band.

**Zeitstrahl**: Über der Tabelle steht je System eine Zeile über den gewählten Zeitraum, darauf Ausfälle (rot),
Störungen (gelb) und Wartungen (blau, schraffiert) an ihrer Stelle und in ihrer Länge. Beim Überfahren
und mit der Tabulatortaste nennt jede Marke, was war, wie lange und wann; ein Klick öffnet die Störung. Laufendes
reicht bis jetzt. Ist ein System gewählt, zeigt der Zeitstrahl nur dieses.

**Ausfallzeiten**: Für einen frei wählbaren Zeitraum (Vorgabe: die letzten 30 Tage) zeigt die Tabelle je System
die Zahl der Störungen, die Ausfallzeit, die Wartungszeit und die Verfügbarkeit, darunter die Summe. Die
Verfügbarkeit ist der Anteil der vergangenen Zeit des Zeitraums ohne Ausfall; überlappende Ausfälle eines
Systems zählen einmal. Die Gesamtverfügbarkeit ist der Mittelwert der Systeme in Betrieb. Das Feld „System“
neben dem Zeitraum oder ein Klick auf ein System in der Tabelle beschränkt den Verlauf darunter auf dieses System;
„Alle Systeme“ im Feld oder neben der Überschrift „Verlauf“ zeigt wieder alle.

**Bericht**: Wer die Ausfallzeiten sehen darf, lädt mit „Bericht (Excel)“ eine Excel-Datei mit dem eingestellten
Zeitraum und System (die Filter, die gerade angezeigt sind; eine Änderung im Feld gilt erst nach „Anzeigen“).
Das Blatt „Übersicht“ nennt Zeitraum, System und Erstellungszeit und enthält je System Kategorie, Stand,
Störungen, Ausfallzeit, Wartung und Verfügbarkeit samt Summe; ist ein System gewählt, nur dieses. Das Blatt
„Verlauf“ enthält die Störungen und Wartungen des Zeitraums mit Beginn, Ende, Dauer, System, Art, Titel und
Beschreibung. Zeitpunkte, Dauern (Stunden:Minuten) und die Verfügbarkeit (Prozent) sind Zahlen, mit denen Excel
rechnen und filtern kann; Zeitpunkte in der Ortszeit des Servers. Die Beschriftungen folgen der Sprache der
Oberfläche. „Drucken / PDF“ druckt die Seite als Bericht: oben Zeitraum, System, Zeitpunkt und die vier Kennzahlen
(Verfügbarkeit, Störungen, Ausfallzeit, Wartung), darunter Diagramm, Systeme und Verlauf; ohne den aktuellen
Stand und, ist ein System gewählt, nur mit diesem. Die Schrift ist kleiner als am Bildschirm, damit die Tabellen
auf ein Hochformat passen; keine Zeile reißt am Seitenende.

**Benachrichtigen**: Beim Speichern einer Störung oder Wartung und bei „Behoben“ lassen sich alle Benutzer, eine
Abteilung oder ein Standort benachrichtigen. Sie bekommen eine Mitteilung in der Anwendung; ist der
E-Mail-Versand eingerichtet und im Konto eine Adresse hinterlegt, geht sie auch per E-Mail. An Adressen mit den
reservierten Endungen `.invalid`, `.example`, `.test` und `.localhost` verschickt die Anwendung nie etwas.
Betreff und Text dieser E-Mails lassen sich je Ereignis (Ausfall, Störung, Wartung angekündigt, behoben,
Wartung beendet) anpassen, mit Platzhaltern wie `{system}`, `{beginn}` und `{ende}`
([WISSEN.md](WISSEN.md), „E-Mail-Vorlagen“).
„Öffnen“ an der Mitteilung zeigt die Störung mit System, Beginn, Ende und Hinweis. Diese Ansicht sieht, wer die
Mitteilung bekommen hat, auch ohne das Recht „IT-Infrastruktur ansehen“; die Übersicht mit den Ausfallzeiten
bleibt denen mit diesem Recht.

**Störung melden**: Jede angemeldete Person meldet über „Störung melden“ (Karte „Systemstatus“ der Startseite und
Reiter IT-Infrastruktur), was nicht geht, wahlweise mit System und Beschreibung, und sieht dort den Stand ihrer
Meldungen. Wer Systeme und Störungen pflegt, bekommt eine Mitteilung und findet die Meldungen oben im Reiter: „Als
Störung übernehmen“ legt einen Ausfall ab dem Zeitpunkt der Meldung an (Art, Beginn und Text lassen sich danach
ändern), „Schließen“ erledigt sie ohne Störung. Die meldende Person erfährt beides.

Soll die IT über diesen Weg keine Meldungen bekommen, sondern Störungen nur bekannt geben: **Verwaltung ›
Anbindungen › IT-Infrastruktur**, Schalter „Anwender können Störungen melden“ aus (Vorgabe: an). Dann fehlt der
Verweis „Störung melden“ auf der Startseite und im Reiter, und die Seite dahinter gibt es nicht mehr. Die Karte
„Systemstatus“, die Übersicht, das Eintragen von Störungen und Wartungen, die Benachrichtigungen und die
automatische Prüfung bleiben. Meldungen, die schon da sind, stehen weiter oben im Reiter und lassen sich
übernehmen oder schließen.

**Automatische Prüfung**: Für Umgebungen ohne eigenes Monitoring lässt sich je System eine Prüfung eintragen:
„Adresse abrufen (HTTP)“ mit einer Adresse oder „Port prüfen (TCP)“ mit `server:port`. Die Anwendung fragt sie im
Takt der Mitteilungen ab (`NOTIFY_INTERVAL_MINUTES`). Antwortet ein System zweimal in Folge nicht, legt sie einen
Ausfall „Nicht erreichbar (automatische Prüfung)“ an und benachrichtigt, wer Systeme und Störungen pflegt; sobald
es wieder antwortet, schließt sie ihn. „Jetzt prüfen“ am System zeigt das Ergebnis sofort.

- HTTP gilt als erreichbar, wenn der Server antwortet und keinen Fehler 5xx meldet (auch eine Anmeldeseite oder
  „kein Zugriff“ zählt als erreichbar); das Zertifikat wird nicht geprüft.
- Geprüft wird vom Server der Anwendung aus: Er muss das System im Netz erreichen können.
- Nicht prüfen lässt sich die Anwendung selbst: der eigene Rechner (`localhost`, `127.0.0.1`), die Dienste der
  Anwendung (`db`, `app`, `indexer` …), Adressen aus `169.254.x.x` und jede Adresse aus den Docker-Netzen, an
  denen der Container der Anwendung hängt – damit auch die Namen der Container (`knowledgecenter-db-1`) und der
  Rechner, auf dem Docker läuft, unter seiner Adresse in diesen Netzen. Unter seiner Adresse im Firmennetz bleibt
  er prüfbar. Die Adresse steht ohne Benutzername und Kennwort; in der Störung und der Mitteilung erscheinen von
  ihr nur Server und Port.
- Ein vorhandenes Monitoring braucht die Prüfung nicht. Es meldet Störungen über die Schnittstelle
  ([API.md](API.md), `POST /api/v1/it/incidents` und `…/resolve`); beides zusammen für dasselbe System ergäbe
  doppelte Einträge.

## Startseite bearbeiten

Administratoren ordnen die Startseite direkt dort an: Der Stift oben rechts schaltet den Bearbeiten-Modus ein
(auch über Verwaltung › Design › „Startseite bearbeiten“). Die Anordnung gilt für alle; gespeichert wird erst mit
„Speichern“, „Abbrechen“ verwirft, „Vorgabe“ stellt die Vorgabe wieder her.

Die Seite hat drei Zonen, im Modus gestrichelt umrandet: oben eine Reihe aus Karten, darunter Hauptspalte und
Seitenspalte.

- **Verschieben**: ein Feld an seiner Leiste greifen und an die neue Stelle ziehen, auch in eine andere Zone. Die
  übrigen Felder rücken beim Ziehen zur Seite. Ohne Maus (Tastatur, Fingerbedienung) setzen die Pfeile in der
  Leiste das Feld einen Platz weiter, am Rand einer Zone in die nächste.
- **Hinzufügen**: „+ Feld“ am Ende einer Zone bietet die Felder an, die noch nirgends stehen.
- **Entfernen**: das Kreuz in der Leiste; das Feld steht danach wieder unter „+ Feld“.

Die Größe der Kacheln ergibt sich von selbst: Die Seitenspalte ist immer so breit wie eine Karte der oberen
Reihe, damit die Kanten übereinander liegen. Bei 3, 5 oder 6 Karten oben hat die Seite drei Spalten, sonst vier;
die letzte Karte füllt eine angebrochene Reihe, zwei Karten liegen über Haupt- und Seitenspalte, eine einzelne
nimmt die ganze Breite. Bleibt eine der beiden Spalten leer, nimmt die andere die ganze Breite. Auf schmalen
Bildschirmen stehen alle Felder untereinander.

Karten passen in jede Zone; Blöcke nur in die beiden Spalten:

| Feld | Art | Vorgabe |
|---|---|---|
| Offene Umfragen, Überprüfungen, Systemstatus, Neu in Ihren Bereichen | Karte | oben |
| Meine Aufgaben (offene Aufgaben aus den Bereichen), Mitteilungen (ungelesene) | Karte | nicht eingeblendet |
| Nachrichten | Block | Hauptspalte |
| Ihre Anwendungen, Telefonliste, Neu im Team | Block | Seitenspalte |

Felder, deren Modul für eine Person geschlossen ist, erscheinen bei ihr nicht; „Überprüfungen“ sieht nur, wer
damit zu tun hat, „Neu im Team“ nur, wenn es Neuzugänge gibt. Solche Felder behalten ihren Platz in der Anordnung.

## Design

Unter **Verwaltung › Design** stellen Administratoren das Aussehen für alle ein; es gilt sofort, ohne Neustart.

**Farben**: drei Werte, jeweils als Farbwähler oder Wert wie `#0f766e`. Daraus leitet die Anwendung alle Töne
für den hellen und den dunklen Modus ab und passt sie so an, dass Schrift lesbar bleibt (Kontrast mindestens
4,5:1).

| Feld | Wirkt auf |
|---|---|
| Akzentfarbe | Verweise, Markierungen, gewählte Reiter. Hell wird sie dafür abgedunkelt, im dunklen Modus aufgehellt (der Farbton bleibt). |
| Schaltflächen | Gefüllte Flächen: Schaltflächen, Zähler, gewählte Kästen. Leer: wie die Akzentfarbe. Eine helle Farbe bleibt hell und bekommt dunkle Schrift, sonst ist die Schrift weiß. Im dunklen Modus dieselbe Farbe; nur eine sehr dunkle wird dort aufgehellt, damit die Schaltfläche zu sehen ist. |
| Seitenleiste | Die Seitenleiste; im dunklen Modus haben zusätzlich die Karten fast denselben Ton (etwas dunkler), die Linien einen helleren. Braucht eine dunkle Farbe, weil ihre Schrift hell ist; eine zu helle lehnt die Seite ab. |

Für ein Erscheinungsbild mit zwei Hausfarben (dunkle Grundfarbe, helle Signalfarbe): die Grundfarbe als
Seitenleiste, die Signalfarbe als Schaltflächen, als Akzentfarbe die Grundfarbe oder ein mittlerer Ton davon.
Das Logo in der Seitenleiste und die Farben der Dateiarten ändern sich nicht.

**Schrift**: für den Text Inter (Vorgabe), Space Grotesk, die Schrift des Geräts oder dessen Serifenschrift; für
Überschriften JetBrains Mono (Vorgabe), Space Grotesk oder dieselbe Schrift wie der Text. Angeboten werden nur
mitgelieferte Schriften und die des Geräts; aus dem Netz wird nichts geladen.

Die Felder der Startseite werden nicht hier, sondern auf der Startseite selbst angeordnet (siehe „Startseite
bearbeiten“).

„Auf Vorgabe zurücksetzen“ stellt Farben und Schrift wieder her.

## Teams-Kanäle

Unter Verwaltung › Anbindungen › Mitteilungen › Teams-Kanäle lassen sich Kanäle eintragen, in die das KnowledgeCenter zusätzlich
zu den Mitteilungen in der App und per E-Mail eine Karte schickt. Je Kanal wird gewählt, was dorthin geht:

| Thema | Wann eine Karte kommt |
|---|---|
| Störungen und Wartungen der IT-Infrastruktur | beim Anlegen einer Störung oder Wartung und bei „behoben“ (nicht beim Bearbeiten) |
| Wichtige Nachrichten | beim Speichern mit „Benachrichtigen“, wenn die Nachricht als wichtig markiert ist |
| Nachrichten an alle | beim Speichern mit „Benachrichtigen“, wenn die Zielgruppe „alle“ ist |
| Fällige Überprüfungen | mit der Vorankündigung und den Erinnerungen an überfällige Überprüfungen |

Nachrichten mit eingeschränkter Zielgruppe (Abteilung, Standort, Gruppe) gehen nur in Kanäle, bei denen „auch
Inhalte mit eingeschränkter Zielgruppe“ angekreuzt ist; wer den Kanal liest, ist dem KnowledgeCenter nicht
bekannt. Eine Karte zeigt Titel, kurzen Text und den Knopf „Im KnowledgeCenter öffnen“ (nur wenn unter
Anbindungen › Allgemein die Adresse der Anwendung steht).

Einrichten in Teams: im Kanal „…“ › Workflows, die Vorlage zum Posten in einen Kanal bei Empfang einer
Webhook-Anforderung wählen (der genaue Name hängt von Sprache und Version ab), die erzeugte Adresse kopieren und
hier eintragen. Die alten Office-365-Connectors („Incoming Webhook“) hat Microsoft
abgekündigt; solche Adressen nimmt die Anwendung nicht an. Die Adresse ist ein Geheimnis (wer sie kennt, kann in
den Kanal schreiben): Sie wird verschlüsselt gespeichert (braucht `SETTINGS_KEY`), nie angezeigt und steht nicht im
Protokoll. „Testnachricht“ prüft sie sofort.

Versand: Die Karte wird nach dem Speichern im Hintergrund verschickt; ein Fehler in Teams hält nichts auf.
Schlägt der Versand fehl, versucht es die Anwendung noch zweimal im Abstand von zehn Minuten. Der letzte Fehler
steht am Kanal. Die Anwendung muss dafür ins Internet dürfen (wie für Microsoft Graph). Sind die Mitteilungen für alle
abgeschaltet („Mitteilungen an alle: Aus“, [WISSEN.md](WISSEN.md)), entstehen auch keine Karten.
