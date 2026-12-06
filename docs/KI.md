# KI-Anbindung

Das KnowledgeCenter läuft ohne KI. Drei Dienste lassen sich einzeln zuschalten; jeder verbessert die Suche
um eine Stufe. Der Index und die Rechteprüfung bleiben immer in der Anwendung: Ein KI-Dienst bekommt nur,
was die Suche für den angemeldeten Benutzer freigibt.

| verbunden | Suche |
|---|---|
| nichts | Volltext über Inhalt und Dateiname |
| Embedding | zusätzlich Bedeutungssuche: findet auch sinngleiche Formulierungen |
| Embedding und Reranker | zusätzlich Reihenfolge nach Passung zur Frage; weitere Abschnitte der besten Dokumente werden nachgezogen |
| dazu Antwort-KI | zusätzlich eine Antwort in ganzen Sätzen, jede Aussage mit Quellennummer |

Welche Dienste verbunden und erreichbar sind, zeigt die Übersicht der Verwaltung; eingetragen und getestet
werden sie unter Verwaltung › Anbindungen › KI (oder in `.env`). Fällt ein Dienst aus, läuft die
Suche ohne ihn weiter und sagt das unter der Trefferliste.

## Wo die Dienste laufen können

| Aufbau | Embedding und Reranker | Antwort-KI | Abschnitt |
|---|---|---|---|
| alles auf einem Rechner | `compose.ki.yml` | `compose.ki.yml` mit Profil `antwort-ki` | Lokale KI auf demselben Rechner |
| Antwort-KI auf einem eigenen Server | `compose.ki.yml` | `compose.llm.yml` auf dem KI-Server | Antwort-KI auf einem eigenen Server |
| alle KI-Dienste auf einem eigenen Server | `compose.ki-server.yml` auf dem KI-Server | `compose.ki-server.yml` mit Profil `antwort-ki` | Alle KI-Dienste auf einem eigenen Server |
| Antwort-KI von einem Anbieter | `compose.ki.yml` oder keine | Adresse des Anbieters | Externe Antwort-KI |

Die ersten drei Aufbauten beschreibt [INSTALLATION.md](INSTALLATION.md) Schritt für Schritt vom leeren Server an,
mit Ausstattung, Netz und Absicherung der Ports. Hier steht, was die Dienste tun und wie sie sich einstellen lassen.

## Lokale KI auf demselben Rechner

`compose.ki.yml` bringt drei Dienste mit: zwei Mal Text Embeddings Inference (Embedding und Reranker) und
llama.cpp als Antwort-KI. Sie hängen an einem Netz ohne Verbindung nach außen. Embedding und Reranker starten
immer, die Antwort-KI nur mit dem Profil `antwort-ki`.

1. Modelle laden (einmalig, von huggingface.co; jede Datei wird gegen ihre Prüfsumme geprüft):

   ```bash
   MODELS_DIR=./models python3 scripts/fetch_models.py           # Embedding und Reranker
   MODELS_DIR=./models python3 scripts/fetch_models.py llm-4b    # Antwort-KI, klein
   ```

   `llm-35b` lädt stattdessen das große Modell: deutlich bessere Antworten, braucht aber rund 21 GB
   Arbeitsspeicher.

2. In `.env` eintragen:

   ```
   COMPOSE_FILE=compose.yml:compose.ki.yml
   COMPOSE_PROFILES=antwort-ki
   MODELS_DIR=./models
   EMBED_BASE_URL=http://embed:80
   RERANK_BASE_URL=http://rerank:80
   LLM_BASE_URL=http://llm:8080
   LLM_MODEL_FILE=Qwen3-4B-Q4_K_M.gguf
   LLM_EXTRA_BODY='{"chat_template_kwargs": {"enable_thinking": false}}'
   ```

   Ohne die Zeile `COMPOSE_PROFILES` und ohne `LLM_BASE_URL` laufen nur Bedeutungssuche und Reranker; die
   Suche liefert dann die Trefferliste ohne ausformulierte Antwort.

3. Starten: `docker compose up -d`. Die Antwort-KI braucht beim ersten Start einige Minuten zum Laden.

4. Der Indexer rechnet für alle vorhandenen Abschnitte Vektoren nach. Den Fortschritt zeigt die Übersicht der
   Verwaltung;
   bis dahin findet die Bedeutungssuche nur, was schon einen Vektor hat.

Arbeitsspeicher der Dienste: Embedding rund 3 GB, Reranker bis 3 GB, Antwort-KI 6 GB (kleines Modell) oder
21 GB (großes Modell). Ohne Grafikkarte rechnet alles auf der CPU.

Anhaltswerte von einem Mini-PC mit 20 Kernen und 32 GB Arbeitsspeicher, rund 39.000 Abschnitte im Index:
Die Trefferliste braucht 1,2 s (davon 1,0 s Reranking), das erste Wort der Antwort kommt mit dem großen
Modell nach etwa 13 s.

Mit `LLM_EXTRA_ARGS` lassen sich weitere Schalter an llama-server geben, etwa um die Rechen-Threads an die
schnellen Kerne eines Prozessors mit zwei Kernarten zu binden (`--cpu-range 0-7 --cpu-strict 1`). Mit
`EMBED_CPUSET` und `RERANK_CPUSET` lassen sich Embedding und Reranker auf getrennte Kerne legen, damit ein
langer Indexlauf die Suche nicht bremst. `EMBED_CPUS` begrenzt stattdessen die Zahl der Kerne, ohne sie
festzulegen; der Dienst rechnet dann mit ebenso vielen Threads. Mehr als etwa 6 machen ihn nicht schneller
([PRODUKTION.md](PRODUKTION.md), „Serverausstattung“).

Der Embedding-Dienst rechnet jeden Text einzeln (`EMBED_MAX_BATCH_TOKENS` = `EMBED_MAX_TOKENS` = 512): Treffen
mehrere Anfragen zugleich ein, fasst er sie sonst zu einem Stapel zusammen. Beim 8-Bit-Modell hängt der Vektor
dann von den anderen Texten im Stapel ab (gemessen: Ähnlichkeit zum einzeln gerechneten Vektor bis hinunter auf
0,97), und der Stapel braucht mehr Arbeitsspeicher. App und Indexer schicken ihre Texte ohnehin nacheinander.

### Großes Modell wechseln

Bis 0.84 war Qwen3-30B das große Modell, seit 0.85 ist es Qwen3.6-35B. In einer Messung mit 155 Fragen an einen
Bestand von 39.000 Abschnitten beantwortete es mit drei Quellen 139 richtig, Qwen3-30B 130; das erste Wort kam
nach 13 statt 14 Sekunden. Der Wechsel ändert nichts am Index. Auf dem Rechner, auf dem die Antwort-KI läuft:

```bash
MODELS_DIR=./models python3 scripts/fetch_models.py llm-35b
```

Dann in `.env` `LLM_MODEL_FILE=Qwen3.6-35B-A3B-Q4_K_M.gguf` und `LLM_MEM_LIMIT=24g` setzen und den Dienst neu
anlegen: `docker compose up -d` (eigener KI-Server: `docker compose -f compose.llm.yml up -d`). `LLM_EXTRA_BODY`
bleibt, wie es ist. Zurück geht es mit den alten beiden Werten; die Datei des alten Modells kann danach weg.

### Modell der Bedeutungssuche

Vorgabe ist bge-m3 als 8-Bit-Modell (`EMBED_MODEL=bge-m3-int8`, 0,6 GB). Gegen dasselbe Modell in voller
Genauigkeit gemessen (8 Kerne, 39.000 Abschnitte, 237 Fragen über die ganze Suche): Die Treffer sind gleich gut,
die Vektoren rund dreimal so schnell gerechnet (5,0 statt 1,6 Abschnitte je Sekunde), der Dienst braucht 2,6 GB
statt 3,2 GB Arbeitsspeicher. Die Reihenfolge einzelner Treffer kann sich unterscheiden.

Bei 8-Bit-Modellen hängt ein Vektor davon ab, mit welchen anderen Texten er zusammen gerechnet wird. Deshalb
schickt der Indexer jeden Abschnitt einzeln (`EMBED_BATCH_SIZE=1`, so lassen), und die App stellt gleichzeitige
Suchen nacheinander. Einzeln ist der Vektor wiederholbar; auf der CPU ist das zugleich der schnellste Weg.

Volle Genauigkeit: `python3 scripts/fetch_models.py embed-full` lädt das Modell (2,1 GB), `EMBED_MODEL=bge-m3`
schaltet es ein.

`EMBED_MODEL` ist bei der lokalen KI zugleich der Name des Ordners unter `MODELS_DIR/tei` (abweichend:
`EMBED_MODEL_DIR`). Modell wechseln: laden, `EMBED_MODEL` in `.env` ändern, `docker compose up -d`. Ist das Modell
auch unter Verwaltung › Anbindungen › KI eingetragen, dort denselben Namen setzen. Der Indexer verwirft dann alle
Vektoren und rechnet sie neu; bis dahin findet die Bedeutungssuche nur, was schon einen Vektor hat.

## Antwort-KI auf einem eigenen Server

Die Anwendung läuft mit Embedding und Reranker auf einem Server, die Antwort-KI auf einem zweiten im selben
Netz. Index, Rechteprüfung und Dokumente bleiben auf dem Server der Anwendung; zum KI-Server gehen je Frage
nur die Frage und die ausgewählten Textabschnitte (Standard: drei).

**Auf dem KI-Server** (Docker mit Compose v2, x86-64; Arbeitsspeicher wie oben für die Antwort-KI genannt):

1. Das Repo holen und das Modell laden:

   ```bash
   git clone https://github.com/noxil-it/KnowledgeCenter.git knowledgecenter && cd knowledgecenter
   MODELS_DIR=./models python3 scripts/fetch_models.py llm-4b      # oder llm-35b
   ```

2. Eine Datei `.env` anlegen (`chmod 600 .env`):

   ```
   LLM_API_KEY=<langer zufälliger Wert, z. B. aus: openssl rand -hex 32>
   MODELS_DIR=./models
   LLM_MODEL_FILE=Qwen3-4B-Q4_K_M.gguf
   LLM_MEM_LIMIT=6g              # großes Modell: 24g
   LLM_THREADS=4                 # höchstens die Zahl der schnellen Kerne
   LLM_PARALLEL=2
   #LLM_BIND=0.0.0.0             # Adresse und Port, unter denen der Dienst im Netz erreichbar ist
   #LLM_PORT=8080
   ```

3. Starten: `docker compose -f compose.llm.yml up -d`. Ohne `LLM_API_KEY` startet der Dienst nicht.

4. Den Port (Standard 8080) per Firewall nur für den Server der Anwendung öffnen.

**Auf dem Server der Anwendung** in `.env` (Adressen, Modell und Schlüssel lassen sich stattdessen auch in der
Verwaltung unter „Anbindungen › KI“ eintragen und testen; `COMPOSE_FILE` und `MODELS_DIR` gehören
immer in `.env`):

```
COMPOSE_FILE=compose.yml:compose.ki.yml
MODELS_DIR=./models
EMBED_BASE_URL=http://embed:80
RERANK_BASE_URL=http://rerank:80
LLM_BASE_URL=http://<KI-Server>:8080
LLM_API_KEY=<derselbe Wert wie auf dem KI-Server>
LLM_PARALLEL=2
LLM_EXTRA_BODY='{"chat_template_kwargs": {"enable_thinking": false}}'
```

`COMPOSE_PROFILES` bleibt leer, damit hier keine zweite Antwort-KI startet. Vorher Embedding und Reranker
laden (`scripts/fetch_models.py` ohne Zusatz), dann `docker compose up -d`. `LLM_PARALLEL` trägt auf beiden
Servern denselben Wert: So viele Antworten rechnet der KI-Server gleichzeitig, und so viele schickt die
Anwendung höchstens zugleich.

Prüfen vom Server der Anwendung aus; die Übersicht der Verwaltung zeigt die Antwort-KI dann als erreichbar,
„Verbindung testen“ unter KI-Anbindung ebenso:

```bash
curl -s http://<KI-Server>:8080/health
```

Die Verbindung zwischen den beiden Servern ist unverschlüsselt und nur durch den Schlüssel geschützt. Sie
gehört deshalb ins eigene Netz. Liegt ein fremdes Netz dazwischen, einen Reverse-Proxy mit TLS vor den
KI-Server stellen (einem Zertifikat der eigenen Zertifizierungsstelle vertraut die Anwendung über `data/ca`,
siehe [ZERTIFIKATE.md](ZERTIFIKATE.md)) oder ein VPN nutzen; `LLM_EXTERNAL=true` setzen, wenn der KI-Server nicht im eigenen Haus
steht.

Ein anderer Dienst mit OpenAI-kompatibler Schnittstelle auf dem KI-Server geht genauso; dann zusätzlich
`LLM_MODEL` setzen und `LLM_EXTRA_BODY` leer lassen, sofern er die Angabe nicht kennt.

## Alle KI-Dienste auf einem eigenen Server

`compose.ki-server.yml` startet auf einem KI-Server Embedding, Reranker und (mit dem Profil `antwort-ki`) die
Antwort-KI und veröffentlicht sie auf den Ports 8081, 8082 und 8080. Die Dienste sind dieselben wie in
`compose.ki.yml`; dazu kommt je Dienst ein Schlüssel (`EMBED_API_KEY`, `RERANK_API_KEY`, `LLM_API_KEY`), ohne den
er nicht startet und keine Anfrage annimmt. Auf dem Server der Anwendung stehen die drei Adressen und dieselben
Schlüssel in `.env` oder unter Verwaltung › Anbindungen › KI; dort läuft dann kein KI-Dienst. Schritte, Ausstattung
und Absicherung: [INSTALLATION.md](INSTALLATION.md), Aufbau 3.

Zu beachten: Über die Verbindung zum Embedding läuft beim Indexieren der Text aller Dokumente, unverschlüsselt.
Beide Server gehören ins eigene Netz, die Ports per Firewall auf den Server der Anwendung beschränkt.
`EMBED_MODEL` muss auf beiden Servern gleich sein.

## Externe Antwort-KI

Jeder Anbieter mit OpenAI-kompatibler Schnittstelle (`/v1/chat/completions`) lässt sich eintragen:

```
LLM_BASE_URL=https://api.anbieter.example
LLM_MODEL=modellname
LLM_API_KEY=...
LLM_EXTERNAL=true
LLM_PROVIDER_NAME=Name des Anbieters
```

**Dann verlassen bei jeder Frage die Frage selbst und die ausgewählten Textabschnitte (Standard: drei) das
Haus.** Die Oberfläche zeigt neben jeder Antwort „extern erzeugt“ an, die Verwaltung markiert den Dienst.
Ob das für die eigenen Dokumente zulässig ist, entscheidet der Betreiber; die Sichtbarkeit je Quelle und
die Auswahl der Quellen in der Suche begrenzen, was hinausgehen kann.

Embedding und Reranker können dabei lokal bleiben oder fehlen.

## Externes Embedding

Möglich mit `EMBED_API=openai` für Dienste mit der Schnittstelle `/v1/embeddings`. Das Modell muss Vektoren
mit 1024 Werten liefern.

```
EMBED_BASE_URL=https://api.anbieter.example
EMBED_API=openai
EMBED_MODEL=modellname
EMBED_API_KEY=...
KI_NETWORK_INTERNAL=false
```

**Dann verlässt der gesamte Text aller indexierten Dokumente das Haus**, denn jeder Abschnitt wird zum
Rechnen seines Vektors an den Dienst geschickt, dazu jede Suchanfrage. `KI_NETWORK_INTERNAL=false` gibt dem
Indexer die dafür nötige Verbindung nach außen.

Wird `EMBED_MODEL` geändert, verwirft der Indexer alle vorhandenen Vektoren und rechnet sie neu: Vektoren
verschiedener Modelle sind nicht vergleichbar. Ein externer Dienst darf mehrere Abschnitte je Anfrage bekommen
(`EMBED_BATCH_SIZE=8`). Läuft `compose.ki.yml` für den Reranker weiter, sucht der lokale Embedding-Dienst sein
Modell unter dem Namen aus `EMBED_MODEL`; `EMBED_MODEL_DIR=bge-m3-int8` lässt ihn wie bisher starten.

Der Reranker spricht nur die Schnittstelle von Text Embeddings Inference.

Bedeutungssuche und Reranker bekommen je Abschnitt denselben Text: den Ordner mit Dateinamen, die Überschriften
und den Text des Abschnitts. Sprechende Ordner- und Dateinamen (Kunde, Objekt, Jahr, Art des Dokuments) verbessern
deshalb Vorauswahl und Reihenfolge der Treffer: Oft steht nur dort, zu welchem Vorgang ein Dokument gehört.

Weil der Ort im Vektor steht, rechnet der Indexer den Vektor neu, wenn eine Datei verschoben oder umbenannt wird
(auch der Ordner in der Ablage). Gelesen wird die Datei dafür nicht noch einmal, und der alte Vektor gilt, bis der
neue da ist. Die Übersicht der Verwaltung zeigt, wie viele Vektoren noch neu gerechnet werden.

Nach dem Update auf 0.84.0 rechnet der Indexer einmalig alle vorhandenen Vektoren neu (vorher stand der Ordner
nicht darin). Die Suche läuft währenddessen mit den alten Vektoren weiter. Dauer: Zahl der Abschnitte geteilt durch
die Geschwindigkeit des Embedding-Dienstes, auf der CPU rund 5 Abschnitte je Sekunde, also etwa 3,5 Minuten je
1.000 Abschnitte; neue und geänderte Dokumente kommen zuerst.

## Einstellungen der Suche mit KI

| Einstellung | Wirkung |
|---|---|
| `SEARCH_VECTOR_INDEX_FROM` | Bis zu so vielen Abschnitten im Index (Vorgabe 100 000) wird die Frage mit jedem Abschnitt verglichen. Darüber sucht ein Index vor, und nur für diese Vorauswahl wird genau gerechnet: siehe „Große Bestände“. `0`: immer mit jedem vergleichen. |
| `SEARCH_VECTOR_CANDIDATES` | so viele Abschnitte holt der Index als Vorauswahl (Vorgabe 800). Mehr ist genauer und langsamer. |
| `RERANK_CANDIDATES` | so viele Abschnitte bewertet der Reranker (Standard 30) |
| `SEARCH_FOLLOWUP_DOCS`, `_PER_DOC`, `_MAX` | Nachziehen: aus den besten Dokumenten weitere Abschnitte bewerten. Hilft, wenn die Suche ein Dokument über den Abschnitt mit dem Kundennamen findet, die Antwort aber im Abschnitt daneben steht. `0` schaltet es ab. |
| `TOP_K` | höchstens so viele Abschnitte bekommt die Antwort-KI als Quellen (Standard 3). Mehr Quellen bringen den richtigen Abschnitt öfter mit, verlängern aber die Wartezeit bis zum ersten Wort und können das Modell ablenken. Gemessen mit 155 Fragen: Qwen3-30B gewann mit fünf Quellen nichts (130 richtige Antworten wie mit drei, es nahm häufiger eine Angabe aus einem ähnlichen, aber falschen Abschnitt). Qwen3.6-35B kam mit fünf Quellen auf 146 statt 139, das erste Wort kam dann aber nach 22 statt 13 Sekunden. Vor dem Erhöhen mit eigenen Fragen prüfen. |
| `CONTEXT_MIN_SHARE` | Abschnitte, die der Reranker unter diesem Anteil am Score des besten bewertet, kommen nicht in die Quellen (Standard 0,25; `0` schaltet es ab). So bleiben es weniger als `TOP_K` Quellen, wenn nur wenige passen. |
| `CONTEXT_MAX_CHARS` | Text aller Quellen zusammen, in Zeichen (Standard 9000; `0` = ohne Grenze). Der beste Abschnitt kommt immer mit und wird nötigenfalls gekürzt; ein weiterer, der nicht mehr hineinpasst, bleibt weg. Der Wert muss zum Kontext der Antwort-KI passen: 9000 Zeichen sind rund 3000 Token und passen zu `LLM_CTX_SIZE=8192` bei zwei gleichzeitigen Antworten. |
| `MIN_RERANK_SCORE` | bewertet der Reranker den besten Abschnitt darunter, gibt es keine KI-Antwort, sondern den Hinweis, dass nichts gefunden wurde |
| `LLM_PARALLEL` | so viele Antworten entstehen gleichzeitig; weitere Benutzer sehen ihre Position in der Warteschlange |

## Große Bestände

Die Bedeutungssuche vergleicht die Frage mit den Vektoren der Abschnitte. Bis `SEARCH_VECTOR_INDEX_FROM`
Abschnitte (Vorgabe 100 000, das sind einige tausend Dokumente) geschieht das mit jedem Abschnitt, den der Benutzer
sehen darf. Die Dauer wächst dabei mit dem Bestand: gemessen 0,26 s bei 50 000 Vektoren, hochgerechnet über 10 s
bei zwei Millionen. Darüber schaltet die Suche von selbst um:

1. **Vorauswahl über den Index.** Ein Index (HNSW, auf Vektoren halber Genauigkeit) liefert die 800 Abschnitte,
   die der Frage im ganzen Bestand am nächsten liegen. Für die davon sichtbaren wird der Abstand mit dem vollen
   Vektor nachgerechnet; die 50 nächsten gehen wie bisher weiter an Zusammenführen und Reranker. Die Dauer hängt
   kaum vom Bestand ab (gemessen 45 ms).
2. **Wer nur einen Teil sieht**, dessen Treffer liegen in der Vorauswahl weiter hinten. Liegen die gesuchten 50
   nicht im vorderen Achtel, wird einmal tiefer gesucht (bis 3200 Abschnitte).
3. **Vorauswahl über Kurz-Vektoren.** Der Index kennt keine Rechte. Liegt das Thema der Frage in einem Teil des
   Bestands, den der Benutzer nicht sieht oder den der Quellenfilter ausschließt, hilft er nicht weiter. Dann werden
   alle sichtbaren Abschnitte verglichen, aber über ihren Kurz-Vektor (1 Bit je Wert, 128 Byte statt 4 KB), und für
   die 4000 nächsten wird genau nachgerechnet. Das dauert länger, je mehr der Benutzer sieht (gemessen 70 ms bei
   49 000 sichtbaren Abschnitten, hochgerechnet rund 2 s bei zwei Millionen). Sieht er weniger als 4000 Abschnitte,
   ist das Ergebnis das der genauen Suche.

Der Rechtefilter gilt auf jedem der Wege in derselben Abfrage. Gemessen gegen die genaue Suche (52 Fragen, 49 000
Vektoren, sechs verschiedene Sichten von 0,2 % bis 100 % des Bestands): Der beste Abschnitt war in jedem Fall
dabei, von den ersten zehn fehlte in 0 bis 0,4 % der Fälle einer, die ersten 50 stimmten zu 98 bis 100 % überein.
Mit den 155 Testfragen und ihren Gegenproben (159 Fragen, alles sichtbar) gingen bei 158 dieselben Quellen an die
Antwort-KI wie mit der genauen Suche; bei einer kam eine dritte Quelle hinzu. Der richtige Abschnitt war in genau
denselben Fällen unter den Quellen.

Der Index und die Kurz-Vektoren entstehen mit den Vektoren und brauchen keine Pflege. Was die Datenbank bei großem
Bestand an Speicher braucht und wie er eingestellt wird, steht in [PRODUKTION.md](PRODUKTION.md) unter
„Arbeitsspeicher der Datenbank“.

Woraus die KI antwortet, lässt sich je Freigabe festlegen: Auf den Stufen „nur Titel“ und „Volltext“ bekommt eine
Freigabe keine Vektoren und ist keine Quelle für Antworten; Regeln nehmen ausgewählte Ordner oder Dateien davon aus
([QUELLEN.md](QUELLEN.md), „Umfang einer Freigabe“). Das hält den Bestand der Bedeutungssuche klein und die
Antworten bei gepflegten Inhalten.

## Grenzen

- Die Antwort-KI stützt sich nur auf die übergebenen Abschnitte. Steht die Antwort in einem Abschnitt, den
  die Suche nicht unter die besten bringt, antwortet sie „in den Quellen nicht angegeben“ oder zieht einen
  falschen Schluss. Jede Aussage trägt deshalb eine Quellennummer zum Nachprüfen; nennt eine Antwort keine,
  warnt die Oberfläche.
- Fragen nach einem Überblick über ein langes Dokument lassen sich mit wenigen Abschnitten nicht vollständig
  beantworten.
- Bei gleichen Quellen kann die Formulierung der Antwort von Mal zu Mal abweichen.
