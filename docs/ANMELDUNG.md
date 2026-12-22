# Anmeldung über das Unternehmensverzeichnis

Neben lokalen Benutzern kennt das KnowledgeCenter drei Wege zur Anmeldung mit dem Firmenkonto. Sie lassen
sich einzeln einschalten und gleichzeitig mit lokalen Konten betreiben; ein lokaler Administrator bleibt
als Zugang für den Notfall sinnvoll.

Alle Angaben unten lassen sich in der Verwaltung unter **Anbindungen › Anmeldung** eintragen und mit „Verbindung testen“
prüfen; sie gelten dann sofort, ohne Neustart. Die Einträge in `.env` sind die Alternative für eine Einrichtung
ohne Oberfläche. Was in der Verwaltung gespeichert ist, gilt statt `.env`. Nur `COOKIE_SECURE`,
`LDAP_CA_FILE` und `KERBEROS_DIR` stehen ausschließlich in `.env`.

| Weg | Anmeldung | Einsatz |
|---|---|---|
| OpenID Connect | Die Anmeldeseite leitet von selbst zum Anbieter weiter (Schaltfläche als Rückfall) | Microsoft 365 (Entra ID) und andere OpenID-Anbieter |
| LDAP | Benutzername und Kennwort im Formular der Anwendung | Active Directory im eigenen Netz |
| Kerberos | Ohne Eingabe: Der Browser weist sich mit der Windows-Sitzung aus | Rechner der Domäne, zusätzlich zu LDAP |

**Automatische Anmeldung:** Ist Kerberos oder OpenID Connect eingerichtet, geht die Anmeldeseite beim Aufruf
sofort diesen Weg. Wer an Windows oder beim Anbieter schon angemeldet ist, landet ohne Klick in der Anwendung.
Ist beides eingerichtet, kommt Kerberos zuerst; hat das Gerät kein Ticket, zeigt die Seite beide Schaltflächen
und das Formular. Die Seite mit Schaltflächen und Formular bleibt stehen

- mit `/anmelden?lokal=1` (Anmeldung mit Benutzername und Kennwort, etwa für den lokalen Administrator, wenn der
  Anbieter ausfällt),
- nach dem Abmelden, damit man nicht sofort wieder angemeldet ist,
- nach einer abgebrochenen oder fehlgeschlagenen Anmeldung, mit der Fehlermeldung,
- auf einem Gerät, das für Kerberos kein Ticket hat.

In den letzten drei Fällen gilt das acht Stunden lang oder bis zur nächsten erfolgreichen Anmeldung. Ohne
Kerberos und OpenID Connect verhält sich die Anmeldeseite wie bisher.

Benutzer aus dem Verzeichnis legt der Abgleich der Konten von selbst an, bevor sie sich angemeldet haben (siehe
„Neue Benutzer aus dem Verzeichnis“); sonst entstehen sie bei der ersten Anmeldung. Name, E-Mail und Gruppen folgen dem Verzeichnis bei jeder Anmeldung, die Standardgruppe
(Leser, Redakteure, Administratoren) ebenso, solange sie nicht in der Verwaltung fest vergeben ist. Sperren lassen sie sich in der Verwaltung; ihr
Kennwort kennt die Anwendung nie.

## Standardgruppen aus Verzeichnisgruppen

Für jeden Weg gibt es drei Einstellungen:

- `…_ADMIN_GROUPS` („Verzeichnisgruppen für Administratoren“): Mitglieder gehören zur Gruppe Administratoren
- `…_EDITOR_GROUPS` („Verzeichnisgruppen für Redakteure“): Mitglieder gehören zur Gruppe Redakteure
- `…_DEFAULT_ROLE` („Ohne passende Verzeichnisgruppe“): Gruppe für alle anderen, Standard `leser`. Leer heißt: Wer in keiner der genannten Gruppen
  ist, wird abgewiesen.

Mehrere Gruppen werden mit Komma getrennt; Groß- und Kleinschreibung spielt keine Rolle. Bei Microsoft 365
lassen sich die Gruppen in der Verwaltung ankreuzen.

Unter Verwaltung › Benutzer und Rechte hat jeder Verzeichnisbenutzer bei der Gruppe die Wahl:

- **nach Verzeichnis** (Vorgabe): Die Gruppe ergibt sich bei jeder Anmeldung aus den Verzeichnisgruppen oben.
- **fest** (Leser, Redakteure oder Administratoren): Das Verzeichnis ändert sie nicht mehr, und der Benutzer kommt
  auch dann hinein, wenn `…_DEFAULT_ROLE` leer ist und er in keiner der Gruppen steht.

## Sichtbarkeit von Quellen über Gruppen

In der Verwaltung lässt sich bei jeder Quelle neben „Sichtbar für“ eine Liste von Gruppen eintragen.
Mitglieder dieser Gruppen sehen die Quelle auch dann, wenn ihre Standardgruppe allein nicht reicht. So bleibt eine
Freigabe auf „nur Administratoren“ und ist trotzdem für die Abteilung sichtbar, der sie gehört.

Die Gruppen eines Benutzers stehen in der Verwaltung an seinem Eintrag. Sie werden bei der Anmeldung
gelesen; eine Änderung im Verzeichnis wirkt nach der nächsten Anmeldung.

Rechte einzelner Dateien innerhalb einer Freigabe (NTFS-Berechtigungen) wertet die Anwendung nicht aus: Wer
eine Quelle sieht, findet alle Dokumente darin. Anders bei Dateien aus Microsoft 365: Dort gilt zusätzlich das
Recht je Datei aus Microsoft 365 ([QUELLEN.md](QUELLEN.md#dateien-aus-microsoft-365)).

## Microsoft 365 (Entra ID)

### Einrichtung per Anmeldung

Voraussetzungen: Die Anwendung ist über HTTPS erreichbar ([ZERTIFIKATE.md](ZERTIFIKATE.md);
Microsoft nimmt als Rückkehradresse nur `https://` an), unter „Anbindungen“ steht die Adresse der Anwendung mit `https://`,
`SETTINGS_KEY` ist gesetzt, und unter Microsoft 365 ist die Anwendungs-ID der Einrichtungs-App eingetragen
(von NOXIL; eine eigene App geht ebenso: App-Registrierung mit dem Kontotyp „Mehrere Entra ID-Mandanten“,
„Öffentliche Clientflows zulassen“ und den delegierten Graph-Berechtigungen `Application.ReadWrite.All`,
`DelegatedPermissionGrant.ReadWrite.All` und `AppRoleAssignment.ReadWrite.All`, ohne geheimen Schlüssel).

1. Verwaltung › Anbindungen › Anmeldung › Microsoft 365 › **Mit Microsoft einrichten**.
2. Die Karte zeigt einen Code. Auf `microsoft.com/devicelogin` (auch auf einem anderen Gerät) den Code eingeben
   und mit einem Konto anmelden, das Anwendungsadministrator oder Globaler Administrator ist. Der
   Einrichtungs-App „NOXIL KnowledgeCenter Einrichtung“ zustimmen. Die Seite wartet und macht danach von
   selbst weiter.
3. Die Anwendung legt die App-Registrierung „NOXIL KnowledgeCenter (Adresse)“ an: nur für diesen Mandanten,
   mit Rückkehradresse, Sicherheitsgruppen im Token und Zustimmung für alle Benutzer (Anmelden, Profil). Dazu
   die Anwendungsberechtigungen, nur lesend: Gruppen (`Group.Read.All`), Benutzer (`User.Read.All`), Seiten
   und Dateien (`Sites.Read.All`, `Files.Read.All`) für die Dateien aus Microsoft 365. Ist in der Telefonliste
   „Status aus Teams anzeigen“ eingeschaltet, kommt `Presence.Read.All` dazu ([INTRANET.md](INTRANET.md)). Dazu einen geheimen
   Schlüssel für 24 Monate. Aussteller, Client-ID und Schlüssel trägt sie selbst ein; die Anmeldung mit
   Microsoft ist danach eingeschaltet.
4. Unter „Verzeichnisgruppen für Administratoren/Redakteure“ erscheinen die Sicherheitsgruppen und Teams des Mandanten
   zum Ankreuzen. Kurz nach der Einrichtung kann es ein paar Minuten dauern, bis Microsoft die Rechte freigibt;
   bis dahin steht der Grund unter den Feldern.

Der Zugriff des Administrators wird nur für diesen Vorgang genutzt und nicht gespeichert. Die Einrichtungs-App
bleibt danach unter „Unternehmensanwendungen“ stehen und kann dort gelöscht werden; beim Erneuern wird sie
wieder angelegt.

Vier Wochen vor Ablauf des Schlüssels bekommen alle Administratoren wöchentlich eine Mitteilung, und die
Übersicht der Verwaltung zeigt einen Hinweis. **Schlüssel erneuern** läuft wie die Einrichtung, an derselben
App-Registrierung; der alte Schlüssel wird dabei zurückgezogen, fehlende Berechtigungen werden nachgetragen.

Geht etwas schief, steht der Grund in der Karte, bei Fehlern von Microsoft mit dem Code (AADSTS…):

| Meldung | Abhilfe |
|---|---|
| „Microsoft findet die Einrichtungs-App unter dieser Anwendungs-ID nicht“ (AADSTS50059, 700016, 50194) | Anwendungs-ID prüfen; in der App-Registrierung der Einrichtungs-App unter „Authentifizierung“ den Kontotyp „Mehrere Entra ID-Mandanten“ wählen |
| „erlaubt keine Anmeldung per Code“ (AADSTS7000218, 70002) | dort „Öffentliche Clientflows zulassen“ einschalten |
| „Microsoft kennt den geheimen Schlüssel (noch) nicht“ (AADSTS7000215) | kurz nach der Einrichtung ein paar Minuten warten, sonst „Schlüssel erneuern“ |
| „Der geheime Schlüssel ist abgelaufen“ (AADSTS7000222) | „Schlüssel erneuern“ |
| „Die Anmeldung kam aus einem anderen Microsoft-Mandanten als dem eingerichteten“ | mit einem Konto des eingerichteten Mandanten anmelden. Soll die Anwendung den Mandanten wechseln: bei „Anmeldung über Microsoft 365“ auf „Werte aus .env“, dann neu einrichten. Konten des alten Mandanten bleiben bestehen und sind unter Benutzer und Rechte zu prüfen |

### Benutzer und Gruppen

- **Benutzer aus Microsoft 365 übernehmen** (Verwaltung › Benutzer und Rechte; der Knopf erscheint nur, wenn der
  Abgleich der Konten nicht selbst anlegt, siehe „Neue Benutzer aus dem Verzeichnis“) legt alle aktiven Mitglieder
  des Mandanten an, mit Name und E-Mail-Adresse, ohne Gäste und deaktivierte Konten. So stehen sie schon vor der ersten
  Anmeldung in der Liste („noch nicht angemeldet“) und können einer Standardgruppe zugeordnet werden; die erste Anmeldung findet
  sie über ihre Objekt-ID. Mehrfach ausführbar; vorhandene Benutzer bleiben, wie sie sind. Gibt es den
  Benutzernamen schon als lokales Konto, wird er nicht übernommen.
- Für die Standardgruppe und die Gruppenliste der Quellen zählen bei Microsoft 365 alle Gruppen, in denen der Benutzer
  direkt oder über andere Gruppen Mitglied ist, auch Teams. Die Anwendung liest sie bei der Anmeldung über
  Microsoft Graph, dazu, ob er Gast ist: Gäste zählen nicht zur Organisation und finden Dateien aus Microsoft 365
  nur über Freigaben an sie selbst oder ihre Gruppen. Ist Graph nicht erreichbar, gelten die Sicherheitsgruppen
  aus dem Token und keine Freigaben für die ganze Organisation, bis zur nächsten Anmeldung oder zum nächsten
  Abgleich; hat ein Benutzer mehr als 200 Gruppen, stehen im Token keine, und er bekommt die Gruppe aus „Ohne
  passende Verzeichnisgruppe“.

### Ein Konto je Person: Active Directory und Microsoft 365

Wer sich mal über das Active Directory (Formular oder Kerberos) und mal über Microsoft 365 anmeldet, landet
beide Male im selben Konto – in dem, das es zuerst gab. Erkannt wird die Person an ihrer Windows-Kennung (SID):
Microsoft 365 kennt sie bei Konten, die aus dem Active Directory abgeglichen werden (Entra Connect). Fehlt sie auf
einer Seite, zählt die E-Mail-Adresse (bei Microsoft 365 auch der Anmeldename). Dabei gilt nur eine Adresse, die
das Verzeichnis oder die Verwaltung eingetragen hat; eine unter „Mein Konto“ selbst eingetragene Adresse dient nur
für Mitteilungen (selbst eintragen können sie nur lokale Konten). Verknüpft wird nur, wenn genau ein
Konto passt; nie mit einem Konto, dessen SID eine andere ist, nie für Gäste und nie mit einem Konto, das schon mit
einem anderen Konto des anderen Wegs verknüpft ist. Passt keins, entsteht wie bisher ein neues Konto.

Die Adresse allein führt nie in ein Konto der Standardgruppe Administratoren und verknüpft nur, wen die
Gruppenprüfung des Anmeldewegs einlässt: Wer in einem Verzeichnis eine Adresse eintragen darf, käme sonst über sie
in das Konto eines anderen. Mit der Windows-Kennung (SID) gilt das nicht – die vergibt nur das Active Directory.
Ein solches Paar führt die Verwaltung unter „Doppelte Konten“ zusammen.

Für das verknüpfte Konto bestimmt das Verzeichnis, aus dem es stammt, weiter Name, Gruppen und Standardgruppe.
Die Anmeldung über Microsoft 365 bringt die Rechte für Dateien aus Microsoft 365 mit, die über das Active Directory
die Windows-Kennungen für Freigaben. Ein gesperrtes Konto bleibt auch auf dem anderen Weg gesperrt. Das Protokoll
hält jede neue Verknüpfung fest („Anmeldeweg mit vorhandenem Konto verknüpft“).

Was das Active Directory bestimmt (bei einem Konto von dort: Standardgruppe, Gruppen, Name; immer: die
Windows-Kennungen), holt auch die Anmeldung über Microsoft 365 von dort – mit dem Dienstkonto, als hätte sich die
Person am Active Directory angemeldet. So greift ein dort entzogenes Recht bei der nächsten Anmeldung, gleich über
welchen Weg. Gesucht wird der Eintrag über den Anmeldenamen (bei einem Namen mit @ auch über den Teil davor);
übernommen wird er nur, wenn seine Kennung die des Kontos ist. Ist das Verzeichnis gerade nicht erreichbar oder
der Eintrag nicht zu finden, gelingt die Anmeldung mit dem letzten Stand, und das Log vermerkt es. Ein im Active
Directory deaktiviertes Konto wird abgelehnt.

**Doppelte Konten zusammenführen:** Sind vorher schon zwei Konten für dieselbe Person entstanden, zeigt Verwaltung ›
Benutzer und Rechte sie unter „Doppelte Konten“ (gleiche E-Mail-Adresse, bei Microsoft 365 auch als Anmeldename;
nur eindeutige Paare). „Zusammenführen“ behält das ältere Konto; alles, was am anderen hängt – Favoriten der
Telefonliste, Gruppen, Lesestände, Aufgaben, Verantwortung, Protokoll –, geht darauf über, Doppeltes (derselbe
Favorit in beiden) einmal. Danach führen beide Anmeldewege in dieses Konto. Eine von Hand fest vergebene
Standardgruppe des anderen Kontos geht mit, wenn das bleibende keine hat. Das Zusammenführen lässt sich nicht
rückgängig machen (außer über eine Sicherung). „Alle zusammenführen“ lässt Paare mit einem Administrator aus; sie
werden einzeln zusammengeführt, nachdem jemand hingesehen hat.

### Nur anbinden, nicht darüber anmelden

Läuft die Anmeldung über das Active Directory, soll Microsoft 365 aber nur für Teams, Telefonliste, Organigramm,
Profilbilder oder Dateien angebunden sein, lässt sich die Anmeldung über Microsoft 365 abschalten: **Verwaltung ›
Anbindungen › Anmeldung › Microsoft 365 › Anmeldung über Microsoft 365** oder `OIDC_LOGIN=false` in `.env`. Sonst
leitet die Anmeldeseite zu Microsoft weiter.

Abgeschaltet gilt:

- Die Anmeldeseite leitet nicht weiter und zeigt keine Schaltfläche für Microsoft; die Rückkehr vom Anbieter wird
  abgewiesen.
- Wer mit einem Konto aus Microsoft 365 angemeldet ist, ist mit dem nächsten Aufruf abgemeldet und meldet sich über
  das Active Directory an.
- Der Abgleich legt keine Konten aus Microsoft 365 an, der Knopf „Benutzer aus Microsoft 365 übernehmen“ entfällt.
  Das Active Directory legt auch an, wen es mit derselben Adresse schon als Konto aus Microsoft 365 gibt; solche
  Paare führt „Doppelte Konten“ zusammen.
- Teams-Chat, Telefonliste, Organigramm, Dateneigentümer, Profilbilder und Dateien aus Microsoft 365 laufen
  unverändert über die App-Registrierung.

### Einrichtung von Hand

1. Im Entra Admin Center unter „App-Registrierungen“ eine neue Registrierung anlegen: Kontotyp „Nur Konten
   in diesem Organisationsverzeichnis“, Plattform „Web“, Umleitungs-URI
   `https://<Adresse der Anwendung>/anmelden/oidc/callback`. Die genaue Adresse zeigt die Verwaltung unter
   „Anbindungen“, sobald die Adresse der Anwendung (`APP_BASE_URL`) eingetragen ist.
2. Unter „Zertifikate & Geheimnisse“ einen geheimen Clientschlüssel anlegen.
3. Für Standardgruppen aus Verzeichnisgruppen: unter „Tokenkonfiguration“ den Anspruch „Gruppen“ hinzufügen
   (Sicherheitsgruppen). Im Token stehen dann die Objekt-IDs der Gruppen; diese IDs gehören in die
   Einstellungen und in die Gruppenliste der Quellen.
4. In der Verwaltung unter „Anbindungen“ eintragen oder in `.env`:

   ```
   APP_BASE_URL=https://wissen.example.de
   COOKIE_SECURE=true
   OIDC_ISSUER=https://login.microsoftonline.com/<Verzeichnis-ID (Mandant)>/v2.0
   OIDC_CLIENT_ID=<Anwendungs-ID (Client)>
   OIDC_CLIENT_SECRET=<geheimer Clientschlüssel>
   OIDC_ADMIN_GROUPS=<Objekt-ID der Administratorgruppe>
   OIDC_EDITOR_GROUPS=<Objekt-ID der Redakteursgruppe>
   ```

5. Beim Speichern in der Verwaltung gilt es sofort; nach Änderungen in `.env` die Anwendung neu starten
   (`docker compose up -d`). Die Anmeldeseite leitet dann von selbst zu Microsoft weiter; unter `/anmelden?lokal=1`
   steht sie mit „Mit Microsoft anmelden“ und dem Formular.

Für die Gruppen zum Ankreuzen, das Übernehmen von Benutzern und die Dateien aus Microsoft 365 braucht die
Registrierung zusätzlich die Anwendungsberechtigungen (Microsoft Graph) `Group.Read.All`, `User.Read.All`,
`Sites.Read.All` und `Files.Read.All` mit Administratorzustimmung, für den Status aus Teams in der Telefonliste
außerdem `Presence.Read.All`. Einfacher ist „Mit Microsoft einrichten“.

Hinweise:

- Microsoft verlangt für die Umleitungs-URI HTTPS (außer für `localhost`): mit `compose.https.yml` oder einem
  eigenen Reverse-Proxy ([ZERTIFIKATE.md](ZERTIFIKATE.md)).
- Ist ein Benutzer in sehr vielen Gruppen (über 200), lässt Microsoft die Gruppen im Token weg. Mit den
  Anwendungsberechtigungen oben liest die Anwendung sie dann über Microsoft Graph. Sonst App-Rollen verwenden: in der Registrierung App-Rollen anlegen, Benutzern oder Gruppen zuweisen und
  `OIDC_GROUPS_CLAIM=roles` setzen; in die Einstellungen gehören dann die Werte der App-Rollen.
- Andere Anbieter mit OpenID Connect funktionieren genauso; `OIDC_ISSUER` ist die Adresse, unter der
  `/.well-known/openid-configuration` liegt, `OIDC_LABEL` der Text der Schaltfläche.

Die Anwendung nutzt den Ablauf „Authorization Code“ mit PKCE und prüft am Anmeldetoken Signatur, Aussteller,
Empfänger, Ablaufzeit und die mitgegebene Zufallszahl.

## Active Directory (LDAP)

Die Anwendung sucht den Benutzer mit einem Dienstkonto und meldet sich dann mit dessen Eintrag und dem
eingegebenen Kennwort am Verzeichnis an.

```
LDAP_URL=ldaps://dc01.firma.local:636
LDAP_BASE_DN=DC=firma,DC=local
LDAP_BIND_DN=CN=svc-knowledgecenter,OU=Dienstkonten,DC=firma,DC=local
LDAP_BIND_PASSWORD=<Kennwort des Dienstkontos>
LDAP_ADMIN_GROUPS=KC-Admins
LDAP_EDITOR_GROUPS=KC-Redaktion
```

- Das Dienstkonto braucht nur Leserechte auf Benutzer und ihre Gruppen.
- Gruppen werden mit ihrem Namen (CN) angegeben oder mit ihrem ganzen Eintrag, mehrere Einträge durch Semikolon
  getrennt: `LDAP_ADMIN_GROUPS=CN=KC-Admins,OU=Gruppen,DC=firma,DC=local`. Der Name allein zählt für jede Gruppe
  dieses Namens, gleich in welcher OU: Dürfen in der Domäne auch andere als die Domänen-Administratoren Gruppen
  anlegen (delegierte OUs), gehört für Administratoren und Redakteure der ganze Eintrag hinein. Ausgewertet werden
  die direkten Mitgliedschaften (`memberOf`), keine verschachtelten Gruppen.
- Angemeldet wird mit dem Windows-Anmeldenamen (`sAMAccountName`). `LDAP_USER_FILTER` ändert das, zum
  Beispiel auf `(&(objectClass=user)(userPrincipalName={username}))`.
- `ldaps://` ist dringend empfohlen: Über `ldap://` geht das Kennwort unverschlüsselt durchs Netz. Hat der
  Domänencontroller ein Zertifikat der eigenen Zertifizierungsstelle, deren Zertifikat nach `data/ca` legen und
  die App neu starten ([ZERTIFIKATE.md](ZERTIFIKATE.md)). `LDAP_TLS_VERIFY=false` schaltet die Prüfung ab und ist
  nur zum Testen gedacht. Als Adresse den Namen des Servers eintragen, wie er in seinem Zertifikat steht, nicht
  die IP-Adresse.
- Gibt es zu einem Benutzernamen ein lokales Konto, wird immer dieses geprüft und nie das Verzeichnis.
- Die Sperre nach Fehlversuchen gilt auch hier, damit die Anwendung nicht zum Sperren von Windows-Konten
  taugt: Nach `LOGIN_MAX_FAILURES` falschen Kennwörtern fragt sie das Verzeichnis für diesen Namen einige
  Minuten nicht mehr.
  Kommen von einer Adresse in einer Minute `LOGIN_ADDRESS_FAILURES` Fehlversuche (Vorgabe 20, gleich unter
  welchen Namen), wartet die Adresse ebenso lange – ausgenommen, wer sich in den letzten zwölf Stunden richtig
  angemeldet hat ([PRODUKTION.md](PRODUKTION.md), Abschnitt Sicherheit).
- Dieselbe Sperre gilt in „Mein Konto“. Lokale Konten weisen dort das Kennwort oder den Code der
  Zwei-Faktor-Anmeldung nach, bevor sich an der Anmeldung etwas ändert: Kennwort ändern, Authenticator-App
  einschalten oder abschalten, Passkey oder Sicherheitsschlüssel hinterlegen oder entfernen, neue Ersatzcodes,
  E-Mail-Adresse ändern (dorthin geht der Code, der den zweiten Faktor ersetzt). Eine offene Sitzung allein reicht
  dafür nicht. Es gibt `LOGIN_MAX_FAILURES` Versuche, danach einige Minuten Pause; ein richtiges Kennwort setzt
  die Zählung nicht zurück. Gezählt wird je Konto und getrennt von den Benutzernamen der Anmeldeseite.

## Anmeldung ohne Eingabe (Kerberos)

Auf Rechnern der Domäne meldet der Browser die Benutzer mit ihrer Windows-Sitzung an, ohne Benutzername und
Kennwort („integrierte Windows-Authentifizierung“). Er holt dazu beim Domänencontroller ein Ticket für die
Anwendung und schickt es mit. Die Anwendung prüft das Ticket mit einem Schlüssel aus einer Datei, der
Schlüsseltabelle (Keytab), und fragt dabei den Domänencontroller nicht. Name, Gruppen und Standardgruppe kommen
wie bei der Anmeldung mit Kennwort aus dem Verzeichnis: **Die Anmeldung über Active Directory (LDAP) muss
eingerichtet sein** (Abschnitt oben). Es entsteht dasselbe Konto, gleich auf welchem der beiden Wege.

Zur Schreibweise: `wissen.firma.example` steht für den Namen, unter dem die Anwendung aufgerufen wird,
`FIRMA.LOCAL` für die Domäne in Großbuchstaben, `FIRMA` für ihren Kurznamen. Blöcke mit `# Windows, PowerShell`
laufen als Administrator der Domäne auf einem Domänencontroller oder einem Rechner mit den Verwaltungswerkzeugen,
die anderen auf dem Server der Anwendung im Ordner `knowledgecenter`.

### 1. Voraussetzungen

- Die Anwendung wird unter einem **Namen** aufgerufen, nicht über die IP-Adresse; mit einer IP-Adresse gibt es
  kein Ticket. Der Name steht im DNS als eigener Eintrag (A), nicht als Alias (CNAME): Bei einem Alias fragen
  Browser das Ticket für den Namen dahinter an.
- Die Uhr des Servers geht richtig (Zeitabgleich): Tickets gelten nur bei höchstens fünf Minuten Abweichung.
- HTTPS ist empfohlen ([ZERTIFIKATE.md](ZERTIFIKATE.md)), aber keine Bedingung.

### 2. Dienstkonto und Schlüsseltabelle

Ein eigenes Benutzerkonto in der Domäne anlegen, zum Beispiel `svc-kc-web`, mit „Kennwort läuft nie ab“. Es
dient nur als Träger des Dienstnamens und meldet sich nirgends an. Nicht das Dienstkonto der LDAP-Anmeldung
nehmen: Der nächste Schritt setzt Kennwort und Anmeldenamen des Kontos neu.

AES für das Konto einschalten, sonst stellt der Domänencontroller Tickets mit einem veralteten Verfahren aus:

```powershell
# Windows, PowerShell
Set-ADUser svc-kc-web -KerberosEncryptionType AES256
```

Schlüsseltabelle erzeugen. `ktpass` trägt dabei den Dienstnamen `HTTP/wissen.firma.example` am Konto ein, fragt
nach einem neuen Kennwort für das Konto und schreibt den Schlüssel dazu in die Datei:

```powershell
# Windows, PowerShell
ktpass -princ HTTP/wissen.firma.example@FIRMA.LOCAL -mapuser FIRMA\svc-kc-web -crypto AES256-SHA1 -ptype KRB5_NT_PRINCIPAL -pass * -out krb5.keytab
setspn -L svc-kc-web
setspn -X
```

`setspn -L` zeigt den eingetragenen Dienstnamen. `setspn -X` sucht doppelte Einträge: Steht derselbe Dienstname
an zwei Konten, stellt der Domänencontroller kein Ticket aus.

Die Datei ist so geheim wie ein Kennwort: Wer sie hat, kann sich gegenüber der Anwendung als jeder Benutzer
ausgeben. Auf den Server kopieren, die Kopie unter Windows löschen:

```powershell
# Windows, PowerShell
scp krb5.keytab <Benutzer>@<App-Server>:knowledgecenter/
```

```bash
mkdir -p data/kerberos
mv krb5.keytab data/kerberos/krb5.keytab
sudo chown 1000:1000 data/kerberos/krb5.keytab
sudo chmod 600 data/kerberos/krb5.keytab
docker compose up -d
```

Die Datei gehört dem Benutzer aus `PUID`/`PGID` in `.env` (Vorgabe 1000), nur er liest sie. Der Ordner lässt
sich mit `KERBEROS_DIR` verlegen. `docker compose up -d` bindet ihn beim ersten Mal ein.

### 3. Einschalten

Unter Verwaltung › Anbindungen › Anmeldung im Abschnitt „Anmeldung ohne Eingabe (Kerberos)“ den Haken setzen
und speichern, oder in `.env`:

```
KERBEROS_ENABLED=true
```

„Verbindung testen“ liest die Schlüsseltabelle und nennt den Dienstnamen und das Verfahren darin, zum Beispiel
`HTTP/wissen.firma.example@FIRMA.LOCAL (aes256)`. Es warnt, wenn die Adresse der Anwendung nicht dazu passt.
Dieselbe Angabe steht unter Verwaltung › Übersicht in der Zeile „Ohne Eingabe (Kerberos)“. Ein Ticket prüft der
Test nicht; das zeigt erst die Anmeldung von einem Rechner der Domäne.

### 4. Browser

Browser schicken ein Ticket nur an Adressen, die zum Intranet zählen.

- **Edge und Chrome** (Windows) richten sich nach der Zone „Lokales Intranet“ von Windows. Namen ohne Punkt
  zählen in der Regel von selbst dazu. Für einen Namen mit Punkten die Adresse per Gruppenrichtlinie eintragen:
  Administrative Vorlagen › Windows-Komponenten › Internet Explorer › Internetsystemsteuerung › Sicherheitsseite ›
  „Liste der Site zu Zonenzuweisungen“, Name `https://wissen.firma.example`, Wert `1`. Stattdessen geht auch die
  Richtlinie `AuthServerAllowlist` von Edge oder Chrome mit dem Wert `wissen.firma.example`.
- **Firefox:** Einstellung `network.negotiate-auth.trusted-uris` mit dem Wert `https://wissen.firma.example`
  (als Richtlinie: Authentication › SPNEGO).

### 5. Prüfen

Auf einem Rechner der Domäne, als gewöhnlicher Benutzer:

```powershell
# Windows, PowerShell
klist get HTTP/wissen.firma.example
```

Die Ausgabe nennt ein Ticket für den Dienst mit dem Verfahren AES-256. Kommt stattdessen ein Fehler, fehlt der
Dienstname oder er ist doppelt vergeben (Schritt 2). Danach die Anwendung im Browser aufrufen: Sie öffnet sich
ohne Anmeldeseite. Unter Verwaltung › Protokoll steht die Anmeldung mit dem Weg „Kerberos“.

### Was gilt

- Angenommen werden Konten der eigenen Domäne. Konten aus vertrauten Domänen werden abgelehnt: Ihr Anmeldename
  könnte im eigenen Verzeichnis jemand anderem gehören.
- Gesucht wird das Konto im Verzeichnis mit dem Anmeldenamen aus dem Ticket (`sAMAccountName`, Filter und
  Suchbasis der LDAP-Anmeldung). Ein Konto, das im Verzeichnis deaktiviert ist, wird abgelehnt, auch wenn sein
  Ticket noch gilt.
- Gibt es zu dem Anmeldenamen ein lokales Konto der Anwendung, wird die Anmeldung abgelehnt. Das lokale Konto
  meldet sich weiter mit seinem Kennwort an.
- Geräte ohne Ticket (nicht in der Domäne, Browser nicht eingerichtet) bekommen die Anmeldeseite. Zählt die
  Adresse dort zum Intranet, fragt der Browser vorher mit einem eigenen Fenster nach Benutzername und Kennwort;
  „Abbrechen“ führt zur Anmeldeseite.
- Jedes Ticket gilt einmal. Die Anwendung weist sich auch gegenüber dem Browser aus.
- Wird das Kennwort des Dienstkontos geändert oder `ktpass` erneut ausgeführt, ist die alte Schlüsseltabelle
  ungültig: die neue Datei ablegen. Ein Neustart ist nicht nötig, sie wird bei jeder Anmeldung gelesen.
- Die Schlüsseltabelle wird nicht mit der Anwendung gesichert.

### Fehlersuche

| Bild | Ursache |
|---|---|
| Die Anmeldeseite erscheint, im Protokoll steht nichts | Der Browser hat kein Ticket geschickt: Die Adresse zählt nicht zum Intranet (Schritt 4), oder die Anwendung wurde über einen anderen Namen oder die IP-Adresse aufgerufen |
| Der Browser fragt mit einem eigenen Fenster nach Benutzername und Kennwort | Der Rechner hat für die Anwendung kein Ticket bekommen: nicht in der Domäne, Dienstname fehlt oder ist doppelt (`klist get …`, `setspn -X`) |
| „Die Anmeldung mit der Windows-Sitzung hat nicht geklappt“ | Das Ticket wurde nicht anerkannt. Der Grund steht unter Verwaltung › Protokoll bei der fehlgeschlagenen Anmeldung, in den Worten der Kerberos-Bibliothek |
| … Grund nennt einen fehlenden oder falschen Schlüssel („key“, „Decrypt integrity check failed“) | Die Schlüsseltabelle passt nicht mehr zum Konto (Kennwort geändert, `ktpass` erneut ausgeführt), oder das Konto stellt keine AES-Tickets aus (Schritt 2) |
| … Grund „Clock skew too great“ | Die Uhr des Servers weicht um mehr als fünf Minuten ab |
| … Grund „Konto aus einer anderen Domäne“ | Das Konto gehört zu einer vertrauten Domäne; es meldet sich nicht ohne Eingabe an |
| „Ihr Konto wurde im Verzeichnis nicht gefunden“ | Suchbasis oder Filter der LDAP-Anmeldung erfassen das Konto nicht, oder es ist im Verzeichnis deaktiviert |
| „Verbindung testen“: „Die Schlüsseltabelle fehlt“ oder „nicht lesbar“ | Die Datei liegt nicht in `data/kerberos`, heißt anders als `krb5.keytab`, oder sie gehört nicht dem Benutzer aus `PUID` |
| „Verbindung testen“: „Achtung: Die Adresse der Anwendung … steht nicht darin“ | Die Schlüsseltabelle wurde für einen anderen Namen erzeugt, oder unter Anbindungen › Allgemein steht eine andere Adresse der Anwendung |

## Zwei-Faktor-Anmeldung für lokale Konten

Lokale Konten (Benutzername und Kennwort der Anwendung) lassen sich mit einem zweiten Faktor schützen:

- einem Einmalcode aus einer **Authenticator-App** (TOTP, zum Beispiel Microsoft Authenticator, Google
  Authenticator, Aegis),
- einem **Passkey** (Windows Hello, Telefon, Kennwortverwaltung) oder einem **FIDO2-Sicherheitsschlüssel**
  (zum Beispiel YubiKey).

Beides geht nebeneinander. Konten aus Microsoft 365 und dem Active Directory betrifft das nicht; dort gilt, was
der Anmeldedienst verlangt.

- **App einrichten**: Mein Konto › Zwei-Faktor-Anmeldung › Authenticator-App › „Einrichten“, den QR-Code mit der
  App scannen (oder den Schlüssel eintippen) und den angezeigten Code eingeben.
- **Passkey oder Sicherheitsschlüssel hinterlegen**: Mein Konto › Zwei-Faktor-Anmeldung › Passkeys und
  Sicherheitsschlüssel › „Hinzufügen“; der Browser fragt nach dem Gerät. Bis zu zehn je Konto, sinnvoll sind zwei
  (einer als Reserve). Entfernen verlangt das Kennwort.
- **Ersatzcodes**: Nach dem ersten zweiten Faktor zeigt die Seite einmalig zehn Ersatzcodes; jeder gilt einmal
  und meldet an, wenn Telefon oder Schlüssel fehlen. Neue erzeugt „Neue Ersatzcodes“ (mit dem Code der App, ohne
  App mit dem Kennwort). Andere Sitzungen des Kontos enden, sobald der erste zweite Faktor eingerichtet ist.
- **Anmelden**: Nach Benutzername und Kennwort fragt die Anwendung den zweiten Faktor ab: den Code der App
  (gilt 30 Sekunden und kein zweites Mal) oder den Schlüssel („Passkey oder Schlüssel verwenden“). Nach mehreren
  falschen Codes ist das Konto einige Minuten gesperrt.
- **Code per E-Mail** (Ersatz): Fehlen Telefon und Schlüssel, schickt „Code per E-Mail senden“ im zweiten
  Schritt einen sechsstelligen Code an die E-Mail-Adresse des Kontos. Er gilt zehn Minuten, einmal und nur für
  diese Anmeldung; höchstens drei Codes in einer Viertelstunde. Den Knopf gibt es, wenn der E-Mail-Versand
  eingerichtet ist und am Konto eine Adresse steht (Mein Konto oder Verwaltung › Benutzer). Das Konto ist damit so
  gut geschützt wie das Postfach; abschalten unter Verwaltung › Anbindungen › Anmeldung › „Code per E-Mail als
  Ersatz erlauben“ (`TOTP_MAIL_FALLBACK`). Jeder gesendete Code steht im Protokoll.
- **Mit Passkey anmelden**: Die Anmeldeseite zeigt den Knopf, sobald ein Schlüssel hinterlegt ist. Er meldet ohne
  Benutzername und Kennwort an, wenn der Schlüssel den Benutzer selbst prüft (PIN, Fingerabdruck, Gesicht) und
  das Konto auf sich gespeichert hat; in der Liste steht er dann als „Passkey“. Besitz und Prüfung sind die zwei
  Faktoren. Ein Schlüssel ohne beides steht als „Sicherheitsschlüssel“ in der Liste und gilt nur nach dem
  Kennwort.
- **Pflicht**: Verwaltung › Anbindungen › Anmeldung › „Pflicht für lokale Konten“. Lokale Konten ohne zweiten
  Faktor kommen dann nach der Anmeldung nur auf „Mein Konto“, bis App oder Schlüssel eingerichtet sind. Der
  letzte zweite Faktor lässt sich dann nicht mehr entfernen.
- **Telefon oder Schlüssel verloren**: Ein Administrator wählt unter Benutzer und Rechte › Benutzer beim Konto
  „Zurücksetzen“ › „Zwei-Faktor zurücksetzen“; das entfernt App, Schlüssel und Ersatzcodes, und die Sitzungen
  des Kontos enden. Konten mit zweitem Faktor tragen in der Liste den Vermerk „Zwei-Faktor“. Über die
  Schnittstelle: `POST /api/v1/admin/users/{id}/two-factor/reset` ([API.md](API.md)). Für den letzten
  Administrator ohne zweiten Faktor und ohne Ersatzcodes bleibt nur die Datenbank:
  `DELETE FROM webauthn_credentials WHERE user_id = (SELECT id FROM users WHERE username = '…')` und
  `UPDATE users SET totp_secret = NULL, totp_enabled_at = NULL, totp_recovery = '{}' WHERE username = '…'`.
- Der Schlüssel der App liegt in der Datenbank, mit `SETTINGS_KEY` verschlüsselt, wenn er gesetzt ist;
  Ersatzcodes nur als Prüfsumme; von Passkeys und Sicherheitsschlüsseln nur der öffentliche Teil. API-Schlüssel
  sind nicht betroffen.

**Voraussetzungen für Passkeys und Sicherheitsschlüssel** (Vorgabe der Browser, WebAuthn):

- Die Anwendung ist über **https** und unter einem **Namen** erreichbar, nicht unter einer IP-Adresse
  ([PRODUKTION.md](PRODUKTION.md), „Sicherheit“). Sonst zeigt „Mein Konto“ den Hinweis statt „Hinzufügen“.
- Hinter einem Reverse-Proxy steht unter Verwaltung › Anbindungen die **Adresse der Anwendung**
  (`APP_BASE_URL`), so wie die Benutzer sie aufrufen.
- Ein Schlüssel gilt nur unter dem Namen, unter dem er hinterlegt wurde. Ändert sich der Name der Anwendung
  (andere Domain), müssen alle neu hinterlegt werden; bis dahin melden Kennwort und App oder ein Ersatzcode an.
  Der Browser gibt einen Schlüssel keiner anderen Adresse heraus: Das schützt vor nachgebauten Anmeldeseiten.

## Neue Benutzer aus dem Verzeichnis

Damit sich bei der Einrichtung schon auf Personen verweisen lässt (Verantwortliche, Prüfende, Gruppen,
Zielgruppen), legt der Abgleich der Konten neue Benutzer von selbst an, bevor sie sich angemeldet haben. Er läuft
im Hintergrund alle `ACCOUNT_SYNC_MINUTES` Minuten (Vorgabe 15) und mit „Jetzt abgleichen“ unter Verwaltung ›
Benutzer und Rechte. In der Liste stehen diese Benutzer mit „noch nicht angemeldet“; die erste Anmeldung findet
das Konto über die Kennung des Verzeichnisses, es entsteht kein zweites.

- **Microsoft 365:** alle aktiven Mitglieder des Mandanten, ohne Gäste und gesperrte Konten. Voraussetzung: die
  Anmeldung über Microsoft 365 ist eingerichtet und nicht abgeschaltet (`OIDC_LOGIN`), und die App-Registrierung darf Benutzer und Gruppen lesen
  (`User.Read.All`, `Group.Read.All`; „Schlüssel erneuern“ trägt sie nach).
- **Active Directory:** alle nicht gesperrten Personen unter der Suchbasis, die der Filter für Benutzer findet
  (`{username}` durch `*` ersetzt), ohne Computerkonten. Voraussetzung: ein Dienstkonto.

Angelegt wird nur, wer sich auch anmelden dürfte: Die Standardgruppe folgt den Verzeichnisgruppen für
Administratoren und Redakteure, sonst gilt „Ohne passende Verzeichnisgruppe“; steht dort „keine – Anmeldung ablehnen“,
bekommen nur Mitglieder dieser Gruppen ein Konto. Bei Microsoft 365 zählen dafür die als Objekt-ID eingetragenen
Gruppen, auch über mehrere Stufen; im Active Directory die direkten Gruppen wie bei der Anmeldung.

Sind beide Verzeichnisse angebunden, bekommt eine Person (gleiche E-Mail-Adresse) ein Konto: aus dem Active
Directory, wenn die Anmeldung ohne Eingabe (Kerberos) eingeschaltet ist, sonst aus Microsoft 365. Gibt es den
Benutzernamen schon als anderes Konto (zum Beispiel lokal), wird niemand angelegt; die Meldung nennt die Zahl.
Vorhandene Konten bleiben, wie sie sind, auch von Hand gesperrte.

Zu beachten: Auch wer sich noch nie angemeldet hat, zählt damit zu „alle“ und bekommt zum Beispiel Mitteilungen
und E-Mails zu Nachrichten. Dienst- und Funktionskonten des Verzeichnisses kommen mit in die Liste; im Active
Directory hält sie ein engerer Filter für Benutzer draußen, sonst lassen sie sich in der Verwaltung sperren.

Abschalten: **Verwaltung › Anbindungen › Anmeldung › Benutzer aus dem Verzeichnis** („Neue Benutzer automatisch
anlegen“) oder `ACCOUNT_IMPORT=false` in `.env`. Dann entstehen Benutzer wieder bei der ersten Anmeldung, und für
Microsoft 365 gibt es den Knopf „Benutzer aus Microsoft 365 übernehmen“.

## Titel aus dem Verzeichnis

Konten aus Active Directory und Microsoft 365 tragen den Titel (Dr., Prof.) vor dem Namen, überall, wo die Anwendung
den Namen zeigt: Seitenleiste, Listen, Auswahlfelder, Protokoll, E-Mails. Der Titel kommt aus dem Eintrag der
Telefonliste mit derselben E-Mail-Adresse, sonst aus dem des Organigramms (nur Einträge aus dem Verzeichnis, siehe
[INTRANET.md](INTRANET.md#felder-aus-dem-verzeichnis)). Übernommen wird er bei jedem Abgleich von Telefonliste und
Organigramm, beim Abgleich der Konten und bei der Anmeldung; fällt er im Verzeichnis weg, fällt er auch am Konto weg.
Lokale Konten und selbst eingetragene Adressen bekommen keinen. Sortiert und verglichen wird nach dem Namen ohne
Titel; die Begrüßung auf der Startseite und die Anfangsbuchstaben lassen ihn weg.

## E-Mail-Adresse aus dem Verzeichnis

Die E-Mail-Adresse eines Kontos aus Active Directory oder Microsoft 365 führt allein das Verzeichnis (im Active
Directory das Attribut `mail`). In der Anwendung steht sie nur zur Ansicht, unter „Mein Konto“ wie unter
Verwaltung › Benutzer und Rechte; geändert wird sie im Verzeichnis. Lokale Konten bekommen ihre Adresse von der
Verwaltung oder tragen sie selbst ein.

Die Anwendung übernimmt die Adresse bei jeder Anmeldung und beim Abgleich der Konten (alle `ACCOUNT_SYNC_MINUTES`
Minuten und über „Jetzt abgleichen“ in Benutzer und Rechte). Das Konto wird dabei über seine Kennung im Verzeichnis
gefunden, nie über die Adresse. Bekommt eine Person erst später eine Adresse, steht sie deshalb am selben Konto;
ein neues entsteht nicht. Was gilt:

- **Active Directory:** Der Abgleich übernimmt die Adresse des Verzeichnisses, auch eine geänderte.
- **Microsoft 365:** Der Abgleich trägt eine fehlende Adresse nach; eine geänderte bringt die nächste Anmeldung mit.
- Nennt das Verzeichnis keine Adresse, bleibt eine früher eingetragene stehen. Ohne Adresse bekommt das Konto keine
  E-Mails und keine Abteilung aus Organigramm oder Telefonliste.
- An der Adresse erkennt die Anmeldung dieselbe Person im anderen Verzeichnis (siehe „Ein Konto je Person“). Steht
  sie im Active Directory, hat der Abgleich sie aber noch nicht übernommen, und meldet sich die Person in dieser
  Zeit zum ersten Mal über Microsoft 365 an, entsteht ein zweites Konto. Die beiden lassen sich unter Benutzer und
  Rechte › „Doppelte Konten“ zusammenführen. Mit `ACCOUNT_SYNC_MINUTES=0` kommt die Adresse nur mit der Anmeldung
  über das Verzeichnis, aus dem das Konto stammt.

## Gesperrte und gelöschte Konten

Wer im Verzeichnis gesperrt oder gelöscht wird, kann sich nicht mehr neu anmelden. Eine laufende Sitzung
bleibt aber bis zu ihrem Ende gültig: `SESSION_HOURS` nach der Anmeldung (Vorgabe 12), auch wenn sie genutzt
wird. Deshalb gleicht die Anwendung die Konten im Hintergrund ab, alle
`ACCOUNT_SYNC_MINUTES` Minuten (Vorgabe 15, `0` schaltet den Abgleich ab):

- **Microsoft 365:** Konten mit Objekt-ID, über Microsoft Graph (`accountEnabled`). Das braucht die
  App-Registrierung (Einrichtung per Anmeldung oder Client-Geheimnis) mit der Anwendungsberechtigung
  `User.Read.All`.
- **Active Directory:** Konten aus der LDAP-Anmeldung, über das Dienstkonto. Gesucht wird mit dem Filter für
  Benutzer, wobei `{username}` durch `*` ersetzt wird. Gesperrt heißt `userAccountControl` mit Bit 2.

Ist ein Konto im Verzeichnis gesperrt, gelöscht oder nicht mehr zu finden, wird es hier gesperrt, und alle
Sitzungen enden. Unter Verwaltung › Benutzer und Rechte steht dann „vom Verzeichnis gesperrt“. Gibt das Verzeichnis das
Konto wieder frei, hebt der nächste Abgleich die Sperre auf, ebenso eine erfolgreiche Anmeldung. Ein Konto, das
ein Administrator von Hand gesperrt hat, bleibt gesperrt. Gibt ein Administrator ein vom Verzeichnis gesperrtes
Konto von Hand frei, sperrt der nächste Abgleich es wieder, solange es im Verzeichnis gesperrt ist.

Schutz vor Störungen: Antwortet das Verzeichnis nicht oder liefert es keine Konten, wird niemand gesperrt. Das
gilt auch, wenn auf einmal mindestens fünf Konten und mehr als die Hälfte der aktiven Konten einer Quelle
gesperrt würden. Das deutet eher auf einen falschen Filter oder eine falsche Suchbasis hin. Der Grund steht unter
Verwaltung › Benutzer und Rechte, dort gibt es auch „Jetzt abgleichen“.

Nicht abgeglichen werden lokale Konten und Konten von anderen OpenID-Anbietern als Microsoft 365. Ebenfalls
nicht abgeglichen werden Microsoft-Konten ohne gespeicherte Objekt-ID; sie bekommen sie bei der nächsten
Anmeldung oder über „Benutzer aus Microsoft 365 übernehmen“.
