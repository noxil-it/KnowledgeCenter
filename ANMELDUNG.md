# Anmeldung über das Unternehmensverzeichnis

Neben lokalen Benutzern kennt das KnowledgeCenter zwei Wege zur Anmeldung mit dem Firmenkonto. Beide lassen
sich einzeln einschalten und gleichzeitig mit lokalen Konten betreiben; ein lokaler Administrator bleibt
als Zugang für den Notfall sinnvoll.

Alle Angaben unten lassen sich in der Verwaltung unter **Anbindungen › Anmeldung** eintragen und mit „Verbindung testen“
prüfen; sie gelten dann sofort, ohne Neustart. Die Einträge in `.env` sind die Alternative für eine Einrichtung
ohne Oberfläche. Was in der Verwaltung gespeichert ist, gilt statt `.env`. Nur `COOKIE_SECURE` und
`LDAP_CA_FILE` stehen ausschließlich in `.env`.

| Weg | Anmeldung | Einsatz |
|---|---|---|
| OpenID Connect | Die Anmeldeseite leitet von selbst zum Anbieter weiter (Schaltfläche als Rückfall) | Microsoft 365 (Entra ID) und andere OpenID-Anbieter |
| LDAP | Benutzername und Kennwort im Formular der Anwendung | Active Directory im eigenen Netz |

**Automatische Anmeldung:** Ist OpenID Connect eingerichtet, leitet die Anmeldeseite beim Aufruf sofort zum
Anbieter weiter. Wer dort schon angemeldet ist, landet ohne Klick in der Anwendung. Die Seite mit Schaltfläche und
Formular bleibt stehen

- mit `/anmelden?lokal=1` (Anmeldung mit Benutzername und Kennwort, etwa für den lokalen Administrator, wenn der
  Anbieter ausfällt),
- nach dem Abmelden, damit man nicht sofort wieder angemeldet ist,
- nach einer abgebrochenen oder fehlgeschlagenen Anmeldung beim Anbieter, mit der Fehlermeldung.

In den letzten beiden Fällen gilt das acht Stunden lang oder bis zur nächsten erfolgreichen Anmeldung. Ohne
OpenID Connect verhält sich die Anmeldeseite wie bisher.

Benutzer aus dem Verzeichnis entstehen bei der ersten Anmeldung; aus Microsoft 365 lassen sie sich auch vorab
übernehmen (siehe unten). Name, E-Mail und Gruppen folgen dem Verzeichnis bei jeder Anmeldung, die Standardgruppe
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

Voraussetzungen: Die Anwendung ist über HTTPS erreichbar (Reverse-Proxy mit Zertifikat; Microsoft nimmt als
Rückkehradresse nur `https://` an), unter „Anbindungen“ steht die Adresse der Anwendung mit `https://`,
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
   und Dateien (`Sites.Read.All`, `Files.Read.All`) für die Dateien aus Microsoft 365. Dazu einen geheimen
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

### Benutzer und Gruppen

- **Benutzer aus Microsoft 365 übernehmen** (Verwaltung › Benutzer und Rechte) legt alle aktiven Mitglieder des Mandanten
  an, mit Name und E-Mail-Adresse, ohne Gäste und deaktivierte Konten. So stehen sie schon vor der ersten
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
`Sites.Read.All` und `Files.Read.All` mit Administratorzustimmung. Einfacher ist „Mit Microsoft einrichten“.

Hinweise:

- Microsoft verlangt für die Umleitungs-URI HTTPS (außer für `localhost`). Die Anwendung braucht also einen
  Reverse-Proxy mit TLS davor.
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
- Gruppen werden mit ihrem Namen (CN) angegeben, nicht mit dem ganzen Pfad. Ausgewertet werden die direkten
  Mitgliedschaften (`memberOf`), keine verschachtelten Gruppen.
- Angemeldet wird mit dem Windows-Anmeldenamen (`sAMAccountName`). `LDAP_USER_FILTER` ändert das, zum
  Beispiel auf `(&(objectClass=user)(userPrincipalName={username}))`.
- `ldaps://` ist dringend empfohlen: Über `ldap://` geht das Kennwort unverschlüsselt durchs Netz. Hat der
  Domänencontroller ein Zertifikat der eigenen Zertifizierungsstelle, deren Zertifikat in den App-Container
  einbinden und den Pfad in `LDAP_CA_FILE` eintragen. `LDAP_TLS_VERIFY=false` schaltet die Prüfung ab und ist
  nur zum Testen gedacht.
- Gibt es zu einem Benutzernamen ein lokales Konto, wird immer dieses geprüft und nie das Verzeichnis.
- Die Sperre nach Fehlversuchen gilt auch hier, damit die Anwendung nicht zum Sperren von Windows-Konten
  taugt: Nach `LOGIN_MAX_FAILURES` falschen Kennwörtern fragt sie das Verzeichnis für diesen Namen einige
  Minuten nicht mehr.

## Gesperrte und gelöschte Konten

Wer im Verzeichnis gesperrt oder gelöscht wird, kann sich nicht mehr neu anmelden. Eine laufende Sitzung
verlängert sich aber bei jeder Nutzung. Deshalb gleicht die Anwendung die Konten im Hintergrund ab, alle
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
