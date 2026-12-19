# Quellen: Ablage, Freigaben, Microsoft 365 und der Indexer

Woher die Dokumente kommen, die sich durchsuchen und durchblättern lassen, und wer sie sieht. Eingerichtet wird
alles unter **Verwaltung › Anbindungen › Quellen**.

| Quelle | Inhalt | Wer es sieht |
|---|---|---|
| Ablage | Dateien, die direkt in die Anwendung geladen werden | alle Angemeldeten; Ordner lassen sich auf Abteilungen einschränken |
| Freigaben | Ordner eines Dateiservers (SMB), nur lesend | je Freigabe einstellbar |
| Microsoft 365 | SharePoint, Teams, OneDrive aller Benutzer | je Datei wie in Microsoft 365 |
| Bereiche | Seiten der Bereiche (auch Seiten aus Dateien) | wer den Bereich lesen darf |
| Prozesse | freigegebene Prozesse | alle Angemeldeten |
| Nachrichten | geltende Nachrichten (keine Vorlagen, nichts Abgelaufenes) | die Zielgruppe der Nachricht; Administratoren alle |
| Telefonliste | je Eintrag ein Dokument mit dem, was die Liste zeigt | alle Angemeldeten |
| Organigramm | je Abteilung und Gesellschaft ein Dokument: Leitung, Stellen mit Personen, Positionen, Zugehörigkeit | alle Angemeldeten |

## Sichtbarkeit

Die Ablage ist für alle Angemeldeten sichtbar, soweit ein Ordner nicht eingeschränkt ist.

**Ordner der Ablage auf Abteilungen einschränken:** Unter Dokumente den Ordner wählen, „Bearbeiten“, „Sichtbar
für“: eine oder mehrere Abteilungen eintragen und speichern (nur Administratoren; ohne Abteilung ist der Ordner
wieder für alle da). Die Einschränkung gilt für den Ordner und alles darunter. Ein Schloss am Ordner und die Zeile
„Nur für: …“ zeigen sie an. Wer zu keiner der Abteilungen gehört, für den gibt es den Ordner, seine Unterordner
und die Dokumente darin nicht: nicht unter Dokumente, nicht in der Suche und in den Antworten der KI, nicht in
Vorschlagslisten, nicht beim Öffnen über die Adresse, nicht beim Hochladen, Verschieben oder Löschen, nicht als
verknüpftes Dokument an einem Prozess und nicht über die Schnittstelle. Administratoren sehen alles.

- Die Abteilung einer Person kommt aus dem Organigramm, sonst aus der Telefonliste, zugeordnet über die
  E-Mail-Adresse ihres Kontos ([INTRANET.md](INTRANET.md), „Abteilung und Standort einer Person“). Ein Konto ohne
  Abteilung – auch ein Dienstkonto der Schnittstelle – sieht eingeschränkte Ordner nicht.
- Ist auch ein Unterordner eingeschränkt, zählen beide: Man muss den Ordner darüber sehen dürfen und zu einer
  Abteilung des Unterordners gehören.
- Die Ablage selbst (oberste Ebene, „Ohne Ordner“) lässt sich nicht einschränken.
- Überprüfungen: In der Liste aller Überprüfungen fehlen Dokumente aus Ordnern, die man nicht sehen darf. Wer dort
  verantwortlich oder zur Prüfung eingetragen ist, ohne zur Abteilung zu gehören, sieht den Termin weiter, kann die Datei aber nicht
  öffnen.
- Grenze: Ist ein Dokument an einem Prozess verknüpft, steht sein Dateiname im freigegebenen Text des Prozesses
  und ist darüber in der Suche zu finden; die Datei selbst bleibt geschlossen.
- Jede Änderung steht im Protokoll („Ordner auf Abteilungen eingeschränkt“).

Je weiterer Quelle (jede Freigabe, SharePoint und Teams,
OneDrive) legt die Verwaltung unter Anbindungen › Quellen fest, wer ihre Treffer sieht: alle Angemeldeten, Redakteure
und Administratoren oder nur Administratoren. Zusätzlich lässt sie sich für Gruppen aus dem Verzeichnis öffnen
([ANMELDUNG.md](ANMELDUNG.md)).
Neue Freigaben sind zunächst nur für Administratoren sichtbar. Für Dateien aus Microsoft 365 gilt außerdem das
Recht je Datei aus Microsoft 365, für Freigaben über SMB das Recht je Datei vom Dateiserver (nächster Abschnitt).
Der Filter gilt für die Suche, die Quellen der KI, den Reiter Dokumente und das Öffnen von Dokumenten.

### Rechte je Datei bei Freigaben

Eine Freigabe ist in der Regel mit einem Lesekonto eingebunden, das alles lesen darf. Damit trotzdem jeder nur
findet, was er auf dem Dateiserver selbst öffnen dürfte, liest der Indexer bei jedem Abgleich je Datei die
Windows-Rechte (NTFS) und die Anwendung vergleicht sie mit den Windows-Kennungen (SID) des angemeldeten Kontos.
Für Freigaben direkt über SMB ist das die Vorgabe („Rechte je Datei vom Server“); die Einstellung steht in der
Zeile der Freigabe neben „Sichtbar für“. „Sichtbar für“ gilt zusätzlich: Wer die Freigabe nicht sehen darf, findet
auch nichts daraus.

- **Woher die Kennungen kommen:** bei der Anmeldung über Active Directory aus dem Verzeichnis (`objectSid`,
  `tokenGroups`, also auch Gruppen in Gruppen), bei der Anmeldung mit Microsoft 365 über Microsoft Graph
  (`onPremisesSecurityIdentifier` des Kontos und seiner Gruppen). Das setzt voraus, dass Konten und Gruppen aus
  dem Active Directory nach Microsoft 365 abgeglichen werden. Bei Microsoft 365 frischt jeder Abgleich der
  Freigabe die Gruppen auf, beim Active Directory die nächste Anmeldung. Ein Konto, das sich (auch) über das
  Active Directory anmeldet, behält dessen Kennungen: Microsoft 365 kennt nur die dorthin abgeglichenen Gruppen
  und ersetzt sie deshalb nicht.
- **Konten ohne Windows-Kennung** (lokale Konten, reine Cloud-Konten) finden aus solchen Freigaben nichts. Das gilt
  auch für Administratoren. Meldet die Zeile der Freigabe „kein Konto mit Windows-Kennung“, hat sich seit dem
  Update noch niemand über das Verzeichnis angemeldet.
- **Im Zweifel nichts:** Ein Verbot geht immer vor. Eine Datei, deren Rechte sich nicht lesen lassen, sieht
  niemand; die Zeile der Freigabe zählt sie („ohne lesbare Rechte“). Das Lesekonto braucht dafür nur das
  gewöhnliche Leserecht.
- **Gezählt werden** das Konto selbst, seine Gruppen, die Domänen-Benutzer seiner Domäne sowie „Jeder“,
  „Authentifizierte Benutzer“ und die lokale Gruppe „Benutzer“ des Servers. Andere lokale Gruppen des Servers
  (etwa „Administratoren“) und die Rechte der Freigabe selbst (Freigabeberechtigungen) wertet die Anwendung nicht
  aus.
- **„für alle gleich“** schaltet das ab: Dann findet jeder mit Zugang zur Freigabe alles darin. Eingehängte Ordner
  kennen nur diese Einstellung, weil sich die Rechte dort nicht lesen lassen.

Geänderte Rechte gelten nach dem nächsten Abgleich der Freigabe.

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

Sind die Dateien mit Absicht weg (aufgeräumt, archiviert, verschoben auf einen anderen Server), steht unter
Verwaltung → Anbindungen an der Freigabe „angehalten: … Dateien fehlen“ und daneben **Trotzdem abgleichen**. Nach
einer Rückfrage mit der Zahl löscht der nächste Abgleich diese Dokumente aus Suche und Index. Die Erlaubnis gilt für
diesen einen Abgleich und höchstens für die bestätigte Zahl: Fehlen inzwischen mehr Dateien, hält er wieder an und
nennt die neue Zahl. Sind die Dateien inzwischen zurück, löscht er nichts. Wer bestätigt hat, steht im Protokoll.
Vorher prüfen, ob die Freigabe wirklich erreichbar ist: Ein leerer Ordner sieht für den Abgleich aus wie gelöschte
Dateien.

Bei einer Freigabe über SMB mit Rechten je Datei findet die fehlenden Dateien bis dahin niemand: Sie bleiben im
Index, aber ihre Rechte lassen sich auf dem Server nicht mehr lesen, und die zuletzt gelesenen gelten nicht weiter.
Sind die Dateien wieder da, bringt der nächste Abgleich ihre Rechte zurück. Das gilt auch für einen Ordner, den
der Server dem Lesekonto nicht mehr auflistet (zugriffsbasierte Aufzählung): Für den Abgleich fehlt er.

Darf das Lesekonto einen einzelnen Unterordner nicht lesen, läuft der Abgleich für alles Übrige weiter. Der Ordner
wird übergangen und im Log des Indexers genannt („Ordner ohne Leserecht übersprungen“); was aus ihm schon im Index
steht, bleibt, bis er wieder lesbar ist. Soll sein Inhalt gefunden werden, braucht das Lesekonto dort Leserecht.
Bei „Rechte je Datei vom Server“ findet den Inhalt eines solchen Ordners in der Zwischenzeit niemand: Seine Rechte
lassen sich nicht mehr lesen, die Zeile der Freigabe zählt die Dateien unter „ohne lesbare Rechte“. Ohne Rechte je
Datei bleibt er für alle auffindbar, die die Freigabe sehen; soll er verschwinden, den Ordner aus der Freigabe
nehmen oder seinen Namen in `SCAN_EXCLUDE_DIRS` (`.env`) eintragen.

Ordner-Verknüpfungen (Junctions, eingehängte Laufwerke) betritt der Abgleich über SMB nicht, ebenso wenig
symbolische Verknüpfungen: Sie können an eine Stelle außerhalb der Freigabe zeigen. Hält die Sperre gegen das
Löschen vieler Dateien einen Abgleich an, liest er die Rechte der vorhandenen Dateien trotzdem neu.

Eine eingehängte Freigabe lässt sich unter „Zugang“ auf SMB umstellen. Liegen dort dieselben Dateien, bleibt
der Index erhalten; nichts wird neu gelesen.

**Freigabe entfernen**: Unter Verwaltung › Anbindungen › Quellen hat jede Freigabe den Knopf „Entfernen“. Er löscht die
Quelle mit ihrem gespeicherten Zugang und alles, was die Anwendung dazu angelegt hat: die Dokumente im Index mit
Abschnitten und Vektoren, Rechte, Aufträge, Abgleiche und die Verknüpfungen aus Organigramm, Prozessen und
Bereichen. Die Dateien auf dem Server fasst das nicht an. Danach räumt die Anwendung die Datenbank im Hintergrund
auf (`VACUUM ANALYZE`), damit der Platz wieder genutzt wird und die Suche schnell bleibt. Ein eingehängter Ordner
steht anschließend wieder unter den neuen Freigaben zur Auswahl; eine SMB-Freigabe lässt sich neu eintragen. Wer
eine Freigabe nur vorübergehend aus der Suche nehmen will, schaltet sie stattdessen aus.

## Angaben aus dem Produkt: Nachrichten, Telefonliste, Organigramm, Umfragen und Anträge, Dateneigentümer, IT

Was im Produkt selbst gepflegt wird, steht mit in Suche und KI. Die KI beantwortet damit auch Fragen wie „Wer leitet
die IT?“, „Wie ist die Durchwahl von …?“, „Wann ist das Sommerfest?“, „Wo stelle ich einen Urlaubsantrag?“ oder „Wer
ist für das Laufwerk Vertrieb verantwortlich?“ oder „Ich habe eine Automatisierungsidee, an wen wende ich mich?“ und
nennt den Eintrag als Quelle. Ein Klick auf den Treffer führt zur
Nachricht, zum Eintrag der Telefonliste, zur Abteilung im Organigramm, zum Formular, zum Ort in der Liste der
Dateneigentümer oder zum System der IT-Infrastruktur.

- **Nachrichten**: Titel und Text mit Datum und Zielgruppe. Eine Nachricht an eine Abteilung oder einen Standort
  findet nur, wer dazugehört (und Administratoren). Abgelaufene Nachrichten sind sofort nicht mehr zu finden.
- **Telefonliste**: Name, Position, Abteilung, Firma, Standort, Durchwahl, Nummern, Kurzwahl, Fax und E-Mail. Eine
  Mobilnummer, die die Person ausgeblendet hat, steht nicht darin. Bei einer Person dazu ihre Tätigkeitsfelder
  und die Anlaufstelle ihrer Abteilung mit Telefon und E-Mail, als Sätze („… ist zuständig für …, mit Fragen und
  Ideen zu diesen Themen wenden Sie sich an …“); ein Eintrag, der Anlaufstelle ist, nennt die Abteilungen dazu
  ([INTRANET.md](INTRANET.md#tätigkeitsfelder-und-anlaufstelle)). Sätze statt „Feld: Wert“, weil der Reranker nur so
  „an wen wende ich mich mit meiner Automatisierungsidee?“ mit „Automatisierungen“ verbindet.
- **Organigramm**: je Abteilung Gesellschaft, übergeordnete Einheit, Leitung, Stellvertretung, Standort,
  Unterabteilungen, Anlaufstelle, Beschreibung, die Stellen mit ihren Personen (auch unbesetzte), die Positionen und
  den Abschnitt „Ansprechpartner“ (wer wofür zuständig ist, mit der Anlaufstelle im selben Abschnitt); je
  Gesellschaft Geschäftsführung, Abteilungen und Töchter. Ausgeblendete Abteilungen, Gesellschaften und Personen
  fehlen.
- **Umfragen und Anträge**: laufende Umfragen und Antragsformulare mit Titel, Beschreibung, Frist und den Fragen; nie die Antworten.
  Ein Formular findet nur, wer es empfangen hat (und Administratoren). Entwürfe, Vorlagen und beendete Formulare
  stehen nicht im Index; mit dem Ablauf der Frist ist ein Formular sofort nicht mehr zu finden.
- **Dateneigentümer**: je Ort (Verzeichnis, SharePoint-Seite, Team, Microsoft-365-Gruppe) Name, Pfad, Hinweis und
  die Eigentümer mit E-Mail und Telefon, wie die Liste sie zeigt. Ausgeblendete Orte fehlen, ebenso eine
  Mobilnummer, die die Person ausgeblendet hat.
- **IT-Infrastruktur**: je System Kategorie, Beschreibung, Stand (in Betrieb, Ausfall, beeinträchtigt, in Wartung),
  laufende Störungen, geplante Wartungen und der Verlauf der letzten 90 Tage. Stillgelegte Systeme fehlen, ebenso
  die Adresse der automatischen Prüfung. Zu finden nur mit dem Recht „IT-Infrastruktur ansehen“.

Die Anwendung gleicht den Index alle fünf Minuten an den Bestand an und schreibt nur, was sich geändert hat; nach
einer Änderung an Nachrichten, Formularen, Dateneigentümern, Systemen, Störungen, Tätigkeitsfeldern oder
Anlaufstellen sofort. Die Vektoren rechnet der Indexer nach (mit KI), bis dahin sind
neue Einträge über ihre Wörter zu finden.

Wer ein Modul nicht sieht (Verwaltung › Benutzer und Rechte › Module), findet dessen Angaben auch in der Suche
nicht. Jede dieser Quellen lässt sich unter Verwaltung › Anbindungen › Quellen ausschalten („eingeschaltet“);
dann verlassen ihre Angaben den Index und kommen nach dem Einschalten wieder. In der Suche lassen sie sich wie
jede Quelle an- und abwählen.

## Umfang einer Freigabe: Stufen und Regeln

Nicht jede Freigabe muss bis zum letzten Satz erschlossen sein. Unter Verwaltung › Anbindungen › Quellen führt an
jeder Freigabe und an den Quellen aus Microsoft 365 (SharePoint und Teams, OneDrive) der Verweis „Umfang“ zu ihrer
Stufe und ihren Regeln. Was hier für Freigaben steht, gilt für Microsoft 365 ebenso; die Unterschiede nennt der
Abschnitt „Microsoft 365“ weiter unten.

| Stufe | Der Indexer | Zu finden über | Antworten der KI |
|---|---|---|---|
| nur Titel | kennt Dateiname, Ordner und Rechte, liest die Datei nicht | Dateiname und Ordner | nein |
| Volltext | liest die Datei (auch mit Texterkennung), rechnet keine Vektoren | Dateiname, Ordner und Inhalt (Wörter) | nein |
| Volltext und KI | liest die Datei und rechnet Vektoren | Dateiname, Ordner, Inhalt und Bedeutung | ja |

Neue und bestehende Freigaben und Quellen aus Microsoft 365 stehen auf „Volltext und KI“; so war es bis 0.89 (bei
Microsoft 365 bis 0.91). Die Ablage, die Seiten der Bereiche, Prozesse und die Angaben aus dem Produkt
(Nachrichten, Telefonliste, Organigramm, Umfragen und Anträge, Dateneigentümer, IT-Infrastruktur) sind immer auf dieser Stufe.

Wofür welche Stufe:

- **nur Titel** für große Laufwerke, in denen niemand über den Inhalt suchen muss oder die KI nicht aus zufälligen
  Dateien antworten soll. Ein Abgleich von zehntausenden Dateien dauert Minuten; Lesen, Texterkennung und Vektoren
  entfallen, die Datenbank bleibt klein ([PRODUKTION.md](PRODUKTION.md), „Arbeitsspeicher der Datenbank“).
- **Volltext**, wenn der Inhalt über Wörter zu finden sein soll, die KI aber nur aus gepflegten Quellen antwortet.
  Das Rechnen der Vektoren entfällt, bei großen Beständen der längste Teil des Einlesens.
- **Volltext und KI** für alles, woraus die KI antworten soll.

**Regeln** heben ausgewählte Dateien über die Stufe der Freigabe, ohne sie zu kopieren. Eine Regel senkt nie; gelten
mehrere, zählt die höchste Stufe.

- *Ordner hochstufen*: ein Ordner relativ zur Freigabe (`Verträge/Kunden`, auch mit `\`), immer mit allen
  Unterordnern, und optional Dateimuster, mit Komma getrennt (`*.pdf, *.docx`; `pdf` gilt als `*.pdf`). Ohne Ordner
  gilt die Regel für die ganze Freigabe, ohne Muster für alle Dateien des Ordners.
- *Einzelne Dateien hochstufen*: eine Liste von Dateien mit ihrem Pfad in der Freigabe, eine je Zeile
  (`Verträge/Rahmenvertrag.pdf`), höchstens 1000 je Eingabe.

Groß- und Kleinschreibung zählt nicht. Eine Regel für eine Datei, die es (noch) nicht gibt, schadet nicht: Sie
greift, sobald die Datei auftaucht. Wird eine einzeln eingetragene Datei verschoben oder umbenannt, passt ihre
Regel nicht mehr; eine Ordner-Regel folgt dem Ordner nicht, sondern gilt für den eingetragenen Pfad.

**Was eine Änderung bewirkt.** Jede Änderung an Stufe oder Regeln merkt einen Abgleich vor; er stuft die Dokumente um:

- *Hinauf von „nur Titel“*: Die Dateien werden gelesen, in der üblichen Reihenfolge.
- *Hinauf von „Volltext“ auf „Volltext und KI“*: Der Indexer rechnet die Vektoren nach, ohne neu zu lesen.
- *Herunter auf „Volltext“*: Die Vektoren werden entfernt, der Text bleibt.
- *Herunter auf „nur Titel“*: Abschnitte und Vektoren werden entfernt; wartende Leseaufträge entfallen.

Herunterstufen löscht also, was der Indexer gelesen oder gerechnet hat; die Seite fragt deshalb nach. Die Dateien
auf dem Server fasst das nie an, und wieder hinaufstufen liest oder rechnet neu. Nach dem Herunterstufen einer
großen Freigabe sind die Abschnitte sofort weg; die Dateien der Datenbank werden erst mit Verwaltung › Wartung ›
„Platz freigeben“ kleiner ([PRODUKTION.md](PRODUKTION.md), „Wartung der Datenbank“). Stufe und Regeln stehen im
Protokoll.

Die Rechte gelten auf jeder Stufe gleich: Auch den Dateinamen findet nur, wer die Datei sehen darf (Sichtbarkeit der
Quelle, bei „Rechte je Datei“ die Rechte vom Server).

In der Suche stehen Dokumente der Stufe „Volltext“ in der Trefferliste wie alle anderen. Die Antwort der KI nennt
und verwendet sie nicht. Liegt dieselbe Datei zugleich in einer Quelle der Stufe „Volltext und KI“ (etwa in der
Ablage), antwortet die KI aus dieser Kopie.

**Suche über den Ordner.** Die Suche nimmt neben dem Dateinamen den Ordner: „Bauvorhaben Nord Angebot“ findet
`Angebot.pdf` im Ordner `Projekte/Bauvorhaben Nord`, auch auf der Stufe „nur Titel“. Jedes Wort der Suche muss im
Dateinamen oder im Ordner stehen (bei einer Freigabe der Pfad, bei Microsoft 365 Seite, Bibliothek und Ordner, in
der Ablage der Name des Ordners). Diese Treffer stehen hinter denen im Dateinamen und im Inhalt, die neuesten
Dateien zuerst, und tragen den Hinweis „Treffer im Ordner“.

**Microsoft 365.** Der Pfad für Regeln ist dort „Seite/Bibliothek/Ordner/Datei“, so wie die Trefferliste den Ort
zeigt, mit `/` statt „ / “: `Team Vertrieb/Dokumente/Angebote` für einen Ordner,
`Intranet/Dokumente/Richtlinien/Hausordnung.pdf` für eine Datei; bei OneDrive beginnt er mit
„OneDrive von Vorname Nachname“. Auf „nur Titel“ lädt der Indexer keine Datei herunter; Name, Ort und Rechte kommen
weiter mit jedem Abgleich. Eine neue Stufe oder Regel greift mit dem nächsten Abgleich für alle Dateien, auch wenn
Microsoft keine Änderung meldet. Die Übernahme in die Ablage gibt es nur für Freigaben.

## Dateien einer Freigabe in die Ablage übernehmen

Eine Regel kann ausgewählte Dateien auch in die Ablage übernehmen, statt sie nur hochzustufen. Die Ablage führt dann
die freigegebene Fassung: Suche, KI und „Öffnen“ zeigen sie, bis der Verantwortliche eine neue Fassung freigibt. Wer
auf der Freigabe an der Datei weiterarbeitet, veröffentlicht damit nichts.

Einrichten auf derselben Seite „Umfang“, Karte „In die Ablage übernehmen“:

- **Was**: ein Ordner der Freigabe mit allen Unterordnern und optional Dateimuster (`*.pdf`), oder einzelne Dateien
  mit ihrem Pfad, eine je Zeile. Es gilt dieselbe Schreibweise wie bei den Regeln zum Hochstufen.
- **Zielordner** in der Ablage. Eine Ordner-Regel legt die Unterordner der Freigabe darunter genauso an; einzeln
  eingetragene Dateien liegen direkt im Zielordner.
- **Verantwortlich**: die Person, die neue Fassungen freigibt. Die Angabe ist Pflicht und steht danach am Dokument.

Ablauf:

1. **Erste Übernahme.** Die Datei wird in die Ablage kopiert und ist sofort veröffentlicht (wer die Regel anlegt,
   hat sie ausgewählt). Sie wird gelesen und bekommt Vektoren wie jedes Dokument der Ablage, gleich auf welcher
   Stufe die Freigabe steht.
2. **Die Datei ändert sich auf der Freigabe.** In der Ablage entsteht ein Entwurf. Veröffentlicht bleibt die
   bisherige Fassung. Der Verantwortliche bekommt eine Mitteilung (und nach seiner Einstellung eine E-Mail); die
   Vorlage dafür steht unter Verwaltung › Anbindungen › Mitteilungen › „Vorlagen bearbeiten“, Gruppe „Ablage“.
3. **Freigeben oder verwerfen.** Der Verantwortliche sieht den Entwurf im Ordner der Ablage, kann ihn ansehen,
   freigeben oder verwerfen. Auch Administratoren dürfen das. Freigegeben wird der Entwurf die geltende Fassung und
   neu indexiert; verworfen bleibt alles, wie es war, bis sich die Datei auf der Freigabe das nächste Mal ändert.
   Ändert sich die Datei noch einmal, während ein Entwurf wartet, tritt die neue Fassung an seine Stelle.

Frühere Fassungen bleiben in der Ablage erhalten und lassen sich dort herunterladen ([WISSEN.md](WISSEN.md),
„Dokumente“).

Gut zu wissen:

- Die Übernahme läuft alle fünf Minuten und nach „Jetzt übernehmen“ sofort. Sie nimmt den Stand, den der Abgleich
  der Freigabe kennt (Größe und Änderungsdatum): Eine Änderung kommt also nach dem nächsten Abgleich an. Gelesen
  werden nur neue und geänderte Dateien. Ist nur das Änderungsdatum neu und der Inhalt derselbe, entsteht kein Entwurf.
- Die Datei der Freigabe ist in der Suche ausgeblendet, solange die Verbindung besteht; sonst stünde neben der
  freigegebenen Fassung die unfertige. Im Reiter Dokumente bleibt sie unter der Freigabe sichtbar und zu öffnen.
- Es gelten die Grenzen der Ablage: zugelassene Dateitypen und die Höchstgröße eines Uploads
  (`UPLOAD_ALLOWED_EXTS`, `UPLOAD_MAX_MB` in `.env`). Was nicht passt, nennt die Seite unter den Regeln, ebenso Dateien, deren
  Name es im Zielordner schon gibt. Abgelehntes wird erst nach einer Änderung der Datei oder mit „Jetzt übernehmen“
  wieder versucht.
- Die Kopien belegen Platz im Ordner der Uploads und gehören zur Sicherung.
- Wird die Datei auf der Freigabe gelöscht, bleibt das Dokument in der Ablage. Wird die Regel entfernt, bleiben die
  Dokumente ebenfalls; sie werden nur nicht mehr abgeglichen, und die Dateien der Freigabe sind wieder zu finden.
- Wer ein übernommenes Dokument in der Ablage löscht, während die Regel die Datei noch auswählt, bekommt es mit dem
  nächsten Lauf wieder.
- Wählen mehrere Regeln dieselbe Datei aus, gilt die zuerst angelegte.
- In der Ablage gilt die Sichtbarkeit des Zielordners, nicht die der Freigabe: Was dort liegt, sehen alle, soweit
  der Ordner nicht auf Abteilungen eingeschränkt ist.
- Für Dateien aus Microsoft 365 gibt es die Übernahme nicht.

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
  zu einer Microsoft-365-Gruppe gehören: Was die Mitglieder-Gruppe der Seite bearbeiten darf, finden die
  Mitglieder der Gruppe; was nur der Besitzer-Gruppe gehört, finden nur die Besitzer. Die Gruppen eines Benutzers
  (Mitglied und Besitzer) holt die Anwendung bei der Anmeldung mit Microsoft und bei jedem Abgleich, auch über
  mehrere Stufen. Wer sich nicht mit Microsoft anmeldet, sieht keine
  Dateien aus Microsoft 365.
- **Gäste** des Mandanten zählen nicht zur Organisation: Sie finden nur, was ihnen selbst oder ihren Gruppen
  freigegeben ist, wie in Microsoft 365.
- Was sich nicht auflösen lässt (Besuchergruppen, eigene SharePoint-Gruppen auch mit Schreibrecht, externe
  Benutzer), gibt niemandem Zugriff. Mitglieder- und Besitzer-Gruppe erkennt der Abgleich an den Nummern, die
  SharePoint ihnen beim Anlegen der Seite gibt (5 und 3). Die Übersicht der Verwaltung zählt Dateien, die deshalb für niemanden sichtbar sind.
- Treffer öffnen sich in Microsoft 365; dort prüft Microsoft die Rechte noch einmal.
- Die Übersicht der Verwaltung zeigt je Quelle Bibliotheken bzw. OneDrive-Speicher, Dateien und den letzten
  Abgleich; ausgeschaltet heißt die Quelle dort „aus“.
- Vor dem Einschalten von OneDrive klären, ob das mit Datenschutz und Betriebsrat abgestimmt ist: Auch wenn
  jeder nur seine eigenen und ihm freigegebenen Dateien findet, liegt der Text aller OneDrives im Index.

## Indexer

- Ein Upload wird sofort vorgemerkt und kommt vor dem Abgleich großer Freigaben dran.
- Dateien aus Freigaben und Microsoft 365 liest der Indexer in dieser Reihenfolge: Textdateien, Office-Dateien,
  dann PDF nach Größe. So ist früh viel zu finden; große Scans kommen zuletzt.
- Gelesene Dokumente sind sofort über den Volltext zu finden. Die Vektoren für die Bedeutungssuche rechnet der
  Indexer daneben in einem eigenen Faden, hochgeladene Dokumente zuerst; den Stand zeigt die Übersicht der
  Verwaltung.
- Freigaben werden alle `SCAN_INTERVAL_MINUTES` Minuten, Microsoft 365 nach der Einstellung „Abgleich alle …
  Minuten“ (Standard 60) und beides auf Knopfdruck in der Verwaltung abgeglichen; neu gelesen wird nur, was
  sich geändert hat.
- Der Abgleich einer Freigabe liest keine Datei: Er vergleicht Größe und Änderungsdatum und merkt vor. Die
  Prüfsumme rechnet der Auftrag beim Lesen; ist der Inhalt gleich geblieben, bleibt der Index, wie er ist. Eine
  geänderte Datei ist bis dahin mit dem alten Stand zu finden.
- Ein Abgleich läuft in drei Schritten, die die Übersicht der Verwaltung anzeigt: Ordner lesen (mit der Zahl der
  gefundenen Dateien), vergleichen, bei Rechten je Datei die Rechte lesen (mit dem Stand, etwa „1.200 von 49.308“).
  Aufträge legt er erst nach dem Vergleich an, und nur für neue und geänderte Dateien: Solange er Ordner liest und
  wenn sich nichts geändert hat, steht die Warteschlange auf 0. Das Lesen der Rechte fragt jede Datei einzeln
  beim Dateiserver ab und dauert bei großen Freigaben am längsten.
- Verschobene und umbenannte Dateien erkennt der Abgleich an Größe und Änderungsdatum: Das Dokument wird
  umgehängt und behält Abschnitte und Verknüpfungen; der Auftrag prüft danach die Prüfsumme. Gelesen wird
  die Datei nur neu, wenn sie nicht passt. Verschobene zählen nicht als gelöscht. Ordner und Dateiname stehen im
  Vektor: Der Indexer rechnet ihn im Hintergrund neu, bis dahin gilt der alte (siehe `KI.md`).
- Tabellen werden ohne die Füllzeichen des Exports gespeichert und zeilenweise mit wiederholtem Kopf geteilt; eine
  Zeile mit sehr langer Zelle wird als „Spalte: Wert“ geschrieben und geteilt. Kein Abschnitt ist länger, als das
  Embedding lesen kann.
- Für die Größe einer Datei gibt es keine Grenze. Textdateien (`.txt`, `.md`) liest der Indexer Zeile für Zeile
  und schreibt die Abschnitte in Teilen: Auch ein Export oder Protokoll mit hunderten Megabyte liegt nie ganz im
  Arbeitsspeicher und ist bis zur letzten Zeile zu finden – über den Volltext, sobald die Datei gelesen ist, über
  die Bedeutungssuche, sobald die Vektoren gerechnet sind (stufenweise, siehe `PRODUKTION.md`). Ein Absatz ohne
  Leerzeile oder eine Tabelle über 20 000 Zeichen wird dafür an einer Zeilengrenze geteilt (ein Absatz nach
  einem Satzende, eine Tabelle mit wiederholtem Kopf), eine Zeile ohne Ende an einem Leerzeichen. Dateien
  üblicher Größe ergeben dieselben Abschnitte wie zuvor.
- Der Indexer besteht aus einem Leitprozess (Zeitplan, Vektoren, Aufsicht) und `INDEXER_WORKERS` Leseprozessen
  (Vorgabe 1), die sich die Aufträge teilen. Mehr Leseprozesse lesen mehr Dateien gleichzeitig; während ein
  Abgleich läuft, lesen die anderen weiter. Jeder Leseprozess braucht eigenen Arbeitsspeicher und
  `INDEXER_THREADS` Kerne (siehe `PRODUKTION.md`). Dieselbe Datei an mehreren Orten liest nur einer;
  ihren Vektor bekommt sie für jeden Ort eigens, weil der Ordner darin steht.
- Texterkennung: Gescannte Seiten und Bilder in Dokumenten liest Tesseract. Ein Leseprozess erkennt bis zu
  `OCR_JOBS` Bildbereiche gleichzeitig (Vorgabe 4), jeden auf einem Kern; der erkannte Text ist derselbe wie
  nacheinander. `OCR_JOBS=1` schaltet das Nebeneinander ab.
- Stürzt ein Leseprozess an einer Datei ab oder kommt er länger als `JOB_TIMEOUT_S` (Vorgabe 30 Minuten) an
  ihr nicht voran, startet die Aufsicht ihn neu; die anderen arbeiten weiter. Die Datei wird einmal erneut
  versucht und dann als Fehler vermerkt. Die Liste steht in der Verwaltung, mit Schaltfläche zum erneuten
  Versuch. Wer eine sehr große Textdatei liest und dabei laufend Abschnitte schreibt, gilt nicht als hängend
  und darf so lange brauchen, wie die Datei lang ist. Dasselbe gilt für das Holen einer großen Datei.
- Zwischenablage: Dateien von einem Dateiserver (Zugang SMB) und aus Microsoft 365 holt der Indexer zum Lesen in
  seinen Ordner `/tmp` und löscht sie danach. Eine Grenze für die Größe gibt es nicht; geprüft wird der freie Platz.
  Passt eine Datei nicht neben die Reserve `TEMP_RESERVE_MB` (Vorgabe 1 GB), wird sie nicht geholt und steht mit
  „In der Zwischenablage fehlt Platz“ in der Liste der Fehler; der Indexer versucht sie von selbst wieder. Der Platz
  wird auch während des Holens geprüft, weil eine Datei wachsen kann und mehrere Leseprozesse gleichzeitig holen.
  Reste eines beendeten Leseprozesses räumt sein nächster Start.
- Dokumente mit Fehler liest der Indexer von selbst erneut: zuerst nach `ERROR_RETRY_MINUTES` (Vorgabe 60), dann
  jeweils nach der doppelten Zeit, höchstens einmal am Tag. War die Datei nicht erreichbar (Dateiserver oder
  Microsoft 365 antwortet nicht, Datei fehlt), wiederholt er das ohne Grenze; ein Ausfall des Dateiservers
  erledigt sich so von selbst. Scheitert er am Inhalt der Datei, hört er nach `ERROR_RETRY_MAX` Versuchen
  (Vorgabe 3) auf, bis sich die Datei ändert oder jemand „Erneut versuchen“ wählt. Dateien, an denen ein
  Leseprozess abgestürzt ist oder hing, versucht er nicht von selbst wieder. Bis zum Ergebnis bleibt der Fehler
  in der Übersicht stehen; die erneuten Versuche warten hinter allem, was neu oder geändert ist.
  `ERROR_RETRY_MINUTES=0` schaltet das ab.
- Rechenzeit und Speicher lassen sich in `.env` begrenzen (`INDEXER_WORKERS`, `INDEXER_THREADS`,
  `INDEXER_CPUSET`, `INDEXER_MEM_LIMIT`, `OCR_ENABLED`, `OCR_JOBS`).
