# Anmeldung über das Unternehmensverzeichnis

Neben lokalen Benutzern kennt das KnowledgeCenter zwei Wege zur Anmeldung mit dem Firmenkonto. Beide lassen
sich einzeln einschalten und gleichzeitig mit lokalen Konten betreiben; ein lokaler Administrator bleibt
als Zugang für den Notfall sinnvoll.

Alle Angaben unten lassen sich in der Verwaltung unter **Anbindungen** eintragen und mit „Verbindung testen“
prüfen; sie gelten dann sofort, ohne Neustart. Die Einträge in `.env` sind die Alternative für eine Einrichtung
ohne Oberfläche. Was in der Verwaltung gespeichert ist, gilt statt `.env`. Nur `COOKIE_SECURE` und
`LDAP_CA_FILE` stehen ausschließlich in `.env`.

| Weg | Anmeldung | Einsatz |
|---|---|---|
| OpenID Connect | Schaltfläche auf der Anmeldeseite, Anmeldung beim Anbieter | Microsoft 365 (Entra ID) und andere OpenID-Anbieter |
| LDAP | Benutzername und Kennwort im Formular der Anwendung | Active Directory im eigenen Netz |

Benutzer aus dem Verzeichnis entstehen bei der ersten Anmeldung. Name, E-Mail, Gruppen und Rolle folgen
dem Verzeichnis bei jeder weiteren Anmeldung. Sperren lassen sie sich in der Verwaltung; ihr Kennwort kennt
die Anwendung nie.

## Rollen aus Gruppen

Für jeden Weg gibt es drei Einstellungen:

- `…_ADMIN_GROUPS`: Mitglieder werden Administrator
- `…_EDITOR_GROUPS`: Mitglieder werden Redakteur
- `…_DEFAULT_ROLE`: Rolle für alle anderen, Standard `leser`. Leer heißt: Wer in keiner der genannten Gruppen
  ist, wird abgewiesen.

Mehrere Gruppen werden mit Komma getrennt; Groß- und Kleinschreibung spielt keine Rolle. Wird die Rolle eines
Verzeichnisbenutzers in der Verwaltung von Hand geändert, gilt das nur bis zu seiner nächsten Anmeldung.

## Sichtbarkeit von Quellen über Gruppen

In der Verwaltung lässt sich bei jeder Quelle neben „Sichtbar für“ eine Liste von Gruppen eintragen.
Mitglieder dieser Gruppen sehen die Quelle auch dann, wenn ihre Rolle allein nicht reicht. So bleibt eine
Freigabe auf „nur Administratoren“ und ist trotzdem für die Abteilung sichtbar, der sie gehört.

Die Gruppen eines Benutzers stehen in der Verwaltung an seinem Eintrag. Sie werden bei der Anmeldung
gelesen; eine Änderung im Verzeichnis wirkt nach der nächsten Anmeldung.

Rechte einzelner Dateien innerhalb einer Freigabe (NTFS-Berechtigungen) wertet die Anwendung nicht aus: Wer
eine Quelle sieht, findet alle Dokumente darin.

## Microsoft 365 (Entra ID)

### Einrichtung per Anmeldung

Voraussetzungen: Die Anwendung ist über HTTPS erreichbar (Reverse-Proxy mit Zertifikat; Microsoft nimmt als
Rückkehradresse nur `https://` an), unter „Anbindungen“ steht die Adresse der Anwendung mit `https://`,
`SETTINGS_KEY` ist gesetzt, und unter Microsoft 365 ist die Anwendungs-ID der Einrichtungs-App eingetragen
(von NOXIL; eine eigene mehrinstanzenfähige App mit „Öffentliche Clientflows zulassen“ und den delegierten
Graph-Berechtigungen `Application.ReadWrite.All`, `DelegatedPermissionGrant.ReadWrite.All` und
`AppRoleAssignment.ReadWrite.All` geht ebenso).

1. Verwaltung › Anbindungen › Microsoft 365 › **Mit Microsoft einrichten**.
2. Die Seite zeigt einen Code. Auf `microsoft.com/devicelogin` (auch auf einem anderen Gerät) den Code eingeben
   und mit einem Konto anmelden, das Anwendungsadministrator oder Globaler Administrator ist. Der
   Einrichtungs-App „NOXIL KnowledgeCenter Einrichtung“ zustimmen.
3. Die Anwendung legt die App-Registrierung „NOXIL KnowledgeCenter (Adresse)“ an: nur für diesen Mandanten,
   mit Rückkehradresse, Sicherheitsgruppen im Token, Zustimmung für alle Benutzer (Anmelden, Profil) und der
   Berechtigung, Gruppen zu lesen. Dazu einen geheimen Schlüssel für 24 Monate. Aussteller, Client-ID und
   Schlüssel trägt sie selbst ein; die Anmeldung mit Microsoft ist danach eingeschaltet.
4. Unter „Gruppen für Administratoren/Redakteure“ erscheinen die Sicherheitsgruppen und Teams des Mandanten
   zum Ankreuzen. Kurz nach der Einrichtung kann es ein paar Minuten dauern, bis Microsoft die Rechte freigibt;
   bis dahin steht der Grund unter den Feldern.

### Benutzer und Rollen

- **Benutzer aus Microsoft 365 übernehmen** (Verwaltung › Benutzer) legt alle aktiven Mitglieder des Mandanten
  an, ohne Gäste und deaktivierte Konten. So stehen sie schon vor der ersten Anmeldung in der Liste; die erste
  Anmeldung findet sie über ihre Objekt-ID. Mehrfach ausführbar; vorhandene Benutzer bleiben, wie sie sind.
- Die **Rolle** eines Benutzers aus dem Verzeichnis ist entweder „nach Gruppen“ (Vorgabe: bei jeder Anmeldung aus
  den angekreuzten Gruppen, sonst „Rolle ohne passende Gruppe“) oder **fest**. Eine fest vergebene Rolle ändern
  die Gruppen nicht mehr, und der Benutzer kommt auch ohne passende Gruppe hinein.
- Für die Rolle zählen bei Microsoft 365 alle Gruppen, in denen der Benutzer direkt oder über andere Gruppen
  Mitglied ist, auch Teams. Ist Microsoft Graph nicht erreichbar, gelten die Sicherheitsgruppen aus dem Token.

Der Zugriff des Administrators wird nur für diesen Vorgang genutzt und nicht gespeichert. Die Einrichtungs-App
bleibt danach unter „Unternehmensanwendungen“ stehen und kann dort gelöscht werden; beim Erneuern wird sie
wieder angelegt.

Vier Wochen vor Ablauf des Schlüssels bekommen alle Administratoren wöchentlich eine Mitteilung, und die
Übersicht der Verwaltung zeigt einen Hinweis. **Schlüssel erneuern** läuft wie die Einrichtung, an derselben
App-Registrierung; der alte Schlüssel wird dabei zurückgezogen.

Meldet die Karte „Microsoft findet die Einrichtungs-App unter dieser Anwendungs-ID nicht“ (AADSTS50059,
700016 oder 50194), ist die Einrichtungs-App nur für die eigene Organisation angelegt oder die ID falsch: In der
App-Registrierung der Einrichtungs-App unter „Authentifizierung“ als unterstützte Kontotypen „Konten in einem
beliebigen Organisationsverzeichnis“ wählen. Fehlt „Öffentliche Clientflows zulassen“, meldet sie das ebenso.

Hat ein Benutzer mehr als 200 Gruppen, schreibt Microsoft keine Gruppen ins Token; er bekommt dann die
„Rolle ohne passende Gruppe“.

### Einrichtung von Hand

1. Im Entra Admin Center unter „App-Registrierungen“ eine neue Registrierung anlegen: Kontotyp „Nur Konten
   in diesem Organisationsverzeichnis“, Plattform „Web“, Umleitungs-URI
   `https://<Adresse der Anwendung>/anmelden/oidc/callback`. Die genaue Adresse zeigt die Verwaltung unter
   „Anbindungen“, sobald die Adresse der Anwendung (`APP_BASE_URL`) eingetragen ist.
2. Unter „Zertifikate & Geheimnisse“ einen geheimen Clientschlüssel anlegen.
3. Für Rollen aus Gruppen: unter „Tokenkonfiguration“ den Anspruch „Gruppen“ hinzufügen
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

5. Anwendung neu starten: `docker compose up -d`. Auf der Anmeldeseite erscheint „Mit Microsoft anmelden“.

Hinweise:

- Microsoft verlangt für die Umleitungs-URI HTTPS (außer für `localhost`). Die Anwendung braucht also einen
  Reverse-Proxy mit TLS davor.
- Ist ein Benutzer in sehr vielen Gruppen (über 200), lässt Microsoft die Gruppen im Token weg. Dann besser
  App-Rollen verwenden: in der Registrierung App-Rollen anlegen, Benutzern oder Gruppen zuweisen und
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
