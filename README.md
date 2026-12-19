# NOXIL KnowledgeCenter

Intranet und Wissensportal für Unternehmen in einer Anwendung: Nachrichten, Bereiche, Umfragen, Anträge und
Telefonliste auf der einen Seite, eine Suche über Ablage, Dateiserver und Microsoft 365, Organigramm und Prozesse auf der
anderen. Alles liegt hinter einer Anmeldung mit Gruppen und Rechten. Die Anwendung läuft vollständig in Docker auf
einem eigenen Server und kommt ohne KI aus; eine KI lässt sich zuschalten, lokal oder bei einem Anbieter.

## Was es kann

**Intranet**

| Reiter | Kurz |
|---|---|
| Start | Startseite je Person: Nachrichten, Umfrage, Anwendungen (für alle oder je Abteilung), offene Umfragen, fällige Überprüfungen, Systemstatus |
| Nachrichten | an alle, eine Abteilung oder einen Standort; Lesebestätigung, Vorlagen, Bilder, „Gefällt mir“ und Kommentare, Erscheinen zu einem Zeitpunkt |
| Schwarzes Brett | Anzeige für Bildschirme: Seiten mit frei aufgeteilten Fenstern für PDF, Word, Excel, PowerPoint, Webseiten und Text, je mit eigener Dauer; auf Wunsch als Seite ohne Anmeldung; in der Vorgabe aus |
| Bereiche | Seiten je Abteilung oder Thema, als Text oder als Datei (PDF, Word, Excel), mit Versionen, Aufgaben und Kommentaren |
| Umfragen | Befragungen mit Baukasten, Frist, Erinnerung, anonymer Auswertung und Ergebnis für Teilnehmende; kurze Umfragen zum Abstimmen auf der Startseite |
| Anträge | Anträge mit Genehmigung durch Vorgesetzte (Urlaub, Beschaffung) |
| Telefonliste | aus Microsoft 365 und Active Directory, ergänzt um Einträge von Hand |
| Dateneigentümer | wer für ein Verzeichnis, eine SharePoint-Seite oder ein Team verantwortlich ist, mit E-Mail und Telefon; Teams und Gruppen aus Microsoft 365, Verzeichnisse von Hand |
| IT-Infrastruktur | Systeme, Störungen, Wartungen und Verfügbarkeit |

**Wissen**

| Reiter | Kurz |
|---|---|
| Fragen & Suchen | Volltext über alle Quellen mit Fundstelle; mit KI zusätzlich Bedeutungssuche und Antworten mit Quellenangabe |
| Dokumente | Ablage mit Ordnern und Versionen; Freigaben und Microsoft 365 zum Durchblättern |
| Organigramm | Gesellschaften, Abteilungen, Stellen und Personen; aus dem Verzeichnis abgeglichen und von Hand ergänzt |
| Prozesse | Prozesslandkarte, Steckbrief mit Schritten und Ablaufdiagramm, Freigabe mit Versionen, Risikoregister |
| Überprüfungen | Dokumente im Turnus prüfen, mit verantwortlicher Person, Prüfenden (Rückmeldung, gemeinsamer Entwurf) und Erinnerung |

**Verwaltung in der Oberfläche**, ohne Neustart: Benutzer, Gruppen, Rechte und Module; Anbindungen (Freigaben,
Microsoft 365, Active Directory, E-Mail, Teams-Kanäle, KI, Virenprüfung) mit Verbindungstest; Design; Sicherung und
Wiederherstellung (alles oder einzelne Teile); Protokoll der Änderungen; Lizenz.

## Aufbau

| Dienst | Aufgabe |
|---|---|
| `app` | Oberfläche und API; bringt die Datenbank beim Start auf den aktuellen Stand |
| `db` | PostgreSQL 16 mit pgvector |
| `indexer` | liest Dokumente (PDF, Word, Excel, PowerPoint, Text, HTML; mit Texterkennung) und gleicht Freigaben und Microsoft 365 ab |
| `clamav` | prüft Uploads auf Schadsoftware; abschaltbar |

Nach außen ist nur der Port der App offen (Standard 8000). Die optionalen KI-Dienste laufen in eigenen Containern
auf demselben Server (`compose.ki.yml`) oder auf einem eigenen Server (nur die Antwort-KI: `compose.llm.yml`, alle
KI-Dienste: `compose.ki-server.yml`), siehe [KI.md](docs/KI.md).

## Installation

Die Schritte unten richten die Anwendung ohne KI ein. Mit KI führt [INSTALLATION.md](docs/INSTALLATION.md) durch die
drei üblichen Aufbauten: alles auf einem Server, die Antwort-KI auf einem eigenen Server, alle KI-Dienste auf einem
eigenen Server.

### Voraussetzungen

- Linux auf x86-64 mit Docker Engine und Docker Compose v2
- ohne KI 2 bis 4 Kerne, 6 bis 8 GB Arbeitsspeicher und 20 GB Platte, dazu Platz für die Dokumente; mit KI mehr
  (Tabelle in [PRODUKTION.md](docs/PRODUKTION.md))
- Verbindung nach außen zu `github.com` und zur Registry `ghcr.io`: Die fertigen Images sind öffentlich, eine
  Anmeldung dort ist nicht nötig
- für die Anmeldung mit Microsoft 365 und für den Zugriff von außerhalb des eigenen Netzes HTTPS: mit einem
  eigenen Zertifikat ([ZERTIFIKATE.md](docs/ZERTIFIKATE.md)) oder einem eigenen Reverse-Proxy

### Schritte

1. Repository holen:

   ```bash
   git clone https://github.com/noxil-it/KnowledgeCenter.git knowledgecenter
   cd knowledgecenter
   ```

2. Einstellungen anlegen. Die zweite Zeile trägt zufällige Werte für das Kennwort der Datenbank und den Schlüssel
   der Verwaltung ein:

   ```bash
   cp .env.example .env && chmod 600 .env
   sed -i "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -hex 24)|; s|^SETTINGS_KEY=.*|SETTINGS_KEY=$(openssl rand -hex 32)|" .env
   ```

   Danach in `.env` von Hand `ADMIN_PASSWORD` setzen: das Startkennwort des ersten Administrators, mindestens
   zehn Zeichen (mit `$`, `#` oder Leerzeichen in einfachen Anführungszeichen: `ADMIN_PASSWORD='…'`).
   `SETTINGS_KEY` nicht verlieren und nicht ändern: Mit ihm sind die Kennwörter verschlüsselt, die später in der
   Verwaltung gespeichert werden.

3. Ordner für hochgeladene Dokumente anlegen. Er muss dem Benutzer gehören, unter dem die Container laufen
   (`PUID`/`PGID` in `.env`, Vorgabe 1000):

   ```bash
   mkdir -p data/uploads data/shares
   sudo chown -R 1000:1000 data/uploads
   ```

4. Images laden und starten:

   ```bash
   docker compose pull
   docker compose up -d
   ```

   Ohne Zugang zur Registry stattdessen auf dem Server bauen (dauert beim ersten Mal deutlich länger, das Image
   des Indexers ist rund 4 GB groß):

   ```bash
   docker compose up -d --build
   ```

5. Prüfen, ob alles läuft:

   ```bash
   docker compose ps
   curl http://localhost:8000/api/health
   ```

   Die Antwort nennt `"status": "ok"`. Die Version steht nach der Anmeldung unten in der Seitenleiste.

6. Im Browser `http://<server>:8000/` öffnen. Die Anwendung fragt zuerst nach dem **Lizenzschlüssel**; ohne ihn
   ist nichts weiter erreichbar ([PRODUKTION.md](docs/PRODUKTION.md#lizenz)). Danach mit `admin` (`ADMIN_USERNAME`) und
   dem Startkennwort anmelden. Beim ersten Anmelden muss das Kennwort geändert werden.

Die **Virenprüfung** ist in der Vorgabe eingeschaltet. Der Dienst `clamav` braucht rund 1,5 GB Arbeitsspeicher und
lädt nach dem ersten Start einige Minuten seine Signaturen; so lange werden Uploads abgelehnt. Wer sie nicht will,
trägt vor dem Start `VIRUS_SCAN=false` und `CLAMAV_REPLICAS=0` in `.env` ein.

Alle Einstellungen stehen mit Erklärung in [.env.example](.env.example).

### Nach der Installation

Alles Weitere wird in der Oberfläche unter **Verwaltung** eingerichtet:

| Was | Wo | Mehr dazu |
|---|---|---|
| Benutzer anlegen, Gruppen und Rechte vergeben | Benutzer und Rechte | [BERECHTIGUNGEN.md](docs/BERECHTIGUNGEN.md) |
| Zugang für andere Programme (Monitoring, Personalsystem …) | Benutzer und Rechte › API-Schlüssel | [API.md](docs/API.md) |
| Adresse der Anwendung, E-Mail-Versand, Virenprüfung der Uploads | Anbindungen › Allgemein | [PRODUKTION.md](docs/PRODUKTION.md), [WISSEN.md](docs/WISSEN.md) |
| Anmeldung über Microsoft 365 oder Active Directory, auch ohne Eingabe mit der Windows-Sitzung (Kerberos), Zwei-Faktor-Anmeldung | Anbindungen › Anmeldung | [ANMELDUNG.md](docs/ANMELDUNG.md) |
| Freigaben des Dateiservers und Dateien aus Microsoft 365 | Anbindungen › Quellen | [QUELLEN.md](docs/QUELLEN.md) |
| Mitteilungen abschalten, E-Mail-Vorlagen und Teams-Kanäle | Anbindungen › Mitteilungen | [WISSEN.md](docs/WISSEN.md), [INTRANET.md](docs/INTRANET.md) |
| KI-Suche | Anbindungen › KI | [INSTALLATION.md](docs/INSTALLATION.md), [KI.md](docs/KI.md) |
| Organigramm und Telefonliste aus dem Verzeichnis | Anbindungen › Organigramm, Telefonliste | [WISSEN.md](docs/WISSEN.md), [INTRANET.md](docs/INTRANET.md) |
| Dateneigentümer aus Microsoft 365 | Anbindungen › Dateneigentümer | [INTRANET.md](docs/INTRANET.md) |
| „Störung melden“ für Anwender abschalten | Anbindungen › IT-Infrastruktur | [INTRANET.md](docs/INTRANET.md) |
| automatische Sicherung | Wartung | [PRODUKTION.md](docs/PRODUKTION.md) |

Die Übersicht der Verwaltung zeigt den Stand aller verbundenen Dienste.

## Aktualisieren

```bash
git pull
docker compose pull
docker compose up -d
```

Die Datenbank bringt die App beim Start selbst auf den neuen Stand. Vor einem Update lohnt eine Sicherung
(Verwaltung › Wartung › „Jetzt sichern“). Hinweise zu einzelnen Versionen stehen in
[PRODUKTION.md](docs/PRODUKTION.md).

## Dokumentation

Die Anleitungen liegen im Ordner [docs](docs).

| Datei | Inhalt |
|---|---|
| [INSTALLATION.md](docs/INSTALLATION.md) | Einrichtung mit KI Schritt für Schritt: auf einem Server, mit eigenem Server für die Antwort-KI oder für alle KI-Dienste |
| [PRODUKTION.md](docs/PRODUKTION.md) | Betrieb: Serverausstattung, Installation und Update im Einzelnen, Lizenz, Sicherung, Wartung, Virenprüfung, Sicherheit |
| [ZERTIFIKATE.md](docs/ZERTIFIKATE.md) | HTTPS mit einem eigenen Zertifikat, Vertrauen in die eigene Zertifizierungsstelle; Befehle für die Zertifizierungsstelle des Active Directory |
| [BERECHTIGUNGEN.md](docs/BERECHTIGUNGEN.md) | Gruppen, Rechte, Module, Protokoll; was ein Anwender ohne weiteres Recht darf |
| [ANMELDUNG.md](docs/ANMELDUNG.md) | Anmeldung über Microsoft 365 und Active Directory, Anmeldung ohne Eingabe über Kerberos |
| [QUELLEN.md](docs/QUELLEN.md) | Ablage, Freigaben, Dateien aus Microsoft 365, Indexer und wer welche Quelle sieht |
| [INTRANET.md](docs/INTRANET.md) | Start, Schnellzugriff, Nachrichten, Schwarzes Brett, Bereiche, Umfragen, Anträge, Telefonliste, Dateneigentümer, IT-Infrastruktur, Design, Teams-Kanäle |
| [WISSEN.md](docs/WISSEN.md) | Suche, Dokumente, Organigramm, Prozesse, Überprüfungen |
| [KI.md](docs/KI.md) | KI-Suche: lokal, auf einem eigenen Server oder bei einem Anbieter |
| [API.md](docs/API.md) | Schnittstelle für andere Programme: API-Schlüssel, Endpunkte, Beispiele |

## Sicherheit in Kürze

- Kennwörter als Argon2id, Sitzungen auf dem Server, CSRF-Schutz für alle schreibenden Anfragen, Sperre nach
  wiederholten Fehlversuchen
- Kennwörter und Schlüssel aus der Verwaltung liegen verschlüsselt in der Datenbank
- jede Suche, jede KI-Antwort und jedes Öffnen eines Dokuments gilt nur für das, was die angemeldete Person sehen darf
- Uploads werden auf Schadsoftware geprüft; es bleibt immer mindestens ein Administrator
- HTTPS mit einem eigenen Zertifikat, etwa aus der Zertifizierungsstelle des Active Directory
  (`compose.https.yml`); Servern im Haus mit einem solchen Zertifikat vertraut die Anwendung über den Ordner
  `data/ca` ([ZERTIFIKATE.md](docs/ZERTIFIKATE.md))

Einzelheiten stehen in [PRODUKTION.md](docs/PRODUKTION.md) unter „Sicherheit“.
Sicherheitslücken bitte vertraulich melden: [SECURITY.md](.github/SECURITY.md).

## Lizenz und Mitwirken

Die Anwendung ist ein Produkt von NOXIL IT-Dienstleistungen und läuft nur mit einem Lizenzschlüssel; die
Bedingungen stehen in [LICENSE](LICENSE). Fehler und Wünsche als [Issue](.github/CONTRIBUTING.md) melden.

## Fremdsoftware

Eingebundene Schriften und Skripte samt Lizenzen: [app/web/static/vendor/README.md](app/web/static/vendor/README.md).
Das Indexer-Image enthält die Modelle für Seitenaufbau und Tabellen von Docling, Tesseract mit den
Sprachpaketen Deutsch und Englisch, den Tokenizer von BAAI/bge-m3 (MIT-Lizenz) und für das Schwarze Brett
LibreOffice (MPL 2.0) mit den Schriften Liberation, DejaVu, Carlito und Caladea (SIL OFL, DejaVu eigene freie Lizenz). Die Modelle der lokalen KI
lädt `scripts/fetch_models.py` von huggingface.co; ihre Lizenzen stehen auf den dort genannten Modellseiten.
