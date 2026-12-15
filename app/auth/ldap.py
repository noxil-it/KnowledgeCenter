"""Anmeldung über Active Directory oder ein anderes LDAP-Verzeichnis.

Ablauf: mit dem Dienstkonto den Benutzer suchen, dann mit dessen eigenem Eintrag und dem eingegebenen
Kennwort anmelden. Das Kennwort wird nie gespeichert.
"""

import logging
import math

from app.auth.external import ExternalIdentity
from app.config import Settings
from shared import tls
from shared.ntacl import account_sids, sid_text

log = logging.getLogger("kc.auth")

ATTRIBUTES = ["displayName", "mail", "memberOf", "objectGUID", "sAMAccountName", "userPrincipalName", "cn",
              "userAccountControl"]
ACCOUNT_DISABLED = 2  # Bit in userAccountControl (Active Directory)
# Gruppen zur Auswahl: Active Directory (objectCategory) und die üblichen Klassen anderer Verzeichnisse
GROUP_FILTER = "(|(objectCategory=group)(objectClass=groupOfNames)(objectClass=groupOfUniqueNames)(objectClass=posixGroup))"
GROUP_PAGES = 20  # je 500: höchstens 10.000 Gruppen
PAGED = "1.2.840.113556.1.4.319"


def group_name(dn: str) -> str:
    """Name einer Gruppe aus ihrem Eintrag: "CN=KC-Admins,OU=Gruppen,DC=firma,DC=local" -> "kc-admins"."""
    first = dn.split(",", 1)[0]
    return first.split("=", 1)[-1].strip().lower()


class LdapAuthenticator:
    def __init__(self, settings: Settings, connect=None):
        self.settings = settings
        self._custom = connect
        self._connect = connect or self._default_connect

    def with_settings(self, settings: Settings) -> "LdapAuthenticator":
        """Dieselbe Art der Verbindung mit anderen (noch nicht gespeicherten) Einstellungen."""
        return LdapAuthenticator(settings, connect=self._custom)

    @property
    def enabled(self) -> bool:
        return bool(self.settings.ldap_url and self.settings.ldap_base_dn)

    def _default_connect(self, user: str, password: str):
        import ssl

        from ldap3 import Connection, Server, Tls

        s = self.settings
        # LDAP_CA_FILE gilt allein; sonst die bekannten Stellen und die eigenen aus dem Ordner (shared/tls.py)
        trust = Tls(validate=ssl.CERT_REQUIRED if s.ldap_tls_verify else ssl.CERT_NONE,
                    ca_certs_file=s.ldap_ca_file or None,
                    ca_certs_data=None if s.ldap_ca_file else tls.ldap_bundle())
        # ganze Sekunden: ldap3 setzt die Zeitgrenze fürs Empfangen als Ganzzahl am Socket und scheitert an 8.0
        timeout = max(1, math.ceil(s.ldap_timeout_s))
        server = Server(s.ldap_url, use_ssl=s.ldap_url.lower().startswith("ldaps://"), tls=trust,
                        connect_timeout=timeout)
        return Connection(server, user=user, password=password, receive_timeout=timeout, raise_exceptions=False)

    def check(self) -> str:
        """Verbindungstest: mit dem Dienstkonto anmelden und die Suchbasis lesen. Blockiert (Netzwerk)."""
        s = self.settings
        conn = self._connect(s.ldap_bind_dn, s.ldap_bind_password)
        try:
            if not conn.bind():
                raise RuntimeError("Das Dienstkonto wurde abgelehnt (Name oder Kennwort falsch, oder der Server ist "
                                   "nicht erreichbar).")
            if not conn.search(s.ldap_base_dn, "(objectClass=*)", search_scope="BASE", attributes=["objectClass"]):
                raise RuntimeError("Die Suchbasis gibt es nicht oder das Dienstkonto darf sie nicht lesen.")
        finally:
            conn.unbind()
        return "Dienstkonto angemeldet, Suchbasis gefunden."

    def groups(self) -> list[tuple[str, str]]:
        """Gruppen unter der Suchbasis zur Auswahl: (Schlüssel, Name), gelesen mit dem Dienstkonto. Der Schlüssel ist
        der Name klein geschrieben, so wie ihn die Anmeldung aus memberOf liest (group_name). Blockiert (Netzwerk)."""
        s = self.settings
        conn = self._connect(s.ldap_bind_dn, s.ldap_bind_password)
        found: dict[str, str] = {}
        try:
            if not conn.bind():
                raise RuntimeError("Anmeldung des Dienstkontos am Verzeichnis fehlgeschlagen")
            cookie = None
            for _ in range(GROUP_PAGES):
                conn.search(s.ldap_base_dn, GROUP_FILTER, attributes=["cn"], paged_size=500, paged_cookie=cookie)
                for entry in conn.entries:
                    name = entry.entry_dn.split(",", 1)[0].split("=", 1)[-1].strip()
                    if name:
                        found.setdefault(name.lower(), name)
                controls = (conn.result or {}).get("controls") or {}
                cookie = ((controls.get(PAGED) or {}).get("value") or {}).get("cookie")
                if not cookie:
                    break
        finally:
            conn.unbind()
        return sorted(found.items(), key=lambda group: group[1].lower())

    def authenticate(self, username: str, password: str) -> ExternalIdentity | None:
        """Liefert den Benutzer, wenn Name und Kennwort stimmen, sonst None. Blockiert (Netzwerk)."""
        # Ohne Kennwort meldet LDAP "anonym" an und hätte Erfolg; das darf nie als Anmeldung gelten
        if not username.strip() or not password:
            return None
        found = self._find(username)
        if found is None:
            return None
        identity, dn, _ = found
        check = self._connect(dn, password)
        try:
            if not check.bind():
                return None
        finally:
            check.unbind()
        return identity

    def lookup(self, username: str) -> ExternalIdentity | None:
        """Der Benutzer zu einem Anmeldenamen, ohne Kennwort: für die Anmeldung über Kerberos, wo das Ticket den
        Namen schon bewiesen hat. None, wenn unbekannt, nicht eindeutig oder im Verzeichnis deaktiviert (ein
        Ticket gilt noch Stunden, nachdem das Konto gesperrt wurde). Blockiert (Netzwerk)."""
        if not username.strip():
            return None
        found = self._find(username)
        if found is None or found[2]:
            return None
        return found[0]

    def account(self, username: str) -> tuple[ExternalIdentity, bool] | None:
        """Der Benutzer zu einem Anmeldenamen und ob er im Verzeichnis deaktiviert ist, ohne Kennwort: zum
        Auffrischen eines Kontos, das sich über Microsoft 365 angemeldet hat (B-56). None: unbekannt oder nicht
        eindeutig. Blockiert (Netzwerk)."""
        if not username.strip():
            return None
        found = self._find(username)
        return None if found is None else (found[0], found[2])

    def _find(self, username: str) -> tuple[ExternalIdentity, str, bool] | None:
        """(Benutzer, Eintrag im Verzeichnis, deaktiviert) zum Anmeldenamen, gesucht mit dem Dienstkonto."""
        from ldap3.utils.conv import escape_filter_chars

        s = self.settings
        search = self._connect(s.ldap_bind_dn, s.ldap_bind_password)
        try:
            if not search.bind():
                raise RuntimeError("Anmeldung des Dienstkontos am Verzeichnis fehlgeschlagen")
            search.search(s.ldap_base_dn, s.ldap_user_filter.format(username=escape_filter_chars(username.strip())),
                          attributes=ATTRIBUTES, size_limit=2)
            if len(search.entries) != 1:  # unbekannt oder nicht eindeutig
                return None
            entry = search.entries[0]
            attributes = entry.entry_attributes_as_dict
            dn = entry.entry_dn
            own_sid, sids = self._sids(search, dn)
        finally:
            search.unbind()

        def first(name: str) -> str | None:
            value = attributes.get(name) or []
            return str(value[0]) if value else None

        try:
            disabled = bool(int(first("userAccountControl") or 0) & ACCOUNT_DISABLED)
        except ValueError:
            disabled = False
        return ExternalIdentity(
            provider="ldap",
            external_id=first("objectGUID") or dn.lower(),
            username=first("sAMAccountName") or first("userPrincipalName") or first("cn") or username,
            display_name=first("displayName") or first("cn") or username,
            email=first("mail"),
            groups=tuple(sorted({group_name(str(g)) for g in attributes.get("memberOf") or []})),
            group_dns=tuple(sorted({str(g).lower() for g in attributes.get("memberOf") or []})),
            sids=sids,
            sid=own_sid,
        ), dn, disabled

    @staticmethod
    def _sids(conn, dn: str) -> tuple[str | None, tuple[str, ...]]:
        """Windows-Kennungen des Benutzers für Freigaben mit Rechten je Datei: objectSid und tokenGroups (alle
        Sicherheitsgruppen, auch über mehrere Stufen; Active Directory liefert sie nur bei einer Suche genau auf
        dem Eintrag). Andere Verzeichnisse kennen beides nicht: dann keine Kennungen. Erster Wert: die eigene."""
        try:
            conn.search(dn, "(objectClass=*)", search_scope="BASE", attributes=["objectSid", "tokenGroups"])
            if len(conn.entries) != 1:
                return None, ()
            found = conn.entries[0].entry_attributes_as_dict
            raw = conn.response[0].get("raw_attributes", {}) if getattr(conn, "response", None) else {}
        except Exception as exc:
            log.warning("Windows-Kennungen nicht lesbar", extra={"error_type": type(exc).__name__})
            return None, ()

        def values(name: str) -> list:
            return list(raw.get(name) or found.get(name) or [])

        own = values("objectSid")
        sids = account_sids(own[0] if own else None, values("tokenGroups"))
        return (sid_text(own[0]) if own else None), sids
