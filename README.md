# NOXIL KnowledgeCenter

Dokumentenportal für Unternehmen: Dokumente ablegen, eingebundene Laufwerke durchsuchen, alles hinter einer
Anmeldung mit Rollen. Die Anwendung läuft vollständig in Docker und kommt ohne KI aus; eine KI lässt sich
zuschalten, lokal oder bei einem externen Anbieter.

Stand 0.4.0:

- **Anmeldung** mit lokalen Benutzern, über Microsoft 365 (OpenID Connect) oder Active Directory (LDAP);
  drei Rollen (Leser, Redakteur, Administrator), bei Verzeichnisbenutzern aus Gruppen ([ANMELDUNG.md](ANMELDUNG.md))
- **Suche** als Startseite: Volltext über Inhalt und Dateiname, mit Fundstelle und Sprung zum Dokument
- **Ablage**: eigene Ordnergliederung, Hochladen, Ersetzen mit Versionsstand, Verschieben, Löschen
- **Freigaben**: SMB-Freigaben direkt in der Verwaltung eintragen (oder Ordner des Servers) und nur lesend durchsuchen
- **Indexer** als Dienst: liest PDF, Word, Excel, PowerPoint, Text, Markdown und HTML; Texterkennung für
  gescannte Seiten ist im Image enthalten
- **Überprüfungen**: Turnus und verantwortliche Person je Dokument, Erinnerung in der Anwendung und per E-Mail
- **KI-Suche, zuschaltbar**: Bedeutungssuche, Reranking und Antworten mit Quellenangabe über drei einzeln
  anbindbare Dienste; Compose-Dateien für die lokale KI liegen bei, auch für eine Antwort-KI auf einem
  eigenen Server ([KI.md](KI.md))
- **Verwaltung**: Benutzer, Sichtbarkeit der Quellen, Stand der Indexierung und der KI-Dienste

## Aufbau

| Dienst | Aufgabe |
|---|---|
| `app` | Oberfläche und API (FastAPI), legt beim Start das Datenbankschema an |
| `db` | PostgreSQL 16 mit pgvector |
| `indexer` | arbeitet die Auftragsliste ab: Dokumente lesen, in Abschnitte teilen, Freigaben abgleichen |

Nach außen ist nur der Port der App offen (Standard 8000). Datenbank und Indexer hängen an internen Netzen
ohne Verbindung nach außen. Die optionalen KI-Dienste (`compose.ki.yml`: Embedding, Reranker, Antwort-KI)
laufen in eigenen Containern an einem ebenfalls internen Netz. Die Antwort-KI kann stattdessen auf einem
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

## Rollen

| Rolle | darf |
|---|---|
| Leser | suchen, Dokumente der Ablage ansehen und öffnen |
| Redakteur | zusätzlich Ordner anlegen, hochladen, ersetzen, verschieben, löschen |
| Administrator | zusätzlich Benutzer anlegen und sperren, Freigaben aufnehmen, Sichtbarkeit festlegen |

Je Quelle (Ablage und jede Freigabe) legt der Administrator fest, ab welcher Rolle ihre Treffer in der Suche
erscheinen, und kann sie zusätzlich für Gruppen aus dem Verzeichnis öffnen. Neue Freigaben sind zunächst nur für Administratoren sichtbar. Der Filter gilt für die Suche und
für das Öffnen von Dokumenten.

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
- Mitteilungen erscheinen immer in der Anwendung. Ist ein Mailserver eingetragen (Verwaltung › Anbindungen
  oder `SMTP_HOST`/`SMTP_FROM` in `.env`) und hat der Benutzer eine E-Mail-Adresse, gehen sie zusätzlich per
  E-Mail hinaus. Die Adresse
  trägt jeder unter „Mein Konto“ selbst ein; in der Verwaltung lässt sich der Versand mit einer
  Testmitteilung prüfen.

Überprüfungen gibt es für Dokumente der Ablage, nicht für Dateien aus Freigaben.

## Freigaben einbinden

Am einfachsten wird eine SMB-Freigabe unter Verwaltung › Anbindungen bei „Freigabe über SMB aufnehmen“ eingetragen: Pfad
(`\\server\freigabe\ordner`), Benutzer, Domäne und Kennwort. App und Indexer melden sich dann selbst am
Dateiserver an und lesen nur; das Kennwort liegt verschlüsselt in der Datenbank (Schlüssel: `SETTINGS_KEY`).
Aufgenommen wird nur, was sich verbinden lässt. Unter „Zugang“ lassen sich die Angaben später ändern.

Alternativ kann jeder Unterordner von `SHARES_DIR` aufgenommen werden, etwa eine Freigabe, die auf dem Server
nur lesend eingehängt ist, zum Beispiel über `/etc/fstab`:

```
//dateiserver/Freigabe  /pfad/zu/shares/Freigabe  cifs  ro,credentials=/root/.smb-zugang,iocharset=utf8,file_mode=0444,dir_mode=0555,nofail,_netdev  0  0
```

Die Zugangsdaten liegen in einer Datei mit Rechten 600 außerhalb des Repos. Die Anwendung schreibt nie in
eine Freigabe. Freigaben sind über die Suche erreichbar, nicht über den Ordnerbaum der Ablage.

Fehlen bei einem Abgleich plötzlich mehr als 20 % der bekannten Dateien (und mehr als 20), löscht der Indexer nichts und
meldet einen Fehler: So räumt eine nicht eingehängte Freigabe den Index nicht leer. Ist der Dateiserver nicht
erreichbar oder das Kennwort falsch, endet der Abgleich mit einer Meldung und ändert ebenfalls nichts.

Eine eingehängte Freigabe lässt sich unter „Zugang“ auf SMB umstellen. Liegen dort dieselben Dateien, bleibt
der Index erhalten; nichts wird neu gelesen.

## Dateien aus Microsoft 365

SharePoint-Seiten, die Dateien der Teams und das OneDrive aller Benutzer lassen sich mit indexieren
(Verwaltung › Anbindungen › Dateien aus Microsoft 365; beides einzeln einschaltbar). Voraussetzung ist „Mit Microsoft einrichten“ ([ANMELDUNG.md](ANMELDUNG.md)); die
App-Registrierung liest damit nur. Bei bestehenden Einrichtungen trägt „Schlüssel erneuern“ die nötigen
Leserechte nach.

- Der Indexer findet alle Seiten und ihre Dokumentbibliotheken, ohne persönliche OneDrive-Seiten und ohne die
  ausgenommenen. Er holt je Bibliothek nur die Änderungen seit dem letzten Abgleich und liest regelmäßig alle
  Rechte neu (Vorgabe: alle 7 Tage).
- **OneDrive**: Der Indexer liest das OneDrive jedes aktiven Mitglieds des Mandanten, ohne Gäste, ohne
  deaktivierte und ohne ausgenommene Benutzer (Teil von Anmeldename, E-Mail-Adresse oder Name). Wer noch nie
  OneDrive benutzt hat, hat keins und wird übersprungen. Den Inhalt eines OneDrive findet nur sein Besitzer und
  wer von ihm eine Freigabe bekommen hat (Person, Gruppe oder Link für die Organisation). Verlässt jemand das
  Unternehmen oder wird ausgenommen, verschwinden seine Dateien beim nächsten Abgleich aus dem Index.
- Beim ersten Abgleich liest der Indexer jede Datei und ihre Rechte einzeln. Bei vielen Benutzern dauert das
  Stunden; Microsoft bremst dabei, und der Indexer wartet so lange wie verlangt.
- **Rechte je Datei**: Jeder findet nur, was er in Microsoft 365 öffnen darf, auch Administratoren der
  Anwendung. Übernommen werden Benutzer, Entra- und Microsoft-365-Gruppen (Teams), Freigabelinks für die
  Organisation sowie Besitzer und Mitglieder von Seiten, die zu einer Microsoft-365-Gruppe gehören. Die
  Gruppen eines Benutzers holt die Anwendung bei der Anmeldung mit Microsoft und bei jedem Abgleich, auch über
  mehrere Stufen. Wer sich nicht mit Microsoft anmeldet, sieht keine Dateien aus Microsoft 365.
- Was sich nicht auflösen lässt (Besuchergruppen, eigene SharePoint-Gruppen, externe Benutzer), gibt
  niemandem Zugriff. Die Übersicht der Verwaltung zählt Dateien, die deshalb für niemanden sichtbar sind.
- Treffer öffnen sich in Microsoft 365; dort prüft Microsoft die Rechte noch einmal.

## Indexer

- Ein Upload wird sofort vorgemerkt und kommt vor dem Abgleich großer Freigaben dran.
- Freigaben werden alle `SCAN_INTERVAL_MINUTES` Minuten und auf Knopfdruck in der Verwaltung abgeglichen;
  neu gelesen wird nur, was sich geändert hat.
- Stürzt der Indexer an einer Datei ab, versucht er sie einmal erneut und vermerkt sie dann als Fehler. Die
  Liste steht in der Verwaltung, mit Schaltfläche zum erneuten Versuch.
- Rechenzeit und Speicher lassen sich in `.env` begrenzen (`INDEXER_THREADS`, `INDEXER_CPUSET`,
  `INDEXER_MEM_LIMIT`, `OCR_ENABLED`).

## Sicherheit

- Kennwörter als Argon2id; Sitzungen auf dem Server, im Cookie steht nur ein Zufallswert
- Bei Anmeldung über das Verzeichnis sieht oder speichert die Anwendung kein Kennwort (OpenID Connect) bzw.
  speichert es nicht (LDAP)
- CSRF-Schutz für alle schreibenden Anfragen
- Kennwörter und Schlüssel aus der Verwaltung (Freigaben, Verzeichnis, E-Mail, KI) liegen verschlüsselt in der
  Datenbank und werden nie wieder angezeigt; das Änderungsprotokoll enthält nur die Namen der Einstellungen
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
