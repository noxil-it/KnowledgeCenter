# Installation in drei Aufbauten

Das KnowledgeCenter besteht aus der Anwendung (App, Datenbank, Indexer, Virenprüfung) und bis zu drei
KI-Diensten: Embedding (Bedeutungssuche), Reranker und Antwort-KI. Diese Anleitung führt Schritt für Schritt durch
die drei üblichen Verteilungen auf einen oder zwei Server.

| Aufbau | Server der Anwendung | KI-Server | Compose-Dateien |
|---|---|---|---|
| [1. Alles auf einem Server](#aufbau-1-alles-auf-einem-server) | Anwendung, Embedding, Reranker, Antwort-KI | – | `compose.yml` + `compose.ki.yml` |
| [2. Antwort-KI auf einem eigenen Server](#aufbau-2-antwort-ki-auf-einem-eigenen-server) | Anwendung, Embedding, Reranker | Antwort-KI | `compose.yml` + `compose.ki.yml`; auf dem KI-Server `compose.llm.yml` |
| [3. Alle KI-Dienste auf einem eigenen Server](#aufbau-3-alle-ki-dienste-auf-einem-eigenen-server) | Anwendung | Embedding, Reranker, Antwort-KI | `compose.yml`; auf dem KI-Server `compose.ki-server.yml` |

Welcher Aufbau passt:

- **Aufbau 1** ist am einfachsten: ein Server, kein Schlüssel, nichts geht über das Netz. Er braucht einen Server,
  der Anwendung und Antwort-KI zusammen trägt.
- **Aufbau 2** nimmt den größten Verbraucher vom Server der Anwendung: die Antwort-KI. Zum KI-Server gehen je Frage
  nur die Frage und die ausgewählten Textabschnitte (Vorgabe: drei).
- **Aufbau 3** hält den Server der Anwendung klein. Dafür läuft der Text aller indexierten Dokumente einmal über
  das Netz zum KI-Server, denn das Embedding rechnet für jeden Abschnitt einen Vektor.

In allen Aufbauten bleiben Dokumente, Index und Rechteprüfung auf dem Server der Anwendung. Die KI-Dienste
speichern nichts: Sie bekommen Text, rechnen und antworten.

Wer die Antwort-KI nicht will, lässt sie in jedem Aufbau weg; die Stellen sind markiert. Die Suche liefert dann die
Trefferliste ohne ausformulierte Antwort. Was die einzelnen Dienste tun und wie sie sich einstellen lassen, steht in
[KI.md](KI.md); Betrieb, Sicherung und Updates in [PRODUKTION.md](PRODUKTION.md).

## Vor dem Anfang

Auf jedem beteiligten Server:

- Linux auf x86-64 mit Docker Engine und Docker Compose v2 (`docker compose version`). Die Images gibt es nur für
  x86-64; eine Grafikkarte wird nicht benutzt.
- `git` und `python3` (das Skript zum Laden der Modelle braucht nur die Standardbibliothek).
- Verbindung nach außen zu `github.com` (Repository), zu `ghcr.io` (Images) und einmalig zu `huggingface.co`
  (Modelle).
- Der Reranker braucht einen Prozessor mit AVX2: `grep -c avx2 /proc/cpuinfo` muss größer als 0 sein.
- Läuft Docker in einem Linux-Container (LXC, etwa unter Proxmox), muss dort die Verschachtelung („nesting“)
  eingeschaltet sein.

Die Images von App und Indexer sind öffentlich; eine Anmeldung an der Registry ist nicht nötig.

Nur auf dem Server der Anwendung:

- für die Anmeldung mit Microsoft 365 und für den Zugriff von außerhalb des eigenen Netzes HTTPS: mit einem
  eigenen Zertifikat oder einem eigenen Reverse-Proxy ([ZERTIFIKATE.md](ZERTIFIKATE.md)).

Antwort-KI: zwei Modelle stehen zur Wahl. Die Entscheidung bestimmt den Arbeitsspeicher.

| Modell | Datei | Arbeitsspeicher des Dienstes | Angaben in `.env` |
|---|---|---|---|
| klein (Qwen3-4B) | 2,5 GB | 6 GB | `LLM_MODEL_FILE=Qwen3-4B-Q4_K_M.gguf`, `LLM_MEM_LIMIT=6g` |
| groß (Qwen3.6-35B) | 20,5 GB | rund 21 GB | `LLM_MODEL_FILE=Qwen3.6-35B-A3B-Q4_K_M.gguf`, `LLM_MEM_LIMIT=24g` |

Das große Modell antwortet deutlich besser. In den Schritten unten steht das kleine; für das große `llm-4b` durch
`llm-35b` ersetzen und die beiden Angaben aus der Tabelle nehmen. Wer bisher Qwen3-30B als großes Modell nutzt:
Umstieg siehe [KI.md](KI.md), „Großes Modell wechseln“.

Zur Schreibweise: `<KI-Server>` und `<App-Server>` stehen für die Adressen der beiden Server im eigenen Netz.
`.env.example` enthält fast alle Zeilen schon, zum Teil leer oder auskommentiert: die vorhandene Zeile ändern,
nicht eine zweite anhängen.

## Teil A: Die Anwendung (in jedem Aufbau gleich)

Diese Schritte laufen auf dem Server der Anwendung. Danach läuft das KnowledgeCenter ohne KI: Anmeldung, Ablage,
Volltextsuche, Indexer. Die Aufbauten 1 bis 3 setzen darauf auf.

**A1. Repository holen**

```bash
git clone https://github.com/noxil-it/KnowledgeCenter.git knowledgecenter
cd knowledgecenter
```

**A2. Einstellungen anlegen.** Die zweite Zeile trägt zufällige Werte für das Kennwort der Datenbank und den
Schlüssel der Verwaltung ein:

```bash
cp .env.example .env && chmod 600 .env
sed -i "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -hex 24)|; s|^SETTINGS_KEY=.*|SETTINGS_KEY=$(openssl rand -hex 32)|" .env
```

Danach in `.env` von Hand `ADMIN_PASSWORD` setzen: das Startkennwort des ersten Administrators, mindestens zehn
Zeichen (mit `$`, `#` oder Leerzeichen in einfachen Anführungszeichen: `ADMIN_PASSWORD='…'`). `SETTINGS_KEY` nicht
verlieren und nicht ändern: Mit ihm sind die Kennwörter verschlüsselt, die später in der Verwaltung gespeichert
werden.

**A3. Ordner anlegen.** `data/uploads` muss dem Benutzer gehören, unter dem die Container laufen (`PUID`/`PGID` in
`.env`, Vorgabe 1000):

```bash
mkdir -p data/uploads data/shares
sudo chown -R 1000:1000 data/uploads
```

**A4. Images laden und starten**

```bash
docker compose pull
docker compose up -d
```

Erreicht der Server die Registry `ghcr.io` nicht, stattdessen auf dem Server bauen (dauert beim ersten Mal
deutlich länger, das Image des Indexers ist rund 4 GB groß): `docker compose up -d --build`.

**A5. Prüfen**

```bash
docker compose ps
curl http://localhost:8000/api/health
```

Die Antwort nennt `"status": "ok"`; die Version steht nach der Anmeldung unten in der Seitenleiste (auf dem Server:
`docker compose exec app cat VERSION`). Der Dienst `clamav` (Virenprüfung) lädt nach dem ersten Start
einige Minuten seine Signaturen; so lange werden Uploads abgelehnt.

**A6. Lizenz eintragen und anmelden.** Im Browser `http://<App-Server>:8000/` öffnen. Die Anwendung zeigt zuerst die
Seite „Lizenz“: den Lizenzschlüssel einfügen und „Aktivieren“ wählen ([PRODUKTION.md](PRODUKTION.md#lizenz)). Danach
mit `admin` und dem Startkennwort anmelden. Beim ersten Anmelden muss das Kennwort geändert werden.

## Aufbau 1: Alles auf einem Server

Anwendung und alle drei KI-Dienste laufen auf demselben Server. Die KI-Dienste hängen an einem Docker-Netz ohne
Verbindung nach außen; von außen erreichbar ist nur der Port der Anwendung.

| | Kerne | Arbeitsspeicher | Platte (ohne Dokumente) |
|---|---|---|---|
| ohne Antwort-KI | 8 | 16 GB | 30 GB |
| mit kleiner Antwort-KI | 8 | 24 GB | 35 GB |
| mit großer Antwort-KI | 8 schnelle, dazu 4 oder mehr für Embedding und Indexer | 32 GB | 50 GB |

**1.1 Teil A ausführen** (A1 bis A6).

**1.2 Modelle laden.** Im Ordner `knowledgecenter`; jede Datei wird gegen ihre Prüfsumme geprüft, ein abgebrochener
Download setzt beim nächsten Aufruf fort:

```bash
MODELS_DIR=./models python3 scripts/fetch_models.py           # Embedding und Reranker, 0,7 GB
MODELS_DIR=./models python3 scripts/fetch_models.py llm-4b    # Antwort-KI (weglassen, wenn nicht gewünscht)
```

**1.3 `.env` anpassen.** Diese Zeilen müssen danach so in `.env` stehen:

```
COMPOSE_FILE=compose.yml:compose.ki.yml
COMPOSE_PROFILES=antwort-ki
MODELS_DIR=./models
EMBED_BASE_URL=http://embed:80
RERANK_BASE_URL=http://rerank:80
LLM_BASE_URL=http://llm:8080
LLM_MODEL_FILE=Qwen3-4B-Q4_K_M.gguf
LLM_MEM_LIMIT=6g
LLM_THREADS=4
LLM_EXTRA_BODY='{"chat_template_kwargs": {"enable_thinking": false}}'
```

- `LLM_THREADS`: höchstens die Zahl der schnellen Kerne.
- `LLM_EXTRA_BODY` schaltet bei Qwen3 das laute Nachdenken ab; ohne die Zeile dauern Antworten deutlich länger.
- Ohne Antwort-KI: `COMPOSE_PROFILES` und `LLM_BASE_URL` leer lassen; die `LLM_…`-Zeilen sind dann ohne Wirkung.

Nachsehen, was gilt (jede Angabe darf nur einmal vorkommen):

```bash
grep -E '^(COMPOSE_FILE|COMPOSE_PROFILES|MODELS_DIR|EMBED_BASE_URL|RERANK_BASE_URL|LLM_BASE_URL)=' .env
```

**1.4 Starten**

```bash
docker compose up -d
docker compose ps
```

Es laufen jetzt zusätzlich `embed`, `rerank` und `llm`. Die Antwort-KI braucht beim ersten Start einige Minuten zum
Laden des Modells und steht so lange auf „starting“.

**1.5 Prüfen.** In der Oberfläche unter Verwaltung › Anbindungen › KI auf „Verbindung testen“: Bedeutungssuche,
Reranker und Antwort-KI müssen „antwortet“ melden. Die Übersicht der Verwaltung zeigt die drei Dienste als
erreichbar und darunter, wie viele Abschnitte schon einen Vektor haben („Vektoren: … von …“).

**1.6 Abwarten.** Der Indexer rechnet für alle vorhandenen Abschnitte Vektoren, rund fünf Abschnitte je Sekunde auf
acht Kernen. Bis dahin findet die Bedeutungssuche nur, was schon einen Vektor hat; die Volltextsuche findet alles.

Feinheiten (Kerne fest zuteilen, anderes Embedding-Modell): [KI.md](KI.md), „Lokale KI auf demselben Rechner“.

## Aufbau 2: Antwort-KI auf einem eigenen Server

Die Anwendung läuft mit Embedding und Reranker auf dem einen Server, die Antwort-KI auf einem zweiten im selben
Netz.

| | Kerne | Arbeitsspeicher | Platte |
|---|---|---|---|
| Server der Anwendung | 8 | 16 GB | 30 GB, dazu die Dokumente |
| KI-Server, kleines Modell | 4 | 8 GB | 10 GB |
| KI-Server, großes Modell | 8 schnelle | 24 GB | 25 GB |

Netz: Der Server der Anwendung muss den KI-Server auf Port 8080 erreichen. Umgekehrt ist keine Verbindung nötig.
Über diese Verbindung gehen je Frage die Frage und die ausgewählten Textabschnitte, unverschlüsselt und nur durch
einen Schlüssel geschützt: Beide Server gehören ins eigene Netz.

### Auf dem KI-Server

**2.1 Repository holen und Modell laden**

```bash
git clone https://github.com/noxil-it/KnowledgeCenter.git knowledgecenter
cd knowledgecenter
MODELS_DIR=./models python3 scripts/fetch_models.py llm-4b
```

**2.2 `.env` anlegen.** Der Befehl erzeugt den Schlüssel gleich mit:

```bash
cat > .env <<EOF
COMPOSE_FILE=compose.llm.yml
MODELS_DIR=./models
LLM_API_KEY=$(openssl rand -hex 32)
LLM_MODEL_FILE=Qwen3-4B-Q4_K_M.gguf
LLM_MEM_LIMIT=6g
LLM_THREADS=4
LLM_PARALLEL=2
EOF
chmod 600 .env
```

- `COMPOSE_FILE` sorgt dafür, dass `docker compose` auf diesem Server ohne weitere Angabe die richtige Datei nimmt.
- `LLM_PARALLEL`: so viele Antworten rechnet der Server gleichzeitig.
- Adresse und Port lassen sich mit `LLM_BIND` und `LLM_PORT` ändern (Vorgabe: alle Adressen, Port 8080).

**2.3 Starten**

```bash
docker compose up -d
docker compose ps
curl -s http://localhost:8080/health
```

Ohne `LLM_API_KEY` startet der Dienst nicht. `/health` antwortet mit `{"status":"ok"}`, sobald das Modell geladen
ist (einige Minuten).

**2.4 Port absichern.** Port 8080 darf nur der Server der Anwendung erreichen, siehe
[Ports des KI-Servers absichern](#ports-des-ki-servers-absichern).

**2.5 Schlüssel notieren** für den Server der Anwendung: `grep ^LLM_API_KEY= .env`

### Auf dem Server der Anwendung

**2.6 Teil A ausführen** (A1 bis A6).

**2.7 Embedding und Reranker laden**

```bash
MODELS_DIR=./models python3 scripts/fetch_models.py
```

**2.8 `.env` anpassen.** Diese Zeilen müssen danach so in `.env` stehen:

```
COMPOSE_FILE=compose.yml:compose.ki.yml
COMPOSE_PROFILES=
MODELS_DIR=./models
EMBED_BASE_URL=http://embed:80
RERANK_BASE_URL=http://rerank:80
LLM_BASE_URL=http://<KI-Server>:8080
LLM_API_KEY=<derselbe Wert wie auf dem KI-Server>
LLM_PARALLEL=2
LLM_EXTRA_BODY='{"chat_template_kwargs": {"enable_thinking": false}}'
```

- `COMPOSE_PROFILES` bleibt leer, damit hier keine zweite Antwort-KI startet.
- `LLM_PARALLEL` trägt auf beiden Servern denselben Wert: So viele Antworten schickt die Anwendung höchstens
  zugleich, weitere Benutzer sehen ihre Position in der Warteschlange.
- Steht der KI-Server nicht im eigenen Haus, zusätzlich `LLM_EXTERNAL=true`: Die Oberfläche zeigt das dann an.

**2.9 Starten und prüfen**

```bash
docker compose up -d
curl -s http://<KI-Server>:8080/health
```

Danach in der Oberfläche unter Verwaltung › Anbindungen › KI auf „Verbindung testen“: Alle drei Dienste müssen
„antwortet“ melden. „Schlüssel abgelehnt“ heißt, dass `LLM_API_KEY` auf beiden Servern nicht gleich ist.

**2.10 Abwarten**, bis der Indexer die Vektoren gerechnet hat (wie 1.6).

Liegt zwischen den Servern ein fremdes Netz, gehört ein Reverse-Proxy mit TLS vor den KI-Server oder ein VPN
dazwischen. Stammt dessen Zertifikat von der eigenen Zertifizierungsstelle, vertraut ihm die Anwendung über den
Ordner `data/ca` ([ZERTIFIKATE.md](ZERTIFIKATE.md)). Ein anderer Dienst mit OpenAI-kompatibler Schnittstelle statt `compose.llm.yml` geht genauso
([KI.md](KI.md), „Antwort-KI auf einem eigenen Server“).

## Aufbau 3: Alle KI-Dienste auf einem eigenen Server

Auf dem Server der Anwendung laufen nur App, Datenbank, Indexer und Virenprüfung. Embedding, Reranker und
Antwort-KI laufen auf dem KI-Server und sind dort über drei Ports erreichbar, jeder mit eigenem Schlüssel.

| | Kerne | Arbeitsspeicher | Platte |
|---|---|---|---|
| Server der Anwendung | 2, besser 4 | 6 GB, besser 8 GB | 20 GB, dazu die Dokumente |
| KI-Server ohne Antwort-KI | 8 | 8 GB | 10 GB |
| KI-Server mit kleiner Antwort-KI | 8 | 16 GB | 15 GB |
| KI-Server mit großer Antwort-KI | 8 schnelle, dazu 4 oder mehr für das Embedding | 32 GB | 30 GB |

Die Werte für den KI-Server sind Richtwerte, abgeleitet aus den Grenzen der Dienste (Embedding 4 GB, Reranker 3 GB,
Antwort-KI 6 oder 22 GB).

Netz: Der Server der Anwendung muss den KI-Server auf den Ports 8080 (Antwort-KI), 8081 (Embedding) und 8082
(Reranker) erreichen. Umgekehrt ist keine Verbindung nötig.

Was über diese Verbindung geht, unverschlüsselt und nur durch die Schlüssel geschützt:

- zum Embedding: beim Indexieren der Text **aller** Abschnitte aller Dokumente, dazu jede Suchanfrage
- zum Reranker: je Suche die Frage und die rund 30 bis 50 besten Abschnitte
- zur Antwort-KI: je Frage die Frage und die ausgewählten Abschnitte (Vorgabe: drei)

Beide Server gehören deshalb ins eigene Netz, am besten in dasselbe Segment. Gespeichert wird auf dem KI-Server
nichts.

### Auf dem KI-Server

**3.1 Repository holen und Modelle laden**

```bash
git clone https://github.com/noxil-it/KnowledgeCenter.git knowledgecenter
cd knowledgecenter
MODELS_DIR=./models python3 scripts/fetch_models.py           # Embedding und Reranker, 0,7 GB
MODELS_DIR=./models python3 scripts/fetch_models.py llm-4b    # Antwort-KI (weglassen, wenn nicht gewünscht)
```

**3.2 `.env` anlegen.** Der Befehl erzeugt die drei Schlüssel gleich mit:

```bash
cat > .env <<EOF
COMPOSE_FILE=compose.ki-server.yml
COMPOSE_PROFILES=antwort-ki
MODELS_DIR=./models
EMBED_API_KEY=$(openssl rand -hex 32)
RERANK_API_KEY=$(openssl rand -hex 32)
LLM_API_KEY=$(openssl rand -hex 32)
LLM_MODEL_FILE=Qwen3-4B-Q4_K_M.gguf
LLM_MEM_LIMIT=6g
LLM_THREADS=4
LLM_PARALLEL=2
EOF
chmod 600 .env
```

- Alle drei Schlüssel sind Pflicht; ohne sie starten die Dienste nicht.
- Ohne Antwort-KI: die Zeile `COMPOSE_PROFILES=antwort-ki` löschen. `LLM_API_KEY` bleibt stehen, die übrigen
  `LLM_…`-Zeilen sind dann ohne Wirkung.
- Adresse und Ports lassen sich mit `KI_BIND`, `EMBED_PORT`, `RERANK_PORT` und `LLM_PORT` ändern (Vorgabe: alle
  Adressen, Ports 8081, 8082, 8080).
- Kerne lassen sich fest zuteilen: `EMBED_CPUSET`, `RERANK_CPUSET` (z. B. `8-15`) und für die Antwort-KI
  `LLM_EXTRA_ARGS` ([KI.md](KI.md)).

**3.3 Starten**

```bash
docker compose up -d
docker compose ps
```

Es laufen `embed`, `rerank` und, mit dem Profil, `llm`. Startet `embed` oder `rerank` immer wieder neu, fehlt meist
das Modell: `docker compose logs embed` zeigt dann „Modell fehlt“ (Schritt 3.1 wiederholen, `MODELS_DIR` prüfen).

**3.4 Prüfen, noch auf dem KI-Server.** `/health` antwortet ohne Schlüssel, alles andere nur mit:

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8081/health     # 200
curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8082/health     # 200
curl -s http://localhost:8080/health                                      # {"status":"ok"}, sobald geladen

KEY=$(grep ^EMBED_API_KEY= .env | cut -d= -f2)
curl -s -o /dev/null -w '%{http_code}\n' -H 'Content-Type: application/json' \
     -d '{"inputs":["Test"]}' http://localhost:8081/embed                 # 401: ohne Schlüssel abgelehnt
curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
     -d '{"inputs":["Test"]}' http://localhost:8081/embed                 # 200
```

**3.5 Ports absichern.** Die Ports 8080 bis 8082 darf nur der Server der Anwendung erreichen, siehe
[Ports des KI-Servers absichern](#ports-des-ki-servers-absichern).

**3.6 Schlüssel notieren** für den Server der Anwendung: `grep API_KEY= .env`

### Auf dem Server der Anwendung

**3.7 Teil A ausführen** (A1 bis A6). Modelle werden hier nicht geladen.

**3.8 `.env` anpassen.** Diese Zeilen müssen danach so in `.env` stehen:

```
EMBED_BASE_URL=http://<KI-Server>:8081
EMBED_API_KEY=<EMBED_API_KEY vom KI-Server>
EMBED_BATCH_SIZE=1
RERANK_BASE_URL=http://<KI-Server>:8082
RERANK_API_KEY=<RERANK_API_KEY vom KI-Server>
LLM_BASE_URL=http://<KI-Server>:8080
LLM_API_KEY=<LLM_API_KEY vom KI-Server>
LLM_PARALLEL=2
LLM_EXTRA_BODY='{"chat_template_kwargs": {"enable_thinking": false}}'
KI_NETWORK_INTERNAL=false
```

- `COMPOSE_FILE` und `COMPOSE_PROFILES` bleiben auskommentiert (es gilt `compose.yml`): Auf diesem Server startet
  kein KI-Dienst.
- `KI_NETWORK_INTERNAL=false` lässt App und Indexer über das KI-Netz hinaus zum KI-Server.
- `EMBED_API=tei` und `EMBED_MODEL=bge-m3-int8` bleiben, wie sie sind. `EMBED_MODEL` muss auf beiden Servern gleich
  sein, wenn es geändert wird: Auf dem KI-Server wählt es das Modell, hier ist es die Kennung des Bestands.
- Ohne Antwort-KI: `LLM_BASE_URL` leer lassen.
- Adressen und Schlüssel lassen sich stattdessen in der Oberfläche unter Verwaltung › Anbindungen › KI eintragen;
  sie liegen dann verschlüsselt in der Datenbank und gelten statt der Werte in `.env`. `KI_NETWORK_INTERNAL` gehört
  immer in `.env`.

**3.9 Starten**

```bash
docker compose up -d
```

**3.10 Prüfen**

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://<KI-Server>:8081/health   # 200
curl -s -o /dev/null -w '%{http_code}\n' http://<KI-Server>:8082/health   # 200
curl -s http://<KI-Server>:8080/health
```

Danach in der Oberfläche unter Verwaltung › Anbindungen › KI auf „Verbindung testen“: Alle eingetragenen Dienste
müssen „antwortet“ melden.

| Meldung | Ursache |
|---|---|
| nicht erreichbar (Schlüssel abgelehnt) | der Schlüssel dieses Dienstes ist auf beiden Servern nicht gleich |
| nicht erreichbar (ConnectError, ConnectTimeout) | Adresse oder Port falsch, Dienst läuft nicht, oder die Firewall lässt den Server der Anwendung nicht durch |
| Vektor mit … Werten (erwartet: 1024) | auf dem KI-Server läuft ein anderes Embedding-Modell |

**3.11 Abwarten**, bis der Indexer die Vektoren gerechnet hat (wie 1.6). Die Übersicht der Verwaltung zeigt den
Stand.

## Ports des KI-Servers absichern

Gilt für Aufbau 2 und 3. Die KI-Dienste nehmen Anfragen nur mit Schlüssel an, die Verbindung ist aber
unverschlüsselt. Deshalb sollen die Ports nur für den Server der Anwendung offen sein.

Wichtig: Regeln von `ufw` und `firewalld` gelten für veröffentlichte Docker-Ports nicht. Docker leitet diese
Verbindungen um, bevor die üblichen Regeln greifen. Zwei Wege, die funktionieren:

**Im Netz davor:** eine Regel auf dem Router, der Firewall oder dem Hypervisor, die zu den Ports des KI-Servers nur
den Server der Anwendung durchlässt.

**Auf dem KI-Server selbst:** eine Regel in der Kette `DOCKER-USER`, die Docker dafür vorsieht. Sie verwirft alle
Verbindungen zu den Ports, die nicht vom Server der Anwendung kommen:

```bash
# Aufbau 3 (Ports 8080 bis 8082); für Aufbau 2 statt 8080:8082 nur 8080
sudo iptables -I DOCKER-USER -p tcp -m conntrack --ctorigdstport 8080:8082 --ctdir ORIGINAL ! -s <App-Server> -j DROP
```

Prüfen: Vom Server der Anwendung antwortet `curl http://<KI-Server>:8080/health` weiter, von jedem anderen Rechner
läuft derselbe Aufruf ins Leere. Die Regel gilt nur bis zum nächsten Neustart des Servers. Dauerhaft macht sie das
Werkzeug der Distribution für iptables-Regeln (unter Debian und Ubuntu etwa das Paket `iptables-persistent`); nach
einem Neustart nachsehen, ob sie wieder da ist: `sudo iptables -S DOCKER-USER`.

Soll der KI-Server nur auf einer bestimmten Netzwerkkarte lauschen, deren Adresse als `KI_BIND` (Aufbau 3) bzw.
`LLM_BIND` (Aufbau 2) eintragen.

## Danach

- **Aktualisieren**, auf jedem Server im Ordner `knowledgecenter`:

  ```bash
  git pull
  docker compose pull
  docker compose up -d
  ```

  Zuerst der KI-Server, dann der Server der Anwendung. Hinweise zu einzelnen Versionen stehen in
  [PRODUKTION.md](PRODUKTION.md), „Aktualisieren“; nennt ein Hinweis neue Modelle, auf dem Server mit den Modellen
  vorher `scripts/fetch_models.py` ausführen.
- **HTTPS und eigene Zertifizierungsstelle**: [ZERTIFIKATE.md](ZERTIFIKATE.md).
- **Einrichten**: Benutzer, Freigaben, Anmeldung über das Verzeichnis und alles Weitere in der Oberfläche unter
  Verwaltung ([README.md](../README.md), „Nach der Installation“).
- **Sichern**: Gesichert wird nur der Server der Anwendung ([PRODUKTION.md](PRODUKTION.md), „Sichern und
  Wiederherstellen“). Der KI-Server enthält nichts, was sich nicht mit dieser Anleitung neu aufsetzen lässt; nur
  seine `.env` mit den Schlüsseln aufheben.
