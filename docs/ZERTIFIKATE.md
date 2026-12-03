# Eigene Zertifikate

Diese Anleitung führt von der Zertifizierungsstelle des Active Directory (AD CS) bis zur laufenden Anwendung.
Es geht um zwei Dinge, die unabhängig voneinander sind:

- **HTTPS**: Die Anwendung zeigt den Browsern ein Zertifikat der eigenen Zertifizierungsstelle vor.
- **Vertrauen**: Die Anwendung nimmt Server im Haus an, deren Zertifikat von dieser Stelle stammt
  (Domänencontroller, Mailserver, KI-Server, S3-Speicher, Anmeldedienst).

Am Ende liegen diese Dateien auf dem Server der Anwendung, im Ordner `knowledgecenter`:

| Datei | Inhalt | Wofür | Rechte |
|---|---|---|---|
| `data/tls/cert.pem` | Zertifikat der Anwendung, dahinter die Zwischenstellen (PEM) | HTTPS | gehört dem Benutzer aus `PUID` |
| `data/tls/key.pem` | privater Schlüssel dazu, ohne Kennwort (PEM) | HTTPS | gehört dem Benutzer aus `PUID`, nur er liest (600) |
| `data/ca/firmen-ca.cer` | Zertifikat der Stammzertifizierungsstelle (PEM oder binär) | Vertrauen | für alle lesbar (644) |

Gelesen werden nur diese beiden Ordner. Was im Ordner `knowledgecenter` selbst liegt (die kopierten Dateien aus
Schritt 2, `firmen-ca.pem` aus Schritt 4), beachtet die Anwendung nicht.

**Lesbar für die Container:** App, Indexer und Proxy laufen nicht als `root`, sondern als der Benutzer aus
`PUID`/`PGID` in `.env` (Vorgabe 1000). Dateien, die `root` angelegt oder kopiert hat, kann er oft nicht lesen;
dann fehlt das Zertifikat, ohne dass der Start scheitert. Die Rechte stehen in Schritt 3 (`data/tls`) und
Schritt 5 (`data/ca`), dort auch die Kontrolle.

Bei einem zweistufigen Aufbau gehört das Zertifikat der ausstellenden Stelle (Zwischenstelle) hinter das
Zertifikat der Anwendung in `data/tls/cert.pem` und bei Bedarf zusätzlich nach `data/ca` (Schritt 5).

Nichts davon wird mit der Anwendung gesichert: eine Kopie aufbewahren. `data/` liegt nicht im Repository.

Zur Schreibweise: `wissen.firma.example` steht für den Namen, unter dem die Anwendung erreichbar sein soll (er muss
im DNS auf den Server zeigen), `<App-Server>` für die Adresse des Servers. Blöcke, die mit `# Windows, PowerShell`
beginnen, laufen auf einem Windows-Rechner der Domäne, die anderen auf dem Server der Anwendung im Ordner
`knowledgecenter`. Dort liegen auch `compose.yml` und die Datei `.env` mit den Einstellungen.

## 1. Vorab bei der Zertifizierungsstelle

**Welche Stelle?** `certutil` ohne Angaben listet die Zertifizierungsstellen der Domäne; die Zeile „Config“
(„Konfiguration“) nennt Server und Namen:

```powershell
# Windows, PowerShell
certutil
```

Gibt es mehrere, fragen `certreq` und `certutil` in einem Fenster nach, oder die Stelle wird mit
`-config "<CA-Server>\<CA-Name>"` angegeben.

**Welche Vorlage?** Die Schritte unten nehmen die mitgelieferte Vorlage `WebServer`. Bei ihr kommt der Name aus dem
Antrag, wie es hier nötig ist. Das Konto, das den Antrag einreicht, braucht auf der Vorlage das Recht
„Registrieren“; in der Vorgabe haben es nur die Administratoren der Domäne. Eine eigene Vorlage geht genauso: ihren
Namen statt `WebServer` einsetzen.

## 2. Zertifikat der Zertifizierungsstelle holen

Jeder Rechner der Domäne hat es im Speicher „Vertrauenswürdige Stammzertifizierungsstellen“. Die Stelle
heraussuchen und mit ihrem Fingerabdruck („Thumbprint“) exportieren:

```powershell
# Windows, PowerShell
Get-ChildItem Cert:\LocalMachine\Root | Sort-Object Subject | Format-List Subject, NotAfter, Thumbprint
Get-ChildItem Cert:\LocalMachine\Root\<Fingerabdruck> | Export-Certificate -FilePath firmen-ca.cer
```

Die Liste nennt auch die öffentlichen Stellen, die Windows mitbringt; die eigene trägt meist den Namen der Firma
oder der Domäne (`CN=…, DC=firma, DC=local`). Stehen dort mehrere eigene Stammstellen, zählt die, von der das
Zertifikat des jeweiligen Servers stammt (Kontrolle in Schritt 5). Im Zweifel alle exportieren, jede in eine
eigene Datei.

Auf der Zertifizierungsstelle selbst oder mit `-config` geht auch `certutil -ca.cert firmen-ca.cer`. Bei einem
zweistufigen Aufbau (Stammstelle und ausstellende Stelle) liefert das die ausstellende Stelle; gebraucht wird hier
die Stammstelle.

**Zweistufiger Aufbau:** Zusätzlich das Zertifikat der ausstellenden Stelle exportieren. Es liegt im Speicher
„Zwischenzertifizierungsstellen“ und kommt in Schritt 3 hinter das Zertifikat der Anwendung:

```powershell
# Windows, PowerShell
Get-ChildItem Cert:\LocalMachine\CA | Sort-Object Subject | Format-Table Subject, NotAfter, Thumbprint
Get-ChildItem Cert:\LocalMachine\CA\<Fingerabdruck> | Export-Certificate -FilePath zwischenstelle.cer
```

Auf den Server kopieren (`scp` ist ab Windows 10 und Windows Server 2019 dabei):

```powershell
# Windows, PowerShell
scp firmen-ca.cer <Benutzer>@<App-Server>:knowledgecenter/
scp zwischenstelle.cer <Benutzer>@<App-Server>:knowledgecenter/    # nur bei einem zweistufigen Aufbau
```

Dort liegen die Dateien erst einmal nur bereit. An ihren Platz kommen sie in Schritt 3 (Zwischenstelle) und
Schritt 5 (Stammstelle).

## 3. Zertifikat für die Anwendung ausstellen

Zwei Wege. Weg A ist der einfachere und sicherere: Der Schlüssel entsteht auf dem Server und verlässt ihn nie.
Weg B ist für den Fall, dass alles unter Windows geschehen soll.

### Weg A: Schlüssel auf dem Server, Antrag an die Zertifizierungsstelle

**A1. Schlüssel und Antrag** auf dem Server der Anwendung erzeugen:

```bash
cd knowledgecenter
mkdir -p data/tls
openssl req -new -newkey rsa:3072 -nodes -keyout data/tls/key.pem -out wissen.csr \
  -subj "/CN=wissen.firma.example" -addext "subjectAltName=DNS:wissen.firma.example"
```

Soll die Anwendung unter mehreren Namen erreichbar sein, alle aufzählen:
`subjectAltName=DNS:wissen.firma.example,DNS:wissen`.

**A2. Antrag einreichen.** `wissen.csr` auf einen Windows-Rechner der Domäne holen und einreichen:

```powershell
# Windows, PowerShell
scp <Benutzer>@<App-Server>:knowledgecenter/wissen.csr .
certreq -submit -attrib "CertificateTemplate:WebServer" wissen.csr wissen.cer
```

`wissen.cer` ist das Zertifikat, im Format PEM („Base-64-codiert“). Muss ein Verwalter der Zertifizierungsstelle
den Antrag erst freigeben, nennt `certreq` eine Nummer; nach der Freigabe:
`certreq -retrieve <Nummer> wissen.cer`.

**A3. Zertifikat ablegen:**

```powershell
# Windows, PowerShell
scp wissen.cer <Benutzer>@<App-Server>:knowledgecenter/data/tls/cert.pem
```

Bei einem zweistufigen Aufbau die ausstellende Stelle aus Schritt 2 auf den Server kopieren und anhängen:

```bash
openssl x509 -in zwischenstelle.cer >> data/tls/cert.pem
```

OpenSSL ab Version 3 erkennt dabei selbst, ob die Datei binär oder als PEM vorliegt; ältere brauchen bei einer
binären Datei zusätzlich `-inform der`.

### Weg B: alles unter Windows, Übergabe als PFX

**B1. Antrag beschreiben.** Datei `wissen.inf` anlegen:

```ini
[Version]
Signature="$Windows NT$"

[NewRequest]
Subject = "CN=wissen.firma.example"
KeyAlgorithm = RSA
KeyLength = 3072
HashAlgorithm = sha256
KeyUsage = 0xa0
Exportable = TRUE
MachineKeySet = TRUE
RequestType = PKCS10

[Extensions]
2.5.29.17 = "{text}"
_continue_ = "DNS=wissen.firma.example&"

[RequestAttributes]
CertificateTemplate = WebServer
```

Weitere Namen bekommen je eine eigene Zeile `_continue_ = "DNS=…&"`. `Exportable = TRUE` ist nötig, sonst lässt
sich der Schlüssel in B3 nicht exportieren.

**B2. Erzeugen, einreichen, annehmen**, in einer PowerShell als Administrator:

```powershell
# Windows, PowerShell
certreq -new wissen.inf wissen.req
certreq -submit wissen.req wissen.cer
certreq -accept wissen.cer
```

Danach liegt das Zertifikat mit Schlüssel im Speicher des Rechners („Eigene Zertifikate“).

**B3. Als PFX exportieren** und auf den Server kopieren. Das Kennwort wird abgefragt und in B4 wieder gebraucht:

```powershell
# Windows, PowerShell
$cert = Get-ChildItem Cert:\LocalMachine\My | Where-Object Subject -eq "CN=wissen.firma.example" | Sort-Object NotAfter | Select-Object -Last 1
Export-PfxCertificate -Cert $cert -FilePath wissen.pfx -Password (Read-Host -AsSecureString "Kennwort") -CryptoAlgorithmOption AES256_SHA256
scp wissen.pfx <Benutzer>@<App-Server>:knowledgecenter/
```

Kennt eine ältere Windows-Version `-CryptoAlgorithmOption` nicht, die Angabe weglassen und in B4 jedem Aufruf
`-legacy` anhängen.

**B4. Auf dem Server zerlegen.** Die PFX-Datei enthält die ganze Kette; die zweite Zeile hängt sie hinter das
Zertifikat:

```bash
cd knowledgecenter
mkdir -p data/tls
openssl pkcs12 -in wissen.pfx -clcerts -nokeys -out data/tls/cert.pem
openssl pkcs12 -in wissen.pfx -cacerts -nokeys >> data/tls/cert.pem
openssl pkcs12 -in wissen.pfx -nocerts -noenc -out data/tls/key.pem
rm wissen.pfx
```

OpenSSL vor Version 3 kennt `-noenc` nicht: stattdessen `-nodes`.

### Rechte und Kontrolle (beide Wege)

Beide Dateien gehören dem Benutzer aus `PUID`/`PGID` in `.env` (Vorgabe 1000); den Schlüssel liest nur er:

```bash
sudo chown 1000:1000 data/tls/cert.pem data/tls/key.pem
sudo chmod 600 data/tls/key.pem
```

Name, Ablauf und alternative Namen ansehen; die zweite Zeile meldet, ob der Schlüssel zum Zertifikat gehört:

```bash
openssl x509 -in data/tls/cert.pem -noout -subject -enddate -ext subjectAltName
[ "$(openssl x509 -in data/tls/cert.pem -noout -pubkey)" = "$(sudo openssl pkey -in data/tls/key.pem -pubout)" ] && echo passt
```

## 4. HTTPS einschalten

`compose.https.yml` stellt einen Proxy (Caddy) vor die Anwendung. Er zeigt das Zertifikat aus `TLS_DIR` vor
(Vorgabe `./data/tls`) und holt selbst keines.

Diese zwei Zeilen in die Datei `.env` eintragen (auf dem Server der Anwendung, im Ordner `knowledgecenter` neben
`compose.yml`):

```
COMPOSE_FILE=compose.yml:compose.https.yml
APP_BASE_URL=https://wissen.firma.example
```

Stehen die Zeilen dort schon, die vorhandenen ändern. Nennt `COMPOSE_FILE` bereits andere Dateien,
`compose.https.yml` mit Doppelpunkt ans Ende hängen, zum Beispiel
`COMPOSE_FILE=compose.yml:compose.ki.yml:compose.https.yml`.

Starten und prüfen. `curl` braucht das Zertifikat der Stammstelle aus Schritt 2 im Format PEM; die dritte Zeile
wandelt es um:

```bash
docker compose up -d
docker compose ps
openssl x509 -in firmen-ca.cer -out firmen-ca.pem
curl --cacert firmen-ca.pem https://wissen.firma.example/api/health
```

Die Antwort nennt `"status": "ok"` und die Version.

Was sich damit ändert:

- Die Anwendung ist nur noch über HTTPS erreichbar: `HTTPS_PORT` (Vorgabe 443). `HTTP_PORT` (Vorgabe 80) leitet
  dorthin um. In der Firewall beide öffnen.
- Port 8000 ist geschlossen. `APP_BIND`, `APP_PORT`, `COOKIE_SECURE` und `FORWARDED_ALLOW_IPS` gelten nicht mehr;
  die Datei setzt sie selbst.
- Unter Verwaltung › Übersicht steht bei „Sicherheit“ die Zeile „HTTPS-Zertifikat“ mit dem Ablauf. 30 Tage vorher
  wird daraus ein Hinweis, danach ein Fehler.
- **HSTS** (`HSTS_MAX_AGE` in `.env`, Vorgabe 0 = aus): Mit einem Wert wie `31536000` (ein Jahr) merkt sich der
  Browser, dass er die Anwendung nur noch über HTTPS aufruft. Vor dem Einschalten bedenken:
  - Es gilt für den Namen des Servers auf allen Ports. Läuft unter demselben Namen noch etwas ohne HTTPS (ein
    anderer Dienst auf einem anderen Port), erreichen die Browser es danach nicht mehr. Abhilfe: ein eigener Name
    für die Anwendung.
  - Läuft das Zertifikat ab oder wird es durch eines ersetzt, dem der Rechner nicht vertraut, gibt es kein
    „Trotzdem fortfahren“ mehr, bis das Zertifikat erneuert ist. Die Zeile „HTTPS-Zertifikat“ in der Übersicht
    warnt 30 Tage vorher.
  - Der Weg zurück zu HTTP ist für Browser, die die Anwendung schon besucht haben, bis zum Ablauf der Zeit versperrt.
  - Ohne Wirkung und ohne Schaden: bei Aufruf über die IP-Adresse (Browser merken sich HSTS nur für Namen) und auf
    Rechnern, die der eigenen Zertifizierungsstelle nicht vertrauen (bei einem Zertifikatsfehler beachten Browser
    die Angabe nicht).
- Unter Verwaltung › Anbindungen › Anmeldung die Adresse der Anwendung mit `https://` eintragen, falls sie dort
  schon steht (der Eintrag gilt statt `APP_BASE_URL`).
- Rechner der Domäne vertrauen der Zertifizierungsstelle von sich aus. Andere Geräte zeigen eine Warnung, bis das
  Zertifikat der Stelle dort eingespielt ist.

Wer schon einen eigenen Reverse-Proxy betreibt, braucht `compose.https.yml` nicht
([PRODUKTION.md](PRODUKTION.md), „Erste Installation“).

## 5. Der eigenen Zertifizierungsstelle vertrauen

Für Verbindungen, die App und Indexer selbst aufbauen: zum Domänencontroller (`ldaps://`), zum Mailserver, zu
KI-Diensten über `https://`, zum S3-Ziel der Sicherung, zu einem Anmeldedienst im Haus (OpenID Connect). Das
Zertifikat der Stammstelle aus Schritt 2 nach `data/ca` legen (`CA_DIR`), für alle lesbar machen und neu starten:

```bash
mkdir -p data/ca
cp firmen-ca.cer data/ca/
chmod 755 data/ca
chmod 644 data/ca/*
docker compose up -d
docker compose restart app indexer
```

Die Zertifikate von Zertifizierungsstellen sind nicht geheim; jeder darf sie lesen.

- Gelesen wird jede Datei mit der Endung `.pem`, `.crt` oder `.cer`, als PEM („Base-64-codiert“) oder binär
  (DER): Der Export aus Windows passt, wie er ist. Mehrere Dateien und mehrere Zertifikate in einer Datei gehen.
- Die bekannten öffentlichen Zertifizierungsstellen gelten weiter.
- Gelesen wird beim Start: nach einer neuen Datei App und Indexer neu starten.
- Jede Stelle nur einmal ablegen: `firmen-ca.pem` aus Schritt 4 ist dieselbe wie `firmen-ca.cer`.
- Schickt ein Server im Haus seine Zwischenstelle nicht mit, deren Zertifikat ebenfalls nach `data/ca` legen. Es
  schadet nicht, sie von vornherein dazuzulegen.
- `LDAP_CA_FILE` aus älteren Einrichtungen gilt weiter und dann für das Verzeichnis allein.
- Nicht betroffen: die Prüfung der Systeme unter IT-Infrastruktur (prüft kein Zertifikat), Freigaben über SMB und
  Sicherungen über SFTP (der Server weist sich dort mit seinem Fingerabdruck aus).

### Kontrolle

**Liest die Anwendung die Dateien?** Der Befehl liest sie so, wie es die Anwendung tut. Er antwortet mit
`lesbar` oder nennt die Datei mit „Permission denied“; dann fehlen die Rechte von oben:

```bash
docker compose exec app sh -c 'cat /data/ca/* > /dev/null && echo lesbar'
```

**Was hat sie geladen?** Unter Verwaltung › Übersicht steht bei „Sicherheit“ die Zeile „Eigene
Zertifizierungsstellen“ mit jeder geladenen Stelle und ihrem Ablauf. Eine Datei, die nicht lesbar oder kein
Zertifikat ist, steht dort als Fehler, ebenso ein Ordner, den die Anwendung nicht lesen darf. Fehlt die Zeile, hat
die Anwendung beim Start keine Datei gefunden.

**Von welcher Stelle stammt das Zertifikat eines Servers?** Der erste Befehl zeigt, was der Server vorzeigt (`s:`
ist der Inhaber, `i:` der Aussteller), der zweite, welche Stellen in `data/ca` liegen. Der Aussteller in der
letzten Zeile `i:` muss darunter sein:

```bash
openssl s_client -connect dc01.firma.example:636 -showcerts </dev/null 2>/dev/null | grep -E "^ *[0-9]+ s:|^ +i:"
for f in data/ca/*; do openssl x509 -in "$f" -noout -subject; done
```

Für einen Mailserver mit STARTTLS: `-connect mail.firma.example:587 -starttls smtp`.

Danach unter Verwaltung › Anbindungen die betroffene Verbindung mit „Verbindung testen“ prüfen.

### Server mit selbst signiertem Zertifikat

Meldet „Verbindung testen“ `self-signed certificate`, zeigt der Server ein Zertifikat vor, das von keiner Stelle
stammt (bei Mailservern häufig das der Erstinstallation). Die Stammstelle hilft dann nicht. Am besten bekommt der
Server ein Zertifikat der eigenen Stelle. Bis dahin lässt sich sein Zertifikat selbst nach `data/ca` legen:

```bash
openssl s_client -connect mail.firma.example:587 -starttls smtp </dev/null 2>/dev/null | openssl x509 -noout -subject -enddate -ext subjectAltName
openssl s_client -connect mail.firma.example:587 -starttls smtp </dev/null 2>/dev/null | openssl x509 -out data/ca/mailserver.pem
chmod 644 data/ca/mailserver.pem
docker compose restart app indexer
```

Die erste Zeile zeigt Inhaber, Ablauf und die Namen im Zertifikat. Der Name, der in der Anwendung als Server
eingetragen ist, muss darunter sein, sonst folgt die Meldung `Hostname mismatch`. Die zweite Zeile vertraut dem,
was der Server in diesem Augenblick über das Netz liefert: den Fingerabdruck mit dem Betreuer des Servers
abgleichen. Erneuert der Server sein Zertifikat, die Datei ersetzen.

## Erneuern

Ein Zertifikat der Anwendung gilt bei der Vorlage `WebServer` in der Regel zwei Jahre. Vor dem Ablauf Schritt 3
wiederholen (bei Weg A reicht ein neuer Antrag mit dem vorhandenen Schlüssel:
`openssl req -new -key data/tls/key.pem -out wissen.csr …`), die Dateien ersetzen und den Proxy neu starten:

```bash
docker compose restart proxy
```

Wird die Zertifizierungsstelle selbst erneuert, ihr neues Zertifikat zusätzlich nach `data/ca` legen und App und
Indexer neu starten.

## Fehlersuche

| Meldung oder Bild | Ursache |
|---|---|
| Start bricht ab mit „bind source path does not exist … cert.pem“ | `data/tls/cert.pem` fehlt |
| `docker compose logs proxy`: „permission denied“ bei `key.pem` | die Datei gehört nicht dem Benutzer aus `PUID` |
| `docker compose logs proxy`: „failed to find any PEM data“ | `cert.pem` liegt binär vor: mit `openssl x509 -in … -out …` umwandeln |
| `docker compose logs proxy`: „encrypted private keys are not supported“ | `key.pem` hat ein Kennwort: mit `openssl pkey -in … -out …` entfernen |
| `docker compose logs proxy`: „private key … does not match public key“ | Schlüssel und Zertifikat gehören nicht zusammen (Kontrolle in Schritt 3) |
| Browser warnt trotz Rechner der Domäne | der aufgerufene Name steht nicht im Zertifikat (alternative Namen), oder die Zwischenstelle fehlt in `cert.pem` |
| „Verbindung testen“ meldet „CERTIFICATE_VERIFY_FAILED … unable to get local issuer certificate“ | die Stammstelle fehlt in `data/ca`, die Dateien dort sind für die Anwendung nicht lesbar, App und Indexer wurden danach nicht neu gestartet, oder der Server hat sein Zertifikat von einer anderen Stelle (Kontrolle in Schritt 5) |
| „Verbindung testen“ meldet „… self-signed certificate“ | der Server zeigt ein selbst signiertes Zertifikat vor (Schritt 5, „Server mit selbst signiertem Zertifikat“) |
| „Verbindung testen“ meldet „… Hostname mismatch“ oder „doesn't match any name“ | der eingetragene Name des Servers steht nicht in seinem Zertifikat; bei der Anmeldung über LDAP den Namen eintragen, nicht die IP-Adresse |
| Übersicht: „Eigene Zertifizierungsstellen“ nennt „nicht lesbar (Permission denied)“ | der Datei in `data/ca` fehlt das Leserecht: `chmod 644 data/ca/*`, dann App und Indexer neu starten |
| Übersicht: „Eigene Zertifizierungsstellen“ nennt „CA_DIR: Ordner nicht lesbar“ | der Ordner `data/ca` selbst ist für die Anwendung gesperrt: `chmod 755 data/ca`, dann App und Indexer neu starten |
| Übersicht: die Zeile „Eigene Zertifizierungsstellen“ fehlt | `data/ca` ist leer, oder die Dateien haben eine andere Endung als `.pem`, `.crt` oder `.cer` |
| `certreq` lehnt den Antrag ab (Vorlage verweigert oder nicht unterstützt) | dem Konto fehlt „Registrieren“ auf der Vorlage, oder die Stelle stellt die Vorlage nicht aus |
| `openssl pkcs12`: „unsupported“ | älterer PFX-Export: `-legacy` anhängen |
