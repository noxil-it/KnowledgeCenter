# Schnittstelle (API)

Über die Schnittstelle lesen und schreiben andere Programme, was sonst Menschen in der Oberfläche tun: ein
Monitoring meldet Störungen, das Personalsystem pflegt das Organigramm, ein Redaktionswerkzeug veröffentlicht
Nachrichten, eine Anzeige im Foyer liest sie.

- Adresse: `https://<ihre-adresse>/api/v1`
- Format: JSON (UTF-8), Zeitpunkte nach ISO 8601 (`2026-11-19T14:30:00+01:00`), Tage als `2026-11-19`
- Anmeldung: API-Schlüssel im Kopf der Anfrage
- Beschreibung aller Endpunkte zum Einlesen (OpenAPI 3): `GET /api/v1/openapi.json`

## Schlüssel anlegen

Verwaltung › Benutzer und Rechte › **API-Schlüssel** (nur Administratoren):

1. Namen vergeben, zum Beispiel „Monitoring“.
2. **Handelt als** wählen:
   - *Neues Dienstkonto* (Vorgabe): ein Konto nur für die Schnittstelle, in der Gruppe Leser oder Redakteure. Es
     hat kein Kennwort und meldet sich nie an der Oberfläche an.
   - *ein vorhandenes Konto*: Der Schlüssel darf genau, was dieser Benutzer oder dieses Dienstkonto darf.
3. Wahlweise **nur lesen**, ein Ablaufdatum und eigene Grenzen setzen (siehe „Grenzen“).
4. Den angezeigten Schlüssel kopieren. Er wird nur dieses eine Mal gezeigt; gespeichert ist nur ein Prüfwert.

Ein Schlüssel für das Konto einer Person aus dem Verzeichnis (Active Directory, Microsoft 365) **ruht**, wenn sich
die Person 30 Tage nicht angemeldet hat: Gruppen und Rolle des Kontos stammen von ihrer letzten Anmeldung, und ein
Schlüssel soll nicht auf Dauer mit einem alten Stand arbeiten. Die Liste zeigt dann „ruht“, die Schnittstelle
antwortet mit 401; mit der nächsten Anmeldung der Person gilt der Schlüssel wieder. Die Frist steht unter
**Grenzen** (`API_KEY_LOGIN_DAYS`, 0: nie). Für Programme ist ein Dienstkonto die bessere Wahl: Es ruht nie.

Ein Schlüssel lässt sich jederzeit sperren, wieder freigeben oder löschen. Die Liste zeigt, wann und von welcher
Adresse er zuletzt benutzt wurde. Zum Wechseln legt man einen zweiten Schlüssel für dasselbe Konto an („Handelt
als“ das Dienstkonto), stellt das Programm um und löscht den alten. Mit dem letzten Schlüssel eines Dienstkontos
wird das Konto gesperrt; es bleibt als Verfasser dessen stehen, was es angelegt hat.

Ein Dienstkonto ohne Schlüssel lässt sich unter Benutzer und Rechte › Benutzer **löschen**. Was es angelegt hat,
bleibt und steht danach ohne Verfasser da; seine Rechte und seine Einträge in Zielgruppen entfallen. Im Protokoll
bleiben seine Einträge mit dem Namen stehen. Solange ein Schlüssel besteht, gibt es den Knopf nicht. Andere Konten
werden nicht gelöscht, nur gesperrt.

## Was ein Schlüssel darf

Dasselbe wie sein Konto, nach denselben Regeln wie für Benutzer ([BERECHTIGUNGEN.md](BERECHTIGUNGEN.md)):

- **Gruppe**: Ein Dienstkonto steht unter Benutzer und Rechte › Benutzer („Dienstkonto (API)“) und gehört zu den
  Lesern oder den Redakteuren. Administrator wird ein Dienstkonto nie; wer die Verwaltung über die Schnittstelle
  braucht, legt den Schlüssel für einen Administrator an.
- **Rechte**: unter Benutzer und Rechte › Rechte an das Dienstkonto oder an eine Gruppe vergeben, in der es
  Mitglied ist (zum Beispiel „Systeme, Störungen und Wartungen pflegen“ für das Monitoring).
- **Module**: Ein ausgeschaltetes Modul gibt es auch an der Schnittstelle nicht (404).
- **Bereiche**: Ein Schlüssel sieht die Bereiche, die sein Konto lesen darf, und schreibt Seiten, wo es
  „Bearbeiten“ hat. Dazu trägt man das Dienstkonto am Bereich als Benutzer ein oder nimmt es in eine Gruppe auf.
- **Zielgruppen**: Nachrichten an alle sieht jedes Konto. Ein Dienstkonto hat keine Abteilung und keinen Standort;
  mit dem Recht, Nachrichten zu schreiben, liest es mit `scope=all` alle.

Dienstkonten bekommen keine Mitteilungen und zählen nicht als Empfänger von Formularen. Was ein Schlüssel
anlegt, trägt den Namen seines Kontos als Verfasser, und was die Oberfläche protokolliert, steht auch für die
Schnittstelle im Protokoll.

## Erste Schritte

```bash
KC=https://wissen.example.de/api/v1
KEY=kc_…

# Stimmt der Schlüssel, und was darf er?
curl -H "Authorization: Bearer $KEY" $KC

# Telefonliste durchsuchen
curl -H "Authorization: Bearer $KEY" "$KC/phones?q=empfang"

# Störung melden (System über seinen Namen), später beenden
curl -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
     -d '{"system": "ERP", "title": "Datenbank nicht erreichbar", "notify": {"kind": "alle"}}' $KC/it/incidents
curl -X POST -H "Authorization: Bearer $KEY" $KC/it/incidents/17/resolve
```

Statt `Authorization: Bearer …` geht auch der Kopf `X-API-Key: …`. Die Sitzung eines im Browser angemeldeten
Benutzers gilt an der Schnittstelle nicht.

## Regeln

| | |
|---|---|
| Listen | `{"count": 2, "items": […]}` |
| Anlegen | `POST`, Antwort 201 mit dem angelegten Eintrag |
| Ändern | `PATCH` (auch `PUT`): Nur die genannten Felder ändern sich, Listen werden jeweils ganz ersetzt |
| Löschen | `DELETE`, Antwort 204 ohne Inhalt |
| Unbekannte Felder | werden abgelehnt (422), damit ein Tippfehler nicht still verloren geht |

Fehler kommen als `{"detail": "…"}` mit einer Meldung auf Deutsch:

| Code | Bedeutung |
|---|---|
| 400 | Angaben abgelehnt; die Meldung ist dieselbe wie in der Oberfläche |
| 401 | Schlüssel fehlt, ist ungültig, gesperrt oder abgelaufen, oder sein Konto ist gesperrt |
| 403 | Dem Konto fehlt das Recht, oder der Schlüssel darf nur lesen; auch: die Anwendung hat keine gültige Lizenz |
| 404 | Gibt es nicht, oder nicht für dieses Konto (auch: Modul ausgeschaltet) |
| 409 | Passt nicht zum Stand, zum Beispiel ein schon gesendetes Formular ändern |
| 422 | Die Anfrage passt nicht zum Schema (Feld fehlt, falscher Typ, unbekanntes Feld) |
| 429 | Zu viele Anfragen; der Kopf `Retry-After` nennt die Sekunden bis zur nächsten (siehe „Grenzen“) |

**Zielgruppen** (Empfänger eines Formulars, Rechte eines Bereichs) sind Listen aus `{"kind": …, "value": …}`:
`alle` (ohne Wert), `abteilung` und `standort` (Name), `gruppe` (Name der Gruppe), `benutzer` (Nummer des Kontos).

**Texte** von Nachrichten und Seiten nutzen die einfache Auszeichnung der Oberfläche: `# Überschrift`, `- Liste`,
`1. Liste`, `**fett**`, `*kursiv*`, `[Text](https://…)`. HTML wird nicht angenommen; beim Lesen liefert `html`
die fertige Darstellung.

## Grenzen

Gezählt wird je Schlüssel, nicht je Adresse: Mehrere Programme hinter derselben Adresse stören sich nicht.

| | Vorgabe | |
|---|---|---|
| Anfragen | 600 je Minute | gleichmäßig 10 je Sekunde, kurzzeitig bis 60 auf einmal |
| Suche (`/search`) | 60 je Minute | eigener Zähler, kurzzeitig bis 10 auf einmal; jede Suche belegt die KI-Dienste |
| Ungültige Schlüssel | 10 je Minute und Adresse | danach 15 Minuten lang 429 für diese Adresse |

- Über der Grenze kommt 429 mit `Retry-After` (Sekunden). Das Programm wartet so lange und wiederholt die
  Anfrage. In n8n am Knoten „HTTP Request“ unter Settings **Retry On Fail** einschalten (Wartezeit 1000 ms oder
  mehr), bei vielen Einträgen zusätzlich unter Options **Batching** (zum Beispiel 10 Einträge je Sekunde).
- Ein Abruf einer Liste ist eine Anfrage: Wer die Dateneigentümer, die Telefonliste oder das Organigramm ausliest,
  bleibt weit unter der Grenze.
- Die Vorgaben stehen unter Verwaltung › Benutzer und Rechte › API-Schlüssel › **Grenzen** (0: unbegrenzt bzw.
  nicht zählen) oder in `.env` (`API_LIMIT_PER_MINUTE`, `API_LIMIT_SEARCH_PER_MINUTE`, `API_AUTH_FAILURES`,
  `API_AUTH_LOCK_MINUTES`). Je Schlüssel lässt sich in der Liste unter „Je Minute“ eine eigene Grenze setzen (leer:
  Vorgabe, 0: unbegrenzt), etwa für ein Monitoring, das viele Meldungen auf einmal schickt.
- Die Sperre nach ungültigen Schlüsseln trifft keinen gültigen Schlüssel: Ein falsch eingerichtetes Programm
  sperrt das richtig eingerichtete hinter derselben Adresse nicht aus. Anfragen ganz ohne Schlüssel zählen nicht.
- `GET /api/v1` nennt unter `limits` die Grenzen des eigenen Schlüssels.
- Die Zähler liegen im Arbeitsspeicher der Anwendung und beginnen nach einem Neustart neu.

## Endpunkte

Alle Adressen stehen unter `/api/v1`. Die Spalte „Verlangt“ nennt das Recht aus Benutzer und Rechte › Rechte;
„–“ heißt: jedes Konto.

### Allgemein

| | Adresse | Verlangt | |
|---|---|---|---|
| GET | `/` (also `/api/v1` selbst) | – | Konto, Gruppe, Rechte, Module und Grenzen des Schlüssels |
| GET | `/openapi.json` | – | Beschreibung aller Endpunkte |
| GET | `/search?q=…` | – | Suche über Ablage, Freigaben, Microsoft 365, Bereiche und Prozesse, soweit das Konto sie sehen darf; `source_id` grenzt ein |

### Nachrichten

Eine gespeicherte Nachricht ist sofort für ihre Zielgruppe sichtbar. Was erst geprüft werden soll, legt man mit
`"publish": false` als Vorlage ab; Vorlagen sehen nur die, die Nachrichten schreiben dürfen (in der Oberfläche
unter Nachrichten › Vorlagen). `…/publish` macht aus der Vorlage eine sichtbare Nachricht.

| | Adresse | Verlangt | |
|---|---|---|---|
| GET | `/news` | – | sichtbare Nachrichten; `scope=all` (alle Zielgruppen) und `scope=templates` verlangen das Schreibrecht |
| GET | `/news/{id}` | – | eine Nachricht mit `html` und Bildern |
| POST | `/news` | Nachrichten erstellen | Felder: `title`, `body`, `audience` (`alle`, `abteilung`, `standort`), `audience_value`, `important`, `must_confirm`, `link_url`, `link_label`, `expires_on`, `notify`, `publish` |
| PATCH | `/news/{id}` | Nachrichten erstellen | ändern; `notify: true` benachrichtigt (erneut) |
| POST | `/news/{id}/publish` | Nachrichten erstellen | Vorlage veröffentlichen; wahlweise `expires_on`, `notify` |
| DELETE | `/news/{id}` | Nachrichten erstellen | |
| POST | `/news/{id}/images` | Nachrichten erstellen | Bild anhängen (`multipart/form-data`, Feld `file`; PNG, JPEG, GIF, WebP) |
| GET | `/news/{id}/images/{bild}` | – | Bild laden |
| DELETE | `/news/{id}/images/{bild}` | Nachrichten erstellen | |

`notify` schickt der Zielgruppe eine Mitteilung, mit eingerichtetem Versand auch per E-Mail und in die
Teams-Kanäle.

### Telefonliste

Geschrieben werden nur Einträge von Hand. Was aus Microsoft 365 oder Active Directory kommt, ändert das Verzeichnis.

| | Adresse | Verlangt | |
|---|---|---|---|
| GET | `/phones` | – | `q` sucht in Name, Funktion, Firma, Abteilung, Standort, Kurzwahl, Nummern, Tätigkeitsfeldern; `source` = `m365`, `ldap`, `hand`; jeder Eintrag nennt seine Tätigkeitsfelder (`topics`, nur lesen) |
| GET | `/phones/{id}` | – | |
| POST | `/phones` | Telefonliste bearbeiten | `name`, `kind` (`person`, `raum`, `funktion`), `honorific` (Titel wie Dr., nur bei Personen), `title`, `company`, `department`, `location`, `landline`, `mobile`, `speed_dial` (Kurzwahl), `fax`, `email` |
| PATCH | `/phones/{id}` | Telefonliste bearbeiten | |
| DELETE | `/phones/{id}` | Telefonliste bearbeiten | |

### Bereiche und Seiten

| | Adresse | Verlangt | |
|---|---|---|---|
| GET | `/spaces` | – | Bereiche, die das Konto lesen darf |
| GET | `/spaces/{id}` | Lesen im Bereich | mit Rechten (`read`, `edit`) und Seitenbaum |
| POST | `/spaces` | Bereiche anlegen und verwalten | `name`, `description`, `read`, `edit` (Zielgruppen) |
| PATCH | `/spaces/{id}` | Bereiche anlegen und verwalten, Bearbeiten im Bereich | |
| DELETE | `/spaces/{id}` | wie oben | mit allen Seiten |
| GET | `/spaces/{id}/pages` | Lesen im Bereich | Seiten in Baumreihenfolge mit Tiefe |
| POST | `/spaces/{id}/pages` | Bearbeiten im Bereich | `title`, `body`, `parent_id`, `must_confirm`, `read_by`, `as_news` |
| POST | `/spaces/{id}/pages/file` | Bearbeiten im Bereich | Seite aus einer Datei (`multipart/form-data`: `file` als PDF, .docx oder .xlsx, `title`, `parent_id`) |
| GET | `/pages/{id}` | Lesen im Bereich | Text, `html`, Version; bei einer Datei-Seite deren Text in `file.text` |
| GET | `/pages/{id}/file` | Lesen im Bereich | die Datei einer Datei-Seite |
| PATCH | `/pages/{id}` | Bearbeiten im Bereich | neue Version, wenn sich Titel oder Text ändern; `reset_reads` setzt Lesebestätigungen zurück |
| DELETE | `/pages/{id}` | Bearbeiten im Bereich | mit Unterseiten |

### Umfragen

Eine Umfrage gehört dem Konto, das sie angelegt hat. Nur dieses Konto und Administratoren ändern sie und sehen die
Antworten. Mit `show_results` sieht, wer geantwortet hat, die Balken der Auswahlfragen. Antragsformulare (Reiter
„Anträge“) legt die Oberfläche an, nicht die Schnittstelle.

| | Adresse | Verlangt | |
|---|---|---|---|
| GET | `/forms` | Umfragen erstellen | eigene Formulare (Administratoren: alle); `templates=true`: Vorlagen |
| GET | `/forms/{id}` | Umfragen erstellen | mit Fragen, Empfängern und Zahl der Antworten |
| POST | `/forms` | Umfragen erstellen | `title`, `description`, `questions`, `recipients`, `deadline`, `remind_days`, `anonymous`, `as_news`, `show_results`, `template_id`, `send` |
| PATCH | `/forms/{id}` | Umfragen erstellen | Fragen und Empfänger nur, solange es ein Entwurf ist |
| POST | `/forms/{id}/send` | Umfragen erstellen | an die Empfänger senden |
| POST | `/forms/{id}/remind` | Umfragen erstellen | erinnern, wer noch nicht geantwortet hat |
| POST | `/forms/{id}/close` | Umfragen erstellen | beenden |
| DELETE | `/forms/{id}` | Umfragen erstellen | mit Antworten |
| GET | `/forms/{id}/results` | Umfragen erstellen | Auswertung je Frage (`summary`) und einzelne Antworten (`responses`); anonym: ohne Nummer und Zeitpunkt, laufend nur in Fünferschritten (`held`: so viele warten noch) |
| GET | `/forms/{id}/results.csv` | Umfragen erstellen | Antworten als CSV für Excel |

Eine Frage ist `{"kind": …, "label": …, "required": false, "other": false, "options": […]}` mit `kind` aus
`auswahl`, `mehrfach`, `text`, `bewertung` (1 bis 5), `janein`, `datum`, `abschnitt` (Zwischenüberschrift),
`kenntnis` (Kenntnisnahme: `body` ist der Text, den die Person vor dem Absenden bestätigt; immer Pflicht).
Anonyme Formulare zeigen Ergebnisse erst ab fünf Antworten und nennen nie Namen.

### Dateneigentümer

| | Adresse | Verlangt | |
|---|---|---|---|
| GET | `/owners` | – | Orte mit Eigentümern; `q` sucht, `kind` = `verzeichnis`, `sharepoint`, `team`, `gruppe` |
| GET | `/owners/{id}` | – | |
| POST | `/owners` | Dateneigentümer eintragen und bearbeiten | `name`, `kind`, `path`, `note`, `hidden`, `owners` (je `name`, `email`, `phone`) |
| PATCH | `/owners/{id}` | wie oben | `owners` ersetzt die von Hand eingetragenen Eigentümer |
| DELETE | `/owners/{id}` | wie oben | nur von Hand eingetragene Orte |

Bei Orten aus Microsoft 365 bleiben Name, Art und Adresse, wie der Abgleich sie liefert. Ergänzen lassen sich
Eigentümer von Hand, Bemerkung und Ausblenden.

### IT-Infrastruktur

Gedacht vor allem für ein vorhandenes Monitoring: Es legt bei einem Alarm eine Störung an (`POST /it/incidents`,
das System über seinen Namen) und schließt sie bei Entwarnung (`POST /it/incidents/{id}/resolve`). Die eigene
automatische Prüfung der Anwendung ([INTRANET.md](INTRANET.md)) ist für Umgebungen ohne Monitoring; für ein System
nur eines von beiden verwenden.

| | Adresse | Verlangt | |
|---|---|---|---|
| GET | `/it/status` | IT-Infrastruktur ansehen | laufende Störungen und nächste Wartungen |
| GET | `/it/systems` | IT-Infrastruktur ansehen | Systeme mit Stand jetzt und Kennzahlen für `from` bis `to` |
| GET | `/it/systems/{id}` | IT-Infrastruktur ansehen | |
| POST | `/it/systems` | Systeme, Störungen und Wartungen pflegen | `name`, `category`, `description`, `active` |
| PATCH | `/it/systems/{id}` | wie oben | |
| DELETE | `/it/systems/{id}` | wie oben | mit seinen Störungen |
| GET | `/it/incidents` | IT-Infrastruktur ansehen | Störungen und Wartungen für `from` bis `to`; `system_id`; `open=true`: laufende und geplante |
| GET | `/it/incidents/{id}` | IT-Infrastruktur ansehen | |
| POST | `/it/incidents` | Systeme, Störungen und Wartungen pflegen | `system_id` oder `system` (Name), `kind` (`ausfall`, `beeintraechtigung`, `wartung`), `title`, `description`, `started_at`, `ended_at`, `notify` |
| PATCH | `/it/incidents/{id}` | wie oben | |
| POST | `/it/incidents/{id}/resolve` | wie oben | Ende auf jetzt setzen; `{"notify": true}` benachrichtigt alle |
| DELETE | `/it/incidents/{id}` | wie oben | entfernen |
| GET | `/it/downtime` | IT-Infrastruktur ansehen | Ausfallzeit, Wartungszeit und Verfügbarkeit je System und in Summe für `from` bis `to` |

Ohne `from` und `to` gelten die letzten 30 Tage. Ohne `started_at` beginnt eine Störung jetzt. Nur Wartungen
dürfen in der Zukunft beginnen. `notify` ist `{"kind": "alle"}` oder `{"kind": "abteilung", "value": "Vertrieb"}`
(`standort` entsprechend).

### Dokumente (Ablage)

Die Ablage lesen alle Konten. Ordner, die auf Abteilungen eingeschränkt sind, gibt es samt ihren Dokumenten nur
für Konten dieser Abteilungen und für Administratoren; für alle anderen antworten sie mit 404 und fehlen in den
Listen. Ein Dienstkonto hat keine Abteilung und sieht sie deshalb nie. Eine hochgeladene Datei wird im Hintergrund indexiert: `status` ist erst `pending`,
dann `ok` (durchsuchbar), `skipped` (ohne Text) oder `error`.

| | Adresse | Verlangt | |
|---|---|---|---|
| GET | `/documents/folders` | – | Ordner in Baumreihenfolge mit `path`; der erste ist die Ablage selbst |
| POST | `/documents/folders` | Dokumente hochladen und bearbeiten | `name`, `parent_id` (ohne: direkt in der Ablage) |
| PATCH | `/documents/folders/{id}` | wie oben | umbenennen: `name` |
| DELETE | `/documents/folders/{id}` | wie oben | nur leere Ordner |
| GET | `/documents` | – | Dokumente; `folder_id` für einen Ordner, `q` sucht im Dateinamen |
| GET | `/documents/{id}` | – | ein Dokument mit Fassung, Stand und Überprüfung |
| POST | `/documents` | Dokumente hochladen und bearbeiten | hochladen (`multipart/form-data`: `file`, wahlweise `folder_id`) |
| POST | `/documents/{id}/file` | wie oben | neue Fassung (`multipart/form-data`: `file`); die alte bleibt als Version |
| PATCH | `/documents/{id}` | wie oben | verschieben: `folder_id` |
| DELETE | `/documents/{id}` | wie oben | mit allen Fassungen |
| GET | `/documents/{id}/file` | – | Datei laden; geht für jeden Treffer der Suche, den das Konto sehen darf (auch Freigaben). Bei Microsoft 365 leitet die Antwort dorthin weiter (303) |

```bash
curl -H "Authorization: Bearer $KEY" -F file=@Reisekosten.pdf -F folder_id=4 $KC/documents
```

Gibt es im Ordner schon ein Dokument dieses Namens, lehnt die Ablage ab (400); eine neue Fassung kommt über
`/documents/{id}/file`. Es gelten Dateitypen, Größe und Virenprüfung wie beim Hochladen in der Oberfläche.

### Überprüfungen

| | Adresse | Verlangt | |
|---|---|---|---|
| GET | `/reviews` | – | `scope=mine` (Vorgabe): wofür das Konto verantwortlich oder zur Prüfung eingetragen ist; `scope=all` zeigt alle nur mit dem Recht unten. `status`: `planned`, `due`, `overdue` |
| GET | `/reviews/{dokument}` | wie die Liste | mit Verlauf (`log`) |
| PUT | `/reviews/{dokument}` | Überprüfungen einrichten und Verantwortliche ändern | `interval_months`, `next_due`, wahlweise `responsible_id`: die verantwortliche Person des Dokuments (ohne Angabe bleibt sie; ist keine eingetragen, Pflicht) |
| DELETE | `/reviews/{dokument}` | wie oben | der Verlauf bleibt |
| PUT | `/reviews/{dokument}/reviewers` | verantwortlich oder das Recht oben | `users`, `groups` (Nummern) |
| POST | `/reviews/{dokument}/complete` | verantwortlich oder das Recht oben | als überprüft eintragen, wahlweise `note` |
| POST | `/reviews/{dokument}/checked` | zur Prüfung eingetragen | Rückmeldung geben: `result` `ohne` (keine Änderungen, Vorgabe) oder `vorschlag` (dann `note` Pflicht); ersetzt die eigene frühere |

Überprüfungen gibt es für Dokumente der Ablage; `{dokument}` ist die Nummer des Dokuments.
Je Eintrag in `reviewers` und `review_groups` steht die Rückmeldung in `checked`, `result` (`ohne`, `vorschlag`,
`entwurf`; leer bei einem Vermerk aus einer früheren Version), `note` und `at`. Einen Entwurf lädt man an der
Oberfläche hoch.

### Organigramm

| | Adresse | Verlangt | |
|---|---|---|---|
| GET | `/org` | – | Gesellschaften (mit Geschäftsführung), Abteilungen, Positionen, Personen (`name` ohne Titel, Titel wie Dr. unter `honorific`) |
| POST | `/org/units` | Organigramm bearbeiten | Abteilung: `name`, `parent_id` oder `company_id` |
| PATCH | `/org/units/{id}` | Organigramm bearbeiten | `name`, `parent_id`, `company_id`, `lead_id`, `deputy_id`, `location`, `description`, `position` |
| DELETE | `/org/units/{id}` | Organigramm bearbeiten | |
| POST | `/org/companies` | Organigramm bearbeiten | Gesellschaft: `name`, `parent_id`, `share`, `location`, `description`, `domains`; Gruppe über Gesellschaften: `is_group: true` (die Gesellschaften nennen sie als `parent_id`) |
| PATCH | `/org/companies/{id}` | Organigramm bearbeiten | |
| DELETE | `/org/companies/{id}` | Organigramm bearbeiten | |
| POST | `/org/companies/{id}/leads` | Organigramm bearbeiten | Geschäftsführung: `name`, `title`, bei gleichen Namen `person_id` |
| DELETE | `/org/leads/{id}` | Organigramm bearbeiten | |
| POST | `/org/people` | Organigramm bearbeiten | Person auf eine Stelle setzen: `name`, `title`, `unit_id`. Eine Person aus dem Verzeichnis behält ihren Platz (`unit_id`, `title`) und steht zusätzlich dort (`assignments`); der Abgleich lässt den Eintrag stehen. Heißen mehrere so, nennt `person_id` die gemeinte (Nummer aus `people`), sonst 400 |
| DELETE | `/org/people/{id}` | Organigramm bearbeiten | |
| DELETE | `/org/assignments/{id}` | Organigramm bearbeiten | Person von einer weiteren Stelle nehmen (Nummer aus `assignments` der Person) |
| POST | `/org/positions` | Organigramm bearbeiten | Position: `name`, `person`, `unit_id` oder `company_id` |
| PATCH | `/org/positions/{id}` | Organigramm bearbeiten | mit `person`: genau diese Person (leer: unbesetzt); ohne: Personen bleiben |
| POST | `/org/positions/{id}/people` | Organigramm bearbeiten | weitere Person: `name`, bei gleichen Namen `person_id`; die Antwort nennt alle unter `people`, die erste auch unter `person` |
| DELETE | `/org/positions/{id}/people/{person}` | Organigramm bearbeiten | |
| DELETE | `/org/positions/{id}` | Organigramm bearbeiten | |

Was aus dem Verzeichnis kommt, behält seinen Namen. „Löschen“ blendet es aus, weil der nächste Abgleich es sonst
zurückbrächte; von Hand Angelegtes wird gelöscht. Bei einer Abteilung aus dem Verzeichnis legen `parent_id`,
`company_id` und `lead_id` den Wert fest, `"auto"` überlässt ihn wieder dem Verzeichnis. Eine Person, die es im
Verzeichnis schon gibt, wird eingeordnet statt doppelt angelegt.

### Prozesse

Jede Änderung macht den Prozess wieder zum Entwurf, bis er freigegeben wird. Wer weder bearbeiten noch freigeben
darf, liest immer die letzte freigegebene Fassung.

| | Adresse | Verlangt | |
|---|---|---|---|
| GET | `/processes` | – | Liste mit Stand; `q`, `system`, `company_id` |
| GET | `/processes/structure` | – | Kategorien, Gruppen und Managementsysteme (Werte für `placement` und `systems`) |
| GET | `/processes/risks` | – | Risikoregister über alle Prozesse |
| GET | `/processes/{id}` | – | Steckbrief mit Schritten, Dokumenten und Ablauf; `version` liefert eine frühere Fassung |
| POST | `/processes` | Prozesse erstellen und bearbeiten | `title`, `placement` und die Felder des Steckbriefs |
| PATCH | `/processes/{id}` | Prozesse erstellen und bearbeiten | `purpose`, `requirements`, `kpis`, `risks`, `notes`, `owner_unit_id`, `owner_label`, `systems`, `review_months`, `next_review`, `layout`, `companies`, `units`, `position` |
| DELETE | `/processes/{id}` | Prozesse erstellen und bearbeiten | |
| POST | `/processes/{id}/steps` | Prozesse erstellen und bearbeiten | Schritt: `title`, `description`, `inputs`, `outputs`, `roles`, `tools`, `risks` (je `text`, `level`, `measure`), `detail_id` |
| PATCH | `/processes/{id}/steps/{schritt}` | Prozesse erstellen und bearbeiten | |
| POST | `/processes/{id}/steps/{schritt}/move` | Prozesse erstellen und bearbeiten | `{"direction": "up"}` oder `"down"` |
| DELETE | `/processes/{id}/steps/{schritt}` | Prozesse erstellen und bearbeiten | |
| POST | `/processes/{id}/flow` | Prozesse erstellen und bearbeiten | Element des Ablaufs: `kind` (`start`, `schritt`, `entscheidung`, `ende`), `label`, `lane`, `sublabel`, `description`, `next_id`, `yes_id`, `no_id`, `step_id` |
| PATCH | `/processes/{id}/flow/{element}` | Prozesse erstellen und bearbeiten | |
| POST | `/processes/{id}/flow/{element}/move` | Prozesse erstellen und bearbeiten | `{"direction": "up"}` oder `"down"` |
| DELETE | `/processes/{id}/flow/{element}` | Prozesse erstellen und bearbeiten | |
| POST | `/processes/{id}/documents` | Prozesse erstellen und bearbeiten | Dokument der Ablage verknüpfen: `document_id`, wahlweise `step_id` |
| DELETE | `/processes/{id}/documents/{verknüpfung}` | Prozesse erstellen und bearbeiten | `link_id` aus dem Steckbrief |
| POST | `/processes/{id}/release` | Prozesse freigeben | neue Fassung für alle; wahlweise `note` |
| POST | `/processes/{id}/reviewed` | Prozesse erstellen und bearbeiten | Überprüfung eintragen, nächster Termin rückt um den Turnus weiter |

Der **Ablauf** besteht aus Elementen, die aufeinander zeigen: `next_id` nennt das folgende Element, eine
Entscheidung hat `yes_id` und `no_id`. `lane` ist die Bahn (Rolle oder Abteilung), `step_id` der Schritt des
Steckbriefs, den das Element zeigt. Ein Ziel muss es schon geben: erst die Elemente anlegen, dann verbinden. Das
Diagramm zeichnet die Oberfläche daraus.

### Verwaltung

Alles unter `/admin` verlangt die Gruppe Administratoren. Dienstkonten werden nie Administratoren; die Verwaltung
erreicht deshalb nur ein Schlüssel, der als Administrator handelt („Handelt als“ ein Administrator). API-Schlüssel
selbst legt man nur in der Oberfläche an.

| | Adresse | |
|---|---|---|
| GET | `/admin/users`, `/admin/users/{id}` | Konten mit Gruppe, Stand, Herkunft und zweitem Faktor (`two_factor`: `app`, `keys`); auch Dienstkonten |
| POST | `/admin/users` | lokalen Benutzer anlegen: `username`, `password` (Startkennwort), `display_name`, `email`, `group` (`leser`, `redakteur`, `admin`) |
| PATCH | `/admin/users/{id}` | `group` (`"auto"`: bei Konten aus dem Verzeichnis wieder nach dessen Gruppen), `active`, `email` |
| POST | `/admin/users/{id}/password` | Kennwort eines lokalen Benutzers setzen: `password` |
| POST | `/admin/users/{id}/two-factor/reset` | Zwei-Faktor-Anmeldung zurücksetzen (App, Passkeys, Sicherheitsschlüssel, Ersatzcodes); 400, wenn keiner eingerichtet ist |
| GET | `/admin/groups`, `/admin/groups/{id}` | Gruppen mit Mitgliedern und Rechten |
| POST | `/admin/groups` | `name`, `description`, `directory_keys` (Gruppen aus dem Verzeichnis: Objekt-ID aus Microsoft 365 oder Name aus dem Active Directory), `departments` (Abteilungen: wer dazugehört, ist Mitglied), `members` |
| PATCH | `/admin/groups/{id}` | `members` ersetzt die von Hand eingetragenen Konten, `directory_keys` die zugeordneten Gruppen aus dem Verzeichnis (`[]` hebt sie auf), `departments` die Abteilungen. Die frühere Angabe `directory_key` (genau eine) gilt weiter; die Antwort nennt alle in `directory_keys` und mit Namen in `directory` |
| DELETE | `/admin/groups/{id}` | ihre Rechte sind damit entzogen |
| GET | `/admin/rights` | Rechte und wer sie hat |
| POST | `/admin/rights/{recht}/grants` | vergeben: `{"kind": "gruppe", "id": 4}`, `"benutzer"` mit `id` oder `{"kind": "abteilung", "name": "IT"}` |
| DELETE | `/admin/rights/{recht}/grants/{kind}/{id}` | entziehen; bei `abteilung` steht an der Stelle von `id` ihr Name |
| GET | `/admin/modules` | Module mit Stand und Testern |
| PATCH | `/admin/modules/{modul}` | `{"state": "an"}`, `"test"` oder `"aus"` |
| GET | `/admin/settings`, `/admin/settings/{bereich}` | Einstellungen je Bereich mit Feldern, Werten und Herkunft |
| PATCH | `/admin/settings/{bereich}` | Objekt aus Feldname und Wert; nur Genanntes ändert sich, gilt sofort |
| POST | `/admin/settings/{bereich}/test` | Verbindung prüfen, wahlweise mit noch nicht gespeicherten Werten |
| POST | `/admin/settings/{bereich}/reset` | wieder die Werte aus `.env` |
| GET | `/admin/audit` | Protokoll: `from`, `to`, `user_id`, `event`, `limit`, `before` (weiter zurück) |

Was die Oberfläche schützt, gilt auch hier: Der letzte aktive Administrator bleibt es, Standardgruppen lassen sich
umbenennen, aber nicht löschen, und ihre Mitglieder stehen am Konto (`group`). Tester eines Moduls im Testbetrieb
bekommen das Recht `modul.<modul>`.

Einstellungen: Die Bereiche sind die der Verwaltung (Anbindungen wie `allgemein`, `oidc`, `ldap`, `kerberos`, `email`, `ki`,
`m365dateien`, `organigramm`, `dateneigentuemer`, `virenschutz`, dazu `telefonliste`, `design`, `wartung`,
`protokoll`, `schnittstelle`); `GET /admin/settings` nennt Felder und zulässige Werte. Kennwörter und Schlüssel
gibt die Schnittstelle nie aus (`value` ist `null`, `is_set` sagt, ob etwas gespeichert ist); `null` löscht einen
solchen Wert.

```bash
curl -X PATCH -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" $KC/admin/settings/email \
     -d '{"smtp_host": "mail.example.de", "smtp_port": 587, "smtp_starttls": true}'
```

## Beispiele

Nachricht als Vorlage ablegen und nach der Prüfung veröffentlichen:

```bash
curl -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" $KC/news \
     -d '{"title": "Inventur am 2. Januar", "body": "Das Lager bleibt **geschlossen**.", "publish": false}'
# Antwort: {"id": 42, "is_template": true, …}
curl -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" $KC/news/42/publish -d '{"notify": true}'
```

Umfrage anlegen, senden und auswerten:

```bash
curl -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" $KC/forms -d '{
  "title": "Sommerfest", "deadline": "2027-06-01", "send": true,
  "recipients": [{"kind": "alle"}],
  "questions": [
    {"kind": "auswahl", "label": "Essen", "options": ["Fleisch", "Vegetarisch"], "required": true},
    {"kind": "text", "label": "Anmerkung"}]}'
curl -H "Authorization: Bearer $KEY" $KC/forms/7/results
```

Seite in einem Bereich anlegen und später ändern:

```bash
curl -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" $KC/spaces/3/pages \
     -d '{"title": "VPN einrichten", "body": "# Schritte\n- Client laden\n- Anmelden"}'
curl -X PATCH -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" $KC/pages/12 \
     -d '{"body": "Neu: nur noch über das Portal."}'
```

Ausfallzeiten des letzten Jahres:

```bash
curl -H "Authorization: Bearer $KEY" "$KC/it/downtime?from=2026-01-01&to=2026-12-31"
```

## Was die Schnittstelle nicht kann

- Formulare ausfüllen (das tun die Empfänger in der Oberfläche)
- API-Schlüssel anlegen oder ändern
- Freigaben und Teams-Kanäle einrichten, „Mit Microsoft einrichten“, Abgleiche von Hand starten
- Sicherungen erstellen und wiederherstellen
- Kacheln und Felder der Startseite, Mitteilungen

## Sicherheit

- Ein Schlüssel ist ein Zufallswert mit 256 Bit, beginnt mit `kc_` und steht nur als Prüfwert (SHA-256) in der
  Datenbank. Wer ihn verliert, legt einen neuen an.
- Schlüssel gehören nicht in Adressen (`?key=…`), sondern in den Kopf der Anfrage. Außerhalb des eigenen Netzes
  nur über HTTPS ([PRODUKTION.md](PRODUKTION.md), „Sicherheit“).
- So wenig Rechte wie nötig: eigenes Dienstkonto je Programm, „nur lesen“, wo nichts geschrieben wird, und ein
  Ablaufdatum für Zugänge auf Zeit.
- Anlegen, Sperren und Löschen von Schlüsseln stehen unter Verwaltung › Protokoll, der Schlüssel selbst nie.
