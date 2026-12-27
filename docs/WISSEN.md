# Wissen: Suche, Dokumente, Organigramm, Prozesse, Überprüfungen, Kenntnisnahme, Maßnahmen

Was die Reiter der Gruppe **Wissen** in der Seitenleiste tun. Die Reiter der Gruppe Intranet (Start, Nachrichten,
Bereiche, Umfragen, Anträge, Telefonliste, Dateneigentümer, IT-Infrastruktur) beschreibt [INTRANET.md](INTRANET.md); wie
Quellen angebunden werden, [QUELLEN.md](QUELLEN.md); wer was darf, [BERECHTIGUNGEN.md](BERECHTIGUNGEN.md).

## Fragen & Suchen

Die Suche geht über Inhalt, Dateiname und Ordner aller Quellen, die die angemeldete Person sehen darf: Ablage,
Freigaben, Microsoft 365, Seiten der Bereiche, freigegebene Prozesse, Nachrichten, Telefonliste, Organigramm,
laufende Umfragen und Antragsformulare, Dateneigentümer und IT-Infrastruktur ([QUELLEN.md](QUELLEN.md), „Angaben aus dem Produkt“). Jeder Treffer zeigt die Fundstelle. Ohne KI ist es
eine Volltextsuche; mit zugeschalteter KI kommen Bedeutungssuche, Reranking und eine Antwort mit Quellenangabe
dazu ([KI.md](KI.md)). Die Quellen lassen sich in der Suche an- und abwählen.

### Treffer öffnen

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

### Auswertung der Suche

Mit dem Recht „Auswertung der Suche ansehen“ (Vorgabe: nur Administratoren; es lässt sich wie jedes Recht an Gruppen
und einzelne Personen vergeben) zeigt die Suchseite den Knopf „Auswertung“. Die Seite wertet das Suchprotokoll für
7, 30, 90 Tage oder ein Jahr aus:

- **Ohne Treffer**: Anfragen, zu denen die Suche nichts fand. Hier fehlt Wissen im Bestand, oder es heißt dort
  anders.
- **Nicht hilfreich bewertet**: Anfragen mit der Rückmeldung „nicht hilfreich“.
- **Häufigste Suchen** mit der mittleren Zahl der Treffer.

Gleiche Anfragen zählen zusammen (Groß- und Kleinschreibung egal). Gezeigt werden Summen: wie oft und von wie vielen
Personen gesucht wurde, nie von wem. Die Anfragen selbst stehen im Klartext da; wer das Recht bekommt, sieht also,
wonach gesucht wird. Ein Klick auf eine Anfrage stellt sie selbst.

## Dokumente

- **Ablage** ganz oben: Jeder Hauptordner ist eine Karte; aufgeklappt links der Ordnerbaum, rechts die Dateien des
  gewählten Ordners. Wer „Dokumente hochladen und bearbeiten“ darf (Vorgabe: Redakteure), legt Hauptordner oben an; „Bearbeiten“ an einem Ordner
  bietet Hochladen, Unterordner, Umbenennen, Löschen und je Dokument Ersetzen, Verschieben, Überprüfung und
  Löschen. Die alte Adresse `/ablage` leitet hierher. Administratoren schränken dort unter „Sichtbar für“ einen
  Ordner auf Abteilungen ein; wer nicht dazugehört, sieht ihn nicht ([QUELLEN.md](QUELLEN.md), Sichtbarkeit).
- **Fassungen, Entwurf und Verantwortlicher.** Jedes Ersetzen legt eine neue Fassung an; die früheren bleiben
  erhalten. Unter „Bearbeiten“ stehen sie am Dokument unter „Fassungen“ zum Herunterladen (für alle, die Dokumente
  bearbeiten oder Überprüfungen einrichten dürfen, und für den Verantwortlichen; wer an der Überprüfung beteiligt
  ist, lädt geltende Fassung und Entwurf auf der Seite der Überprüfung herunter). Ein Dokument kann eine
  verantwortliche Person haben („Ändern“ › „Verantwortlich“); sie gibt Entwürfe frei und ist auch für die
  Überprüfung des Dokuments verantwortlich – es gibt je Dokument nur eine. Beim Ersetzen lässt sich die neue Fassung
  „als Entwurf, bis zur Freigabe“ ablegen: Suche, KI und „Öffnen“ zeigen weiter die bisherige Fassung, der
  Verantwortliche bekommt eine Mitteilung und gibt den Entwurf im Ordner frei oder verwirft ihn (auch
  Administratoren dürfen das; zu Entwürfen der Prüfenden siehe „Überprüfungen und Mitteilungen“). Solange ein Entwurf wartet, lässt sich das Dokument nicht an ihm vorbei ersetzen. So
  entstehen auch die Entwürfe von Dateien, die aus einer Freigabe übernommen sind ([QUELLEN.md](QUELLEN.md),
  „Dateien einer Freigabe in die Ablage übernehmen“).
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
| nichts („Gesamt“) | den ganzen Aufbau |
| eine Gesellschaft | nur diese Gesellschaft mit dem, was unter ihr steht |
| eine Abteilung | nur diese Abteilung und alles darunter |
| eine Stelle oder Position | die Abteilung bzw. Gesellschaft darüber und darunter nur diese Stelle mit ihren Personen |

Aufgeklappt sind so viele Ebenen, wie in den Ausschnitt passen (beim Einpassen noch lesbar verkleinert, sonst in
der gewählten Zoomstufe), mindestens zwei. Das richtet sich nach dem Fenster: Wird es größer oder kleiner, wechselt
ins Vollbild oder schließt den Steckbrief, klappt das Bild entsprechend weiter auf oder zu. Wer die Ebenen mit „−“
und „+“ wählt oder im Bild selbst auf- oder zuklappt, behält seine Ansicht, bis er einen anderen Ausschnitt wählt.
Ohne JavaScript und in der Schnittstelle bleibt es bei zwei Ebenen (bei einer Abteilung: allen).

Der Pfad über dem Diagramm führt nach oben bis „Gesamt“. „Ebenen“ oben rechts nennt, wie viele Ebenen gerade zu
sehen sind, gezählt ab der Spitze des Ausschnitts; die Zahl geht mit, wenn
man im Bild auf- oder zuklappt. „−“ zeigt eine Ebene weniger, „+“ eine mehr, bis nichts Tieferes mehr da ist. Jeder
neu gewählte Knoten beginnt wieder mit seiner Vorgabe. Die Angaben zum gewählten Knoten (Leitung, Stellvertretung, Mitarbeitende, Standort, Gesellschaft, Aufgaben,
fachliche Zuständigkeiten, Dokumente und Prozesse, dazu „KI fragen“ und beim Bearbeiten die Formulare) stehen als
**Steckbrief** in einem Fenster über dem Diagramm, oben rechts. Es lässt sich mit „×“ schließen und mit
„Steckbrief“ in der Leiste des Diagramms wieder öffnen; ist Platz, steht das Diagramm daneben statt darunter. Auf
schmalen Bildschirmen (unter 1024 px) und im Druck steht der Steckbrief als Block unter dem Diagramm. Beim Bearbeiten bleibt der ganze Aufbau stehen. Dazu die Ansichten **Personen**
(Position, Abteilung, Standort, Kontakt) und **Standorte** sowie eine Suche nach Person, Abteilung, Position,
Gesellschaft oder Tätigkeitsfeld mit Treffern zum Anklicken. Personen zeigen im Steckbrief ihre Tätigkeitsfelder,
Abteilungen ihre Anlaufstelle (z. B. „IT-Support“); wer sie pflegt, steht in
[INTRANET.md](INTRANET.md#tätigkeitsfelder-und-anlaufstelle).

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
- **Kompakte Anordnung**: Kinder ohne eigene Unterknoten (Stellen, Positionen, Abteilungen ohne Stellen) stehen
  nebeneinander. Wäre ein Baum breiter als 16 Spalten (`MAX_COLUMNS` in `app/web/org_pages.py`), stehen sie als
  Liste untereinander, die größten Gruppen zuerst, bis er passt; reicht das nicht, hängen seine tieferen Ebenen als
  eingerückte Liste unter ihrem Knoten. Das richtet sich nach dem ganzen Aufbau, nicht danach, was gerade
  aufgeklappt ist.
- **Als PDF exportieren** (Druckansicht des Browsers): „A4 quer“ oder „A3 quer“, das passende Format ist als
  „empfohlen“ markiert. Gedruckt wird immer das ganze Diagramm auf eine Seite, unabhängig von Zoom und Ausschnitt,
  so wie es gerade auf- und zugeklappt ist. Ein sehr großes, ganz aufgeklapptes Diagramm wird dabei klein; weniger
  Ebenen oder eingeklappte Zweige machen es lesbar.

- **Stellen**: Alle Personen einer Abteilung mit derselben Bezeichnung bilden eine Stelle (z. B.
  „Systemadministration“ mit fünf Personen); die Stelle der Leitung steht vorn und ist farblich abgesetzt. Ein
  Klick auf eine Stelle zeigt ihre Personen mit Kontakt. Die Geschäftsführung einer Gesellschaft steht im Kasten
  der Gesellschaft und als Stelle darunter.
- **Eine Person an mehreren Stellen**: An jede Stelle – aus dem Verzeichnis oder von Hand angelegt –, an jede
  Position und in jede Geschäftsführung lässt sich jede Person setzen: Stelle, Position, Abteilung oder
  Gesellschaft anklicken und im Steckbrief unter **Person hinzufügen** die Person aus der Liste wählen (beim
  Bearbeiten geht dasselbe in der Leiste „Hinzufügen“). Ein Name, den es noch nicht gibt, legt die Person von Hand
  an. Gemeint ist die gewählte Person, nicht ihr Name: Zwei Personen dürfen gleich heißen, die Liste zeigt zu jeder
  Stelle, Abteilung und E-Mail. Wer einen solchen Namen nur eintippt, bekommt die Meldung „Mehrfach vorhanden,
  bitte in der Liste wählen“, und nichts wird eingetragen.
  Eine Person aus dem Verzeichnis behält dabei ihren Platz und steht zusätzlich an der neuen Stelle – sie hat dann
  eben zwei Stellen; gezählt wird jede Person einmal. **Der Abgleich ändert an Einträgen von Hand nichts:**
  Liefert das Verzeichnis die Abteilung A mit X und Y, kommt Z von Hand dazu, und wechseln X und Y im Verzeichnis
  nach B, dann steht danach A mit Z und B mit X und Y. Die Abteilung A bleibt stehen, solange von Hand etwas an ihr
  hängt. Im Steckbrief der Stelle steht bei einer zusätzlichen Person **entfernen** (nur dieser Eintrag geht, ihr
  Platz bleibt) und **nur hier** (die Stelle wird ihr Platz, an der bisherigen steht sie nicht mehr, auch nach dem
  Abgleich). Eine von Hand angelegte Person ohne Platz (etwa nur Geschäftsführung) bekommt ihn mit dem ersten
  Eintrag. Für Zielgruppen, Genehmigungen und den Sprung aus der Telefonliste zählt der Platz der Person, nicht
  eine weitere Stelle (nur der Sprung aus der Telefonliste führt ohne eigenen Platz zur ersten Stelle von Hand). Bringt der Abgleich jemanden genau an eine Stelle, an der er zusätzlich steht,
  steht er dort einmal.
- **Positionen**: Eine Position ist eine einzelne Rolle ohne eigene Abteilung (z. B. Inhaber, Datenschutz,
  Ersthelfer, eine Stabsstelle) mit beliebig vielen Personen; ohne Person steht sie als „unbesetzt“ da. Sie hängt
  unter einer Gesellschaft, unter einer Abteilung oder steht ganz oben, hat nichts unter sich und ist im Baum und
  im Bild rund und grün mit einem Personen-Zeichen. Angelegt wird sie in der Leiste „Hinzufügen“ (Bezeichnung und
  Person) oder über „Mehrere auf einmal“ (`Bezeichnung: Name, Name`). Ein Klick zeigt ihre Personen mit Kontakt
  und „entfernen“, darunter das Feld „Person hinzufügen“ (beim Bearbeiten nimmt auch die Leiste weitere auf:
  „Hinzufügen zur Position“). Unter „Bearbeiten“ lassen sich Bezeichnung, Platz („Gehört zu“) und
  Reihenfolge ändern und die Position löschen. Die Suche
  findet sie über Bezeichnung und Personen. Der Abgleich lässt Positionen stehen: Der Name einer Person kommt weiter
  aus dem Verzeichnis; fehlt sie dort oder ist sie deaktiviert, steht sie nicht mehr an der Position. Eine von Hand
  angelegte Abteilung, die nur für eine Rolle steht (keine Unterabteilung, höchstens eine Person), lässt sich
  unter „Bearbeiten“ mit **In Position umwandeln** umstellen; von selbst geschieht das nicht.
- **Bearbeiten** (mit dem Recht „Organigramm bearbeiten“, Vorgabe: Redakteure; ein leeres Organigramm öffnet sich gleich so): Der ganze
  Aufbau bleibt stehen, ein Klick auf einen Kasten wählt ihn nur aus. Oben steht die Leiste **Hinzufügen**: Art
  wählen (Gesellschaft, Abteilung, Stelle / Person, Geschäftsführung, Position), Name eintragen, Eingabetaste – der Eintrag
  entsteht unter dem gewählten Kasten, und der Cursor steht wieder im Feld für den nächsten. Bei einer Stelle
  gibt es zwei Felder (Stelle und Person; ohne Person ist sie unbesetzt), vorhandene Stellen werden
  vorgeschlagen; ist eine Stelle oder eine Position gewählt, kommt die nächste Person direkt dazu. Das Feld Person
  schlägt alle bekannten Personen vor, auch die aus Microsoft 365 oder Active Directory; Name, E-Mail, Telefon und
  Standort einer Person aus dem Verzeichnis kommen weiter von dort (siehe „Eine Person an mehreren Stellen“).
  Ist kein Verzeichnis angebunden, führt „Verzeichnis anbinden“ unter der Überschrift zu den Anbindungen.
  „Mehrere auf einmal“ nimmt eine Liste, ein Eintrag je Zeile (`Name | Quote`, `Stelle: Name, Name`); dort trennt
  das Komma die Namen, in der Leiste darf ein Name ein Komma tragen („Nachname, Vorname“). Der gewählte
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
- **Gruppe**: Ein Kasten über mehreren Gesellschaften, zum Beispiel „Beispiel Gruppe“ über Firma 1, Firma 2 und
  Firma 3. Anlegen beim Bearbeiten in der Leiste „Hinzufügen“ (Gruppe), ganz oben oder unter einer anderen Gruppe.
  Im Feld der Gruppe unter „Bearbeiten › Gesellschaften der Gruppe“ ankreuzen, welche Gesellschaften dazugehören;
  abgewählte stehen wieder ganz oben. Die Gesellschaften bleiben, was sie sind: Kommen sie aus dem Verzeichnis,
  füllt der Abgleich sie weiter mit Abteilungen und Personen, und die Zuordnung zur Gruppe übersteht ihn. Dasselbe
  geht von der Gesellschaft aus („Gruppe / Muttergesellschaft“) oder in der Leiste unter der Gruppe: Trägt man dort
  den Namen einer vorhandenen Gesellschaft ein, die ganz oben steht, zieht sie unter die Gruppe. Eine neue
  Gesellschaft aus dem Verzeichnis erscheint zuerst ganz oben, bis man sie ankreuzt. Eine Gruppe hat keine
  Beteiligungsquote und keine E-Mail-Domains; Geschäftsführung, Positionen, Logo und Beschreibung gehen wie bei
  einer Gesellschaft. Eine von Hand angelegte Gesellschaft wird über das Häkchen „Gruppe“ zur Gruppe und zurück.
- **Logo**: Beim Bearbeiten einer Gesellschaft lässt sich ein Logo hochladen (PNG, JPEG, GIF oder WebP, höchstens
  1 MB; SVG wird nicht angenommen, weil es Skripte tragen kann). Es steht im Kasten der Gesellschaft, in ihrer
  Detailansicht, in der Prozessübersicht und über ihrer Landkarte.
- **Fachliche Zuständigkeiten (Matrix)**, optional: Eine Abteilung kann fachlich für eine andere Abteilung oder
  eine Gesellschaft zuständig sein (z. B. die IT der Holding für die IT-Sicherheit einer Tochter). Sie erscheinen
  gestrichelt an der Abteilung („fachlich ⇢ 2“) und in beiden Detailansichten; die Linienstruktur bleibt davon
  unberührt.

- **Abgleich** (Verwaltung › Anbindungen › Organigramm): aus Microsoft 365 (Abteilung, Position, Standort,
  Vorgesetzter aus Entra ID; braucht „Mit Microsoft einrichten“) oder aus Active Directory (über das
  LDAP-Dienstkonto: `department`, `title`, `physicalDeliveryOfficeName`, `manager`, `company`). Den **Titel**
  (Dr., Prof.) liest er aus demselben Feld wie die Telefonliste (Active Directory `personalTitle`, Microsoft 365 nur
  ein eingetragenes Feld, siehe [INTRANET.md](INTRANET.md#felder-aus-dem-verzeichnis)); er steht im Organigramm vor
  dem Namen, sortiert wird nach dem Namen ohne Titel. Ist eine Quelle
  gewählt, gleicht die Anwendung einmal täglich im Hintergrund ab, zur eingestellten Uhrzeit (Vorgabe 02:00,
  Ortszeit des Servers; leer heißt nur auf Knopfdruck). Dort stehen auch **Jetzt abgleichen**, der letzte Abgleich
  mit Ergebnis und Zahl der Änderungen, der nächste geplante Abgleich und nach einem Fehlschlag der Grund. Schlägt
  ein Abgleich fehl, bleibt das Organigramm, wie es war, und der nächste Versuch folgt nach einer Stunde. Auf der
  Organigramm-Seite steht „Abgeglichen aus … · Zeit“ (für Administratoren ein Verweis zur Anbindung, nach einem
  Fehlschlag mit Hinweis). Wer das Organigramm bearbeiten darf, hat dort, wenn eine Quelle gewählt ist, ebenfalls
  **Jetzt abgleichen**; danach bleibt die Ansicht, wie sie war. Den Grund eines Fehlschlags sehen nur
  Administratoren. Es läuft nie mehr als ein Abgleich zugleich (`app/syncjobs.py`, wie bei der
  Telefonliste). Gäste und deaktivierte Konten kommen nicht hinein.
- **Wie die Abteilungen entstehen**: je Wert im Feld „Abteilung“ eine Abteilung. Leitung ist, wer darin arbeitet
  und dessen Vorgesetzter nicht darin arbeitet; die Abteilung dieses Vorgesetzten ist die Oberabteilung. Die
  Gesellschaft einer Abteilung ist die ihrer Personen; Muttergesellschaft und Quote werden von Hand gepflegt.
- **Gleicher Name in zwei Gesellschaften**: Eine Abteilung des Verzeichnisses ist durch ihren Namen und ihre
  Gesellschaft bestimmt. Führen zwei Gesellschaften beide eine „IT“, entstehen zwei Abteilungen „IT“, jede unter
  ihrer Gesellschaft, mit eigener Leitung. Wer im Verzeichnis keine Gesellschaft trägt, zählt zur häufigsten seiner
  Abteilung. Nennt das Verzeichnis dieselbe Gesellschaft in zwei Schreibweisen („Firma GmbH“, „Firma“), sind das
  zwei Gesellschaften und damit zwei Abteilungen – dann die Angabe im Verzeichnis vereinheitlichen oder die
  Gesellschaft über die E-Mail-Domain festlegen (siehe unten).
- **Gleicher Name wie eine Abteilung von Hand**: Gibt es genau eine von Hand angelegte Abteilung mit dem Namen aus
  dem Verzeichnis, füllt der Abgleich diese, statt eine zweite anzulegen. Das gilt nicht, wenn sie von Hand zu einer
  anderen Gesellschaft gehört als die Personen des Verzeichnisses (an ihr selbst festgelegt oder über ihre
  Oberabteilung): Dann entsteht daneben die Abteilung aus dem Verzeichnis, unter ihrer Gesellschaft. So bleiben
  etwa die „Geschäftsführung“ zweier Gesellschaften getrennt. Gibt es mehrere gleichnamige von Hand, nimmt der
  Abgleich die eine, die zur Gesellschaft passt. Ohne Angabe einer Gesellschaft im Verzeichnis (keine Domain, kein
  Feld „Firma“) zählt allein der Name.
- **Gesellschaft über die E-Mail-Domain**: Unter „Bearbeiten“ an einer Gesellschaft stehen ihre **E-Mail-Domains**
  (z. B. `firma.example`, mehrere mit Komma). Wer im Verzeichnis eine Adresse mit dieser Domain hat, gehört beim Abgleich
  zu dieser Gesellschaft, und damit auch seine Abteilung. Hat ein Konto kein Postfach und damit keine
  E-Mail-Adresse (etwa ein Administratorkonto ohne Lizenz), zählt die Domain seines Anmeldenamens. Das gilt vor der Angabe „Firma“ im Verzeichnis
  (`companyName` bzw. `company`), die sonst zählt; eine Domain gehört zu höchstens einer Gesellschaft. Nach dem
  Speichern läuft der Abgleich gleich an. Eine Gesellschaft, die an einer Abteilung von Hand festgelegt ist, bleibt.
- **Von Hand** (mit dem Recht „Organigramm bearbeiten“): Gesellschaften, Abteilungen und Positionen anlegen (auch offene),
  Leitung, Oberabteilung und Gesellschaft fest vorgeben statt „aus dem Verzeichnis“, Stellvertretung, Standort,
  Aufgaben, fachliche Zuständigkeiten und verknüpfte Dokumente der Ablage pflegen (das Feld sucht beim Tippen und
  schlägt Dokumente vor). Das alles lässt der Abgleich
  stehen; Gesellschaften aus dem Verzeichnis behalten ihren Namen von dort. Wer im Verzeichnis fehlt, verschwindet beim
  nächsten Abgleich; eine Abteilung aus dem Verzeichnis nur, wenn sie leer ist und nichts von Hand daran hängt.
- **Profilbilder**: Leitung, Personen einer Stelle und die Besetzung einer Position zeigen im Steckbrief das
  Profilbild aus dem Verzeichnis, wenn „Profilbilder übernehmen“ eingeschaltet ist (siehe
  [INTRANET.md](INTRANET.md#profilbilder-aus-dem-verzeichnis)); sonst die Initialen.
- **Benutzer vom Abgleich ausnehmen** (Verwaltung › Anbindungen › Organigramm): Unter „Nicht aufnehmen: Benutzer“
  stehen Teile von Anmeldename, E-Mail-Adresse oder Name, mit Komma getrennt (z. B. `admin, test`); wer dazu passt,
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
Vorgabe sind Führungs-, Kern- und Unterstützungsprozesse; wer Prozesse bearbeiten darf, benennt sie um, färbt und
sortiert sie und legt weitere an („+ Kategorie“ unter der Landkarte oder „anpassen“ an der Kategorie). Auf der Karte stehen
Stand (freigegeben mit Version, Überprüfung fällig, Entwurf; Entwürfe sieht nur, wer Prozesse bearbeiten oder
freigeben darf, alle anderen lesen die freigegebene Fassung – auch Titel und Prozesseigner in Listen und Verweisen,
und die Suche der Landkarte trifft für sie nur diese Fassung), Prozesseigner, Geltungsbereich und als farbige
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
  fest, was bei ihrer Freigabe galt. Den Entwurf eines noch nie freigegebenen Einzelprozesses nimmt sie nicht auf:
  Der Schritt zeigt darin seine eigenen Angaben, bis der Einzelprozess freigegeben und der Hauptprozess danach
  erneut freigegeben ist. Die eigenen Angaben des Schritts bleiben gespeichert und gelten wieder, wenn die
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
- **Kategorien und Systeme** (mit dem Recht „Prozesse erstellen und bearbeiten“, Knopf auf der Landkarte): Prozesskategorien anlegen, umbenennen,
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
- **Bearbeiten** darf, wer das Recht „Prozesse erstellen und bearbeiten“ hat (Vorgabe: nur Administratoren).
  Dokumente der Ablage hängt man über ein Feld an, das beim Tippen sucht und Dokumente vorschlägt. Listen werden zeilenweise eingegeben, Kennzahlen als
  `Name | Ziel | gemessen`, Risiken eines Schritts als `mittel: Text | Maßnahme` (Stufe niedrig, mittel oder hoch; nach dem senkrechten
  Strich die Maßnahme dagegen, sie steht im Steckbrief unter dem Risiko). Stufe und Maßnahme dürfen fehlen: Ein
  Risiko ohne Stufe gilt als noch nicht bewertet und steht im Risikoregister am Ende. Jede Änderung macht den Prozess zum
  Entwurf.
- **Freigeben** darf, wer das Recht „Prozesse freigeben“ hat (Vorgabe: nur Administratoren), sobald Ziel und
  Zweck und ein Schritt da sind. Die Version steigt, der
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

## Überprüfungen und Mitteilungen

Für jedes Dokument der Ablage lässt sich eine turnusmäßige Überprüfung einrichten: Turnus in Monaten, Prüfende,
nächster Termin. Verantwortlich ist die verantwortliche Person des Dokuments (Feld „Verantwortlich“ unter „Ändern“);
ist noch keine eingetragen, verlangt das Einrichten eine. Wer sie dort ändert, ändert sie auch für die Überprüfung;
die neue Person bekommt eine Mitteilung. Einrichten darf, wer das Recht „Überprüfungen einrichten und
Verantwortliche ändern“ hat (Vorgabe: Redakteure). Die Seite „Überprüfungen“ zeigt jedem seine eigenen, wer das
Recht hat, sieht alle, nach Termin geordnet.

- `REVIEW_NOTICE_DAYS` Tage vor dem Termin bekommt die verantwortliche Person eine Mitteilung, bei
  Überfälligkeit eine weitere und danach alle `REVIEW_OVERDUE_REPEAT_DAYS` Tage eine Erinnerung.
- „Überprüft“ darf die verantwortliche Person eintragen oder wer Überprüfungen einrichten darf, mit optionaler
  Bemerkung. Der
  nächste Termin ist das Datum der Überprüfung plus Turnus. Jede Überprüfung steht im Protokoll.
- Gibt es die verantwortliche Person nicht mehr oder ist sie gesperrt, gehen die Mitteilungen an alle
  Administratoren.
- **Prüfende**: Wer Überprüfungen einrichten darf, trägt sie in der Ablage unter „Ändern“ am Dokument gleich mit
  ein (Feld „Prüfende“: Personen und Gruppen); die verantwortliche Person kann sie auch auf der Seite der
  Überprüfung ändern. Prüfende selbst ändern weder die Prüfenden noch die verantwortliche Person. Sie bekommen
  eine Mitteilung, wenn sie eingetragen werden, sehen das Dokument unter ihren Überprüfungen und werden bei
  anstehender und überfälliger Überprüfung wie die verantwortliche Person benachrichtigt, solange ihre
  Rückmeldung fehlt.
- **Für einen ganzen Ordner**: „Bearbeiten“ am Ordner › „Überprüfung für alle Dokumente dieses Ordners“ richtet
  Turnus, verantwortliche Person, Termin und Prüfende für alle Dokumente des Ordners ein, auf Wunsch samt
  Unterordnern. Dokumente, die schon eine Überprüfung haben, bleiben unverändert, solange „Bestehende
  Überprüfungen ändern“ nicht gewählt ist. Verantwortliche und Prüfende bekommen eine Mitteilung für den Ordner,
  nicht eine je Dokument.
- **Regel am Ordner**: Die Einrichtung für einen ganzen Ordner bleibt als Regel stehen (Marke „Regel“ an der Karte;
  sie lässt sich auch an einem leeren Ordner anlegen). Jedes Dokument, das später in den Ordner kommt –
  hochgeladen, über die Schnittstelle, aus einer Freigabe übernommen oder hineinverschoben – und noch keine
  Überprüfung hat, bekommt Turnus und Prüfende der Regel; der Termin ist der Tag plus Turnus. Verantwortlich wird
  die Person der Regel, es sei denn, das Dokument hat schon eine (dann bleibt sie). Ist die Person der Regel
  gesperrt oder gelöscht, entsteht die Überprüfung ohne verantwortliche Person; zum Termin erfahren es die
  Administratoren. Verantwortliche und Prüfende bekommen eine Mitteilung, bei mehreren Dateien auf einmal eine
  für alle; wer selbst hochlädt, bekommt keine. Mit „Unterordner einschließen“ gilt die Regel auch in den Ordnern
  darunter, soweit dort keine eigene steht (die nähere gewinnt); dort zeigt die Karte „Regel aus …“. In einen auf
  Abteilungen eingeschränkten Ordner und die Ordner darunter reicht eine Regel von oben nicht: Er bekommt seine
  eigene, eingerichtet von jemandem, der ihn sieht. „Regel
  entfernen“ beendet sie für Neues; Überprüfungen, die Dokumente schon haben, bleiben. Eine Überprüfung, die am
  einzelnen Dokument entfernt wird, kommt nicht von selbst wieder. Wer die Regel erneut speichert, ersetzt sie.
- **Seite der Überprüfung** (aus der Liste mit „Öffnen“ oder „Rückmeldung geben“): Termin, Arbeitsstand und
  Rückmeldungen. Prüfende melden „Keine Änderungen“ oder einen „Änderungsvorschlag“ (Text) oder laden einen
  **Entwurf** hoch; die eigene Rückmeldung lässt sich ändern, bis die Überprüfung abgeschlossen ist. Die
  verantwortliche Person erfährt jede Rückmeldung.
- **Ein Entwurf für alle**: Je Dokument gibt es höchstens einen Entwurf. Solange keiner wartet, ist die geltende
  Fassung der Arbeitsstand; lädt jemand einen Entwurf hoch, ist er es für alle Beteiligten (sie bekommen eine
  Mitteilung und laden ihn auf der Seite herunter). Ein weiterer Upload ersetzt den wartenden Entwurf – aber nur,
  wenn er auf ihm aufbaut: Hat inzwischen jemand anderes hochgeladen, wird nichts überschrieben und die Seite
  sagt es. Das Dokument behält seinen Namen, wie die hochgeladene Datei auch heißt. Veröffentlicht (Suche, KI,
  „Öffnen“) bleibt die bisherige Fassung, bis die verantwortliche Person den Entwurf auf der Seite freigibt oder
  verwirft; freigeben dürfen außerdem Administratoren. So ersetzt die
  verantwortliche Person das Dokument auch selbst: Entwurf hochladen, freigeben.
- „Als überprüft eintragen“ schließt ab: Der nächste Turnus beginnt, die Rückmeldungen sind wieder offen. Ein
  wartender Entwurf bleibt dabei liegen.
- Mitteilungen erscheinen immer in der Anwendung. Ist ein Mailserver eingetragen (Verwaltung › Anbindungen ›
  Allgemein oder `SMTP_HOST`/`SMTP_FROM` in `.env`) und hat der Benutzer eine E-Mail-Adresse, gehen sie
  zusätzlich per E-Mail hinaus, gesammelt alle `NOTIFY_INTERVAL_MINUTES` Minuten (Standard 15). Die Adresse
  kommt bei Konten aus Microsoft 365 oder Active Directory allein aus dem Verzeichnis; bei lokalen Konten trägt
  die Verwaltung sie unter Benutzer ein oder die Person selbst unter „Mein Konto“ (dort nur Adressen, die zu
  keinem anderen Konto und zu keiner Person in Organigramm oder Telefonliste gehören).
- Für die Einrichtung lassen sich Mitteilungen für alle abschalten (Verwaltung › Anbindungen › Mitteilungen ›
  „Mitteilungen an alle“ oder `NOTIFY_MODE` in `.env`):
  - **An** (Vorgabe): in der Anwendung und per E-Mail.
  - **Ohne E-Mail**: Mitteilungen entstehen nur in der Anwendung. Zu ihnen geht auch später keine E-Mail hinaus.
  - **Aus**: Es entstehen keine Mitteilungen, keine E-Mails und keine Karten in Teams-Kanälen, gleich wodurch
    (Nachrichten, Störungen, Kenntnisnahmen, Formulare, Maßnahmen, Überprüfungen, Hinweise an Administratoren).
    Was in dieser Zeit angefallen wäre, wird nicht nachgeholt. Die Erinnerungen nach Termin (fällige
    Überprüfungen, offene Kenntnisnahmen und Formulare, Maßnahmen, Rezertifizierung, Berechtigungsanträge, Ablauf von Lizenz und
    Microsoft-Schlüssel) ruhen nur: Was beim Einschalten noch fällig ist, meldet der nächste Durchlauf.

  Immer verschickt werden der Anmeldecode per E-Mail und die „Testmitteilung an mich“; auch „Verbindung testen“
  und die Testnachricht an einen Teams-Kanal gehen. Solange nicht „An“ gewählt ist, steht in der Verwaltung ›
  Übersicht unter Mitteilungen ein Hinweis.
- „Testmitteilung an mich“ (Verwaltung › Anbindungen › Allgemein › E-Mail-Versand) schickt sofort eine E-Mail an die
  eigene Adresse und zeigt das Ergebnis: verschickt, keine Adresse am Konto, oder warum der Server ablehnt (Anmeldung, Absender,
  Empfänger, nicht erreichbar).
- **E-Mail-Vorlagen** (Verwaltung › Anbindungen › Mitteilungen › „Vorlagen bearbeiten“): Betreff und Text der
  E-Mail lassen sich je Ereignis anpassen, zum Beispiel für eine angekündigte Wartung, eine Störung oder eine
  fällige Überprüfung. Die Mitteilung in der Anwendung und die Karten in Teams-Kanälen bleiben, wie sie sind.
  - **Aussehen:** Jede E-Mail geht als Text und als HTML hinaus; das Mailprogramm zeigt, was es kann. Das HTML
    entsteht aus dem Text der Vorlage und nimmt Akzentfarbe, Schaltflächen und Seitenleiste aus Verwaltung › Design
    (ändert sich das Design, folgen die E-Mails). Im Kopf steht das Logo, eingebettet in die E-Mail (kein Bild aus
    dem Netz). Der erste Absatz wird Überschrift, wenn er im Betreff vorkommt
    (wie `{mitteilung}` in der Vorgabe). Eine Zeile, die nur aus `{link}` besteht, davor höchstens eine kurze
    Beschriftung mit Doppelpunkt („Zur Anwendung: {link}“), wird eine Schaltfläche mit dieser Beschriftung (ohne
    Beschriftung „Öffnen“); das braucht die Adresse der Anwendung unter Anbindungen › Allgemein. Andere Adressen
    werden Verweise, der Schluss steht klein unter dem Kasten. HTML in der Vorlage wird nicht ausgeführt,
    sondern als Text gezeigt. Der Anmeldecode erscheint groß hervorgehoben.
  - Es gilt die eigene Vorlage des Ereignisses, sonst die **allgemeine Vorlage**, sonst die eingebaute Vorgabe.
    Wer nur den Betreff-Vorsatz aller E-Mails ändern will, passt die allgemeine Vorlage an.
  - Der **Schluss** unter dem Kasten (Vorgabe „Diese Nachricht kommt vom NOXIL KnowledgeCenter.“) gilt für alle
    E-Mails, auch für Anmeldecodes, Probe und Testmitteilung. Er lässt sich auf jeder Vorlage direkt in der E-Mail
    ändern und wird mit der Vorlage gespeichert; ändert sich nur der Schluss, entsteht keine eigene Vorlage. Er ist
    reiner Text ohne Auszeichnung und Platzhalter, Zeilenumbrüche bleiben, Adressen werden Verweise, höchstens 500
    Zeichen. Leer heißt: kein Schluss. Eine Änderung steht im Protokoll als „Einstellungen geändert“ (Schluss der
    E-Mails), ohne den Wert. Text- und HTML-Teil nehmen denselben Wert.
  - **Platzhalter** stehen in geschweiften Klammern und werden beim Versand ersetzt. Die Seite der Vorlage
    listet, was das Ereignis kennt; ein Klick setzt den Platzhalter an der Schreibmarke ein. Unbekannte
    Platzhalter weist das Speichern ab.

    | Platzhalter | Bedeutung | bei |
    |---|---|---|
    | `{mitteilung}`, `{text}` | Titel und Text der Mitteilung, wie sie in der Anwendung stehen | allen |
    | `{link}` | Adresse in der Anwendung (mit der Adresse aus Anbindungen › Allgemein, sonst nur der Weg) | allen |
    | `{empfaenger}` | Name der Person, die die E-Mail bekommt | allen |
    | `{system}`, `{kategorie}`, `{art}`, `{titel}`, `{beschreibung}`, `{beginn}`, `{ende}`, `{dauer}` | System, seine Kategorie, Ausfall/Störung/Wartung, Titel, Hinweis für die Benutzer, Zeiten | Störung: Ausfall, Störung: Beeinträchtigung, Wartung angekündigt, Störung behoben, Wartung beendet |
    | `{titel}`, `{autor}` | Titel der Nachricht, wer sie veröffentlicht hat | Neue Nachricht |
    | `{dokument}`, `{faellig}` | Name des Dokuments, Termin | Überprüfung fällig, Überprüfung überfällig |
    | `{formular}`, `{beschreibung}`, `{frist}` | Titel, Beschreibung, Frist | Neue Umfrage, neues Antragsformular; Erinnerung an eine Umfrage |
    | `{titel}`, `{frist}`, `{hinweis}` | Dokument oder Prozess, Frist, Hinweis (nicht in der Erinnerung) | Kenntnisnahme verlangt, Erinnerung an eine Kenntnisnahme |
    | `{person}`, `{antragsteller}` | Für wen beantragt wird, wer den Antrag gestellt hat | Berechtigungsanträge: Antrag zu entscheiden, umzusetzen, neuen Benutzer anlegen, abgelehnt, umgesetzt, zurückgezogen, Erinnerung |

  - Eine Zeile, deren Platzhalter alle leer sind, entfällt: „Ende: {ende}“ steht bei einer Störung ohne Ende nicht
    in der E-Mail. Bliebe der Betreff oder der ganze Text leer, gilt dafür die eingebaute Vorgabe.
  - Der **Text wird direkt in der E-Mail bearbeitet**: Kopf, Logo und Farben stehen fest, der Inhalt darunter und
    der Schluss sind bearbeitbar. Platzhalter erscheinen als Marken; ein Klick auf einen Platzhalter der Liste setzt ihn
    an der Schreibmarke ein (im Betreff als Text). „F“, „K“ und „Liste“ setzen fett, kursiv und Aufzählung. Der
    erste Absatz erscheint als Überschrift, wenn er im Betreff vorkommt, eine Zeile „Beschriftung: {link}“ als
    Schaltfläche, wie in der versendeten E-Mail. Eingefügtes kommt immer als reiner Text an.
  - Gespeichert wird Text mit einfacher Auszeichnung (`**fett**`, `*kursiv*`, Zeilen mit `- ` als Aufzählung); der
    Text-Teil der E-Mail zeigt ihn ohne Sternchen, der HTML-Teil formatiert. Was in Platzhaltern steht, formatiert
    nie (ein Sternchen im Titel einer Mitteilung bleibt ein Sternchen).
  - **Mit Beispielwerten** zeigt unter dem Betreff die E-Mail so, wie sie hinausgeht, nach jeder Eingabe neu
    gerechnet; „Probe an mich“ schickt die gespeicherte
    Vorlage mit denselben Beispielwerten an die eigene Adresse. „Zurücksetzen“ entfernt die eigene Vorlage.
  - Beispiel für „Wartung angekündigt“: Betreff `Wartung {system} am {beginn}`, Text

    ```
    Guten Tag {empfaenger},

    {system} wird gewartet: {titel}
    Beginn: {beginn}
    Ende: {ende}

    {beschreibung}

    {link}
    ```
  - Die E-Mails sind reiner Text. Der Anmeldecode per E-Mail hat keine Vorlage. Änderungen stehen im Protokoll.

Überprüfungen gibt es für Dokumente der Ablage, nicht für Dateien aus Freigaben.

## Kenntnisnahme

Zuschaltbares Modul (Verwaltung › Benutzer und Rechte › Module, nach der Installation aus). Es fasst zusammen, was
eine Person als „gelesen und verstanden“ bestätigen soll, und zeigt, wer noch fehlt.

- **Offen für mich**: Der Reiter „Kenntnisnahme“ listet, was die Person noch bestätigen soll: Prozesse und
  Dokumente mit einer Anforderung sowie Nachrichten und Seiten der Bereiche mit Lesebestätigung
  ([INTRANET.md](INTRANET.md)). Prozesse und Dokumente bestätigt sie dort oder am Prozess („Gelesen und verstanden“),
  Nachrichten und Seiten wie bisher an Ort und Stelle.
- **Verlangen** (Recht „Kenntnisnahme verlangen und auswerten“, Vorgabe: Redakteure): einen freigegebenen Prozess
  oder ein Dokument der Ablage wählen, dazu die Zielgruppe (alle, Abteilung, Standort, Gruppe oder eine Person),
  wahlweise eine Frist und einen Hinweis. Die Zielgruppe bekommt eine Mitteilung. Am Prozess führt „Kenntnisnahme
  verlangen“ direkt dorthin. Wer später zur Zielgruppe stößt, hat die Kenntnisnahme ebenfalls offen.
- **Auswertung**: je Anforderung, Nachricht und Seite die Zahl der Bestätigungen; ein Klick zeigt die Personen mit
  Abteilung und Zeitpunkt, zuerst die, die fehlen, auch als CSV. „Erinnern“ schickt den Fehlenden eine Mitteilung;
  ist die Frist verstrichen, geschieht das einmal von selbst. „Abschließen“ beendet die Anforderung, die
  Bestätigungen bleiben. Die Auswertung zeigt, was die Person an Ort und Stelle sähe: Seiten aus Bereichen, die
  sie lesen darf, Nachrichten an ihre Zielgruppe oder von ihr selbst, Dokumente aus Ordnern der Ablage, die ihr
  offenstehen. Administratoren sehen alles.

Eine Anforderung gilt dem Prozess oder Dokument als Ganzem, nicht einer bestimmten Fassung: Nach einer wesentlichen
Änderung wird sie abgeschlossen und neu verlangt.

## Maßnahmen

Die Maßnahmenliste hält fest, was zu tun ist, wer es tut, bis wann, und wie es steht. Sie ist für die Nachverfolgung
gedacht, nicht als persönliche Aufgabenliste: Jede Maßnahme hat eine verantwortliche Person.

- **Anlegen** (Recht „Maßnahmen anlegen, zuweisen und alle sehen“, Vorgabe: Redakteure): frei oder über „+ Maßnahme“
  im Risikoregister der Prozesse, an einer Überprüfung und an einer Störung der IT-Infrastruktur. Die Herkunft
  bleibt als Verweis an der Maßnahme stehen; aus dem Risikoregister kommt die dort genannte Maßnahme als Titel mit.
  Die verantwortliche Person bekommt eine Mitteilung.
- **Ansichten**: „Meine“ (offen und selbst verantwortlich), „Alle offenen“ und „Erledigt“. Ohne das Recht sieht man
  nur Maßnahmen, für die man verantwortlich ist oder die man angelegt hat.
- **Stand**: offen, in Arbeit, erledigt oder verworfen, mit Bemerkung. Den Stand setzt die verantwortliche Person;
  ist die Maßnahme abgeschlossen, erfährt es, wer sie angelegt hat. Titel, Frist, Verantwortung und Löschen bleiben
  denen mit dem Recht.
- **Erinnerung**: einmal drei Tage vor der Frist, danach wöchentlich, solange die Maßnahme offen und überfällig ist.

Das Modul lässt sich unter Benutzer und Rechte › Module ausschalten.
