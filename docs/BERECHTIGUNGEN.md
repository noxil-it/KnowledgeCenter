# Berechtigungen

Wer was darf, ergibt sich aus drei Dingen: den **Gruppen** des Kontos, den **Rechten** dieser Gruppen (oder der
Person selbst) und dem Stand der **Module**. Eingestellt wird alles unter **Verwaltung › Benutzer und Rechte** (Reiter
Benutzer, Gruppen, Rechte, Module); Änderungen gelten sofort. Rollen gibt es in der Oberfläche nicht: Was früher
Rolle hieß, sind die drei Standardgruppen.

## Standardgruppen

Drei Gruppen gibt es immer. Sie stehen unter Gruppen an erster Stelle, lassen sich umbenennen und beschreiben, aber
nicht löschen:

- **Leser**: alle angemeldeten Benutzer. Ein Recht dieser Gruppe gilt für jeden.
- **Redakteure**: An dieser Gruppe hängen in der Vorgabe die meisten Rechte der Tabelle unten.
- **Administratoren**: haben immer alle Rechte, sehen jedes Modul im Testbetrieb und verwalten Benutzer,
  Anbindungen, Design, Gruppen und Rechte. Das lässt sich nicht einschränken.

Jedes Konto gehört zu Leser und höchstens zu einer der beiden anderen. Zugeordnet wird unter **Benutzer** („Gruppe“
am Konto) oder bei Konten aus dem Verzeichnis über die dort gewählten Verzeichnisgruppen (Anbindungen › Anmeldung);
die Seite der Gruppe zeigt, wer dazugehört. Als Zielgruppe, als Prüfende und als Tester eines Moduls zählen die
Standardgruppen wie jede andere Gruppe.

**Mindestens ein Administrator**: Der letzte aktive Administrator lässt sich weder herabstufen noch sperren noch
löschen, auf keinem Weg. Die Verwaltung lehnt es ab, eine Anmeldung über das Verzeichnis lässt ihm die Gruppe, auch
wenn seine Verzeichnisgruppen sie nicht mehr hergeben, und der Abgleich gesperrter Konten lässt ihn aktiv (mit
Warnung im Log). Zusätzlich sichert es die Datenbank selbst ab.

## Was jeder Angemeldete darf

Ein Konto, das nur zur Gruppe Leser gehört und kein weiteres Recht hat, kann lesen, was für es freigegeben ist, und ändert nur,
was es selbst betrifft:

- **eigenes Konto**: Kennwort, Zwei-Faktor-Anmeldung und E-Mail-Adresse für Mitteilungen (lokale Konten), Farbmodus, die eigene
  Mobilnummer in der Telefonliste ausblenden (wenn die Verwaltung das erlaubt). Über die Adresse hängen Abteilung,
  Standort und der eigene Eintrag der Telefonliste am Konto. Deshalb lässt sich selbst nur eine Adresse eintragen,
  die zu keinem anderen Konto und zu keiner Person in Organigramm oder Telefonliste gehört; solche Adressen kommen
  aus dem Verzeichnis oder von der Verwaltung (Benutzer und Rechte).
- **eigene Ansicht**: Favoriten der Telefonliste, Mitteilungen und
  Nachrichten als gelesen vermerken, Rückmeldung zur eigenen Suchanfrage.
- **was an sie gerichtet ist**: das Schwarze Brett ansehen; Nachrichten, die sie sieht, mit „Gefällt mir“ versehen und kommentieren; Formulare ausfüllen und Anträge stellen, deren Zielgruppe sie angehört; Anträge
  entscheiden, die bei ihr zur Genehmigung liegen; Nachrichten und Seiten mit
  Lesebestätigung bestätigen; eine an sie gerichtete Kenntnisnahme bestätigen; den Stand
  einer Maßnahme melden, für die sie verantwortlich ist; als eingetragener Dateneigentümer die Zugriffe auf den
  eigenen Ort bestätigen; der IT eine Störung melden (sofern nicht abgeschaltet); die eigene Überprüfung erledigen, ihre Prüfenden festlegen und einen Entwurf freigeben; als Prüfende eine Rückmeldung geben und einen Entwurf hochladen;
  eine zugewiesene Aufgabe abhaken.
- **in Bereichen, die sie lesen darf**: Seiten beobachten, kommentieren und eigene Kommentare löschen. Seiten
  anlegen, ändern und löschen nur dort, wo der Bereich ihr „Bearbeiten“ gibt; eine Nachricht zur Seite legt auch
  dann nur an, wer „Nachrichten erstellen“ darf.
- **Prozesse**: Zu sehen ist, was freigegeben ist. Einen Prozess gibt es für sie erst mit seiner ersten Freigabe;
  wird danach wieder daran gearbeitet, liest sie weiter die freigegebene Fassung. Entwürfe sieht, wer Prozesse
  bearbeiten oder freigeben darf.
- **Telefonliste drucken und exportieren**: in der Vorgabe für alle (Recht in der Tabelle unten, entziehbar).

Alles andere antwortet mit „Dafür fehlt Ihnen die Berechtigung“: jede Seite der Verwaltung, Hochladen und Ändern
von Dokumenten, Nachrichten und Formulare erstellen, Organigramm, Telefonliste, Prozesse und IT-Infrastruktur
bearbeiten.

## Gruppen

Eine Gruppe fasst Benutzer zusammen. Es gibt drei Wege, die sich mischen lassen:

- **von Hand**: Gruppe anlegen und Mitglieder ankreuzen.
- **aus dem Verzeichnis**: der Gruppe unter „Bearbeiten“ Gruppen aus Microsoft 365 und Active Directory zuordnen,
  beliebig gemischt und bis zu 50 je Gruppe. Mitglied ist, wer eine davon bei der Anmeldung mitbringt (Microsoft
  365: Objekt-ID der Gruppe, Active Directory: ihr Name). Sind beide Verzeichnisse angebunden, ordnet man die
  Gruppe aus jedem zu: Wer sich über das eine anmeldet, bringt nur dessen Gruppen mit. Das Feld sucht beim Tippen;
  zur Auswahl stehen die Gruppen aus Microsoft 365 (wenn die Anbindung eingerichtet ist), die Gruppen aus dem
  Active Directory (gelesen mit dem Dienstkonto unter der Suchbasis) und alle, die Benutzer bisher mitgebracht
  haben. Tragen zwei Gruppen denselben Namen, steht die Herkunft dabei. Ein Name, der nicht in der Liste steht,
  gilt als Name einer Gruppe aus dem Active Directory. „Gruppe aus Microsoft 365 oder Active Directory“ neben der
  Liste legt eine Gruppe gleich mit Namen und Zuordnung an.

  Die Mitgliedschaft folgt dem Verzeichnis jeweils bei der nächsten Anmeldung der Person. Aus dem Active Directory
  zählen die Gruppen, in denen die Person direkt Mitglied ist (`memberOf`), nicht Gruppen in Gruppen. Die
  Standardgruppen Redakteure und Administratoren bekommen ihre Verzeichnisgruppen weiter unter Anbindungen ›
  Anmeldung ([ANMELDUNG.md](ANMELDUNG.md)).

- **über die Abteilung**: der Gruppe unter „Bearbeiten“ Abteilungen zuordnen (bis zu 30). Mitglied ist, wer zu
  einer davon gehört. Die Abteilung einer Person kommt aus dem Organigramm, sonst aus der Telefonliste, zugeordnet
  über die E-Mail-Adresse des Kontos; es gilt der Stand von jetzt, ohne neue Anmeldung. Konten ohne Abteilung
  (auch Dienstkonten der Schnittstelle) gehören über diesen Weg zu keiner Gruppe.

Die Liste der Gruppen nennt unter „Herkunft“, woher die Mitglieder kommen, die Seite der Gruppe zeigt es je Person
(„Verzeichnis“, „Abteilung“).

Gruppen lassen sich an vier Stellen verwenden: für Rechte, als Tester eines Moduls, als Zielgruppe (Formulare,
Bereiche: Art „Gruppe“ mit dem Namen der Gruppe) und als Prüfende bei Dokumenten. Wird eine Gruppe gelöscht, sind
ihre Rechte entzogen.

## Rechte

Jedes Recht lässt sich beliebig oft vergeben: an Gruppen (auch an die Standardgruppen Leser und Redakteure), an
Abteilungen und an einzelne Benutzer. Es genügt ein Treffer. Zur Wahl stehen die Abteilungen aus Organigramm und
Telefonliste. Für mehrere Rechte auf einmal ordnet man die Abteilung einer Gruppe zu und gibt der Gruppe die
Rechte.

**Wer die Abteilung bestimmt, bestimmt die Rechte mit.** Die Abteilung steht im Organigramm und in der
Telefonliste. Wer eines von beiden bearbeiten darf (in der Vorgabe die Redakteure), kann eine Person in eine
Abteilung setzen und ihr damit deren Gruppen und Rechte geben. Kommen beide aus dem Verzeichnis, folgt die
Abteilung dem Abgleich. Die Gruppe Administratoren lässt sich über eine Abteilung nicht vergeben.

| Modul | Recht | Vorgabe |
|---|---|---|
| Start | Anwendungen der Startseite bearbeiten (Kacheln und Gruppen für alle oder eine Abteilung: hinzufügen, ändern, ordnen, entfernen) | nur Administratoren |
| Nachrichten | Nachrichten erstellen, veröffentlichen und bearbeiten (auch die anderer), Vorlagen pflegen | Redakteure |
| Schwarzes Brett | Schwarzes Brett verwalten (Seiten, Inhalte, Anzeige ohne Anmeldung) | Redakteure |
| Bereiche | Bereiche anlegen und verwalten (Name, Lesen/Bearbeiten, Löschen), und zwar die Bereiche, die man bearbeiten darf; wer anlegt, darf seinen Bereich bearbeiten | nur Administratoren |
| Umfragen | Umfragen erstellen und veröffentlichen; Antworten sieht nur, wem sie gehören | Redakteure |
| Anträge | Antragsformulare erstellen und veröffentlichen; Antworten sieht nur, wem sie gehören | Redakteure |
| Anträge | Kataloge pflegen (die Datengrundlage der „Auswahl mit Zuständigen“, etwa ein interner Shop) | Redakteure |
| Telefonliste | Telefonliste bearbeiten (Einträge von Hand) | Redakteure |
| Telefonliste | Telefonliste drucken und exportieren (Drucken / PDF, vCard) | Leser (alle) |
| Dateneigentümer | Dateneigentümer eintragen und bearbeiten (Orte von Hand, weitere Eigentümer, Ausblenden) | nur Administratoren |
| Berechtigungsanträge | Berechtigungen beantragen (für sich oder andere) | Leser (alle) |
| Berechtigungsanträge | Berechtigungsanträge umsetzen und verwalten (alle Anträge sehen, umsetzen, streichen, zurückziehen; entscheiden, wo niemand zuständig ist) | nur Administratoren |
| IT-Infrastruktur | IT-Infrastruktur ansehen (der Reiter mit Ausfallzeiten und Verlauf, Bericht exportieren) | nur Administratoren |
| IT-Infrastruktur | Systeme, Störungen und Wartungen pflegen | nur Administratoren |
| Fragen & Suchen | Auswertung der Suche ansehen (häufigste Suchen, Suchen ohne Treffer; ohne Namen) | nur Administratoren |
| Dokumente | Dokumente hochladen und bearbeiten (Ordner, Ersetzen, Verschieben, Löschen) | Redakteure |
| Dokumente | Überprüfungen einrichten und Verantwortliche ändern; alle Überprüfungen sehen und erledigen | Redakteure |
| Organigramm | Organigramm bearbeiten | Redakteure |
| Prozesse | Prozesse erstellen und bearbeiten, Kategorien und Managementsysteme pflegen | nur Administratoren |
| Prozesse | Prozesse freigeben | nur Administratoren |
| Kenntnisnahme | Kenntnisnahme verlangen und auswerten (wer bestätigt hat, wer fehlt) | Redakteure |
| Maßnahmen | Maßnahmen anlegen, zuweisen und alle sehen | Redakteure |

Eine Nachricht auf der Startseite entsteht nur mit dem Recht „Nachrichten erstellen“, auch über den Haken „Als
Nachricht auf der Startseite“ an einem Formular oder an der Seite eines Bereichs.

Beispiel: Die Gruppe „IT“ bekommt „IT-Infrastruktur ansehen“ und „Systeme, Störungen und Wartungen pflegen“.
Ihre Mitglieder sehen den Reiter und pflegen ihn; alle anderen sehen nur die Karte „Systemstatus“ auf der
Startseite.

Nicht über Rechte, sondern am Gegenstand geregelt bleiben: Lesen und Bearbeiten in den **Bereichen** (je Bereich),
die Sichtbarkeit von **Freigaben** und Microsoft 365 (Verwaltung › Anbindungen › Quellen, [QUELLEN.md](QUELLEN.md)) und alles, was nur der Person
zusteht, die es betrifft (eigene Überprüfung erledigen, zugewiesene Aufgabe abhaken, eigenes Formular auswerten).

## Module

Jedes Modul ist **an**, **aus** oder im **Testbetrieb**:

| Stand | Wer sieht das Modul |
|---|---|
| an | alle, im Rahmen ihrer Rechte |
| Testbetrieb | die eingetragenen Tester (Gruppen, Benutzer) und alle Administratoren |
| aus | niemand, auch kein Administrator; einschalten lässt es sich jederzeit wieder |

Module: Nachrichten, Schwarzes Brett, Bereiche, Umfragen, Anträge, Telefonliste, Dateneigentümer, Berechtigungsanträge, IT-Infrastruktur,
Fragen & Suchen, Dokumente, Organigramm, Tätigkeitsfelder, Prozesse, Überprüfungen, Kenntnisnahme, Maßnahmen. Start,
Mitteilungen und die Verwaltung sind immer an. Kenntnisnahme, Berechtigungsanträge und das Schwarze Brett sind zuschaltbar und nach der
Installation aus.

**Tätigkeitsfelder** hat keinen eigenen Reiter: Das Modul schaltet Tätigkeitsfelder und Anlaufstellen in Mein Konto,
Telefonliste, Organigramm und an der Schnittstelle. In Suche und KI stehen sie nur, solange das Modul **an** ist;
im Testbetrieb sehen die Tester sie in der Oberfläche, die KI kennt sie noch nicht (der Index gilt für alle).
Eingetragenes bleibt beim Ausschalten erhalten ([INTRANET.md](INTRANET.md#tätigkeitsfelder-und-anlaufstelle)).

Ist ein Modul für eine Person zu, fehlt sein Reiter, seine Seiten antworten mit „Diese Seite gibt es nicht“, und
seine Felder auf der Startseite entfallen. Seiten der Bereiche und Prozesse erscheinen dann auch nicht in der
Suche. Einzelne Dokumente lassen sich weiter öffnen, wenn „Dokumente“ aus ist, weil Suche, Bereiche und Prozesse
darauf verweisen. Daten bleiben erhalten; ein laufendes Formular oder eine fällige Überprüfung meldet sich
weiter per Mitteilung.

## API-Schlüssel

Andere Programme greifen über die Schnittstelle `/api/v1` zu ([API.md](API.md)) und melden sich mit einem
API-Schlüssel an (Benutzer und Rechte › API-Schlüssel, nur Administratoren). Ein Schlüssel hat keine eigenen
Rechte: Er handelt als ein Konto und darf, was dieses Konto darf.

- **Dienstkonto**: ein Konto nur für die Schnittstelle, ohne Kennwort und ohne Anmeldung an der Oberfläche. Es
  steht unter Benutzer („Dienstkonto (API)“), gehört zu den Lesern oder den Redakteuren, lässt sich in Gruppen
  aufnehmen und bekommt Rechte wie jeder Benutzer. Administrator wird ein Dienstkonto nie. Mitteilungen bekommt
  es nicht, als Empfänger von Formularen zählt es nicht.
- **vorhandener Benutzer**: Der Schlüssel handelt mit dessen Rechten; wird der Benutzer gesperrt, gilt auch der
  Schlüssel nicht mehr.
- **nur lesen** und **gültig bis** schränken einen Schlüssel zusätzlich ein. Sperren wirkt sofort.

Module gelten auch an der Schnittstelle: Ein ausgeschaltetes Modul antwortet dort mit 404.

Benutzer, Gruppen, Rechte, Module und Einstellungen lassen sich auch über die Schnittstelle verwalten (`/admin`),
aber nur mit einem Schlüssel, der als Administrator handelt. API-Schlüssel selbst entstehen nur in der Oberfläche.

## Überprüfungen

Den Reiter „Überprüfungen“ und die Karte auf der Startseite sieht nur, wer damit zu tun hat: wer für ein Dokument
verantwortlich ist, wer zur Prüfung eingetragen ist, wer einer prüfenden Gruppe angehört, und wer Überprüfungen
einrichten darf (er sieht alle).

Als Prüfende lassen sich einzelne Personen und **Gruppen** eintragen. Alle Mitglieder einer prüfenden Gruppe
werden benachrichtigt, wenn die Gruppe eingetragen wird und wenn die Überprüfung ansteht oder überfällig ist. Es
genügt, dass ein Mitglied seine Rückmeldung gibt: Sie gilt für die ganze Gruppe und nennt, wer sie gegeben hat
(nur diese Person kann sie noch ändern). Mit „Überprüft“ beginnt der nächste Turnus, und die Rückmeldungen sind
wieder offen.

| Wer | darf an der Überprüfung |
|---|---|
| Recht „Überprüfungen einrichten und Verantwortliche ändern“ | einrichten, ändern, entfernen (am Dokument und für einen ganzen Ordner, dort auch als Regel für später Hochgeladenes), verantwortliche Person und Prüfende festlegen, abschließen |
| verantwortliche Person des Dokuments (es gibt je Dokument eine, für Freigabe und Überprüfung) | Prüfende festlegen, Entwurf hochladen, freigeben oder verwerfen, abschließen |
| Prüfende (Person oder Mitglied einer Gruppe) | Rückmeldung geben (keine Änderungen, Änderungsvorschlag), Entwurf hochladen, geltende Fassung und Entwurf herunterladen – nicht: Prüfende oder Verantwortliche ändern, freigeben, abschließen |

Liegt das Dokument in einem Ordner, den die Person nicht sehen darf, bleibt es dabei: Termin ja, Datei und
Entwurf nein.

## Protokoll

Unter Verwaltung › Protokoll steht, wer wann was geändert hat. Die Seite sehen nur Administratoren, wie alle
Seiten der Verwaltung. Festgehalten werden:

- Anmeldung (lokal, Active Directory, Microsoft), fehlgeschlagene Anmeldung mit Grund, Abmeldung, eigenes
  Kennwort geändert
- Benutzer angelegt, geändert (Gruppe, aktiv, E-Mail), Kennwort zurückgesetzt, aus Microsoft 365 übernommen,
  vom Verzeichnis gesperrt oder freigegeben
- Gruppen angelegt, geändert (mit Mitgliedern) und gelöscht, Rechte vergeben und entzogen, Module umgestellt
- API-Schlüssel angelegt, gesperrt, freigegeben und gelöscht (nie der Schlüssel selbst)
- Freigaben aufgenommen, geändert und entfernt
- Dokumente gelöscht und verschoben, Ordner gelöscht
- Einstellungen geändert (nur die Namen der Felder, nie die Werte)
- Lizenzschlüssel eingetragen (Nummer und Lizenznehmer, nie der Schlüssel)
- Sicherungen erstellt, gelöscht und wiederhergestellt (bei einzelnen Teilen mit deren Namen)

Je Eintrag: Zeitpunkt, Person (oder „System“ bei Abgleichen und Zeitplänen), Ereignis, betroffenes Objekt,
Einzelheiten und die Adresse, von der die Anfrage kam. Kennwörter, Schlüssel und Inhalte von Dokumenten stehen
nie darin. Filtern lässt sich nach Zeitraum, Person und Ereignis; „CSV exportieren“ liefert die gefilterte
Liste (Semikolon getrennt, für Excel).

In der Oberfläche lassen sich Einträge weder ändern noch löschen. Die Wartung entfernt Einträge, die älter sind
als die Aufbewahrung (Vorgabe 365 Tage, `0` = unbegrenzt). Einstellen unten auf der Seite Protokoll
(„Aufbewahren … Tage“, gilt sofort, statt `.env`) oder in `.env` mit `AUDIT_RETENTION_DAYS`. Eine vollständige Wiederherstellung ersetzt auch das
Protokoll durch den Stand der Sicherung; die Wiederherstellung selbst steht danach als erster neuer Eintrag darin.
Beim Wiederherstellen einzelner Teile bleibt das Protokoll, wie es ist.

Jedes Ereignis steht außerdem als JSON-Zeile im Log der App (Logger `kc.audit`, Felder `event`, `actor`,
`actor_id`, `target`, `detail`, `ip`). Wer ein SIEM betreibt, leitet die Container-Logs dorthin weiter,
z. B. mit dem Logging-Treiber `syslog` oder `fluentd` von Docker, und filtert auf `"logger": "kc.audit"`.

Hinter einem Reverse-Proxy sieht die Anwendung nur dessen Adresse. Steht seine Adresse in
`FORWARDED_ALLOW_IPS` (in `.env`), übernimmt sie die echte Adresse aus `X-Forwarded-For`.
