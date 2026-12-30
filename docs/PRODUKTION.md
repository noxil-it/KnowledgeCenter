# Betrieb

## Serverausstattung

Voraussetzungen in jedem Ausbau: Linux auf x86-64 mit Docker Engine und Docker Compose v2. Die Images gibt
es nur für x86-64. Eine Grafikkarte wird nicht benutzt; alle Angaben gelten für reinen CPU-Betrieb.

| Ausbau | Kerne | Arbeitsspeicher | Platte (ohne Dokumente) |
|---|---|---|---|
| **Ohne KI:** Anmeldung, Ablage, Volltextsuche, Indexer mit Texterkennung, Virenprüfung | 2, besser 4 | 6 GB, besser 8 GB | 20 GB |
| **Mit Bedeutungssuche und Reranker** | 8 | 16 GB | 30 GB |
| **Mit lokaler Antwort-KI, kleines Modell** (Qwen3-4B) | 8 | 24 GB | 35 GB |
| **Mit lokaler Antwort-KI, großes Modell** (Qwen3.6-35B) | 8 schnelle Kerne, dazu 4 oder mehr für Embedding und Indexer | 32 GB, besser 40 GB | 50 GB |
| **Antwort-KI auf einem eigenen Server oder von einem Anbieter** | wie „Mit Bedeutungssuche und Reranker“ | wie dort | wie dort |
| **Alle KI-Dienste auf einem eigenen Server** ([INSTALLATION.md](INSTALLATION.md), Aufbau 3) | Anwendung wie „Ohne KI“; KI-Server 8, mit großem Modell dazu 4 oder mehr | KI-Server 8 GB ohne Antwort-KI, 16 GB mit kleinem, 32 GB mit großem Modell (Richtwerte) | KI-Server 10 GB, 15 GB oder 30 GB |
| **Eigener KI-Server nur für die Antwort-KI** | 4 (kleines Modell), 8 schnelle (großes Modell) | 8 GB oder 32 GB | 10 GB oder 30 GB |

Woraus sich das ergibt (gemessen auf einem Rechner mit 20 Kernen und 32 GB, 900 Dokumente, 39.000
Abschnitte im Index):

| Dienst | Arbeitsspeicher | Bemerkung |
|---|---|---|
| App | 0,1 bis 0,2 GB | |
| Datenbank | 0,6 GB, Grenze 2 GB | wächst mit dem Index; ab rund 100 000 Abschnitten anheben, siehe „Arbeitsspeicher der Datenbank“ |
| Indexer | 0,4 GB im Leerlauf, Grenze 6 GB | die Grenze wird beim Lesen großer PDF mit Texterkennung gebraucht; `INDEXER_MEM_LIMIT`. Je weiterem Leseprozess (`INDEXER_WORKERS`) 1,5 GB bei kleinen PDF, bei großen deutlich mehr: die Grenze um rund 3 GB je Prozess anheben |
| Embedding | 2,6 GB, Grenze 4 GB | nur mit lokaler KI; in voller Genauigkeit 3,2 GB |
| Reranker | 2 bis 3 GB | nur mit lokaler KI; der Prozessor braucht AVX2 |
| Virenprüfung (ClamAV) | 1 bis 1,5 GB, Grenze 3 GB | beim Nachladen der Signaturen kurz mehr; `CLAMAV_MEM_LIMIT`, abschaltbar |
| Antwort-KI | 6 GB (kleines Modell) oder 21 GB (großes Modell) | nur mit lokaler KI; das große Modell liegt fast ganz als Datei im Speicher |

Platte:

- Images: App 0,4 GB, Indexer 4,6 GB (mit LibreOffice für das Schwarze Brett), Datenbank 0,7 GB, Virenprüfung 0,2 GB (dazu rund 0,2 GB Signaturen);
  mit lokaler KI zusätzlich 2,1 GB.
- Modelle der lokalen KI: Embedding und Reranker 0,7 GB (Embedding in voller Genauigkeit 2,1 GB mehr),
  Antwort-KI 2,5 GB (klein) oder 18,6 GB (groß).
- Index in der Datenbank: rund 10 MB je 1.000 Abschnitte mit Vektoren, rund 3 MB ohne. Die 900 Dokumente
  der Messung (39.000 Abschnitte) belegen damit rund 400 MB.
- Dazu die hochgeladenen Dokumente selbst (mit allen Versionen) und Platz für Sicherungen. Eingebundene
  Freigaben und Dateien aus Microsoft 365 belegen nur ihren Index; sie bleiben auf dem Dateiserver bzw. in
  Microsoft 365.

Geschwindigkeit auf dem Messrechner, als Anhalt:

- Volltextsuche ohne KI: unter 20 ms.
- Trefferliste mit Bedeutungssuche und Reranker: 1,2 s. Mehrere gleichzeitige Suchen werden beim Reranking
  nacheinander bedient; bei drei gleichzeitigen Benutzern waren es rund 2 s.
- Antwort der großen lokalen KI: erstes Wort nach etwa 13 s, zwei Antworten gleichzeitig, weitere warten.
  Das kleine Modell ist auf diesem Rechner im Produkt nicht gemessen.
- Indexieren: eine gescannte Seite mit Texterkennung 2 s, 5 s, während das Embedding nebenher rechnet (bis 0.85
  waren es dann rund 15 s). Ein großer Bestand braucht beim ersten Mal Stunden bis Tage; gesucht werden kann
  währenddessen.
- Vektoren: Das Embedding rechnet einen Abschnitt nach dem anderen. Gemessen auf einem Prozessor mit 35 W und
  10 zugeteilten Kernen: 5,3 Abschnitte je Sekunde mit 6 Kernen, 4,4 mit allen 10, 4,0 mit 4 – mehr als etwa
  6 Kerne machen es langsamer. Liest der Indexer nebenher auf denselben Kernen, fällt es auf 2,5. Deshalb beiden
  ein eigenes Kontingent geben: `EMBED_CPUS=6` und dem Indexer den Rest (`INDEXER_CPUS`); damit waren es beim
  Lesen 4,8. Eine zweite Instanz des Embedding-Dienstes brachte auf diesem Prozessor nichts (zusammen 5,3).
  Fest zugeteilte Kerne (`EMBED_CPUSET`, `INDEXER_CPUSET`) wirken ebenso, passen aber nicht, wenn sich die
  Nummern der Kerne ändern können (Container unter Proxmox).
- Reihenfolge der Vektoren: zuerst die ersten 200 Abschnitte jedes Dokuments, dann der Rest sehr großer Dateien.
  In einem Bestand der Messung stellten 100 von 6400 Dokumenten (lange Textdateien und Tabellen) zwei Drittel
  aller Abschnitte; alle übrigen Dokumente sind so nach einem Drittel der Zeit über die Bedeutungssuche zu finden.
- Mehrere Leseprozesse (`INDEXER_WORKERS`) lohnen sich, wenn Kerne und Arbeitsspeicher frei sind: je Prozess
  `INDEXER_THREADS` Kerne, bei gescannten Seiten zusätzlich bis zu `OCR_JOBS` Kerne für die Texterkennung.
  Gemessen auf einem Rechner mit 8 Kernen, auf dem auch das Embedding läuft: 18 kleine PDF in 39,5 s mit einem
  und in 27,6 s mit zwei Leseprozessen (je 4 Threads).
- Mehr Leseprozesse bringen mehr als mehr Threads je Prozess. Gemessen an kleinen gescannten PDF auf 4 Kernen:
  ein Prozess mit 4 Threads 0,45 Dateien je Sekunde, zwei mit je 2 Threads 0,51, vier mit je 1 Thread 0,53.
  Fast die ganze Lesezeit einer PDF liegt im Erkennen von Aufbau und Tabellen (zusammen über 90 %), bei
  einseitigen Scans rund 10 % in der Texterkennung. Die Kerne des Indexers deshalb auf Prozesse verteilen
  (`INDEXER_WORKERS` × `INDEXER_THREADS` ≈ `INDEXER_CPUS`), soweit der Arbeitsspeicher reicht.
- Kerne zwischen Lesen und Vektoren teilen: Gemessen auf dem Prozessor mit 35 W und 10 Kernen an kleinen
  gescannten PDF, beides gleichzeitig:

  | `EMBED_CPUS` | `INDEXER_CPUS` | Leseprozesse × Threads | Lesen | Vektoren |
  |---|---|---|---|---|
  | 6 | 4 | 1 × 4 | 14,6 Dateien je Minute | 3,2 je Sekunde |
  | 4 | 6 | 2 × 3 | 25,1 Dateien je Minute | 2,3 je Sekunde |

  Zwei Leseprozesse belegten dabei zusammen 2,8 GB. Welche Teilung passt, hängt vom Bestand ab, siehe „Erstes
  Einlesen eines großen Bestands“.

### Große Bestände

Ein Dokument ergibt im Mittel 20 bis 40 Abschnitte (gemessen 36 bei einem Bestand aus PDF, Word und Excel);
50 000 Dokumente sind also ein bis zwei Millionen Abschnitte. Lange Tabellen und Textdateien zählen wie viele
Dokumente (100 MB Text sind rund 125 000 Abschnitte). Maßgeblich ist deshalb die Zahl der Abschnitte, nicht die
der Dokumente; sie steht in Verwaltung › Übersicht. Ab `SEARCH_VECTOR_INDEX_FROM` Abschnitten (Vorgabe 100 000)
sucht die Bedeutungssuche über einen Index vor ([KI.md](KI.md), „Große Bestände“).

### Arbeitsspeicher der Datenbank

Die Vorgabe (2 GB) reicht bis rund 100 000 Abschnitte. Darüber wächst der Bedarf mit dem Index. Was die Datenbank
je Abschnitt ablegt, gemessen an einem Bestand mit 956 000 Abschnitten, davon 97 000 mit Vektor:

| Teil | je Abschnitt | muss im Arbeitsspeicher liegen |
|---|---|---|
| Index der Bedeutungssuche (`chunks_embedding_half_hnsw`) | 2,5 KB | ja, ganz: Jede Suche und jeder neue Vektor springt quer durch ihn |
| Kurz-Vektoren (`chunks_embedding_bits_idx`) | 0,2 KB | ja |
| Volltextindex (`chunks_tsv_gin`) | 1,3 KB | die häufig gebrauchten Teile, etwa die Hälfte |
| Vektor in voller Genauigkeit | 4,1 KB | nein: gelesen wird er nur für die wenigen Abschnitte der Vorauswahl |
| Text des Abschnitts | 2,0 KB | nein: gelesen wird er nur für die Treffer |

Daraus die Faustregel: **0,5 GB und dazu 4 GB je Million Abschnitte.** Die fünf Werte gehören zusammen:

| Abschnitte im Index | `DB_MEM_LIMIT` | `DB_SHARED_BUFFERS` | `DB_CACHE_SIZE` | `DB_MAINTENANCE_MEM` | `DB_SHM_SIZE` | Platte für den Index |
|---|---|---|---|---|---|---|
| bis 100 000 (Vorgabe) | `2g` | `512MB` | `1500MB` | `192MB` | `512m` | 1 GB |
| 500 000 | `4g` | `1GB` | `3GB` | `512MB` | `1g` | 5 GB |
| 1 Million | `6g` | `2GB` | `4500MB` | `1GB` | `2g` | 10 GB |
| 1,5 Millionen | `8g` | `2GB` | `6GB` | `1GB` | `2g` | 15 GB |
| 2 Millionen | `10g` | `3GB` | `7500MB` | `2GB` | `3g` | 20 GB |

- `DB_MEM_LIMIT`: Obergrenze für den Container der Datenbank, eigener Puffer und Dateicache zusammen.
- `DB_SHARED_BUFFERS`: eigener Puffer der Datenbank, ein Viertel bis ein Drittel der Grenze. Nur dieser Teil ist
  fest belegt; den Rest nutzt das System als Dateicache und gibt ihn wieder her, wenn ein anderer Dienst ihn braucht.
- `DB_CACHE_SIZE`: was die Datenbank insgesamt als zwischengespeichert annehmen darf, rund drei Viertel der
  Grenze. Belegt selbst nichts.
- `DB_MAINTENANCE_MEM`: für den Aufbau von Indexen (Aktualisierung mit neuem Index, Wiederherstellen einer
  Sicherung). `DB_SHM_SIZE` muss größer sein, sonst bricht der Aufbau ab.
- Platte: rund 10 MB je 1 000 Abschnitte mit Vektor, 3,4 bis 3,7 MB ohne.

Einstellen:

1. Zahl der Abschnitte in Verwaltung › Übersicht ablesen und die Zeile der Tabelle wählen, die darüber liegt.
   Läuft das erste Einlesen noch, die erwartete Endzahl nehmen.
2. Der Server (oder der Container, in dem Docker läuft) muss den Arbeitsspeicher haben: zuerst dort anheben.
3. Die fünf Werte in `.env` eintragen.
4. `docker compose up -d db` – die Datenbank startet neu (gemessen 13 Sekunden). App und Indexer verbinden sich von
   selbst wieder; eine Suche in diesem Augenblick kann fehlschlagen, das Rechnen der Vektoren setzt nach einer
   Minute fort.
5. Prüfen: `docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SHOW shared_buffers"'`
   zeigt den neuen Wert.

Zu wenig Arbeitsspeicher bricht nichts ab, es wird langsamer: Die Bedeutungssuche braucht merklich länger, und
neue Vektoren entstehen langsamer, weil die Datenbank Teile des Index von der Platte holen muss. Wie groß die
Indexe gerade sind, zeigt
`docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "\di+ chunks_*"'`; die Zeilen
`chunks_embedding_half_hnsw` und `chunks_embedding_bits_idx` sollten zusammen in `DB_MEM_LIMIT` passen und noch
Platz für den halben Volltextindex lassen. Dass der Container der Datenbank an seiner Grenze steht, ist dagegen
kein Zeichen von Mangel – der Dateicache füllt sie immer.

Ohne lokale KI und ohne Embedding gibt es keine Vektoren; dann zählt nur der Volltextindex, und die Vorgabe
reicht nach dieser Rechnung bis rund 500 000 Abschnitte.

Die Tabelle ist aus den gemessenen Größen je Abschnitt gerechnet, nicht mit Beständen dieser Größe gemessen. Auf
dem Messrechner laufen 956 000 Abschnitte (bisher ein Zehntel davon mit Vektor) mit der Zeile für 500 000.

### Erstes Einlesen eines großen Bestands

Die längste Zeit braucht beim ersten Einlesen eines großen Bestands das Rechnen der Vektoren: Bei 5
Abschnitten je Sekunde sind es für eine Million Abschnitte gut zwei Tage. Bei Text- und Office-Dateien sind Lesen
und Volltextsuche lange vorher fertig; bei vielen gescannten PDF kann auch das Lesen Tage dauern (Texterkennung,
siehe oben). Die Bedeutungssuche findet einen Abschnitt, sobald sein Vektor gerechnet ist. Mehr Kerne helfen beim
Rechnen der Vektoren nicht (siehe oben), ein schnellerer Prozessor oder das Embedding auf einem eigenen, stärkeren
Server schon ([KI.md](KI.md)).

Lesen und Vektoren teilen sich den Prozessor; wer mehr Kerne bekommt, wird schneller, der andere langsamer
(Messwerte oben). Für das erste Einlesen die Kerne dem längeren Teil geben:

- Viele gescannte PDF, das Lesen dauert länger als die Vektoren: dem Indexer mehr Kerne und einen zweiten
  Leseprozess geben, zum Beispiel bei 10 Kernen

  ```
  EMBED_CPUS=4
  INDEXER_CPUS=6
  INDEXER_WORKERS=2
  INDEXER_THREADS=3
  INDEXER_MEM_LIMIT=9g
  ```

  und mit `docker compose up -d embed indexer` übernehmen. Die Datei, die gerade gelesen wurde, liest der Indexer
  danach noch einmal.
- Viel Text, wenig Scans (Text- und Office-Dateien, sehr große Textdateien): Das Lesen ist schnell fertig, die
  Vektoren sind der längere Teil – bei `EMBED_CPUS=6` bleiben.
- Ist die Warteschlange des Lesens leer, dem Embedding die Kerne zurückgeben (`EMBED_CPUS=6`); die Kerne des
  Indexers liegen sonst brach.

Muss ein großes Laufwerk nicht bis zum letzten Satz durchsuchbar sein, spart seine Stufe den größten Teil der Zeit:
„nur Titel“ liest keine Datei, „Volltext“ rechnet keine Vektoren; Regeln nehmen ausgewählte Ordner oder Dateien
davon aus ([QUELLEN.md](QUELLEN.md), „Umfang einer Freigabe“).

Wie weit beides ist, zeigt die Verwaltung: unter Anbindungen › Quellen je Quelle die Dokumente „in Arbeit“, in der
Übersicht unter „Verbundene Dienste“ die Vektoren („… von … Abschnitten“).

Sehr große Textdateien (Exporte, Protokolle) haben keine Grenze: Der Indexer liest sie Zeile für Zeile, der
Arbeitsspeicher des Leseprozesses bleibt dabei gleich (gemessen 350 bis 390 MB bei Dateien von 125 bis 207 MB). Sie
zählen aber wie viele Dokumente: 100 MB Text sind rund 120 000 bis 130 000 Abschnitte, gelesen in 3 bis 5 Minuten,
danach sofort über den Volltext zu finden. Ihre Vektoren brauchen bei 5 je Sekunde rund 7 Stunden je 100 MB und
kommen stufenweise nach den übrigen Dokumenten; der Platz in der Datenbank und ihr Arbeitsspeicher wachsen mit
(„Arbeitsspeicher der Datenbank“).

### Netz und Container

Nach außen offen ist nur der Port der App (Standard 8000). Hinaus muss der Server zur Registry
`ghcr.io` (Images), je nach Ausbau zu `huggingface.co` (einmalig für die Modelle), zum Mailserver, zum
Domänencontroller und zu Microsoft (`login.microsoftonline.com`, `graph.microsoft.com`, für die Dateien aus
Microsoft 365 auch `*.sharepoint.com`). Für den Zugriff von außerhalb des eigenen Netzes und für die Anmeldung
über Microsoft 365 braucht die Anwendung HTTPS: mit `compose.https.yml` und einem eigenen Zertifikat
([ZERTIFIKATE.md](ZERTIFIKATE.md)) oder hinter einem eigenen Reverse-Proxy. Der Indexer erreicht Dateiserver und Microsoft über
das Netz `dateien`; `DATEIEN_NETWORK_INTERNAL=true` schließt es und gehört nur gesetzt, wenn beides nicht
genutzt wird.

Läuft Docker in einem Linux-Container (LXC, etwa unter Proxmox), muss für den Container die Verschachtelung
(„nesting“) eingeschaltet sein. SMB-Freigaben werden in der Verwaltung direkt eingetragen; App und Indexer
melden sich dann selbst am Dateiserver an (Port 445), einhängen ist nicht nötig.

## Erste Installation

Die Schritte stehen in der [README](../README.md#installation): Repository holen, `.env` anlegen
(`POSTGRES_PASSWORD`, `ADMIN_PASSWORD`, `SETTINGS_KEY`), Ordner anlegen, Images laden, starten, anmelden. Mit KI
auf einem oder zwei Servern führt [INSTALLATION.md](INSTALLATION.md) durch alle Schritte. Hier, was dabei zu
beachten ist:

- **Registry**: Die Images sind öffentlich, `docker compose pull` braucht keine Anmeldung. Wer nicht aus der
  Registry laden will oder sie nicht erreicht, baut auf dem Server selbst: `docker compose up -d --build`.
- **`SETTINGS_KEY`** (`openssl rand -hex 32`): Kennwörter und Schlüssel aus der Oberfläche liegen damit
  verschlüsselt in der Datenbank. Ohne ihn lassen sich Kennwörter nicht speichern; geht er verloren oder wird er
  geändert, müssen sie neu eingegeben werden.
- **`data/uploads`** muss dem Benutzer aus `PUID`/`PGID` gehören (Vorgabe 1000). Dort liegen die Dateien der Ablage,
  die Dateien von Seiten der Bereiche und, solange `BACKUP_DIR` nichts anderes sagt, die Sicherungen.
- **HTTPS**: mit einem eigenen Zertifikat über `compose.https.yml` ([ZERTIFIKATE.md](ZERTIFIKATE.md)). Hinter einem
  eigenen Reverse-Proxy stattdessen `APP_BIND=127.0.0.1`, `COOKIE_SECURE=true` und `FORWARDED_ALLOW_IPS` mit der
  Adresse des Proxys setzen. In beiden Fällen die Adresse der Anwendung unter Verwaltung › Anbindungen › Allgemein
  eintragen.
- **Virenprüfung**: in der Vorgabe an, siehe unten.
- **Lizenz**: Beim ersten Aufruf fragt die Anwendung nach dem Lizenzschlüssel, siehe [Lizenz](#lizenz).

Alles Weitere wird in der Oberfläche eingerichtet. Die **Verwaltung** in der Seitenleiste klappt auf:

- **Übersicht**: Stand aller verbundenen Dienste (Freigaben, Microsoft 365, KI, Anmeldung, E-Mail, Virenprüfung),
  dazu Indexierung und Dokumente mit Fehler. Die Seite lädt sofort und prüft die Dienste im Hintergrund; der Stand
  gilt eine Minute, „Neu prüfen“ prüft sofort.
- **Benutzer und Rechte**: Benutzer anlegen und sperren, Kennwörter zurücksetzen, Benutzer aus Microsoft 365
  übernehmen, die Liste durchsuchen und nach Quelle filtern (Active Directory, Microsoft 365, lokal, Dienstkonten;
  Suche und Filter stehen in der Adresse und bleiben nach dem Speichern); Gruppen (auch die Standardgruppen Leser, Redakteure, Administratoren), Rechte und Module
  ([BERECHTIGUNGEN.md](BERECHTIGUNGEN.md)).
- **Anbindungen** in Reitern, jeweils mit „Verbindung testen“: Allgemein (Adresse der Anwendung, E-Mail-Versand,
  Virenprüfung), Quellen (Freigaben über SMB, Dateien aus Microsoft 365; [QUELLEN.md](QUELLEN.md)), Anmeldung
  (Microsoft 365, Active Directory, Kerberos, Zwei-Faktor-Anmeldung; [ANMELDUNG.md](ANMELDUNG.md)), Organigramm,
  Telefonliste, Dateneigentümer, Berechtigungsanträge, IT-Infrastruktur („Störung melden“ abschaltbar;
  [INTRANET.md](INTRANET.md)), Mitteilungen (für die Einrichtung abschaltbar, E-Mail-Vorlagen, Teams-Kanäle;
  [WISSEN.md](WISSEN.md)), KI ([KI.md](KI.md)). Was dort gespeichert ist, gilt sofort und statt der Werte in `.env`;
  „Werte aus .env“ nimmt es zurück.
- **Design**: Farben und Schriften.
- **Wartung**: Sicherung, Wiederherstellung, Optimierung der Datenbank (siehe unten).
- **Protokoll**: wer wann was geändert hat.
- **Lizenz**: Lizenznehmer, Nummer und Ablauf; neuen Lizenzschlüssel eintragen.

## Aktualisieren

```bash
git pull
docker compose pull
docker compose up -d
```

Das Datenbankschema bringt die App beim Start selbst auf den neuen Stand. Um bei einer bestimmten Version zu
bleiben, `KC_VERSION` in `.env` setzen (zum Beispiel `0.98.1`); im Produktivbetrieb ist das zu empfehlen, damit
ein Neustart oder `docker compose pull` nicht unbemerkt eine neuere Version holt.

Immer `git pull` vor `docker compose pull`: Neue Versionen bringen gelegentlich Änderungen an `compose.yml` mit
(zuletzt den Dienst `clamav`). Vor einem Update lohnt eine Sicherung (Verwaltung › Wartung).

Von 0.165.x oder früher kommend: Kataloge der Anträge haben ein eigenes Recht, **„Kataloge pflegen“**
(`catalogs.edit`). Wer bisher Antragsformulare erstellen durfte, bekommt es mit dem Update dazu; zu tun ist nichts.
Wer beides trennen will, nimmt es unter Benutzer und Rechte › Rechte der einen oder der anderen Gruppe.

Von 0.146.x oder früher kommend: Aus dem Modul „Umfragen und Anträge“ sind zwei geworden, **Umfragen** und
**Anträge**, mit je einem Recht zum Erstellen. Beide übernehmen den bisherigen Stand (an, Testbetrieb, aus) und die
Tester; wer bisher Umfragen und Antragsformulare erstellen durfte, darf weiter beides. Zu tun ist nichts. Wer die
Schnittstelle nutzt: Das Modul `formulare` heißt dort jetzt `umfragen` und `antraege`, das Recht für
Antragsformulare `requests.create` (`forms.create` gilt nur noch für Umfragen).

Von 0.126.x oder früher kommend: Aus dem Reiter „Formulare“ sind zwei geworden, **Umfragen** und **Anträge**
(Formulare mit Genehmigung). Vorhandene Formulare, Antworten und Vorlagen bleiben und stehen im passenden Reiter;
alte Verweise auf `/formulare` führen weiter. Neu ist das **Schwarze Brett** (in der
Vorgabe aus; einschalten unter Benutzer und Rechte › Module, betreuen dürfen in der Vorgabe die Redakteure). Unter
Nachrichten gibt es „Gefällt mir“ und Kommentare (abschaltbar unter Anbindungen › Intranet). Die Startseite zeigt
in der Vorgabe zusätzlich das Feld „Umfrage“; eine von Hand gespeicherte Anordnung bleibt, das Feld lässt sich dort
hinzufügen. Zu tun ist beim Update nichts; alles Weitere steht in [INTRANET.md](INTRANET.md).

Von 0.66.2 oder früher kommend: `BACKUP_DIR` in `.env` nennt jetzt den Ordner des Servers, in dem die Sicherungen
liegen sollen; `compose.yml` hängt ihn selbst ein. Bisher kam die Angabe im Container nicht an. Wer die Zeile nicht
gesetzt hat, muss nichts tun (der leere Ordner `data/backups`, den Docker dabei anlegt, bleibt unbenutzt). In
`.env.example` stehen Erklärungen zu leeren Werten jetzt in der Zeile darüber: Docker Compose nimmt einen Kommentar
hinter einem leeren Wert (`NAME=   # Erklärung`) als Wert. Eine `.env` mit solchen Zeilen bitte bereinigen.

Von 0.64.x oder früher kommend: Die Anwendung braucht jetzt einen **Lizenzschlüssel** ([Lizenz](#lizenz)). Nach dem
Update zeigt sie jedem nur noch die Seite „Lizenz“, bis ein gültiger Schlüssel eingetragen ist; auch der Indexer
und die Abgleiche warten so lange. Den Schlüssel deshalb vor dem Update bereithalten. Daten und Einstellungen
bleiben unberührt. App und Indexer müssen beide auf dem neuen Stand sein (`docker compose pull` zieht beide).

Von 0.61.x oder früher kommend: Neu sind `compose.ki-server.yml` (alle KI-Dienste auf einem eigenen Server) und
dafür ein Schlüssel für den Reranker (`RERANK_API_KEY`, auch unter Anbindungen › KI). Wer die KI-Dienste lässt, wo
sie sind, muss nichts tun. Die Anleitungen für die drei Aufbauten stehen in [INSTALLATION.md](INSTALLATION.md).

Von 0.59.x oder früher kommend: Die Vorgabe für die Bedeutungssuche ist jetzt bge-m3 als 8-Bit-Modell
(`bge-m3-int8`): gleich gute Treffer, Vektoren rund dreimal so schnell gerechnet ([KI.md](KI.md), „Modell der
Bedeutungssuche“). Steht in `.env` die Zeile `EMBED_MODEL=bge-m3` (so stand sie in `.env.example`), bleibt alles
beim bisherigen Modell; zu tun ist nichts. Umstellen: `python3 scripts/fetch_models.py` lädt das neue Modell
(0,6 GB), dann in `.env` `EMBED_MODEL=bge-m3-int8` und `EMBED_BATCH_SIZE=1` setzen und `docker compose up -d`. Der
Indexer rechnet danach alle Vektoren neu; so lange findet die Bedeutungssuche nur, was schon einen Vektor hat.
Fehlt die Zeile `EMBED_MODEL` in `.env`, gilt die neue Vorgabe mit dem Update: dann vorher das Modell laden.

Von 0.44.x oder früher kommend: Freigaben über SMB gelten jetzt mit den Rechten je Datei vom Dateiserver
([QUELLEN.md](QUELLEN.md), „Rechte je Datei bei Freigaben“). Das Update stellt alle SMB-Freigaben darauf um und
stößt einen Abgleich an, der die Rechte liest. Bis er durch ist, findet die Suche aus diesen Freigaben nichts; danach
findet jeder nur, was er auf dem Server lesen darf. Benutzer müssen sich dafür einmal neu über das Verzeichnis
anmelden (Active Directory) oder den nächsten Abgleich abwarten (Microsoft 365). Lokale Konten finden aus diesen
Freigaben nichts mehr; wer das alte Verhalten braucht, stellt die Freigabe unter Anbindungen › Quellen auf „für alle
gleich“.

Von 0.42.x oder früher kommend: Neu ist die Schnittstelle für andere Programme unter `/api/v1` ([API.md](API.md)).
Sie ist erst erreichbar, wenn ein Administrator unter Benutzer und Rechte › API-Schlüssel einen Schlüssel anlegt;
zu tun ist beim Update nichts.

Von 0.41.x oder früher kommend: Neu ist der Reiter Dateneigentümer (Gruppe Intranet), für alle Angemeldeten sichtbar
und zunächst leer. Den Abgleich mit Microsoft 365 schaltet man unter Anbindungen › Dateneigentümer ein; wer den
Reiter nicht will, stellt das Modul unter Benutzer und Rechte › Module auf „aus“.

Von 0.38.x oder früher kommend: Aus den Rollen werden die Standardgruppen Leser, Redakteure und Administratoren.
Das Update hängt alle Rechte, die an einer Rolle hingen, an die passende Gruppe um; zu tun ist nichts. Der letzte
aktive Administrator lässt sich seitdem weder herabstufen noch sperren.

Von 0.33.x oder früher kommend: Neu ist die Virenprüfung der Uploads, in der Vorgabe eingeschaltet (Dienst
`clamav`, rund 1,5 GB Arbeitsspeicher). Wer sie nicht will, trägt vor dem Start `VIRUS_SCAN=false` und
`CLAMAV_REPLICAS=0` in `.env` ein. Ohne die neue `compose.yml` fehlt der Dienst, und Uploads werden abgelehnt.

Von 0.10.1 oder früher kommend: Beim Start liest die Anwendung die Rechte aus Microsoft 365 beim nächsten
Abgleich neu (Gäste, OneDrive-Links). Bis dahin finden OneDrive-Dateien nur ihr Besitzer und wem sie ausdrücklich
freigegeben sind; Freigaben an „Jeder außer externen Benutzern“ kommen mit dem Abgleich zurück.

Von 0.7.x kommend: Ist Microsoft 365 schon eingerichtet, einmal „Schlüssel erneuern“ wählen. Das trägt die
Leserechte für Seiten, Dateien und Benutzer nach, die Dateien aus Microsoft 365 und „Benutzer aus Microsoft 365
übernehmen“ brauchen. Wer `DATEIEN_NETWORK_INTERNAL=true` gesetzt hat, muss es für die Dateien aus Microsoft 365
auf `false` stellen.

Von 0.5.0 kommend: `SETTINGS_KEY` in `.env` eintragen (`openssl rand -hex 32`), damit sich Kennwörter in der
Verwaltung speichern lassen. Erst die `compose.yml` ab 0.6.0 reicht ihn an App und Indexer weiter: also vorher
`git pull`, sonst meldet die Verwaltung trotz Eintrag „SETTINGS_KEY fehlt“. Die Zeile nur einmal eintragen; die
leere Zeile `SETTINGS_KEY=` aus `.env.example` darf nicht zusätzlich darin stehen (es gilt die letzte). Eingehängte
Freigaben laufen weiter; unter „Zugang“ lassen sie sich auf SMB umstellen, ohne neu zu indexieren.

Von 0.4.0 kommend: Läuft die Antwort-KI auf demselben Rechner, vorher `COMPOSE_PROFILES=antwort-ki` in `.env`
eintragen. Ohne die Zeile startet sie seit 0.5.0 nicht mehr mit.

## Woher die Images kommen

Der Workflow `.github/workflows/docker-publish.yml` baut bei jedem Push auf `main`, bei Tags `v*` und von
Hand die Images für App und Indexer und legt sie in der Registry ab, angemeldet mit dem Secret `GHCR_PAT`
(ersatzweise `GITHUB_TOKEN`).

| Auslöser | Tags der Images |
|---|---|
| Push auf `main` | `latest`, `<Version aus VERSION>`, `main` |
| Git-Tag `vX.Y.Z` | `X.Y.Z`, `X.Y` |

Images: `ghcr.io/noxil-it/knowledgecenter-app` und `ghcr.io/noxil-it/knowledgecenter-indexer`. Beide Pakete
sind in der Registry öffentlich. Die Sichtbarkeit eines Pakets ist dort eine eigene Einstellung, unabhängig von
der des Repositorys; ein neues Paket ist zunächst privat, und `docker compose pull` meldet dann „unauthorized“.
Datenbank (`pgvector/pgvector`), Virenprüfung (`clamav/clamav`) und der Proxy für HTTPS (`caddy`, nur mit
`compose.https.yml`) kommen fertig von Docker Hub.

## Eigene Zertifikate

[ZERTIFIKATE.md](ZERTIFIKATE.md) führt Schritt für Schritt hindurch, mit den Befehlen für die Zertifizierungsstelle
des Active Directory. In Kürze:

- **HTTPS mit einem eigenen Zertifikat**: Zertifikat und Schlüssel als `data/tls/cert.pem` und `data/tls/key.pem`
  ablegen, in `.env` `COMPOSE_FILE=compose.yml:compose.https.yml` setzen, `docker compose up -d`. Ein Proxy zeigt
  das Zertifikat vor; die Anwendung ist dann nur noch über `HTTPS_PORT` (443) erreichbar, `HTTP_PORT` (80) leitet um.
- **Der eigenen Zertifizierungsstelle vertrauen** (Domänencontroller, Mailserver, KI-Server, S3, Anmeldedienst im
  Haus): ihr Zertifikat nach `data/ca` legen, App und Indexer neu starten.
- Unter Verwaltung › Übersicht steht bei „Sicherheit“, bis wann die Zertifikate gelten; 30 Tage vor dem Ablauf wird
  daraus ein Hinweis.
- `data/tls`, `data/ca` und `data/kerberos` (Schlüsseltabelle der Anmeldung ohne Eingabe,
  [ANMELDUNG.md](ANMELDUNG.md)) werden nicht mit der Anwendung gesichert: eine Kopie aufbewahren.

## Lizenz

Die Anwendung arbeitet nur mit einem gültigen Lizenzschlüssel. Den Schlüssel stellt der Hersteller aus; er nennt
den Lizenznehmer, eine Nummer und, wenn die Lizenz befristet ist, den letzten Tag der Gültigkeit.

- **Eintragen**: Ohne gültige Lizenz zeigt jede Adresse der Anwendung die Seite „Lizenz“. Dort den Schlüssel
  einfügen (Zeilenumbrüche und Leerzeichen aus einer E-Mail stören nicht) und „Aktivieren“ wählen. Eine Anmeldung
  braucht es dafür nicht; danach geht es zur Anmeldung.
- **Ohne gültige Lizenz** (keine eingetragen oder abgelaufen) ist nichts anderes erreichbar: keine Anmeldung, keine
  Seite, keine Schnittstelle (`/api/v1` antwortet mit 403). Der Indexer nimmt keine Aufträge an, Abgleiche,
  Mitteilungen und automatische Sicherungen ruhen. Die Daten bleiben, wie sie sind; mit einem gültigen Schlüssel
  läuft alles weiter, ohne Neustart. Erreichbar bleibt `/api/health` für Docker und die Überwachung.
- **Ansehen und erneuern**: Verwaltung › Lizenz (nur Administratoren) zeigt Lizenznehmer, Nummer und Ablauf. Ein
  neuer Schlüssel ersetzt dort den bisherigen. Die Übersicht der Verwaltung zeigt die Lizenz als eigene Zeile.
- **Vor dem Ablauf**: Ab 30 Tagen vorher bekommen die Administratoren wöchentlich eine Mitteilung, und die Zeile in
  der Übersicht wird zum Hinweis. Die Lizenz gilt bis zum Ende des genannten Tages.
- **Sicherungen** enthalten den Schlüssel nicht. Eine Wiederherstellung ändert die Lizenz der Installation nicht;
  auf einem neuen Server wird zuerst der Schlüssel eingetragen, dann die Sicherung eingespielt.
- Der Schlüssel ist signiert. Er lässt sich nicht verändern (anderer Name, späteres Datum), ohne ungültig zu
  werden, und es gibt keine Einstellung, die die Prüfung abschaltet. Maßgeblich ist das Datum des Servers.
- Eingetragen wird der Schlüssel im Protokoll vermerkt (Nummer und Lizenznehmer, nicht der Schlüssel).

## Sichern und Wiederherstellen

Unter **Verwaltung › Wartung** sichert und stellt ein Administrator in der Oberfläche wieder her.

**Was eine Sicherung enthält**: den Inhalt aller Tabellen aus einem einzigen Schnappschuss der Datenbank (auch
den Suchindex mit Vektoren, gespeicherte Einstellungen, Bilder der Nachrichten) und die Dateien der Ablage mit
allen Versionen. **Nicht enthalten** sind die Anmeldesitzungen, die Dateien der Freigaben (sie liegen auf dem
Dateiserver) und die Datei `.env`. Bewahren Sie `.env` getrennt auf, vor allem `SETTINGS_KEY`: Ohne ihn sind die
in der Verwaltung gespeicherten Kennwörter in der Sicherung nicht lesbar.

**Wo sie liegt**: als ZIP-Datei im Ordner `.sicherungen` innerhalb von `UPLOAD_DIR`. Die Liste zeigt jede
Sicherung mit Zeitpunkt, Art, Version, Umfang und Größe; „Herunterladen“ holt sie auf den eigenen Rechner. Für
einen anderen Ort (etwa einen zweiten Datenträger oder ein eingehängtes Netzlaufwerk) in `.env` `BACKUP_DIR` auf
den Ordner des Servers setzen, zum Beispiel `BACKUP_DIR=/mnt/sicherung/knowledgecenter`, und `docker compose up -d`
ausführen. Der Ordner muss dem Benutzer aus `PUID`/`PGID` gehören; vorhandene Sicherungen aus `.sicherungen`
dorthin verschieben, sonst zeigt die Liste sie nicht mehr. Eine Sicherung auf demselben Datenträger schützt nicht
vor dessen Ausfall: Richten Sie ein externes Ziel ein, laden Sie Sicherungen herunter oder legen Sie den Ordner auf
einen anderen Datenträger.

**Externes Ziel**: Unter „Externes Ziel“ geht nach jeder Sicherung eine Kopie an einen zweiten Ort. So schützt
die Sicherung auch vor dem Ausfall des Servers.

| Art | Adresse | Benutzer und Kennwort |
|---|---|---|
| SMB-Freigabe | `\\server\freigabe\ordner` | Konto mit Schreibrecht, mit Domäne als `DOMÄNE\name` |
| SFTP-Server | `sftp://server[:port]/ordner` | Konto mit Schreibrecht (Anmeldung mit Kennwort) |
| S3-Speicher | `https://endpunkt/bucket/ordner` | Zugriffsschlüssel und geheimer Schlüssel; Region unter „Erweitert“ |

- **Verschlüsselung**: Mit einem „Kennwort der Verschlüsselung“ liegt die Kopie am Ziel verschlüsselt
  (AES-256-GCM, Endung `.zip.enc`). Das Kennwort getrennt aufbewahren: Ohne es ist die Kopie nicht lesbar, und auf
  dem Server liegt es nur verschlüsselt mit `SETTINGS_KEY`.
- **Übertragung**: Auf SMB und SFTP schreibt die Anwendung die Kopie zuerst als `….teil` und benennt sie am Ende
  um; eine abgebrochene Übertragung hinterlässt nur die Teildatei, die nicht als Sicherung zählt und beim nächsten
  Mal überschrieben wird.
- **SFTP**: Beim ersten Speichern oder Testen merkt sich die Anwendung den Fingerabdruck des Servers und sendet das
  Kennwort später nur an einen Server, der sich damit ausweist. Nach einem Wechsel des Servers das Feld
  „Fingerabdruck“ unter „Erweitert“ leeren und neu speichern.
- **S3**: Adresse in Pfad-Schreibweise, auch für S3-kompatible Dienste. Der Schlüssel braucht Schreiben, Auflisten
  und Löschen im Ordner. Sicherungen über 64 MB gehen in Teilen ans Ziel (Multipart Upload), damit auch
  Sicherungen über 5 GB ankommen; ein Teil, der scheitert, wird bis zu dreimal gesendet, und die Datei erscheint
  am Ziel erst, wenn sie vollständig ist. Bricht die Verbindung ganz ab, räumt die Anwendung die angefangenen
  Teile ab; für den Fall, dass auch das nicht mehr gelingt, empfiehlt sich am Bucket eine Regel, die
  unvollständige Uploads nach einigen Tagen löscht.
- **Aufbewahrung am Ziel**: Von den automatischen Sicherungen bleiben die neuesten nach „am Ziel aufbewahren“
  (0: nie löschen); von Hand angelegte bleiben. Andere Dateien im Ordner fasst die Anwendung nicht an.
- **Fehlschlag**: Schlägt die automatische Sicherung oder ihre Übertragung fehl, bekommen die Administratoren eine
  Mitteilung (in der Anwendung und, wenn eingerichtet, per E-Mail); der Grund steht auch auf der Seite. Die
  Sicherung auf dem Server bleibt davon unberührt. „Übertragen“ an einer Sicherung holt die Kopie nach.
- **Zurückholen**: Die Datei vom Ziel laden und unter „Sicherung hochladen“ einspielen; für eine verschlüsselte
  das Kennwort angeben (leer: das eingestellte).

**Automatisch**: „Automatische Sicherung alle … Stunden“ (0: aus) legt Sicherungen von selbst an; es bleiben
die neuesten nach „Automatische Sicherungen aufbewahren“. Von Hand angelegte bleiben, bis sie gelöscht werden.

**Wiederherstellen**: „Wiederherstellen“ an einer Sicherung öffnet die Auswahl, was zurückkommen soll: einzelne
Teile oder alles. In beiden Fällen sichert die Anwendung zuerst den jetzigen Stand („vor dem Wiederherstellen“);
eine Sicherung aus einer neueren Version lehnt sie ab (dann zuerst die Anwendung aktualisieren).

**Einzelne Teile** ersetzt nur das Gewählte durch den Stand der Sicherung; alles andere bleibt, wie es ist, und
niemand wird abgemeldet – außer mit dem Teil „Benutzer und Rechte“: Dann melden sich alle neu an, auch wer die
Wiederherstellung gestartet hat (die Nummer eines Kontos kann in der Sicherung zu einer anderen Person gehören).

| Teil | Inhalt |
|---|---|
| Benutzer und Rechte | Konten mit Passkeys und Sicherheitsschlüsseln, Gruppen mit Mitgliedern, Rechte, Module |
| Einstellungen | alles aus Anbindungen, Design, Anordnung der Startseite, Zeitplan der Wartung, Teams-Kanäle |
| Dokumente und Suche | Ablage mit Ordnern, Dateien und Versionen, Quellen (Freigaben, Microsoft 365), Suchindex mit Vektoren |
| Überprüfungen | Fristen, Verantwortliche, Prüfende, Verlauf |
| Organigramm | Gesellschaften, Abteilungen, Stellen, Positionen, Personen, Matrix |
| Prozesse | Prozesse mit Schritten, Ablauf und Fassungen, Kategorien, Gruppen, Managementsysteme |
| Bereiche | Bereiche mit Seiten, Fassungen, Dateien, Kommentaren, Aufgaben, Verknüpfungen |
| Nachrichten | Nachrichten mit Bildern und Vorlagen, Lesemarken |
| Umfragen und Anträge | Umfragen und Antragsformulare mit Fragen, Empfängern und Antworten |
| Telefonliste | Einträge und Favoriten |
| Dateneigentümer | Orte und ihre Eigentümer |
| Anwendungen | Kacheln der Startseite |
| IT-Infrastruktur | Systeme, Störungen, Wartungen |

Protokoll, Suchverlauf und Mitteilungen gehören zu keinem Teil; sie kommen nur mit „Alles“ zurück. Was dabei gilt:

- **Verweise über die Grenze eines Teils.** Zeigt nach dem Wiederherstellen etwas auf einen Eintrag, den es nicht
  mehr gibt, wird der Verweis geleert oder der abhängige Eintrag entfernt, so wie beim Löschen des Ziels von Hand.
  Beispiel: Kommt nur das Organigramm zurück, verliert ein Prozess die Abteilung, die es im Stand der Sicherung
  noch nicht gab; kommen nur die Benutzer zurück, bleiben Inhalte später angelegter Konten ohne Namen der Person.
  Die Meldung nach dem Wiederherstellen nennt die Zahl. Was zusammengehört, wählt man deshalb zusammen (etwa
  Prozesse und Organigramm, Überprüfungen und Dokumente).
- **Nummern** werden nicht neu vergeben: Ein später angelegter Eintrag bekommt nie die Nummer eines Eintrags, den
  das Wiederherstellen entfernt hat.
- **Suche.** Prozesse und Seiten der Bereiche stehen danach mit ihrem geltenden Stand in der Suche; die
  Vektoren dafür rechnet der Indexer im Hintergrund nach. Freigaben gleicht der Indexer beim nächsten Abgleich ab.
- **Ältere Sicherung.** Sie wird in eine Zwischendatenbank geladen, dort auf den aktuellen Stand migriert, und
  nur die gewählten Teile kommen von dort. Das dauert so lange wie das Laden der ganzen Sicherung, braucht
  vorübergehend deren Platz ein zweites Mal und das Recht des Datenbankkontos, Datenbanken anzulegen (in der
  mitgelieferten Compose-Datei hat es das).
- **Fehler.** Die Tabellen kommen in einem Schritt: Scheitert er, ist nichts geändert. Scheitert danach das
  Holen der Dateien, spielt die Anwendung den Stand von vorher vollständig zurück.

Kleine Teile dauern wenige Sekunden zuzüglich der Sicherung von vorher. Solange „Dokumente und Suche“ lädt (bei
rund 40.000 Abschnitten etwa 40 Sekunden), warten andere Anfragen.

**Alles** ersetzt den gesamten Bestand durch den der Sicherung; alles, was danach geändert wurde, geht verloren.

1. Die Anwendung spielt Tabellen und Dateien der Sicherung ein. Stammt die Sicherung aus einer älteren Version,
   stellt sie zuerst deren Schema her, lädt den Inhalt und migriert danach auf den aktuellen Stand.
2. Scheitert das Einspielen, spielt sie den Stand von vorher zurück und meldet den Fehler.
3. Alle Benutzer müssen sich neu anmelden. Aufträge des Indexers, die beim Sichern liefen, beginnen neu.

Dabei ist die Anwendung kurz nicht benutzbar (bei rund 40.000 Abschnitten etwa eine Minute). Die Seite zeigt den
Fortschritt und danach das Ergebnis.

**Auf einen anderen Server umziehen**: dort dieselbe oder eine neuere Version installieren, `SETTINGS_KEY` aus
der alten `.env` übernehmen, anmelden, unter Verwaltung › Wartung die Sicherung hochladen und alles wiederherstellen.

Von Hand, ohne die Oberfläche, geht es weiterhin (der Ordner `.sicherungen` gehört nicht in das Archiv):

```bash
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' > kc-$(date +%F).dump
tar czf kc-uploads-$(date +%F).tar.gz --exclude=.sicherungen -C data uploads
```

```bash
docker compose up -d db
docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists' < kc-JJJJ-MM-TT.dump
tar xzf kc-uploads-JJJJ-MM-TT.tar.gz -C data
docker compose up -d
```

## Wartung der Datenbank

Ebenfalls unter Verwaltung › Wartung, von Hand und regelmäßig („Datenbank optimieren alle … Stunden“, Vorgabe
24, 0: aus):

**Optimieren** löscht Abgelaufenes (Sitzungen, erledigte Aufträge älter als 30 Tage, Abgleichsprotokolle älter
als 90 Tage) und lässt PostgreSQL danach alle Tabellen aufräumen und die Statistik erneuern (`VACUUM ANALYZE`).
Der Platz gelöschter Zeilen wird wiederverwendet, auch im Vektorindex; Suche und Schreiben laufen dabei weiter.
Die Dateien der Datenbank auf der Platte werden dadurch nicht kleiner. Die Seite zeigt die Größe der Datenbank
und ihrer größten Tabellen.

**Platz freigeben** gibt den Platz gelöschter Zeilen an das Betriebssystem zurück (`VACUUM FULL` für die Tabellen
des Suchindex: Abschnitte, Rechte je Datei, Aufträge). Das lohnt sich, nachdem eine große Freigabe entfernt oder
auf „nur Titel“ gestuft wurde: Der Abgleich löscht die Abschnitte sofort, die Dateien der Datenbank bleiben aber so
groß, wie sie waren, bis dieser Schritt läuft. Die Tabellen werden dabei neu geschrieben, nur mit dem, was noch da
ist; Suche und Indexer warten so lange. Die Dauer hängt von dem ab, was bleibt (gemessen: 40 000 Abschnitte mit Vektoren in
17 Sekunden, die Datenbank schrumpfte von 3,6 auf 0,5 GB), und es braucht vorübergehend so viel freien Platz, wie die Tabellen danach belegen.

**Verwaiste Einträge** sind Einträge, die auf etwas zeigen, das es nicht mehr gibt. Entfernt werden:

- Dokumente der Ablage, deren Datei fehlt, und Dateien der Ablage, zu denen es kein Dokument mehr gibt (nur
  solche, die älter als eine Stunde sind),
- Suchtreffer zu gelöschten Prozessen und Seiten,
- Verknüpfungen aus Bereichen zu gelöschten Dokumenten, Prozessen und Formularen,
- Rechte für gelöschte Gruppen und Benutzer.

Fehlen plötzlich mehr als 20 % der Dateien der Ablage (und mehr als 20), wird dort nichts gelöscht, sondern nur
gemeldet: Dann ist eher der Ordner nicht eingehängt. Dateien der Freigaben gleicht weiterhin der Indexer ab.

## Virenprüfung

Jede Datei, die in die Ablage hochgeladen wird (auch eine neue Version), dazu Bilder von Nachrichten und Logos,
prüft ClamAV, bevor sie gespeichert wird. Der Dienst `clamav` läuft im internen Netz. Seine Signaturen holt er
selbst regelmäßig aus dem Internet (Netz `virenschutz`), gespeichert im Volume `clamav`. Nach dem ersten
Start dauert es ein bis zwei Minuten, bis er antwortet; in dieser Zeit werden Uploads abgelehnt.

- Fund: Die Datei wird nicht gespeichert, wer sie hochgeladen hat, sieht den Namen des Fundes, alle
  Administratoren bekommen eine Mitteilung, und im Log der App steht ein Eintrag (`kc.virus`).
- ClamAV nicht erreichbar: Der Upload wird abgelehnt, nie ungeprüft gespeichert.
- Verwaltung › Übersicht zeigt unter „Sicherheit“ die Version und den Stand der Signaturen. Sind sie älter als
  drei Tage, steht dort ein Hinweis; dann kommt `clamav` meist nicht ins Internet.
- Größe: ClamAV nimmt Dateien bis 100 MB an, so viel wie `UPLOAD_MAX_MB` als Vorgabe erlaubt. Wer größere
  Uploads zulässt, muss in einer eigenen `clamd.conf` `StreamMaxLength` erhöhen und sie in den Dienst einhängen.
- **Ein- und ausschalten in der Oberfläche**: Verwaltung › Anbindungen › Allgemein. Der Haken „Uploads auf
  Schadsoftware prüfen“ gilt sofort und statt `VIRUS_SCAN` aus `.env`; unter „Erweitert“ stehen Server, Port und
  die Höchstdauer je Datei (für ein ClamAV auf einem anderen Rechner). „Verbindung testen“ fragt ClamAV nach Version
  und Signaturen und schickt eine harmlose Testdatei (EICAR), die als Schadsoftware erkannt werden muss.
  Einschalten lässt sich die Prüfung nur, wenn ClamAV antwortet; sonst wären sofort alle Uploads abgelehnt.
- **Den Dienst selbst** startet und stoppt nur `.env`: `CLAMAV_REPLICAS=0` und `docker compose up -d` nimmt den
  Container weg (spart rund 1,5 GB Arbeitsspeicher), `CLAMAV_REPLICAS=1` bringt ihn zurück. Wer nur in der
  Oberfläche ausschaltet, prüft nicht mehr, der Container läuft aber weiter. Ohne Container zuerst in der
  Oberfläche (oder mit `VIRUS_SCAN=false`) ausschalten, sonst werden Uploads abgelehnt.

Dateien aus Freigaben und Microsoft 365 prüft die Anwendung nicht; das übernehmen der Dateiserver bzw. Microsoft.

## Nachsehen, ob alles läuft

```bash
docker compose ps
curl -s http://localhost:8000/api/health
docker compose logs --tail 50 indexer
```

Die Logs sind JSON-Zeilen mit Request-ID. Suchanfragen und Dokumentinhalte stehen dort nicht.
Ereignisse des Protokolls (Verwaltung › Protokoll) stehen zusätzlich mit `"logger": "kc.audit"` darin;
wie man sie an ein SIEM weitergibt, steht in `BERECHTIGUNGEN.md` unter „Protokoll“.

## Sicherheit

- Kennwörter als Argon2id; Sitzungen auf dem Server, im Cookie steht nur ein Zufallswert. Eine Sitzung endet
  `SESSION_HOURS` nach der Anmeldung und verlängert sich nicht mit der Nutzung
- Bei Anmeldung über das Verzeichnis sieht oder speichert die Anwendung kein Kennwort (OpenID Connect) bzw.
  speichert es nicht (LDAP)
- CSRF-Schutz für alle schreibenden Anfragen der Oberfläche
- Die Schnittstelle `/api/v1` nimmt nur API-Schlüssel an, nie die Sitzung eines Browsers. Schlüssel stehen als
  SHA-256 in der Datenbank, lassen sich auf Lesen beschränken, befristen und sperren ([API.md](API.md))
- Kennwörter und Schlüssel aus der Verwaltung (Freigaben, Verzeichnis, Microsoft 365, E-Mail, KI) liegen
  verschlüsselt in der Datenbank und werden nie wieder angezeigt; das Protokoll enthält nur die Namen
  der Einstellungen
- Ein gespeichertes Kennwort geht nur an den Server, für den es eingegeben wurde: Wer die Adresse eines Dienstes
  oder einer Freigabe auf einen anderen Server ändert, gibt das Kennwort neu ein (oder entfernt es) – sonst
  lehnen „Verbindung testen“ und Speichern ab. Das gilt auch für Kennwörter und Schlüssel aus `.env`. Als anderer
  Server zählt auch derselbe Name mit anderem Port oder Protokoll (`https` statt `http`, `ldaps` statt `ldap`),
  eine geänderte Verschlüsselung (STARTTLS, SSL/TLS, Zertifikatsprüfung), eine andere Art des Sicherungsziels, ein
  geleerter Fingerabdruck des SFTP-Servers und eine Adresse mit Benutzerangabe oder Sonderzeichen im Servernamen.
  Ein anderer Ordner oder Pfad auf demselben Server zählt nicht als Änderung.
- Der Zugriff des Microsoft-Administrators bei „Mit Microsoft einrichten“ wird nur für diesen Vorgang genutzt
  und nicht gespeichert; die angelegte App-Registrierung liest nur
- Sperre nach wiederholten Fehlversuchen bei der Anmeldung: je Benutzername (`LOGIN_MAX_FAILURES`,
  `LOGIN_LOCK_MINUTES`) und je Adresse (`LOGIN_ADDRESS_FAILURES` Fehlversuche in einer Minute, gleich unter welchen
  Namen; `0` zählt nicht). Von einer gesperrten Adresse kommt weiter durch, wer sich in den letzten zwölf Stunden
  richtig angemeldet hat – hinter einem Reverse-Proxy oder gemeinsamen Internetzugang teilen sich viele eine
  Adresse. Damit die Anwendung die Adresse der Benutzer und nicht die des Proxys zählt, muss `FORWARDED_ALLOW_IPS`
  stimmen. Die Sperren liegen im Arbeitsspeicher und beginnen nach einem Neustart neu.
- Größe von Anfragen: Ohne Anmeldung (Sitzung oder API-Schlüssel) nimmt die Anwendung höchstens 1 MB an; sonst
  Formulare und Aufrufe der Schnittstelle bis `REQUEST_MAX_MB` (Vorgabe 100), Uploads zusammen bis
  `UPLOAD_REQUEST_MAX_MB` (Vorgabe 1024), die einzelne Datei bis `UPLOAD_MAX_MB`. Gezählt wird, was ankommt, nicht
  die Angabe der Anfrage; darüber antwortet sie mit 413. Das Hochladen einer Sicherung ist ausgenommen.
- Container: App und Indexer laufen ohne Sonderrechte (`cap_drop: ALL`, `no-new-privileges`) und unter der
  Benutzerkennung aus `.env` (`PUID`/`PGID`). Das Dateisystem der App ist nur lesbar; sie schreibt in die
  eingehängten Ordner (`UPLOAD_DIR`, `BACKUP_DIR`) und nach `/tmp`. Die Images der Anwendung bringen beim Bau die
  aktuellen Sicherheitskorrekturen von Debian mit. Die übrigen Dienste (Datenbank, Virenprüfung, KI-Dienste,
  Caddy) sind Images ihrer Hersteller: Mit `docker compose pull` und `up -d` kommen deren Korrekturen innerhalb
  der eingestellten Version (`CLAMAV_VERSION`, `CADDY_VERSION`).
- Hochgeladene und eingebundene HTML-Dateien werden nie im Browser gerendert, sondern heruntergeladen
- Dateien des Schwarzen Bretts wandelt LibreOffice im Indexer um, ohne etwas nachzuladen: Verknüpfungen nach
  außen werden vor dem Umwandeln entfernt, das Profil sperrt fremde Quellen und Makros, und der Inhalt muss zur
  Endung passen. Der Indexer braucht dafür `init: true` in `compose.yml` (ab 0.152.0 enthalten; wer eine eigene
  Kopie der Datei pflegt, trägt es nach): Sonst bleiben Hilfsprozesse von LibreOffice als Reste stehen
- Seiten und Daten tragen `Cache-Control: private, no-cache`, damit kein Zwischenspeicher unterwegs sie aufhebt.
  Nach dem Abmelden lädt eine Seite, die der Browser über „Zurück“ aus seinem Speicher holt, neu und führt zur
  Anmeldung. Die Anwendung nennt in ihren Antworten kein Serverprogramm
- Die Anzeige des Schwarzen Bretts ohne Anmeldung trägt ihren Schlüssel in der Adresse. Im Log der Anwendung steht
  er nicht (`/anzeige/…`); ein Reverse-Proxy davor schreibt die Adresse in sein eigenes Log, wenn er nicht anders
  eingestellt ist
- Die Seiten tragen eine Content-Security-Policy: Der Browser lädt Skripte, Stile, Bilder und Schriften nur von
  der Anwendung selbst, sendet Formulare und Abrufe nur an sie und bettet sie nirgends ein. Das gilt unabhängig
  davon, ob sie unter einem Namen oder einer IP-Adresse, mit oder ohne HTTPS aufgerufen wird. Skripte in der Seite
  bleiben erlaubt (die Oberfläche braucht sie); die Regel hält also fremde Quellen fern, ersetzt aber nicht das
  Maskieren eingegebener Inhalte. Scheitert eine Seite daran (die Konsole des Browsers nennt die Regel), schaltet
  `CSP_ENABLED=false` sie ab.
- Suchanfragen stehen nur in der Tabelle `query_log`, nicht in den Container-Logs
- Die KI bekommt nur Abschnitte, die der angemeldete Benutzer sehen darf; läuft die Antwort-KI außer Haus,
  zeigt die Oberfläche das an ([KI.md](KI.md))
- HTTPS kommt über `compose.https.yml` mit einem eigenen Zertifikat ([ZERTIFIKATE.md](ZERTIFIKATE.md)) oder über einen
  eigenen Reverse-Proxy; dann `COOKIE_SECURE=true` und `APP_BIND=127.0.0.1` setzen. Ohne eines von beiden läuft
  die Anwendung unverschlüsselt und gehört nur ins eigene Netz. Passkeys und
  Sicherheitsschlüssel gibt es nur über HTTPS und unter einem Namen ([ANMELDUNG.md](ANMELDUNG.md)).
- Uploads (Ablage, Seiten der Bereiche, Bilder von Nachrichten, Logos) werden vor dem Speichern auf Schadsoftware
  geprüft; Inhalte aus Word-Dateien, die eine Seite anzeigt, gehen durch einen Filter ohne Skripte
- Es bleibt immer mindestens ein aktiver Administrator; die Datenbank sichert das zusätzlich selbst ab
- Wer was geändert hat, steht unter Verwaltung › Protokoll ([BERECHTIGUNGEN.md](BERECHTIGUNGEN.md))
