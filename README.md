# NOXIL KnowledgeCenter

Dokumentenportal für Unternehmen: Dokumente ablegen, Dateiserver und Microsoft 365 durchsuchen, alles hinter
einer Anmeldung mit Rollen. Die Anwendung läuft vollständig in Docker und kommt ohne KI aus; eine KI lässt sich
zuschalten, lokal oder bei einem externen Anbieter.

Stand 0.10:

- **Anmeldung** mit lokalen Benutzern, über Microsoft 365 (OpenID Connect) oder Active Directory (LDAP);
  drei Rollen (Leser, Redakteur, Administrator), bei Verzeichnisbenutzern aus Gruppen oder fest vergeben.
  Microsoft 365 richtet sich per Anmeldung eines Administrators selbst ein; Benutzer lassen sich vorab aus
  Microsoft 365 übernehmen ([ANMELDUNG.md](ANMELDUNG.md))
- **Startseite** je Person: Nachrichten, Kacheln für Anwendungen, Systemstatus, offene Formulare, fällige
  Überprüfungen, Favoriten der Telefonliste ([INTRANET.md](INTRANET.md))
- **Nachrichten** an alle, eine Abteilung oder einen Standort: Neu-Markierung, Wichtiges oben,
  Lesebestätigung, Vorlagen, Bilder, Benachrichtigung per E-Mail ([INTRANET.md](INTRANET.md))
- **Telefonliste** aus Microsoft 365 und Active Directory, ergänzt um Einträge von Hand (Personen ohne Konto,
  Räume, Funktionsnummern), sortiert nach Durchwahl ([INTRANET.md](INTRANET.md))
- **Bereiche**: Seiten je Abteilung oder Thema mit Seitenbaum, Versionen, Aufgaben, Kommentaren, verknüpften
  Dateien, Prozessen und Formularen; Lese- und Bearbeitungsrecht je Bereich, durchsuchbar nur für
  Leseberechtigte ([INTRANET.md](INTRANET.md))
- **IT-Infrastruktur**: Systeme mit Störungen und Wartungen, Ausfallzeiten und Verfügbarkeit je System und
  gesamt für einen frei wählbaren Zeitraum, Benachrichtigung der Benutzer ([INTRANET.md](INTRANET.md))
- **Formulare**: Umfragen und Abfragen mit Baukasten, an Abteilungen, Standorte, Gruppen oder einzelne Benutzer,
  mit Frist, Erinnerung, anonymer Auswertung und Export ([INTRANET.md](INTRANET.md))
- **Fragen & Suchen**: Volltext über Inhalt und Dateiname, mit Fundstelle; ein Klick öffnet den Treffer
  (siehe „Dokumente öffnen“)
- **Dokumente**: alle Quellen zum Durchblättern. Oben die **Ablage** (Dateien, die direkt in die Anwendung geladen
  werden, für alle Angemeldeten sichtbar) mit eigener Ordnergliederung, Hochladen, Ersetzen mit Versionsstand,
  Verschieben, Löschen; darunter Freigaben und Microsoft 365 als Ordner, mit dem Rechtefilter der Suche
- **Freigaben**: SMB-Freigaben direkt in der Verwaltung eintragen (oder Ordner des Servers) und nur lesend durchsuchen
- **Organigramm**: Unternehmensgruppe (Gesellschaften mit Beteiligungsquote), Abteilungen und Stellen; links der
  Baum, ein Klick auf einen Knoten zeigt das Organigramm darunter; fachliche Zuständigkeiten (Matrix), Personen
  und Standorte; aus Microsoft 365 oder Active Directory abgeglichen und von Hand schnell angelegt
- **Prozesse**: Prozessübersicht je Gesellschaft mit Logo; Prozesslandkarte mit frei anlegbaren Prozesskategorien
  (Vorgabe: Führung, Kern, Unterstützung), Gruppen und anpassbaren Managementsystemen; Steckbrief je Prozess mit
  Prozesskette Schritt für Schritt und Ablaufdiagramm; Prozesse gelten global, je Gesellschaft oder je Abteilung,
  Varianten je Gesellschaft, Freigabe mit Versionen und Überprüfung im Turnus
- **Microsoft 365**: SharePoint, Teams und das OneDrive aller Benutzer durchsuchen, mit den Rechten je Datei
  aus Microsoft 365
- **Indexer** als Dienst: liest PDF, Word, Excel, PowerPoint, Text, Markdown und HTML; Texterkennung für
  gescannte Seiten ist im Image enthalten
- **Überprüfungen**: Turnus, verantwortliche Person und Prüfer je Dokument, Erinnerung in der Anwendung und
  per E-Mail
- **KI-Suche, zuschaltbar**: Bedeutungssuche, Reranking und Antworten mit Quellenangabe über drei einzeln
  anbindbare Dienste; Compose-Dateien für die lokale KI liegen bei, auch für eine Antwort-KI auf einem
  eigenen Server ([KI.md](KI.md))
- **Design** einstellbar: Akzentfarbe, Farbe der Seitenleiste und Schriften; die Startseite ordnen
  Administratoren direkt dort im Bearbeiten-Modus an, per Ziehen und Ablegen ([INTRANET.md](INTRANET.md))
- **Berechtigungen**: Gruppen, einzeln vergebbare Rechte je Modul, Module an, aus oder im Testbetrieb
  ([BERECHTIGUNGEN.md](BERECHTIGUNGEN.md))
- **Sicherung und Wartung** in der Oberfläche: sichern, herunterladen, wiederherstellen (auch aus älteren
  Versionen), automatische Sicherungen, regelmäßige Optimierung der Datenbank, verwaiste Einträge entfernen
  ([PRODUKTION.md](PRODUKTION.md))
- **Bereiche** mit Seiten als Text oder als Datei (PDF, Word, Excel), deren Inhalt die Seite anzeigt
  ([INTRANET.md](INTRANET.md))
- **Verwaltung** in der Oberfläche: Übersicht über alle verbundenen Dienste, Benutzer und Rechte (Benutzer,
  Gruppen, Rechte, Module), Anbindungen in Reitern (Quellen, Anmeldung, Organigramm, Telefonliste, Mitteilungen,
  KI, Sicherheit mit der Virenprüfung) mit Verbindungstest, Design, Wartung und Protokoll; nichts davon braucht einen Neustart

## Aufbau

| Dienst | Aufgabe |
|---|---|
| `app` | Oberfläche und API (FastAPI), legt beim Start das Datenbankschema an |
| `db` | PostgreSQL 16 mit pgvector |
| `indexer` | arbeitet die Auftragsliste ab: Dokumente lesen, in Abschnitte teilen, Freigaben und Microsoft 365 abgleichen; hochgeladene Dateien haben eine eigene Spur und warten nicht auf einen laufenden Abgleich |

Nach außen ist nur der Port der App offen (Standard 8000). Die Datenbank hängt an einem internen Netz ohne
Verbindung nach außen. Der Indexer darf über das Netz `dateien` hinaus, zu den Dateiservern (SMB) und zu
Microsoft 365; werden beide nicht genutzt, schließt `DATEIEN_NETWORK_INTERNAL=true` es. Die optionalen
KI-Dienste (`compose.ki.yml`: Embedding, Reranker, Antwort-KI) laufen in eigenen Containern an einem internen
Netz. Die Antwort-KI kann stattdessen auf einem
eigenen Server laufen (`compose.llm.yml`); ihr Port ist dort durch einen Schlüssel geschützt.

## Schnellstart

Voraussetzung: Docker mit Compose.

```bash
cp .env.example .env && chmod 600 .env
# in .env mindestens POSTGRES_PASSWORD, ADMIN_PASSWORD und SETTINGS_KEY setzen
mkdir -p data/uploads data/shares
docker compose up -d --build
```

Danach `http://<server>:8000/` öffnen und mit `ADMIN_USERNAME` und `ADMIN_PASSWORD` anmelden. Beim ersten
Anmelden muss das Kennwort geändert werden. Alle Einstellungen stehen mit Erklärung in
[.env.example](.env.example).

Der Betrieb mit fertigen Images aus der Registry ist in [PRODUKTION.md](PRODUKTION.md) beschrieben.

`data/uploads` muss dem Benutzer gehören, unter dem die Container laufen (`PUID`/`PGID` in `.env`,
Standard 1000).

## Rollen und Berechtigungen

| Rolle | darf |
|---|---|
| Leser | suchen, Dokumente ansehen und öffnen, ausfüllen, bestätigen, kommentieren |
| Redakteur | in der Vorgabe zusätzlich: Dokumente hochladen und bearbeiten, Überprüfungen einrichten, Nachrichten und Formulare schreiben, Telefonliste und Organigramm bearbeiten |
| Administrator | alles, dazu Benutzer verwalten, Freigaben und Dienste anbinden, Sichtbarkeit festlegen, Gruppen und Berechtigungen pflegen |

Leser, Redakteure und Administratoren sind Gruppen wie alle anderen (umbenennbar, nicht löschbar); was an den
Redakteuren hängt, ist nur die Vorgabe: Unter Verwaltung › Benutzer und Rechte lässt sich jedes Recht
einzeln an Gruppen (Standardgruppen, eigene von Hand oder aus Microsoft 365 / Active Directory) und Benutzer vergeben, und jedes
Modul lässt sich ausschalten oder im Testbetrieb nur für bestimmte Personen einschalten. Einzelheiten stehen in
[BERECHTIGUNGEN.md](BERECHTIGUNGEN.md).

Die Ablage ist immer für alle Angemeldeten sichtbar. Je weiterer Quelle (jede Freigabe, SharePoint und Teams,
OneDrive) legt der Administrator fest, ab welcher
Rolle ihre Treffer in der Suche erscheinen, und kann sie zusätzlich für Gruppen aus dem Verzeichnis öffnen.
Neue Freigaben sind zunächst nur für Administratoren sichtbar. Für Dateien aus Microsoft 365 gilt außerdem das
Recht je Datei aus Microsoft 365. Der Filter gilt für die Suche, die Quellen der KI und das Öffnen von
Dokumenten.

## Reiter Dokumente

- **Ablage** ganz oben: Jeder Hauptordner ist eine Karte; aufgeklappt links der Ordnerbaum, rechts die Dateien des
  gewählten Ordners. Redakteure und Administratoren legen Hauptordner oben an; „Bearbeiten“ an einem Ordner
  bietet Hochladen, Unterordner, Umbenennen, Löschen und je Dokument Ersetzen, Verschieben, Überprüfung und
  Löschen. Die alte Adresse `/ablage` leitet hierher.
- **Freigaben und Microsoft 365** darunter, je Quelle eine Karte mit Ordnerbaum; ein Klick auf den Kopf einer
  offenen Karte klappt sie wieder zu (auch in der Ablage), ein Klick auf einen offenen Ordner im Baum ebenso.
  Die Ordner ergeben sich aus den
  indexierten Dateien (bei Microsoft 365: Seite / Bibliothek / Ordner bzw. OneDrive). Es erscheinen nur Quellen,
  Ordner und Dateien, die der Benutzer auch in der Suche fände; je Ordner höchstens 500 Dateien, die Suche
  findet alle. Bei SMB-Freigaben steht der Pfad des Ordners zum Kopieren dabei.

## Organigramm

Der Reiter **Organigramm** zeigt das Organigramm; die ganze Organisation als Baum (Gesellschaften, Abteilungen,
Stellen, Positionen) klappt in der Seitenleiste unter dem Reiter auf. Was gewählt ist, bestimmt den Ausschnitt
des Diagramms (Klick im Baum, auf einen Suchtreffer, im Pfad oder auf einen Kasten):

| Gewählt | Das Diagramm zeigt |
|---|---|
| nichts („Gesamt“) | den ganzen Aufbau, zunächst zwei Ebenen |
| eine Gesellschaft | nur diese Gesellschaft mit dem, was unter ihr steht, zunächst zwei Ebenen |
| eine Abteilung | nur diese Abteilung und alles darunter, ganz aufgeklappt |
| eine Stelle oder Position | die Abteilung bzw. Gesellschaft darüber und darunter nur diese Stelle mit ihren Personen |

Der Pfad über dem Diagramm führt nach oben bis „Gesamt“. „Ebenen“ oben rechts nennt, wie viele Ebenen gerade zu
sehen sind, gezählt ab der Spitze des Ausschnitts (bei einer Abteilung also gleich alle); die Zahl geht mit, wenn
man im Bild auf- oder zuklappt. „−“ zeigt eine Ebene weniger, „+“ eine mehr, bis nichts Tieferes mehr da ist. Jeder
neu gewählte Knoten beginnt wieder mit seiner Vorgabe. Die Angaben zum gewählten Knoten (Leitung, Stellvertretung, Mitarbeitende, Standort, Gesellschaft, Aufgaben,
fachliche Zuständigkeiten, Dokumente und Prozesse, dazu „KI fragen“ und beim Bearbeiten die Formulare) stehen als
**Steckbrief** in einem Fenster über dem Diagramm, oben rechts. Es lässt sich mit „×“ schließen und mit
„Steckbrief“ in der Leiste des Diagramms wieder öffnen; ist Platz, steht das Diagramm daneben statt darunter. Auf
schmalen Bildschirmen (unter 1024 px) und im Druck steht der Steckbrief als Block unter dem Diagramm. Beim Bearbeiten bleibt der ganze Aufbau stehen. Dazu die Ansichten **Personen**
(Position, Abteilung, Standort, Kontakt) und **Standorte** sowie eine Suche nach Person, Abteilung, Position oder
Gesellschaft mit Treffern zum Anklicken.

- **Ansicht**: Beim Öffnen ist das Diagramm so verkleinert, dass es in den Ausschnitt passt („Einpassen“). Wäre
  es dafür kleiner als 70 %, bleibt es bei 70 %, und die Spitze steht oben in der Mitte. Über dem Diagramm
  stehen −, +, „Einpassen“, „100 %“ und „Vollbild“. Im Vollbild füllen Pfad, „Ebenen“ und Diagramm das Fenster;
  es bleibt bestehen, wenn man einen Knoten, den Pfad oder die Ebenen anklickt, bis man es mit „Vollbild beenden“
  oder Esc verlässt. Zoomen geht auch mit Strg bzw. Cmd und dem
  Mausrad oder mit zwei Fingern, verschoben wird durch Ziehen mit der Maus oder durch Rollen. Die Zoomstufe merkt
  sich der Browser. Der Ausschnitt reicht bis zum unteren Fensterrand.
- **Auf- und Zuklappen**: Jeder Kasten mit etwas darunter trägt an der Unterkante einen kleinen Knopf. Eingeklappt
  steht dort, was verborgen ist („+ 5 Einheiten · 23 MA“). Was man selbst auf- oder zugeklappt hat, bleibt für
  die Sitzung so, solange Auswahl und Ebenen gleich bleiben.
- **Baum der Organisation**: Er steht nicht auf der Seite, sondern in der Seitenleiste: Auf der Organigramm-Seite
  klappt er unter dem Reiter „Organigramm“ auf, ein Klick auf den Reiter klappt ihn zu und wieder auf (der Browser
  merkt sich das). So hat das Diagramm die ganze Breite. Auf dem Handy, wo die Seitenleiste eine Zeile ist, liegt
  der Baum zum Aufklappen über dem Diagramm.
- **Kompakte Anordnung**: Hat ein Knoten vier oder mehr Kinder ohne eigene Unterknoten (Stellen, Positionen,
  Abteilungen ohne Stellen), stehen diese als Liste untereinander statt nebeneinander (`STACK_FROM` in
  `app/web/org_pages.py`). Wäre ein Baum breiter als 16 Spalten (`MAX_COLUMNS`), hängen seine tieferen Ebenen als
  eingerückte Liste unter ihrem Knoten; das richtet sich nach dem ganzen Aufbau, nicht danach, was gerade
  aufgeklappt ist.
- **Als PDF exportieren** (Druckansicht des Browsers): „A4 quer“ oder „A3 quer“, das passende Format ist als
  „empfohlen“ markiert. Gedruckt wird immer das ganze Diagramm auf eine Seite, unabhängig von Zoom und Ausschnitt,
  so wie es gerade auf- und zugeklappt ist. Ein sehr großes, ganz aufgeklapptes Diagramm wird dabei klein; weniger
  Ebenen oder eingeklappte Zweige machen es lesbar.

- **Stellen**: Alle Personen einer Abteilung mit derselben Bezeichnung bilden eine Stelle (z. B.
  „Systemadministration“ mit fünf Personen); die Stelle der Leitung steht vorn und ist farblich abgesetzt. Ein
  Klick auf eine Stelle zeigt ihre Personen mit Kontakt. Die Geschäftsführung einer Gesellschaft steht im Kasten
  der Gesellschaft und als Stelle darunter.
- **Positionen**: Eine Position ist eine einzelne Rolle ohne eigene Abteilung (z. B. Inhaber, Datenschutz, eine
  Stabsstelle) mit höchstens einer Person; ohne Person steht sie als „unbesetzt“ da. Sie hängt unter einer
  Gesellschaft, unter einer Abteilung oder steht ganz oben, hat nichts unter sich und ist im Baum und im Bild
  rund und grün mit einem Personen-Zeichen. Angelegt wird sie in der Leiste „Hinzufügen“ (Bezeichnung und
  Person) oder über „Mehrere auf einmal“ (`Bezeichnung: Person`); ein Klick zeigt die Person mit Kontakt, dort
  lassen sich Bezeichnung, Person, Platz („Gehört zu“) und Reihenfolge ändern und die Position löschen. Die Suche
  findet sie über Bezeichnung und Person. Der Abgleich lässt Positionen stehen: Der Name der Person kommt weiter
  aus dem Verzeichnis; fehlt sie dort oder ist sie deaktiviert, ist die Position unbesetzt. Eine von Hand
  angelegte Abteilung, die nur für eine Rolle steht (keine Unterabteilung, höchstens eine Person), lässt sich
  unter „Bearbeiten“ mit **In Position umwandeln** umstellen; von selbst geschieht das nicht.
- **Bearbeiten** (Redakteure und Administratoren; ein leeres Organigramm öffnet sich gleich so): Der ganze
  Aufbau bleibt stehen, ein Klick auf einen Kasten wählt ihn nur aus. Oben steht die Leiste **Hinzufügen**: Art
  wählen (Gesellschaft, Abteilung, Stelle / Person, Geschäftsführung, Position), Name eintragen, Eingabetaste – der Eintrag
  entsteht unter dem gewählten Kasten, und der Cursor steht wieder im Feld für den nächsten. Bei einer Stelle
  gibt es zwei Felder (Stelle und Person; ohne Person ist sie unbesetzt), vorhandene Stellen werden
  vorgeschlagen; ist eine Stelle gewählt, kommt die nächste Person direkt dazu. Das Feld Person schlägt alle
  bekannten Personen vor, auch die aus Microsoft 365 oder Active Directory: Eine Person aus dem Verzeichnis wird
  damit in diese Abteilung und Stelle eingeordnet und bleibt dort auch nach dem nächsten Abgleich; Name, E-Mail,
  Telefon und Standort kommen weiter aus dem Verzeichnis. „entfernen“ überlässt sie wieder dem Verzeichnis.
  Ist kein Verzeichnis angebunden, führt „Verzeichnis anbinden“ unter der Überschrift zu den Anbindungen.
  „Mehrere auf einmal“ nimmt eine Liste, ein Eintrag je Zeile (`Name | Quote`, `Stelle: Name, Name`). Der gewählte
  Kasten lässt sich in der
  Leiste löschen, wenn er von Hand angelegt ist; umbenennen, Reihenfolge und alles Weitere stehen darunter.
  Eine Bezeichnung wie „Leitung IT“ macht die Person zur Leitung der Abteilung, solange keine eingetragen ist.
  Wer schon als Geschäftsführung eingetragen ist und dann eine Stelle in einer Abteilung bekommt, bleibt eine
  Person. Von Hand angelegte Abteilungen dürfen in verschiedenen Gesellschaften gleich heißen (in Auswahllisten
  steht die Gesellschaft dabei).
- **Mitarbeitende**: Eine Abteilung zählt ihre Personen und die ihrer Unterabteilungen, eine Gesellschaft die
  ihrer Abteilungen, ihrer Geschäftsführung, ihrer Positionen und ihrer Töchter – jede Person einmal, unbesetzte
  Stellen und Positionen nicht.
- **Unternehmensgruppe**: Gesellschaften stehen als eigene Kästen über ihren Abteilungen, Tochtergesellschaften
  unter der Muttergesellschaft; die Beteiligungsquote (optional) steht an der Verbindung. Eine Abteilung gehört
  zur Gesellschaft, die bei ihr eingetragen ist, sonst zu der ihrer Oberabteilung. Ein Klick auf eine
  Gesellschaft zeigt Beteiligungen, Abteilungen, die Prozesse nur für diese Gesellschaft und den Weg zu ihrer
  Prozesslandkarte. Ohne Gesellschaften sieht das Organigramm aus wie bisher.
- **Logo**: Beim Bearbeiten einer Gesellschaft lässt sich ein Logo hochladen (PNG, JPEG, GIF oder WebP, höchstens
  1 MB; SVG wird nicht angenommen, weil es Skripte tragen kann). Es steht im Kasten der Gesellschaft, in ihrer
  Detailansicht, in der Prozessübersicht und über ihrer Landkarte.
- **Fachliche Zuständigkeiten (Matrix)**, optional: Eine Abteilung kann fachlich für eine andere Abteilung oder
  eine Gesellschaft zuständig sein (z. B. die IT der Holding für die IT-Sicherheit einer Tochter). Sie erscheinen
  gestrichelt an der Abteilung („fachlich ⇢ 2“) und in beiden Detailansichten; die Linienstruktur bleibt davon
  unberührt.

- **Abgleich** (Verwaltung › Anbindungen › Organigramm): aus Microsoft 365 (Abteilung, Position, Standort,
  Vorgesetzter aus Entra ID; braucht „Mit Microsoft einrichten“) oder aus Active Directory (über das
  LDAP-Dienstkonto: `department`, `title`, `physicalDeliveryOfficeName`, `manager`, `company`). Ist eine Quelle
  gewählt, gleicht die Anwendung einmal täglich im Hintergrund ab, zur eingestellten Uhrzeit (Vorgabe 02:00,
  Ortszeit des Servers; leer heißt nur auf Knopfdruck). Dort stehen auch **Jetzt abgleichen**, der letzte Abgleich
  mit Ergebnis und Zahl der Änderungen, der nächste geplante Abgleich und nach einem Fehlschlag der Grund. Schlägt
  ein Abgleich fehl, bleibt das Organigramm, wie es war, und der nächste Versuch folgt nach einer Stunde. Auf der
  Organigramm-Seite steht „Abgeglichen aus … · Zeit“ (für Administratoren ein Verweis zur Anbindung, nach einem
  Fehlschlag mit Hinweis). Es läuft nie mehr als ein Abgleich zugleich (`app/syncjobs.py`, wie bei der
  Telefonliste). Gäste und deaktivierte Konten kommen nicht hinein.
- **Wie die Abteilungen entstehen**: je Wert im Feld „Abteilung“ eine Abteilung. Leitung ist, wer darin arbeitet
  und dessen Vorgesetzter nicht darin arbeitet; die Abteilung dieses Vorgesetzten ist die Oberabteilung. Die
  Gesellschaft einer Abteilung ist die der meisten ihrer Personen; Muttergesellschaft und Quote werden von Hand
  gepflegt.
- **Gesellschaft über die E-Mail-Domain**: Unter „Bearbeiten“ an einer Gesellschaft stehen ihre **E-Mail-Domains**
  (z. B. `firma.de`, mehrere mit Komma). Wer im Verzeichnis eine Adresse mit dieser Domain hat, gehört beim Abgleich
  zu dieser Gesellschaft, und damit auch seine Abteilung. Hat ein Konto kein Postfach und damit keine
  E-Mail-Adresse (etwa ein Administratorkonto ohne Lizenz), zählt die Domain seines Anmeldenamens. Das gilt vor der Angabe „Firma“ im Verzeichnis
  (`companyName` bzw. `company`), die sonst zählt; eine Domain gehört zu höchstens einer Gesellschaft. Nach dem
  Speichern läuft der Abgleich gleich an. Eine Gesellschaft, die an einer Abteilung von Hand festgelegt ist, bleibt.
- **Von Hand** (Redakteure und Administratoren): Gesellschaften, Abteilungen und Positionen anlegen (auch offene),
  Leitung, Oberabteilung und Gesellschaft fest vorgeben statt „aus dem Verzeichnis“, Stellvertretung, Standort,
  Aufgaben, fachliche Zuständigkeiten und verknüpfte Dokumente der Ablage pflegen. Das alles lässt der Abgleich
  stehen; Gesellschaften aus dem Verzeichnis behalten ihren Namen von dort. Wer im Verzeichnis fehlt, verschwindet beim
  nächsten Abgleich; eine Abteilung aus dem Verzeichnis nur, wenn sie leer ist und nichts von Hand daran hängt.
- **Benutzer vom Abgleich ausnehmen** (Verwaltung › Anbindungen › Organigramm): Unter „Nicht aufnehmen: Benutzer“
  stehen Teile von Anmeldename, E-Mail-Adresse oder Name, mit Komma getrennt (z. B. `admin, m365.`); wer dazu passt,
  kommt nicht ins Organigramm. „Konten ohne Lizenz nicht aufnehmen“ nimmt bei Microsoft 365 alle Konten ohne Lizenz
  aus, etwa solche, die nur der Administration dienen. Nach dem Speichern läuft der Abgleich gleich an; die Anbindung
  zeigt, wie viele ausgenommen sind, „Verbindung testen“ zeigt es schon vor dem Speichern. Wären alle ausgenommen,
  ändert der Abgleich nichts.
- **Einträge aus dem Verzeichnis entfernen**: Was aus Microsoft 365 oder Active Directory kommt, käme nach dem
  Löschen mit dem nächsten Abgleich zurück. „ausblenden“ (an der Person, in der Leiste „Hinzufügen“ und unter
  „Bearbeiten“ an Abteilung und Gesellschaft) nimmt den Eintrag deshalb dauerhaft aus dem Organigramm: Eine
  ausgeblendete Person fehlt in Diagramm, Listen und Auswahlfeldern und zählt nicht mehr als Leitung (die Abteilung
  bekommt die nächste aus dem Verzeichnis); eine ausgeblendete Abteilung verschwindet mit ihren Personen, ihre
  Unterabteilungen rücken nach oben. Beim Bearbeiten steht unter dem Diagramm „Ausgeblendet (n)“ mit „wieder
  anzeigen“. So lassen sich Dienstkonten, Sammelpostfächer oder Abteilungen fernhalten, die nicht ins Organigramm
  gehören. Von Hand Angelegtes wird wie bisher gelöscht.
- Ohne Quelle („nur von Hand“) wird das Organigramm ganz in der Anwendung gepflegt.

## Prozesse

Gibt es Gesellschaften, beginnt der Reiter **Prozesse** mit der **Prozessübersicht**: eine Karte je Gesellschaft
mit Logo und Zahl der Prozesse, dazu „Ganze Gruppe“; ein Klick öffnet die jeweilige Landkarte, „Übersicht“ führt
zurück. Ohne Gesellschaften öffnet sich gleich die Landkarte.

Die **Prozesslandkarte** zeigt je Prozesskategorie einen Abschnitt mit farbigem Rand, darin die Prozesse als
Karten und Prozessgruppen als Zwischenüberschrift; links derselbe Inhalt als Baum. Im Baum sind
Kategorien und Gruppen eingeklappt und zeigen ihre Zahl der Prozesse; ein Klick (oder Eingabe- bzw. Leertaste)
klappt sie auf, und der Browser merkt sich, was offen war. Immer offen ist der Weg zum gerade geöffneten Prozess;
bei einer Suche oder einem Filter nach Managementsystem klappt alles mit Treffern auf. Die Kategorien sind frei:
Vorgabe sind Führungs-, Kern- und Unterstützungsprozesse, der Administrator benennt sie um, färbt und sortiert sie
und legt weitere an („+ Kategorie“ unter der Landkarte oder „anpassen“ an der Kategorie). Auf der Karte stehen
Stand (freigegeben mit Version, Überprüfung fällig, Entwurf; Entwürfe sieht nur, wer Prozesse bearbeiten oder
freigeben darf, alle anderen lesen die freigegebene Fassung), Prozesseigner, Geltungsbereich und als farbige
Punkte die Managementsysteme, nach denen sich die Landkarte filtern lässt; ebenso nach Gesellschaft und Abteilung.
Die Suche findet Prozesse auch über Stellen und verknüpfte Dokumente. Fällige Überprüfungen stehen oben.

Der **Steckbrief** eines Prozesses zeigt in der **Sicht** die Schritte untereinander an einer Linie: je Schritt
eine Karte mit Nummer, Namen, Stellen und Beschreibung, darunter Eingang → Ausgang sowie Dokumente, Hilfsmittel und
Risiken. Über den Schritten lassen sich diese Angaben für alle Schritte aus- und einblenden; leere Angaben
erscheinen nicht. Daneben (auf schmalen Bildschirmen darunter) der Rahmen des Prozesses: Ziel und Zweck, Kennzahlen
mit Zielwert, Normen/Gesetze/Vorgaben, Risiken des ganzen Prozesses und zusätzliche Informationen. Weitere Reiter:
Ablauf, alle verknüpften Dokumente, die Historie der freigegebenen Versionen (jede lässt sich nachlesen) und die
Überprüfung. „PDF“ druckt den Steckbrief.

Der **Prozessbaum** (Kategorien › Gruppen › Prozesse) steht nicht auf der Seite, sondern in der Seitenleiste: Auf
allen Seiten der Prozesse klappt er unter dem Reiter „Prozesse“ auf. Der Name des Reiters führt zur Landkarte, der
Pfeil daneben klappt den Baum ein und aus (der Browser merkt sich das). Im Baum führt der Name einer Kategorie oder
Gruppe zur Landkarte mit nur diesem Ausschnitt: die Kategorie mit allen Gruppen und Prozessen darin bzw. die Gruppe
mit ihren Untergruppen. Der Baum bleibt dabei ganz; über dem Ausschnitt steht der Weg dorthin, „Alle Kategorien“
zeigt wieder die ganze Landkarte. Suche und Filter gelten im Ausschnitt weiter. Dieselben Verweise tragen Kategorie
und Gruppe im Pfad über dem Titel eines Prozesses. So haben Landkarte und Steckbrief die ganze
Breite. Auf dem Handy, wo die Seitenleiste eine Zeile ist, gibt es den Baum nicht; dort führt die Landkarte zu den
Prozessen.

- **Ablauf oder Teilprozesse**: Ein Prozess besteht aus Schritten. Sind sie ein Ablauf (erst dies, dann das),
  stehen sie in der Sicht untereinander an einer Linie. Besteht ein Prozess aus Teilprozessen, die für sich stehen
  (z. B. „IT“ aus „Daten sichern“, „Berechtigungen managen“, „Systeme überwachen“), legt man jeden Teilprozess als
  Schritt an und wählt beim Bearbeiten „Schritte anzeigen: nebeneinander“. Die Sicht zeigt dann je Teilprozess eine
  Spalte und je Angabe (Stellen, Eingang, Ausgang, Dokumente, Hilfsmittel, Risiken) eine Zeile über alle Spalten;
  der Rahmen des Prozesses steht darunter. Auf breiten Bildschirmen lässt sich zwischen beiden Darstellungen
  umschalten; schmal und im Druck stehen die Schritte immer untereinander. Faustregel: Was einen Eigner, eine
  Version und eine Überprüfung hat, ist ein Prozess; was darin geschieht, sind seine Schritte.
- **Teilprozess mit eigenem Ablauf**: Braucht ein Schritt selbst einen Ablauf, legt man dafür einen eigenen Prozess
  an und wählt ihn beim Bearbeiten des Schritts unter „Eigener Prozess“ aus. Der Name des Schritts führt dann
  dorthin, und der Einzelprozess zeigt oben „Teil von …“ als Weg zurück. Im Baum der Seitenleiste hängt er unter
  seinem Hauptprozess, und der Pfad über seinem Titel nennt den Hauptprozess; eine eigene Gruppe braucht es dafür
  nicht. Die Verknüpfung hält beim Umbenennen; wird
  der Einzelprozess gelöscht, steht der Schritt wieder für sich. Solange ein eigener Prozess hinterlegt ist, zeigt
  der Schritt **dessen Angaben** statt seiner eigenen, gepflegt wird also nur an einer Stelle: Stellen, Hilfsmittel,
  Risiken und Dokumente aller Schritte des Einzelprozesses (dazu dessen Risiken und Dokumente im Ganzen), als
  Ausgang alle Ausgänge seiner Schritte, als Eingang alle Eingänge, die keiner seiner Schritte selbst liefert, als
  Beschreibung sein Ziel und Zweck. Es gilt die zuletzt freigegebene Fassung des Einzelprozesses (am Namen steht
  „v2“); ist noch nichts freigegeben, sein Entwurf („Entwurf“). Eine freigegebene Fassung des Hauptprozesses hält
  fest, was bei ihrer Freigabe galt. Die eigenen Angaben des Schritts bleiben gespeichert und gelten wieder, wenn die
  Auswahl entfernt wird; im Risikoregister und im Organigramm zählen sie so lange nicht. Hat der Einzelprozess einen
  Ablauf, steht am Schritt der Knopf **Ablauf**: Er zeigt das Diagramm in einem Fenster über dem Steckbrief, ohne die
  Seite zu verlassen („Zum Prozess“ führt hinein, Esc oder ein Klick daneben schließt).
- **Stellen und Organigramm**: Gibt es im Organigramm eine Position, eine Stelle einer Abteilung oder eine
  Geschäftsführung mit dem Namen einer Stelle eines Schritts, führt die Stelle im Steckbrief dorthin. Beim Bearbeiten
  eines Schritts lassen sich Stellen aus dem Organigramm hinzufügen (Feld unter „Stellen“). Umgekehrt steht im
  Organigramm im Steckbrief einer Stelle oder Position unter „Beteiligt an“, in welchen Prozessen sie vorkommt.
  Verglichen wird der Name; eine Stelle ohne Gegenstück bleibt Text.
- **Schnittstellen**: Trägt ein Eingang oder Ausgang eines Schritts den Namen eines anderen Prozesses, ist er im
  Steckbrief ein Verweis dorthin. Der Rahmen des Prozesses nennt unter „Schnittstellen“, von welchen Prozessen er
  etwas erhält und an welche er liefert, auch dann, wenn nur der andere Prozess ihn nennt.
- **Risikoregister** (Knopf auf Übersicht und Landkarte): alle Risiken aller Prozesse im aktuellen Stand an einer
  Stelle, die schwersten zuerst, mit Maßnahme, Prozess und Schritt. Filter nach Stufe und „nur ohne Maßnahme“
  zeigen, wo noch etwas offen ist. Die Risiken des ganzen Prozesses stehen ohne Bewertung darin.
- **Kategorien und Systeme** (Administratoren, Knopf auf der Landkarte): Prozesskategorien anlegen, umbenennen,
  umfärben und sortieren (löschen nur, wenn leer); Managementsysteme anlegen, umbenennen,
  umfärben, sortieren und löschen (die Zuordnung verschwindet dann bei allen Prozessen; freigegebene Fassungen
  bleiben unverändert). Prozessgruppen unter Führung, Kern oder Unterstützung anlegen, auch verschachtelt
  (z. B. Unterstützung › IT › Netzwerk); beim Löschen rücken Prozesse und Untergruppen eine Ebene nach oben. Der
  Prozess wird über „Einordnung“ einem Bereich oder einer Gruppe zugeordnet.
- **Geltungsbereich**: Ohne Auswahl gilt ein Prozess global, also für die ganze Unternehmensgruppe, sonst nur für
  die angekreuzten Gesellschaften und Abteilungen. Die Landkarte einer Gesellschaft zeigt die globalen Prozesse,
  ihre eigenen und die ihrer Abteilungen; die einer Abteilung die globalen, die ihrer Gesellschaft, ihre eigenen
  und die ihrer Oberabteilungen. Im Organigramm führt „Prozesse dieser Abteilung“ dorthin. **Variante ableiten** kopiert den aktuellen Stand (Schritte, Ablauf, Dokumente) für
  eine Gesellschaft als Entwurf mit eigener Freigabe und Version; je Gesellschaft gibt es höchstens eine Variante.
  In der Landkarte dieser Gesellschaft ersetzt die Variante den Ausgangsprozess, in der Ansicht „Ganze Gruppe“
  steht beim Ausgangsprozess die Zahl seiner Varianten.
- **Bearbeiten** dürfen nur Administratoren. Listen werden zeilenweise eingegeben, Kennzahlen als
  `Name | Ziel | gemessen`, Risiken eines Schritts als `mittel: Text | Maßnahme` (Stufe niedrig, mittel oder hoch; nach dem senkrechten
  Strich die Maßnahme dagegen, sie steht im Steckbrief unter dem Risiko). Stufe und Maßnahme dürfen fehlen: Ein
  Risiko ohne Stufe gilt als noch nicht bewertet und steht im Risikoregister am Ende. Jede Änderung macht den Prozess zum
  Entwurf.
- **Freigeben** dürfen Administratoren, sobald Ziel und Zweck und ein Schritt da sind. Die Version steigt, der
  Steckbrief wird als Fassung gespeichert, und der erste Überprüfungstermin entsteht (Turnus, Vorgabe 12 Monate).
- **Überprüfung**: Zwei Wochen vor dem Termin gilt der Prozess als „Überprüfung fällig“. „Als überprüft
  eintragen“ setzt den nächsten Termin und steht im Protokoll; der Inhalt bleibt freigegeben.
- Der Prozesseigner zeigt den Prozess im Organigramm unter „Verantwortlich für“.
- **Ablauf**: Elemente (Start, Schritt, Entscheidung, Ende) mit Bahn (Rolle), Text, Zusatz und Beschreibung in
  ihrer Reihenfolge pflegen; ohne Angabe geht es zum nächsten Element, eine Entscheidung hat „ja“ und „nein“. Ein
  Element lässt sich einem Schritt der Prozesskette zuordnen; dann zeigt das Diagramm dessen Eingang, Ausgang und
  Dokumente. Hat dieser Schritt einen eigenen Prozess, führt der Kasten im Diagramm dorthin (Pfeil in der Ecke); so
  geht es Ebene für Ebene tiefer. Das Bahnendiagramm zeichnet die Anwendung daraus (Bahnen untereinander, Elemente
  von links nach rechts, Rücksprünge unten entlang; überspringt eine Verbindung ein Element derselben Bahn, läuft
  sie außen herum, „nein“ unten, sonst oben).
- **Suche und KI**: Jeder freigegebene Prozess steht als Dokument der Quelle „Prozesse“ in der Suche (Steckbrief,
  Schritte und Ablauf in Abschnitten); Entwürfe nicht. Eine Variante trägt ihre Gesellschaft im Namen, etwa
  „IT (Service GmbH)“. Ein Treffer öffnet den Steckbrief. Die Quelle ist für alle
  Angemeldeten sichtbar und lässt sich in der Suche wie jede andere an- und abwählen.

## Dokumente öffnen

Ein Klick auf einen Treffer (auch auf eine Quelle der KI-Antwort und in der Ablage) öffnet das Dokument:

| Art | öffnet |
|---|---|
| Datei aus Microsoft 365 | in Microsoft 365, Office-Dateien in Office für das Web |
| PDF | im Browser, auf der Seite des Treffers |
| Text, Markdown | im Browser |
| Word, Excel, PowerPoint | als Datei mit ihrem richtigen Typ: Der Browser bietet „Öffnen“ an. In Chrome und Edge lässt sich im Download-Menü „Dateien dieses Typs immer öffnen“ wählen; danach geht die Datei mit einem Klick in Word, Excel oder PowerPoint auf. |
| HTML und alles andere | als Datei; HTML wird nie im Browser dargestellt |

Für Dateien einer Freigabe über SMB zeigt der Treffer zusätzlich den Pfad wie im Windows-Explorer
(`\\server\freigabe\ordner\datei.docx`) mit „Pfad kopieren“. Im Explorer eingefügt, öffnet sich die Datei
direkt vom Dateiserver, mit den Rechten des Benutzers dort und zum Bearbeiten. Einen Link, der das mit einem
Klick tut, lassen die Browser nicht zu.

## Überprüfungen und Mitteilungen

Für jedes Dokument der Ablage kann ein Redakteur eine turnusmäßige Überprüfung einrichten: Turnus in
Monaten, verantwortliche Person, nächster Termin. Die Seite „Überprüfungen“ zeigt jedem seine eigenen,
Redakteuren und Administratoren alle, nach Termin geordnet.

- `REVIEW_NOTICE_DAYS` Tage vor dem Termin bekommt die verantwortliche Person eine Mitteilung, bei
  Überfälligkeit eine weitere und danach alle `REVIEW_OVERDUE_REPEAT_DAYS` Tage eine Erinnerung.
- „Überprüft“ darf die verantwortliche Person oder ein Redakteur eintragen, mit optionaler Bemerkung. Der
  nächste Termin ist das Datum der Überprüfung plus Turnus. Jede Überprüfung steht im Protokoll.
- Gibt es die verantwortliche Person nicht mehr oder ist sie gesperrt, gehen die Mitteilungen an alle
  Administratoren.
- **Prüfer**: Die verantwortliche Person (oder ein Redakteur) trägt in der Liste unter „Prüfer festlegen“
  weitere Personen ein, die das Dokument prüfen sollen. Prüfer bekommen eine Mitteilung, wenn sie eingetragen
  werden, sehen das Dokument unter ihren Überprüfungen und werden bei anstehender und überfälliger Überprüfung
  wie die verantwortliche Person benachrichtigt, solange sie noch nicht geprüft haben. Mit „Als geprüft melden“
  vermerkt ein Prüfer seine Prüfung samt Bemerkung; die verantwortliche Person erfährt es und trägt am Ende
  „Überprüft“ ein. Damit beginnt der nächste Turnus, und die Vermerke der Prüfer sind wieder offen.
- Mitteilungen erscheinen immer in der Anwendung. Ist ein Mailserver eingetragen (Verwaltung › Anbindungen ›
  Mitteilungen oder `SMTP_HOST`/`SMTP_FROM` in `.env`) und hat der Benutzer eine E-Mail-Adresse, gehen sie
  zusätzlich per E-Mail hinaus, gesammelt alle `NOTIFY_INTERVAL_MINUTES` Minuten (Standard 15). Die Adresse
  trägt jeder unter „Mein Konto“ selbst ein, Administratoren auch unter Benutzer; aus Microsoft 365
  übernommene Benutzer bringen sie mit.
- „Testmitteilung an mich“ unter E-Mail-Versand schickt sofort eine E-Mail an die eigene Adresse und zeigt das
  Ergebnis: verschickt, keine Adresse am Konto, oder warum der Server ablehnt (Anmeldung, Absender,
  Empfänger, nicht erreichbar).

Überprüfungen gibt es für Dokumente der Ablage, nicht für Dateien aus Freigaben.

## Freigaben einbinden

Am einfachsten wird eine SMB-Freigabe unter Verwaltung › Anbindungen › Quellen bei „Freigabe hinzufügen“ eingetragen: Pfad
(`\\server\freigabe\ordner`), Benutzer, Domäne und Kennwort. App und Indexer melden sich dann selbst am
Dateiserver an und lesen nur; das Kennwort liegt verschlüsselt in der Datenbank (Schlüssel: `SETTINGS_KEY`).
Aufgenommen wird nur, was sich verbinden lässt. Unter „Zugang“ lassen sich die Angaben später ändern.

Alternativ kann jeder Unterordner von `SHARES_DIR` aufgenommen werden, etwa eine Freigabe, die auf dem Server
nur lesend eingehängt ist, zum Beispiel über `/etc/fstab`:

```
//dateiserver/Freigabe  /pfad/zu/shares/Freigabe  cifs  ro,credentials=/root/.smb-zugang,iocharset=utf8,file_mode=0444,dir_mode=0555,nofail,_netdev  0  0
```

Die Zugangsdaten liegen in einer Datei mit Rechten 600 außerhalb des Repos. Die Anwendung schreibt nie in
eine Freigabe. Freigaben sind über die Suche und im Reiter Dokumente erreichbar.

Fehlen bei einem Abgleich plötzlich mehr als 20 % der bekannten Dateien (und mehr als 20), löscht der Indexer nichts und
meldet einen Fehler: So räumt eine nicht eingehängte Freigabe den Index nicht leer. Ist der Dateiserver nicht
erreichbar oder das Kennwort falsch, endet der Abgleich mit einer Meldung und ändert ebenfalls nichts.

Eine eingehängte Freigabe lässt sich unter „Zugang“ auf SMB umstellen. Liegen dort dieselben Dateien, bleibt
der Index erhalten; nichts wird neu gelesen.

**Freigabe entfernen**: Unter Verwaltung › Anbindungen › Quellen hat jede Freigabe den Knopf „Entfernen“. Er löscht die
Quelle mit ihrem gespeicherten Zugang und alles, was die Anwendung dazu angelegt hat: die Dokumente im Index mit
Abschnitten und Vektoren, Rechte, Aufträge, Abgleiche und die Verknüpfungen aus Organigramm, Prozessen und
Bereichen. Die Dateien auf dem Server fasst das nicht an. Danach räumt die Anwendung die Datenbank im Hintergrund
auf (`VACUUM ANALYZE`), damit der Platz wieder genutzt wird und die Suche schnell bleibt. Ein eingehängter Ordner
steht anschließend wieder unter den neuen Freigaben zur Auswahl; eine SMB-Freigabe lässt sich neu eintragen. Wer
eine Freigabe nur vorübergehend aus der Suche nehmen will, schaltet sie stattdessen aus.

## Dateien aus Microsoft 365

SharePoint-Seiten, die Dateien der Teams und das OneDrive aller Benutzer lassen sich mit indexieren
(Verwaltung › Anbindungen › Quellen › Dateien aus Microsoft 365; beides einzeln einschaltbar, mit „Verbindung testen“).
Voraussetzung ist „Mit Microsoft einrichten“ ([ANMELDUNG.md](ANMELDUNG.md)); die App-Registrierung liest damit
nur. Bei Einrichtungen vor 0.8.0 trägt „Schlüssel erneuern“ die nötigen Leserechte nach. Die Dateien selbst
bleiben in Microsoft 365: Der Indexer lädt jede nur kurz zum Lesen herunter und speichert Text und Abschnitte.

- Der Indexer findet alle Seiten und ihre Dokumentbibliotheken, ohne persönliche OneDrive-Seiten und ohne die
  ausgenommenen. Er holt je Bibliothek nur die Änderungen seit dem letzten Abgleich und liest regelmäßig alle
  Rechte neu (Vorgabe: alle 7 Tage).
- **OneDrive**: Der Indexer liest das OneDrive jedes aktiven Mitglieds des Mandanten, ohne Gäste, ohne
  deaktivierte und ohne ausgenommene Benutzer (Teil von Anmeldename, E-Mail-Adresse oder Name). Wer noch nie
  OneDrive benutzt hat, hat keins und wird übersprungen. Den Inhalt eines OneDrive findet nur sein Besitzer und
  wem er ihn ausdrücklich freigegeben hat (Person, Gruppe oder „Jeder außer externen Benutzern“). Benutzer A
  findet also nichts aus dem OneDrive von Benutzer B. Ein Link „für alle in der Organisation“ zählt dabei nicht:
  Mit ihm teilt man meist mit einzelnen Kollegen, und auch Microsoft zeigt die Datei nur dem, der den Link hat.
  Verlässt jemand das Unternehmen oder wird ausgenommen, verschwinden seine Dateien beim nächsten Abgleich aus
  dem Index.
- Beim ersten Abgleich liest der Indexer jede Datei und ihre Rechte einzeln. Bei vielen Benutzern dauert das
  Stunden; Microsoft bremst dabei, und der Indexer wartet so lange wie verlangt.
- **Rechte je Datei**: Jeder findet nur, was er in Microsoft 365 öffnen darf, auch Administratoren der
  Anwendung. Übernommen werden Benutzer, Entra- und Microsoft-365-Gruppen (Teams), Freigaben für die ganze
  Organisation (in SharePoint und Teams auch Freigabelinks dafür) sowie Besitzer und Mitglieder von Seiten, die
  zu einer Microsoft-365-Gruppe gehören. Die Gruppen eines Benutzers holt die Anwendung bei der Anmeldung mit
  Microsoft und bei jedem Abgleich, auch über mehrere Stufen. Wer sich nicht mit Microsoft anmeldet, sieht keine
  Dateien aus Microsoft 365.
- **Gäste** des Mandanten zählen nicht zur Organisation: Sie finden nur, was ihnen selbst oder ihren Gruppen
  freigegeben ist, wie in Microsoft 365.
- Was sich nicht auflösen lässt (Besuchergruppen, eigene SharePoint-Gruppen, externe Benutzer), gibt
  niemandem Zugriff. Die Übersicht der Verwaltung zählt Dateien, die deshalb für niemanden sichtbar sind.
- Treffer öffnen sich in Microsoft 365; dort prüft Microsoft die Rechte noch einmal.
- Die Übersicht der Verwaltung zeigt je Quelle Bibliotheken bzw. OneDrive-Speicher, Dateien und den letzten
  Abgleich; ausgeschaltet heißt die Quelle dort „aus“.
- Vor dem Einschalten von OneDrive klären, ob das mit Datenschutz und Betriebsrat abgestimmt ist: Auch wenn
  jeder nur seine eigenen und ihm freigegebenen Dateien findet, liegt der Text aller OneDrives im Index.

## Indexer

- Ein Upload wird sofort vorgemerkt und kommt vor dem Abgleich großer Freigaben dran.
- Freigaben werden alle `SCAN_INTERVAL_MINUTES` Minuten, Microsoft 365 nach der Einstellung „Abgleich alle …
  Minuten“ (Standard 60) und beides auf Knopfdruck in der Verwaltung abgeglichen; neu gelesen wird nur, was
  sich geändert hat.
- Stürzt der Indexer an einer Datei ab, versucht er sie einmal erneut und vermerkt sie dann als Fehler. Die
  Liste steht in der Verwaltung, mit Schaltfläche zum erneuten Versuch.
- Rechenzeit und Speicher lassen sich in `.env` begrenzen (`INDEXER_THREADS`, `INDEXER_CPUSET`,
  `INDEXER_MEM_LIMIT`, `OCR_ENABLED`).

## Sicherheit

- Kennwörter als Argon2id; Sitzungen auf dem Server, im Cookie steht nur ein Zufallswert
- Bei Anmeldung über das Verzeichnis sieht oder speichert die Anwendung kein Kennwort (OpenID Connect) bzw.
  speichert es nicht (LDAP)
- CSRF-Schutz für alle schreibenden Anfragen
- Kennwörter und Schlüssel aus der Verwaltung (Freigaben, Verzeichnis, Microsoft 365, E-Mail, KI) liegen
  verschlüsselt in der Datenbank und werden nie wieder angezeigt; das Änderungsprotokoll enthält nur die Namen
  der Einstellungen
- Der Zugriff des Microsoft-Administrators bei „Mit Microsoft einrichten“ wird nur für diesen Vorgang genutzt
  und nicht gespeichert; die angelegte App-Registrierung liest nur
- Sperre nach wiederholten Fehlversuchen bei der Anmeldung
- Hochgeladene und eingebundene HTML-Dateien werden nie im Browser gerendert, sondern heruntergeladen
- Suchanfragen stehen nur in der Tabelle `query_log`, nicht in den Container-Logs
- Die KI bekommt nur Abschnitte, die der angemeldete Benutzer sehen darf; läuft die Antwort-KI außer Haus,
  zeigt die Oberfläche das an ([KI.md](KI.md))
- Die Anwendung selbst spricht kein HTTPS. Für den Zugriff von außerhalb des eigenen Netzes gehört ein
  Reverse-Proxy mit TLS davor; dann `COOKIE_SECURE=true` und `APP_BIND=127.0.0.1` setzen.

## Fremdsoftware

Eingebundene Schriften und Skripte samt Lizenzen: [app/web/static/vendor/README.md](app/web/static/vendor/README.md).
Das Indexer-Image enthält die Modelle für Seitenaufbau und Tabellen von Docling, Tesseract mit den
Sprachpaketen Deutsch und Englisch und den Tokenizer von BAAI/bge-m3 (MIT-Lizenz). Die Modelle der lokalen KI
lädt `scripts/fetch_models.py` von huggingface.co; ihre Lizenzen stehen auf den dort genannten Modellseiten.
