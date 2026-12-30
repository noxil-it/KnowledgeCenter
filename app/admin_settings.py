"""Einstellungen, die Administratoren in der Verwaltung ändern: Adresse der Anwendung, Anmeldung über das
Unternehmensverzeichnis, E-Mail-Versand und KI-Anbindung.

.env liefert die Startwerte. Gespeichertes steht in der Tabelle settings und gilt danach statt .env; Kennwörter
und Schlüssel liegen dort verschlüsselt (shared.secretbox). Nach dem Speichern baut die App die betroffenen
Dienste neu auf, ein Neustart ist nicht nötig.
"""

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from itertools import zip_longest
from urllib.parse import urlsplit

from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app import audit, design, notify, phones
from app.ai.clients import AiClients
from app.ai.queue import LlmQueue
from app.auth.kerberos import KEYTAB_NAME, KerberosLogin
from app.auth.ldap import LdapAuthenticator
from app.auth.oidc import OidcClient
from app.config import Settings
from app.notify import Mailer
from shared.overrides import apply, coerce, decode_rows
from shared.secretbox import SecretBox

log = logging.getLogger("kc.settings")

# Standardgruppe für Konten aus dem Verzeichnis; die Vorlage zeigt die Namen, wie die Verwaltung sie genannt hat
ROLE_CHOICES = (("leser", "Leser"), ("redakteur", "Redakteure"), ("admin", "Administratoren"),
                ("", "keine – Anmeldung ablehnen"))


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: str = "text"  # text, url, password, bool, int, select
    help: str = ""
    placeholder: str = ""
    options: tuple[tuple[str, str], ...] = ()
    group: str = ""  # Zwischenüberschrift im Formular; Felder derselben Gruppe stehen zusammen
    advanced: bool = False  # steht im Formular unter „Erweitert“

    @property
    def secret(self) -> bool:
        return self.kind == "password"

    @property
    def short(self) -> str:
        """Beschriftung unter der Zwischenüberschrift der Gruppe: ohne den vorangestellten Namen der Gruppe."""
        return self.label.split(": ", 1)[-1] if self.group else self.label


@dataclass(frozen=True)
class Area:
    key: str
    title: str
    fields: tuple[Field, ...]
    testable: bool = True

    @property
    def keys(self) -> list[str]:
        return [f.key for f in self.fields]

    @property
    def blocks(self) -> list[tuple[str, list[Field]]]:
        """Felder des Formulars ohne die erweiterten, in der Reihenfolge der Gruppen: [(Überschrift, Felder)]."""
        found: dict[str, list[Field]] = {}
        for f in self.fields:
            if not f.advanced:
                found.setdefault(f.group, []).append(f)
        return list(found.items())

    @property
    def advanced(self) -> list[Field]:
        return [f for f in self.fields if f.advanced]


MODULE_AREA = "berechtigungsantraege"  # Bereich mit den Angaben, die nur das gleichnamige Modul nutzt (C-302)

AREAS: tuple[Area, ...] = (
    Area("allgemein", "Adresse der Anwendung",
         (Field("app_base_url", "Adresse", "url", placeholder="https://wissen.firma.example"),), testable=False),
    Area("oidc", "Anmeldung über Microsoft 365 (OpenID Connect)",
         (Field("m365_setup_client_id", "Einrichtungs-App: Anwendungs-ID",
                help="Nur für „Mit Microsoft einrichten“.",
                placeholder="00000000-0000-0000-0000-000000000000", advanced=True),
          Field("oidc_issuer", "Aussteller", "url", placeholder="https://login.microsoftonline.com/<Mandant>/v2.0"),
          Field("oidc_client_id", "Client-ID (Anwendungs-ID)"),
          Field("oidc_client_secret", "Geheimer Clientschlüssel", "password"),
          Field("oidc_login", "Anmeldung über Microsoft 365", "bool",
                help="Aus: nur angebunden (Teams, Telefonliste, Dateien), keine Anmeldung und keine Konten von dort."),
          Field("oidc_label", "Beschriftung der Schaltfläche", advanced=True),
          Field("oidc_scopes", "Bereiche (scopes)", advanced=True),
          Field("oidc_groups_claim", "Feld mit den Gruppen im Token", help="Bei Entra ID „groups“ oder „roles“.",
                advanced=True),
          Field("oidc_admin_groups", "Verzeichnisgruppen für Administratoren",
                help="Kommagetrennt, bei Entra ID die Objekt-IDs."),
          Field("oidc_editor_groups", "Verzeichnisgruppen für Redakteure", help="Kommagetrennt."),
          Field("oidc_default_role", "Ohne passende Verzeichnisgruppe", "select", options=ROLE_CHOICES))),
    Area("m365dateien", "Dateien aus Microsoft 365",
         (Field("m365_index_sharepoint", "SharePoint und Teams indexieren", "bool"),
          Field("m365_index_onedrive", "OneDrive aller Benutzer indexieren", "bool"),
          Field("m365_exclude_sites", "Ausgenommene Seiten",
                help="Teile von Adresse oder Name, kommagetrennt."),
          Field("m365_exclude_users", "Ausgenommene Benutzer (OneDrive)",
                help="Teile von Anmeldename, E-Mail oder Name, kommagetrennt."),
          Field("m365_max_file_mb", "Größte Datei (MB)", "int"),
          Field("m365_sync_minutes", "Abgleich alle … Minuten", "int", help="0: nur auf Knopfdruck."))),
    Area("organigramm", "Organigramm",
         (Field("org_source", "Personen und Abteilungen aus", "select",
                options=(("", "nur von Hand"), ("m365", "Microsoft 365"), ("ldap", "Active Directory"))),
          Field("org_sync_time", "Täglicher Abgleich um", "time", help="Ortszeit des Servers. Leer: nur auf Knopfdruck."),
          Field("org_exclude_users", "Nicht aufnehmen: Benutzer", placeholder="admin, test",
                help="Teile von Anmeldename, E-Mail oder Name, kommagetrennt."),
          Field("org_exclude_unlicensed", "Konten ohne Lizenz nicht aufnehmen (Microsoft 365)", "bool"))),
    Area("dateneigentuemer", "Dateneigentümer",
         (Field("owners_m365", "Teams, Gruppen und SharePoint-Seiten aus Microsoft 365 abgleichen", "bool"),
          Field("owners_sync_time", "Täglicher Abgleich um", "time",
                help="Ortszeit des Servers. Leer: nur auf Knopfdruck."),
          Field("owners_recert_months", "Rezertifizierung der Zugriffe alle … Monate", "int", help="0: aus."))),
    # Gruppen der Verzeichnisse, die sich in Anträgen wählen lassen (C-302): Datengrundlage der Antragsformulare
    # und des Moduls Berechtigungsanträge. Was nur das Modul braucht, steht im Bereich danach.
    Area("berechtigungsgruppen", "Berechtigungsgruppen",
         (Field("permreq_ad", "Active Directory: Gruppen abgleichen", "bool"),
          Field("permreq_m365", "Microsoft 365: Teams und Microsoft-365-Gruppen abgleichen", "bool",
                help="Nur zusammen mit dem Abgleich aus Microsoft 365 unter Dateneigentümer."),
          Field("permreq_ad_bases", "Organisationseinheiten mit den Berechtigungsgruppen", "units",
                help="Eine je Zeile. Leer: die Suchbasis der Anmeldung.",
                placeholder="OU=Gruppen,DC=firma,DC=local"),
          Field("permreq_ad_subtree", "Untergeordnete Organisationseinheiten einschließen", "bool"),
          Field("permreq_owner_source", "Wer entscheidet", "select",
                options=(("verzeichnis", "Verzeichnis: „Verwaltet von“ bzw. Besitzer der Gruppe"),
                         ("modul", "Dateneigentümer: erster Eintrag am Ort der Gruppe"))),
          Field("permreq_sync_time", "Täglicher Abgleich um", "time",
                help="Ortszeit des Servers. Leer: nur auf Knopfdruck."),
          Field("permreq_hide", "Nicht zur Auswahl", "lines", help="Muster mit * und ?, eins je Zeile.",
                advanced=True),
          Field("permreq_never", "Nie beantragbar", "lines", help="Muster mit * und ?, eins je Zeile.",
                advanced=True),
          Field("permreq_companion", "Wird mit beantragt", "lines",
                help="Endung des Namens, eine je Zeile.", advanced=True),
          Field("permreq_rename", "Anzeigename", "pairs",
                help="Der ganze Name oder ein Teil davon.", advanced=True))),
    # Nur für das Modul Berechtigungsanträge; die Seite zeigt den Bereich, solange das Modul nicht aus ist.
    # Antragsformulare regeln dasselbe je Formular (eigene Fragen, Erinnerung je Schritt, Löschfrist).
    Area(MODULE_AREA, "Modul Berechtigungsanträge",
         (Field("permreq_new_fields", "Neuer Benutzer: weitere Angaben", "fields",
                help="Vorname und Nachname stehen immer da."),
          Field("permreq_remind_days", "Erinnern nach … Tagen", "int", help="0: aus."),
          Field("permreq_keep_months", "Abgeschlossene Anträge löschen nach … Monaten", "int", help="0: nie.")),
         testable=False),
    Area("intranet", "Intranet",
         (Field("news_feedback", "Nachrichten: „Gefällt mir“ und Kommentare", "bool"),), testable=False),
    Area("itinfrastruktur", "IT-Infrastruktur",
         (Field("it_reports", "Anwender können Störungen melden", "bool"),), testable=False),
    Area("ldap", "Anmeldung über Active Directory (LDAP)",
         (Field("ldap_url", "Adresse des Servers", "url", placeholder="ldaps://dc01.firma.local:636"),
          Field("ldap_bind_dn", "Dienstkonto", placeholder="CN=KnowledgeCenter,CN=Users,DC=firma,DC=local"),
          Field("ldap_bind_password", "Kennwort des Dienstkontos", "password"),
          Field("ldap_base_dn", "Suchbasis", placeholder="DC=firma,DC=local"),
          Field("ldap_user_filter", "Filter für Benutzer", help="{username} steht für den eingegebenen Namen.",
                advanced=True),
          Field("ldap_admin_groups", "Verzeichnisgruppen für Administratoren",
                help="Namen (CN), kommagetrennt – oder ganze Einträge (CN=…,OU=…,DC=…), mit Semikolon getrennt."),
          Field("ldap_editor_groups", "Verzeichnisgruppen für Redakteure",
                help="Namen (CN), kommagetrennt – oder ganze Einträge (CN=…,OU=…,DC=…), mit Semikolon getrennt."),
          Field("ldap_default_role", "Ohne passende Verzeichnisgruppe", "select", options=ROLE_CHOICES),
          Field("ldap_tls_verify", "Zertifikat des Servers prüfen", "bool",
                help="Nur zum Testen ausschalten.", advanced=True))),
    Area("kerberos", "Anmeldung ohne Eingabe (Kerberos)",
         (Field("kerberos_enabled", "Mit der Windows-Sitzung anmelden", "bool",
                help=f"Braucht die Anmeldung über Active Directory und die Schlüsseltabelle {KEYTAB_NAME}."),)),
    Area("mitteilungen", "Mitteilungen",
         (Field("notify_mode", "Mitteilungen an alle", "select", options=notify.MODES,
                help="Für die Einrichtung. Anmeldecodes und die Testmitteilung gehen immer."),), testable=False),
    Area("email", "E-Mail-Versand",
         (Field("smtp_host", "Server", placeholder="smtp.firma.example"),
          Field("smtp_port", "Port", "int"),
          Field("smtp_starttls", "Verschlüsselung mit STARTTLS (meist Port 587)", "bool"),
          Field("smtp_ssl", "Verschlüsselung von Anfang an (SSL/TLS, meist Port 465)", "bool"),
          Field("smtp_user", "Benutzer", help="Leer, wenn der Server ohne Anmeldung annimmt."),
          Field("smtp_password", "Kennwort", "password"),
          Field("smtp_from", "Absender", placeholder="wissen@firma.example"))),
    Area("ki", "KI-Anbindung",
         (Field("embed_base_url", "Bedeutungssuche (Embedding): Adresse", "url", placeholder="http://embed:80",
                group="Bedeutungssuche"),
          Field("embed_api", "Bedeutungssuche: Schnittstelle", "select", group="Bedeutungssuche",
                options=(("tei", "Text Embeddings Inference"), ("openai", "OpenAI-kompatibel (/v1/embeddings)"))),
          Field("embed_model", "Bedeutungssuche: Modell", group="Bedeutungssuche",
                help="1024 Werte je Vektor; ein Wechsel rechnet alle neu."),
          Field("embed_api_key", "Bedeutungssuche: Schlüssel", "password", group="Bedeutungssuche"),
          Field("rerank_base_url", "Reranker: Adresse", "url", placeholder="http://rerank:80", group="Reranker"),
          Field("rerank_api_key", "Reranker: Schlüssel", "password", group="Reranker"),
          Field("llm_base_url", "Antwort-KI: Adresse", "url", placeholder="http://ki-server:8080", group="Antwort-KI"),
          Field("llm_model", "Antwort-KI: Modell", group="Antwort-KI"),
          Field("llm_api_key", "Antwort-KI: Schlüssel", "password", group="Antwort-KI"),
          Field("llm_external", "Antwort-KI läuft außer Haus", "bool",
                help="Die Oberfläche zeigt dann „extern erzeugt“.", advanced=True),
          Field("llm_provider_name", "Antwort-KI: Name des Anbieters", help="Steht neben der Antwort.", advanced=True),
          Field("llm_extra_body", "Antwort-KI: zusätzliche Felder (JSON)",
                placeholder='{"chat_template_kwargs": {"enable_thinking": false}}', advanced=True),
          Field("llm_parallel", "Antwort-KI: Antworten gleichzeitig", "int", advanced=True))),
    Area("virenschutz", "Virenprüfung der Uploads",
         (Field("virus_scan", "Uploads auf Schadsoftware prüfen (ClamAV)", "bool",
                help="Ist ClamAV dann nicht erreichbar, werden Uploads abgelehnt."),
          Field("clamav_host", "ClamAV: Server", placeholder="clamav", advanced=True),
          Field("clamav_port", "ClamAV: Port", "int", advanced=True),
          Field("virus_timeout_s", "Höchstdauer je Datei (Sekunden)", "int", advanced=True))),
    Area("konten", "Benutzer aus dem Verzeichnis",
         (Field("account_import", "Neue Benutzer automatisch anlegen", "bool",
                help="Beim Abgleich der Konten, aus Microsoft 365 und Active Directory."),
          Field("directory_photos", "Profilbilder übernehmen", "bool",
                help="Für Telefonliste und Organigramm, beim Abgleich. Ausschalten löscht die Bilder.")), testable=False),
    Area("zweifaktor", "Zwei-Faktor-Anmeldung",
         (Field("totp_required", "Pflicht für lokale Konten", "bool",
                help="Konten aus dem Verzeichnis schützt der Anmeldedienst."),
          Field("totp_mail_fallback", "Code per E-Mail als Ersatz erlauben", "bool",
                help="Wenn Telefon oder Schlüssel fehlen; braucht den E-Mail-Versand.")), testable=False),
)
AREAS_BY_KEY = {area.key: area for area in AREAS}
# Eigene Seite statt Anbindungen: Verwaltung › Telefonliste
PHONE_AREA = Area("telefonliste", "Telefonliste", (
    Field("phone_m365", "Microsoft 365", "bool"),
    Field("phone_ldap", "Active Directory", "bool"),
    Field("phone_prefer", "Konto in beiden Quellen: Vorrang hat", "select",
          options=(("m365", "Microsoft 365"), ("ldap", "Active Directory"))),
    Field("phone_sync_minutes", "Abgleich alle … Minuten", "int", help="0: nur auf Knopfdruck."),
    Field("phone_ext_digits", "Länge der Durchwahl", "int"),
    Field("phone_ext_source", "Durchwahl ermitteln aus", "select",
          options=(("ziffern", "den letzten Ziffern der Festnetznummer"),
                   ("ipphone", "Feld ipPhone aus dem Active Directory, sonst letzte Ziffern"))),
    Field("phone_sort", "Sortierung", "select",
          options=(("durchwahl", "Durchwahl"), ("name", "Name"), ("abteilung", "Abteilung"))),
    Field("phone_group_sites", "Nach Standort gruppieren", "bool"),
    Field("phone_hide_mobile", "Mitarbeitende dürfen ihre Mobilnummer ausblenden", "bool"),
    Field("phone_print", "Drucken und PDF erlauben", "bool"),
    Field("phone_teams", "Chat in Teams anbieten", "bool"),
    Field("phone_presence", "Status aus Teams anzeigen", "bool"),
    Field("phone_exclude_group", "Nicht anzeigen: Mitglieder der Gruppe", placeholder="Telefonliste ausblenden"),
    *(Field(f"phone_attr_{source}_{name}", f"{label}: Feld in {where}", placeholder=" oder ".join(default))
      for name, label, m365, ldap in phones.MAPPED
      for source, where, default in (("m365", "Microsoft 365", (m365,)), ("ldap", "Active Directory", ldap))),
    Field("phone_columns", "Spalten der Liste"),
), testable=False)
# Eigene Seite: Verwaltung › Design
DESIGN_AREA = Area("design", "Design", (
    Field("design_accent", "Akzentfarbe", placeholder=design.DEFAULT_ACCENT),
    Field("design_button", "Schaltflächen", placeholder=""),
    Field("design_sidebar", "Seitenleiste", placeholder=design.DEFAULT_SIDEBAR),
    Field("design_font", "Schrift", "select", options=design.FONTS),
    Field("design_heading_font", "Schrift der Überschriften", "select", options=design.HEADING_FONTS),
), testable=False)
# Auf den Seiten der E-Mail-Vorlagen gespeichert (C-174): gilt für alle E-Mails
MAIL_FOOTER_AREA = Area("mailschluss", "Schluss der E-Mails", (Field("mail_footer", "Schluss der E-Mails", "lines"),),
                        testable=False)
MAIL_FOOTER_MAX = 500
# Im Bearbeiten-Modus der Startseite gespeichert
START_AREA = Area("start", "Startseite", (Field("start_layout", "Felder der Startseite"),), testable=False)
# Eigene Seite: Verwaltung › Wartung
MAINTENANCE_AREA = Area("wartung", "Sicherung und Wartung", (
    Field("backup_hours", "Automatische Sicherung alle … Stunden", "int", help="0: aus."),
    Field("backup_keep", "Automatische Sicherungen aufbewahren", "int"),
    Field("maintenance_hours", "Datenbank optimieren alle … Stunden", "int", help="0: aus."),
), testable=False)
# Eigene Seite: Verwaltung › Wartung, Karte „Externes Ziel“ (app/offsite.py)
OFFSITE_AREA = Area("sicherungsziel", "Externes Ziel der Sicherung", (
    Field("backup_target", "Art", "select", options=(("", "aus"), ("smb", "SMB-Freigabe"), ("sftp", "SFTP-Server"),
                                                      ("s3", "S3-Speicher"))),
    Field("backup_target_location", "Adresse",
          placeholder=r"\\server\freigabe\ordner · sftp://server/ordner · https://endpunkt/bucket/ordner"),
    Field("backup_target_user", "Benutzer", help="S3: Zugriffsschlüssel."),
    Field("backup_target_password", "Kennwort", "password", help="S3: geheimer Schlüssel."),
    Field("backup_passphrase", "Kennwort der Verschlüsselung", "password", help="Leer: unverschlüsselt."),
    Field("backup_target_keep", "Automatische Sicherungen am Ziel aufbewahren", "int", help="0: nie löschen."),
    Field("backup_target_region", "Region (nur S3)", placeholder="us-east-1", advanced=True),
    Field("backup_target_hostkey", "Fingerabdruck des SFTP-Servers", placeholder="SHA256:…", advanced=True),
), testable=False)
# Eigene Seite: Verwaltung › Protokoll (gelöscht wird beim Optimieren der Wartung)
AUDIT_AREA = Area("protokoll", "Protokoll", (
    Field("audit_retention_days", "Aufbewahren … Tage", "int", help="0: unbegrenzt."),
), testable=False)
# Eigene Seite: Verwaltung › Benutzer und Rechte › API-Schlüssel (app/ratelimit.py)
API_AREA = Area("schnittstelle", "Grenzen der Schnittstelle", (
    Field("api_limit_per_minute", "Anfragen je Minute und Schlüssel", "int", help="0: unbegrenzt."),
    Field("api_limit_search_per_minute", "Suchanfragen je Minute und Schlüssel", "int", help="0: unbegrenzt."),
    Field("api_auth_failures", "Ungültige Schlüssel je Minute und Adresse", "int", help="0: nicht zählen."),
    Field("api_auth_lock_minutes", "Danach Pause in Minuten", "int"),
    Field("api_key_login_days", "Schlüssel eines Verzeichniskontos ruht nach … Tagen ohne Anmeldung", "int",
          help="0: nie."),
), testable=False)
FIELDS = {f.key: f for area in (*AREAS, PHONE_AREA, DESIGN_AREA, MAIL_FOOTER_AREA, START_AREA, MAINTENANCE_AREA,
                                OFFSITE_AREA, AUDIT_AREA, API_AREA)
          for f in area.fields}
EDITABLE_KEYS = set(FIELDS)
# Von der Einrichtung über Microsoft gespeichert; werden mit geladen, aber nicht im Formular geändert
M365_STATE_KEYS = ("m365_tenant_id", "m365_app_object_id", "m365_secret_key_id", "m365_secret_expires")
LOADED_KEYS = EDITABLE_KEYS | set(M365_STATE_KEYS)
GROUP_PICKER_KEYS = ("oidc_admin_groups", "oidc_editor_groups")


GUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


class SettingsError(ValueError):
    """Ungültige Eingabe, mit einer Meldung für die Oberfläche."""


# --- Laden und anwenden ---------------------------------------------------------------------------

async def stored_rows(conn: AsyncConnection) -> list:
    return (await conn.execute(text("SELECT key, value, secret, updated_at FROM settings ORDER BY key"))).all()


async def effective_settings(engine: AsyncEngine, base: Settings, box: SecretBox) -> Settings:
    async with engine.connect() as conn:
        rows = await stored_rows(conn)
    return apply(base, decode_rows([(r.key, r.value, r.secret) for r in rows], box, LOADED_KEYS))


def rebuild_services(app: FastAPI, settings: Settings) -> None:
    """Dienste, die Einstellungen beim Anlegen übernehmen, mit den neuen Werten neu anlegen."""
    state = app.state
    previous = getattr(state, "settings", None)
    state.settings = settings
    state.status_cache = None  # die Übersicht prüft die Dienste mit den neuen Werten neu (app.status)
    state.mailer = Mailer(settings)
    notify.set_mode(settings.notify_mode)
    state.ai = AiClients.from_settings(state.http, settings)
    state.oidc = OidcClient(state.http, settings)
    state.ldap = LdapAuthenticator(settings)
    state.kerberos = KerberosLogin(settings)
    if previous is None or previous.llm_parallel != settings.llm_parallel or not hasattr(state, "llm_queue"):
        state.llm_queue = LlmQueue(settings.llm_parallel)


async def reload_settings(app: FastAPI) -> Settings:
    settings = await effective_settings(app.state.engine, app.state.base_settings, app.state.box)
    rebuild_services(app, settings)
    return settings


# --- Anzeige --------------------------------------------------------------------------------------

def display_value(settings: Settings, key: str) -> str:
    value = getattr(settings, key)
    if isinstance(value, bool):
        return "true" if value else "false"
    return "" if value is None else str(value)


async def page_state(conn: AsyncConnection, settings: Settings) -> dict:
    """Je Einstellung: Wert für das Formular (nie bei Kennwörtern), ob gesetzt und woher er kommt."""
    stored = {r.key: r for r in await stored_rows(conn)}
    values = {}
    for key, f in FIELDS.items():
        current = display_value(settings, key)
        values[key] = {
            "value": "" if f.secret else current,
            "is_set": bool(current),
            "source": "Verwaltung" if key in stored else ".env",
            "updated_at": stored[key].updated_at if key in stored else None,
        }
    return {"values": values}


# --- Prüfen und speichern -------------------------------------------------------------------------

def _check_value(f: Field, value, settings: Settings) -> None:
    if f.kind == "url" and value:
        schemes = ("ldap://", "ldaps://") if f.key == "ldap_url" else ("http://", "https://")
        if not value.lower().startswith(schemes) or any(c.isspace() for c in value):
            raise SettingsError(f"{f.label}: Die Adresse muss mit {' oder '.join(schemes)} beginnen.")
    if f.kind == "select" and value not in {o[0] for o in f.options}:
        raise SettingsError(f"{f.label}: unbekannte Auswahl.")
    if f.key in ("smtp_port", "clamav_port") and not 1 <= value <= 65535:
        raise SettingsError("Port: Bitte eine Zahl von 1 bis 65535.")
    if f.key == "clamav_host" and (not value or any(c.isspace() or c in "/:@" for c in value) or len(value) > 253):
        raise SettingsError("ClamAV: Server: Bitte den Namen oder die Adresse des Servers angeben (ohne Port).")
    if f.key == "virus_timeout_s" and not 5 <= value <= 3600:
        raise SettingsError("Höchstdauer je Datei: Bitte eine Zahl von 5 bis 3600 Sekunden.")
    if f.key == "m365_max_file_mb" and not 1 <= value <= 1024:
        raise SettingsError("Größte Datei: Bitte eine Zahl von 1 bis 1024.")
    if f.kind == "time" and value and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value):
        raise SettingsError(f"{f.label}: Bitte eine Uhrzeit wie 02:00 angeben.")
    if f.key in ("backup_hours", "maintenance_hours") and not 0 <= value <= 720:
        raise SettingsError(f"{f.label}: Bitte eine Zahl von 0 bis 720.")
    if f.key == "audit_retention_days" and not 0 <= value <= 3650:
        raise SettingsError(f"{f.label}: Bitte eine Zahl von 0 bis 3650.")
    if f.key == "permreq_remind_days" and not 0 <= value <= 365:
        raise SettingsError("Erinnern: Bitte eine Zahl von 0 bis 365 Tagen.")
    if f.key == "permreq_keep_months" and not 0 <= value <= 240:
        raise SettingsError("Abgeschlossene Anträge löschen: Bitte eine Zahl von 0 bis 240 Monaten.")
    if f.key == "permreq_ad_bases" and any("=" not in line for line in value.splitlines() if line.strip()):
        raise SettingsError("Organisationseinheiten: Erwartet wird je Zeile ein Eintrag wie OU=Gruppen,DC=firma,DC=local.")
    if f.key == "permreq_rename" and value:
        from app.permgroups import rename_pairs

        try:
            rename_pairs(value)
        except ValueError as exc:
            raise SettingsError(f"Anzeigename: Bei „{str(exc).strip(' =>')}“ fehlt eines der beiden Felder.") from None
    if f.key == "permreq_new_fields":
        from app.permreq import parse_new_fields

        try:
            parse_new_fields(value)
        except ValueError as exc:
            raise SettingsError(f"Neuer Benutzer: {exc}") from None
    if f.key == "owners_recert_months" and not 0 <= value <= 120:
        raise SettingsError("Rezertifizierung: Bitte eine Zahl von 0 bis 120 Monaten.")
    if f.key in ("api_limit_per_minute", "api_limit_search_per_minute") and not 0 <= value <= 100_000:
        raise SettingsError(f"{f.label}: Bitte eine Zahl von 0 bis 100000.")
    if f.key == "api_auth_failures" and not 0 <= value <= 1000:
        raise SettingsError(f"{f.label}: Bitte eine Zahl von 0 bis 1000.")
    if f.key == "api_auth_lock_minutes" and not 1 <= value <= 1440:
        raise SettingsError("Pause: Bitte eine Zahl von 1 bis 1440 Minuten.")
    if f.key == "api_key_login_days" and not 0 <= value <= 3650:
        raise SettingsError("Ruhen ohne Anmeldung: Bitte eine Zahl von 0 bis 3650 Tagen.")
    if f.key == "backup_target_keep" and not 0 <= value <= 365:
        raise SettingsError("Am Ziel aufbewahren: Bitte eine Zahl von 0 bis 365.")
    if f.key == "backup_target_hostkey" and value and not re.fullmatch(r"SHA256:[A-Za-z0-9+/]{43}", value):
        raise SettingsError("Fingerabdruck: Erwartet wird die Schreibweise SHA256:… (43 Zeichen).")
    if f.key == "backup_keep" and not 1 <= value <= 365:
        raise SettingsError("Aufbewahren: Bitte eine Zahl von 1 bis 365.")
    if f.key == "phone_sync_minutes" and not 0 <= value <= 1440:
        raise SettingsError("Abgleich: Bitte eine Zahl von 0 bis 1440 Minuten.")
    if f.key == "phone_ext_digits" and not 1 <= value <= 6:
        raise SettingsError("Länge der Durchwahl: Bitte eine Zahl von 1 bis 6.")
    if f.key.startswith("phone_attr_") and value and (reason := phones.attribute_error(value)):
        raise SettingsError(f"{f.label}: {reason}")
    if f.key == "phone_columns" and value:
        known = {column[0] for column in phones.COLUMNS}
        if any(part.strip() not in known for part in value.split(",")):
            raise SettingsError("Spalten der Liste: unbekannte Spalte.")
    if f.key == "m365_sync_minutes" and not 0 <= value <= 10080:
        raise SettingsError("Abgleich: Bitte eine Zahl von 0 bis 10080 Minuten.")
    if f.key == "llm_parallel" and not 1 <= value <= 16:
        raise SettingsError("Antworten gleichzeitig: Bitte eine Zahl von 1 bis 16.")
    if f.key == "llm_extra_body" and value:
        try:
            parsed = json.loads(value)
        except ValueError:
            raise SettingsError("Zusätzliche Felder: Das ist kein gültiges JSON.") from None
        if not isinstance(parsed, dict):
            raise SettingsError("Zusätzliche Felder: Erwartet wird ein JSON-Objekt in geschweiften Klammern.")
    if f.key == "m365_setup_client_id" and value and not GUID.fullmatch(value):
        raise SettingsError(f"{f.label}: Erwartet wird eine Kennung wie 00000000-0000-0000-0000-000000000000.")
    if f.key == "mail_footer" and len(value) > MAIL_FOOTER_MAX:
        raise SettingsError(f"Schluss der E-Mails: höchstens {MAIL_FOOTER_MAX} Zeichen.")
    if f.key == "ldap_user_filter" and value and "{username}" not in value:
        raise SettingsError("Filter für Benutzer: {username} fehlt.")


def read_form(area: Area, form, settings: Settings) -> dict[str, str]:
    """Formularwerte des Bereichs als Text, geprüft. Leere Kennwortfelder heißen: unverändert lassen."""
    values: dict[str, str] = {}
    for f in area.fields:
        if f.secret:
            if form.get(f"{f.key}__loeschen") == "on":
                values[f.key] = ""
            elif form.get(f.key):
                values[f.key] = str(form.get(f.key))
            continue
        if f.kind == "int" and f.key not in form:
            continue  # das Formular kennt das Feld nicht (ältere Seite, Schnittstelle): unverändert lassen
        if f.kind == "bool":
            raw = "true" if form.get(f.key) == "on" else "false"
        elif f.kind == "units" and form.get(f"{f.key}__liste"):
            # Auswahl aus den Organisationseinheiten des Verzeichnisses: je Einheit ein Kästchen mit ihrem Eintrag
            # dazu „Weitere Einträge“: was das Verzeichnis nicht zur Auswahl gibt (Container, andere Domäne)
            picked = [str(v) for v in form.getlist(f.key)] + str(form.get(f"{f.key}__weitere", "")).splitlines()
            seen: dict[str, str] = {}
            for line in picked:
                if line.strip():
                    seen.setdefault(line.strip().lower(), line.strip())
            raw = "\n".join(seen.values())
        elif f.kind == "pairs" and form.get(f"{f.key}__paare"):
            # zwei Felder je Zeile (von, nach); gespeichert wie bisher als Zeilen „von => nach“
            rows = zip_longest(form.getlist(f"{f.key}__von"), form.getlist(f"{f.key}__nach"), fillvalue="")
            raw = "\n".join(f"{' '.join(str(old).split())} => {' '.join(str(new).split())}".strip()
                            for old, new in rows if str(old).strip() or str(new).strip())
        elif f.kind == "fields" and form.get(f"{f.key}__felder"):
            # je Zeile Bezeichnung, Art und Pflicht; gespeichert als Zeilen „Bezeichnung | Art | pflicht“
            rows = zip_longest(form.getlist(f"{f.key}__name"), form.getlist(f"{f.key}__art"),
                               form.getlist(f"{f.key}__pflicht"), fillvalue="")
            raw = "\n".join(" | ".join(filter(None, (" ".join(str(label).replace("|", " ").split()), str(kind).strip(),
                                                      "pflicht" if str(need) == "1" else "")))
                            for label, kind, need in rows if str(label).strip())
        elif f.kind in ("units", "lines", "pairs", "fields"):
            raw = "\n".join(line.strip() for line in str(form.get(f.key, "")).splitlines() if line.strip())
        elif f.key in GROUP_PICKER_KEYS and form.get(f"{f.key}__liste"):
            # Auswahl aus den Gruppen von Microsoft 365: je Gruppe ein Kästchen mit der Objekt-ID
            raw = ",".join(dict.fromkeys(str(v).strip() for v in form.getlist(f.key) if str(v).strip()))
        else:
            raw = str(form.get(f.key, "")).strip()
        try:
            typed = coerce(Settings, f.key, raw)
        except ValueError:
            raise SettingsError(f"{f.label}: ungültiger Wert.") from None
        _check_value(f, typed, settings)
        values[f.key] = raw
    if area.key == "email" and values.get("smtp_ssl") == "true" and values.get("smtp_starttls") == "true":
        raise SettingsError("Bitte nur eine Art der Verschlüsselung wählen: STARTTLS oder SSL/TLS.")
    _keep_secrets_at_their_server(area, values, settings)
    return values


# Kennwort oder Schlüssel -> die Felder, die bestimmen, wohin er geht und wie geschützt: zuerst die Adresse, danach
# was sonst daran hängt (Port, Verschlüsselung, Art des Ziels, gemerkter Fingerabdruck des Servers)
SECRET_SERVERS = {
    "oidc_client_secret": ("oidc_issuer",),
    "ldap_bind_password": ("ldap_url", "ldap_tls_verify", "ldap_ca_file"),
    "smtp_password": ("smtp_host", "smtp_port", "smtp_starttls", "smtp_ssl"),
    "embed_api_key": ("embed_base_url",), "rerank_api_key": ("rerank_base_url",), "llm_api_key": ("llm_base_url",),
    "backup_target_password": ("backup_target_location", "backup_target", "backup_target_hostkey"),
}
_PORTS = {"http": 80, "https": 443, "ldap": 389, "ldaps": 636, "sftp": 22}
_HOST = r"(?:[a-z0-9.\-]+|\[[0-9a-f:]+\])"
_PLAIN_NETLOC = re.compile(_HOST + r"(?::\d{1,5})?")


def endpoint_of(address: str, kind: str = "") -> tuple[str, str, int] | None:
    """(Protokoll, Server, Port), wohin ein Kennwort mit dieser Adresse ginge; None, wenn sie sich nicht eindeutig
    lesen lässt. kind: Art des Sicherungsziels (smb, sftp), sonst leer.

    Gelesen wird die Adresse so, wie der jeweilige Baustein sie liest (shared/smb.py, app/offsite.py), nicht mit
    einer eigenen Zerlegung: Eine Adresse wie „fremd.example?@“ las die frühere Fassung als „kein Server“, der
    SFTP-Baustein aber als fremd.example (B-60). Bei Adressen für HTTP, LDAP und SMTP gilt nur ein schlichter
    Servername mit Port; Benutzerangaben, Rückstriche oder Fragezeichen im Servernamen liest nicht jede Bibliothek
    gleich."""
    address = (address or "").strip()
    if kind == "smb" or (not kind and address.startswith(("\\\\", "//"))):
        from shared import smb

        try:
            return "smb", smb.SmbTarget.parse_location(address)[0].lower(), 445
        except smb.SmbError:
            return None
    if kind == "sftp":
        try:
            parts = urlsplit(address if "://" in address else f"sftp://{address}")
            return (parts.scheme.lower(), parts.hostname.lower(), parts.port or 22) if parts.hostname else None
        except ValueError:
            return None
    if "://" not in address:  # ein Servername allein (SMTP)
        return ("", address.lower(), 0) if re.fullmatch(_HOST, address.lower()) else None
    try:
        parts = urlsplit(address)
        scheme, netloc = parts.scheme.lower(), parts.netloc.lower()
        if not _PLAIN_NETLOC.fullmatch(netloc) or not parts.hostname:
            return None
        return scheme, parts.hostname.lower(), parts.port or _PORTS.get(scheme, 0)
    except ValueError:
        return None


def _keep_secrets_at_their_server(area: Area, values: dict[str, str], settings: Settings) -> None:
    """Ein gespeichertes Kennwort geht nicht an einen anderen Server: Ändert sich der Server und bleibt das
    Kennwortfeld leer, ist es neu einzugeben. Sonst ließe es sich über „Verbindung testen“ oder Speichern an einen
    fremden Server schicken, obwohl die Oberfläche es nie zeigt. Als anderer Server zählt auch derselbe Name mit
    anderem Protokoll oder Port (ein anderer Dienst, oder dieselbe Verbindung unverschlüsselt) und eine Adresse,
    die sich nicht eindeutig lesen lässt; ebenso eine geänderte Verschlüsselung, eine andere Art des Sicherungsziels
    und ein geleerter Fingerabdruck des SFTP-Servers (B-60)."""
    for f in area.fields:
        fields = SECRET_SERVERS.get(f.key)
        if not fields or f.key in values or not getattr(settings, f.key):
            continue
        address, *others = fields
        if address in values:
            new, old = values[address].strip(), display_value(settings, address).strip()
            kinds = ((values.get("backup_target", settings.backup_target), settings.backup_target)
                     if f.key == "backup_target_password" else ("", ""))
            if new and new != old and (endpoint_of(new, kinds[0]) is None
                                       or endpoint_of(new, kinds[0]) != endpoint_of(old, kinds[1])):
                raise SettingsError(f"{f.label}: Der Server hat sich geändert – bitte neu eingeben.")
        for key in others:
            if key in values and coerce(Settings, key, values[key]) != getattr(settings, key):
                raise SettingsError(f"{f.label}: Die Verbindung hat sich geändert (Port, Verschlüsselung oder Art) – "
                                    "bitte neu eingeben.")


def candidate(settings: Settings, values: dict[str, str]) -> Settings:
    """Die Einstellungen, wie sie mit den Formularwerten wären (zum Testen vor dem Speichern)."""
    return apply(settings, values)


@dataclass
class SaveResult:
    changed: list[str] = field(default_factory=list)


async def save_area(conn: AsyncConnection, area: Area, values: dict[str, str], settings: Settings, box: SecretBox,
                    user_id: int) -> SaveResult:
    """Geänderte Werte speichern und die Änderung (ohne Werte) protokollieren."""
    result = SaveResult()
    for key, value in values.items():
        f = FIELDS[key]
        if display_value(settings, key) == value and not f.secret:
            continue
        if f.secret and value and not box.enabled:
            raise SettingsError(f"{f.label}: Kennwörter und Schlüssel lassen sich erst speichern, wenn SETTINGS_KEY "
                                f"in .env steht. {box.problem}")
        stored = box.encrypt(value) if f.secret and value else value
        await conn.execute(
            text("INSERT INTO settings (key, value, secret, updated_at, updated_by) VALUES (:k, :v, :s, now(), :u) "
                 "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, secret = EXCLUDED.secret, "
                 "updated_at = now(), updated_by = EXCLUDED.updated_by"),
            {"k": key, "v": stored, "s": f.secret, "u": user_id},
        )
        result.changed.append(key)
    if result.changed:
        await audit.record(conn, "einstellung.geaendert", user_id, area.title, felder=result.changed)
    return result


async def reset_area(conn: AsyncConnection, area: Area, user_id: int) -> list[str]:
    """Gespeicherte Werte des Bereichs löschen: Danach gilt wieder .env."""
    keys = area.keys + (list(M365_STATE_KEYS) if area.key == "oidc" else [])
    removed = list((await conn.execute(text("DELETE FROM settings WHERE key = ANY(:k) RETURNING key"),
                                       {"k": keys})).scalars())
    if removed:
        await audit.record(conn, "einstellung.geaendert", user_id, f"{area.title} (auf .env zurück)",
                           felder=sorted(removed))
    return removed


# --- Verbindungen testen --------------------------------------------------------------------------

@dataclass
class Check:
    label: str
    ok: bool
    message: str


async def check_area(area: Area, s: Settings, http, ldap: LdapAuthenticator | None = None) -> list[Check]:
    """Mit den (noch nicht gespeicherten) Werten eine Verbindung aufbauen. Nichts wird verändert."""
    if area.key == "oidc":
        return [await _test_oidc(s, http)]
    if area.key == "ldap":
        return [await _test_ldap(s)]
    if area.key == "kerberos":
        return [await _test_kerberos(s)]
    if area.key == "email":
        return [await _test_smtp(s)]
    if area.key == "ki":
        return await _test_ai(s, http)
    if area.key == "m365dateien":
        return [await _test_m365_files(s, http)]
    if area.key == "organigramm":
        return [await _test_org(s, http)]
    if area.key == "virenschutz":
        return await _test_virus(s)
    if area.key == "dateneigentuemer":
        return [await _test_owners(s, http)]
    if area.key == "berechtigungsgruppen":
        return await _test_permreq(s, http, ldap.with_settings(s) if ldap else LdapAuthenticator(s))
    return []


async def _test_virus(s: Settings) -> list[Check]:
    """ClamAV erreichbar, und erkennt es die Testdatei? Geprüft wird auch, wenn die Prüfung (noch) aus ist."""
    from app import virus

    try:
        name, stamp = await virus.version(s)
    except virus.ScanError as exc:
        return [Check("ClamAV", False, f"{s.clamav_host}:{s.clamav_port} {exc}")]
    checks = [Check("ClamAV", True, name + (f", Signaturen vom {stamp:%d.%m.%Y}" if stamp else ""))]
    try:
        await virus.scan_bytes(s, virus.TEST_FILE)
        checks.append(Check("Testdatei", False, "nicht als Schadsoftware erkannt; die Signaturen fehlen oder sind veraltet"))
    except virus.VirusFound as found:
        checks.append(Check("Testdatei", True, f"als Schadsoftware erkannt ({found.name})"))
    except virus.ScanError as exc:
        checks.append(Check("Testdatei", False, str(exc)))
    return checks


async def _test_oidc(s: Settings, http) -> Check:
    label = "Microsoft 365 (OpenID Connect)"
    if not (s.oidc_issuer and s.oidc_client_id):
        return Check(label, False, "Aussteller und Client-ID eintragen.")
    try:
        meta = await OidcClient(http, s).metadata()
    except Exception as exc:
        return Check(label, False, f"Der Anbieter antwortet nicht wie erwartet ({type(exc).__name__}: {str(exc)[:160]}).")
    note = "" if s.app_base_url else " Die Adresse der Anwendung fehlt noch; ohne sie bleibt die Anmeldung aus."
    if not s.oidc_client_secret:
        note += " Der geheime Clientschlüssel fehlt."
    return Check(label, not note, f"Anbieter gefunden ({meta.get('issuer')}).{note} Ob Client-ID und Schlüssel "
                                  "stimmen, zeigt erst eine Anmeldung.")


async def _test_m365_files(s: Settings, http) -> Check:
    from app.m365 import GRAPH, LOGIN, tenant_of

    label = "Microsoft 365"
    tenant = tenant_of(s)
    if not (tenant and s.oidc_client_id and s.oidc_client_secret):
        return Check(label, False, "Zuerst Microsoft 365 einrichten (oben).")
    try:
        token = await http.post(f"{LOGIN}/{tenant}/oauth2/v2.0/token", timeout=10, data={
            "grant_type": "client_credentials", "client_id": s.oidc_client_id, "client_secret": s.oidc_client_secret,
            "scope": "https://graph.microsoft.com/.default"})
        if token.status_code != 200:
            return Check(label, False, "Microsoft lehnt die App-Registrierung ab (Client-ID oder Schlüssel falsch?).")
        auth = {"Authorization": f"Bearer {token.json()['access_token']}"}
        probes = [("SharePoint", f"{GRAPH}/sites/getAllSites?$select=id&$top=5")]
        if s.m365_index_onedrive:
            probes.append(("Benutzer und OneDrive", f"{GRAPH}/users?$select=id&$top=5"))
        answers = [(what, await http.get(url, timeout=15, headers=auth)) for what, url in probes]
    except Exception as exc:
        return Check(label, False, f"Microsoft nicht erreichbar ({type(exc).__name__}).")
    for what, answer in answers:
        if answer.status_code == 403:
            return Check(label, False, f"Der App fehlen Leserechte ({what}): oben „Schlüssel erneuern“ wählen, das "
                                       "trägt sie nach.")
        if answer.status_code != 200:
            return Check(label, False, f"Microsoft Graph meldet {answer.status_code} ({what}).")
    return Check(label, True, f"Zugriff auf {' sowie '.join(w for w, _ in answers)} in Ordnung.")


M365_SOURCES = (("sharepoint", "SharePoint und Teams", "m365_index_sharepoint"),
                ("onedrive", "OneDrive", "m365_index_onedrive"))


async def _test_org(s: Settings, http) -> Check:
    """Personen aus der gewählten Quelle lesen, ohne etwas zu speichern."""
    from types import SimpleNamespace

    from app import org

    label = "Organigramm"
    if not s.org_source:
        return Check(label, True, "Keine Quelle gewählt; Abteilungen und Positionen werden von Hand gepflegt.")
    app = SimpleNamespace(state=SimpleNamespace(settings=s, http=http, ldap=LdapAuthenticator(s)))
    try:
        _, found = await org.fetch(app)
    except Exception as exc:
        return Check(label, False, str(exc)[:240] or type(exc).__name__)
    people, excluded = org.exclusions(s, found)
    departments = {p.department for p in people if p.department}
    note = "" if departments else " Keine Person hat eine Abteilung eingetragen; das Organigramm bliebe leer."
    skipped = f", {excluded} ausgenommen" if excluded else ""
    return Check(label, bool(departments), f"{len(people)} Personen in {len(departments)} Abteilungen gefunden{skipped}.{note}")


async def _test_owners(s: Settings, http) -> Check:
    """Teams, Gruppen und Seiten mit ihren Besitzern aus Microsoft 365 lesen, ohne etwas zu speichern."""
    from types import SimpleNamespace

    from app import owners

    label = "Dateneigentümer"
    if not s.owners_m365:
        return Check(label, True, "Abgleich aus; Dateneigentümer werden von Hand eingetragen.")
    app = SimpleNamespace(state=SimpleNamespace(settings=s, http=http))
    try:
        places = await owners.fetch_m365(app)
    except Exception as exc:
        return Check(label, False, str(exc)[:240] or type(exc).__name__)
    kinds = {kind: sum(p.kind == kind for p in places) for kind in ("team", "gruppe", "sharepoint")}
    missing = sum(not p.owners for p in places)
    return Check(label, bool(places), f"{kinds['team']} Teams, {kinds['gruppe']} Microsoft-365-Gruppen und "
                                      f"{kinds['sharepoint']} SharePoint-Seiten ohne Gruppe gefunden, {missing} ohne Besitzer.")


async def _test_permreq(s: Settings, http, ldap: LdapAuthenticator) -> list[Check]:
    """Gruppen und Personen der eingeschalteten Bereiche lesen, ohne etwas zu speichern."""
    from types import SimpleNamespace

    from app import permgroups

    if not permgroups.areas(s):
        return [Check("Berechtigungsgruppen", True, "Kein Bereich eingeschaltet.")]
    app = SimpleNamespace(state=SimpleNamespace(settings=s, http=http, ldap=ldap))
    checks = []
    for area, label in permgroups.AREAS:
        if area not in permgroups.areas(s):
            continue
        try:
            groups, people = (await asyncio.to_thread(permgroups.fetch_ad, app.state.ldap, s) if area == "ad"
                              else await permgroups.fetch_m365(app))
        except Exception as exc:
            checks.append(Check(label, False, str(exc)[:240] or type(exc).__name__))
            continue
        missing = sum(not g.owner_email for g in groups)
        checks.append(Check(label, bool(groups), f"{len(groups)} Gruppen und {len(people)} Personen gefunden, "
                                                 f"{missing} Gruppen ohne Eigentümer mit E-Mail-Adresse."))
    return checks


async def sync_m365_sources(conn: AsyncConnection, settings: Settings) -> bool:
    """Quellen für Microsoft 365 nach den Einstellungen ein- oder ausschalten. True: eine gerade eingeschaltet."""
    switched = False
    for root, name, key in M365_SOURCES:
        on = bool(getattr(settings, key))
        await conn.execute(text("INSERT INTO sources (kind, name, root, min_role, enabled) SELECT 'm365', :n, :r, "
                                "'leser', false WHERE NOT EXISTS (SELECT 1 FROM sources WHERE kind = 'm365' AND root = :r) "
                                "ON CONFLICT (name) DO NOTHING"), {"n": name, "r": root})
        switched_on = (await conn.execute(
            text("UPDATE sources SET enabled = :on WHERE kind = 'm365' AND root = :r AND enabled <> :on RETURNING id"),
            {"on": on, "r": root})).scalar_one_or_none()
        if switched_on and on:
            await conn.execute(text("INSERT INTO jobs (kind, source_id, priority) VALUES ('scan', :s, 5)"),
                               {"s": switched_on})
            switched = True
    return switched


async def _test_ldap(s: Settings) -> Check:
    label = "Active Directory (LDAP)"
    if not (s.ldap_url and s.ldap_base_dn):
        return Check(label, False, "Adresse und Suchbasis eintragen.")
    try:
        message = await asyncio.to_thread(LdapAuthenticator(s).check)
    except Exception as exc:
        return Check(label, False, str(exc)[:240] or type(exc).__name__)
    return Check(label, True, message)


async def _test_kerberos(s: Settings) -> Check:
    label = "Kerberos"
    try:
        message = await asyncio.to_thread(KerberosLogin(s).check)
    except Exception as exc:
        return Check(label, False, str(exc)[:300] or type(exc).__name__)
    return Check(label, True, message)


async def _test_smtp(s: Settings) -> Check:
    label = "E-Mail-Server"
    if not (s.smtp_host and s.smtp_from):
        return Check(label, False, "Server und Absender eintragen.")
    try:
        await asyncio.to_thread(Mailer(s).check)
    except Exception as exc:
        return Check(label, False, f"Keine Verbindung ({type(exc).__name__}: {str(exc)[:160]}).")
    return Check(label, True, "Verbindung und Anmeldung in Ordnung. Eine E-Mail schickt „Testmitteilung an mich“.")


async def _test_ai(s: Settings, http) -> list[Check]:
    clients = AiClients.from_settings(http, s)
    checks = []
    if clients.embed is None:
        checks.append(Check("Bedeutungssuche", True, "aus (keine Adresse)"))
    else:
        try:
            vector = await clients.embed.embed_query("Prüfung der Verbindung")
            ok = len(vector) == 1024
            checks.append(Check("Bedeutungssuche", ok, f"antwortet, Vektor mit {len(vector)} Werten"
                                + ("" if ok else " (erwartet: 1024)")))
        except Exception as exc:
            checks.append(Check("Bedeutungssuche", False, f"nicht erreichbar ({_ai_reason(exc)})"))
    if clients.rerank is None:
        checks.append(Check("Reranker", True, "aus (keine Adresse)"))
    else:
        try:
            await clients.rerank.rerank("Prüfung", ["Prüfung der Verbindung"])
            checks.append(Check("Reranker", True, "antwortet"))
        except Exception as exc:
            checks.append(Check("Reranker", False, f"nicht erreichbar ({_ai_reason(exc)})"))
    if clients.llm is None:
        checks.append(Check("Antwort-KI", True, "aus (keine Adresse)"))
    else:
        try:
            await asyncio.wait_for(_first_token(clients.llm), timeout=60)
            checks.append(Check("Antwort-KI", True, "antwortet"))
        except Exception as exc:
            checks.append(Check("Antwort-KI", False, f"nicht erreichbar ({_ai_reason(exc)})"))
    return checks


def _ai_reason(exc: Exception) -> str:
    return "Schlüssel abgelehnt" if "401" in str(exc) or "403" in str(exc) else type(exc).__name__


async def _first_token(llm) -> None:
    stream = llm.stream_chat([{"role": "user", "content": "Antworte nur mit: ok"}])
    try:
        async for _ in stream:
            return
    finally:
        await stream.aclose()
