from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Alle Einstellungen kommen aus der Umgebung bzw. aus .env (siehe .env.example)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    log_level: str = "INFO"
    database_url: str
    # Schlüssel für Kennwörter, die in der Verwaltung gespeichert werden (mindestens 32 Zeichen, nur in .env)
    settings_key: str = ""

    # Ablage für hochgeladene Dokumente und eingebundene Freigaben (Pfade im Container)
    upload_dir: str = "/data/uploads"
    shares_dir: str = "/data/shares"
    upload_max_mb: int = 100
    request_max_mb: int = 100  # Anfragen ohne Datei (Formulare, JSON)
    upload_request_max_mb: int = 1024  # ganze Anfrage, auch bei mehreren Dateien auf einmal
    upload_allowed_exts: str = "pdf,docx,xlsx,pptx,txt,md,html,htm"
    # Virenprüfung der Uploads mit ClamAV (Dienst clamav). Eingeschaltet und nicht erreichbar: Upload abgelehnt
    virus_scan: bool = True
    clamav_host: str = "clamav"
    clamav_port: int = 3310
    virus_timeout_s: float = 120.0

    # Anmeldung
    admin_username: str = "admin"
    admin_password: str = ""  # nur für die Erstanlage; danach ohne Wirkung
    password_min_length: int = 10
    session_hours: int = 12  # so lange nach der Anmeldung endet die Sitzung, auch wenn sie genutzt wird
    audit_retention_days: int = 365  # Protokoll (Verwaltung › Protokoll) so lange aufbewahren; 0: unbegrenzt
    account_sync_minutes: int = 15  # in M365/AD gesperrte Konten alle … Minuten auch hier sperren; 0: aus (B-12)
    account_import: bool = True  # derselbe Abgleich legt neue Konten aus M365/AD an, vor der ersten Anmeldung (C-103)
    cookie_secure: bool = False  # true, sobald die Anwendung hinter HTTPS läuft
    csp_enabled: bool = True  # Content-Security-Policy an den Seiten; false nur, falls eine Seite daran scheitert
    # Strict-Transport-Security in Sekunden; 0: aus. Der Browser merkt sich dann für den Namen (alle Ports), dass er
    # nur noch HTTPS spricht, und lässt bei einem Zertifikatsfehler kein „Trotzdem fortfahren“ mehr zu.
    hsts_max_age: int = 0
    login_max_failures: int = 5
    login_lock_minutes: int = 5
    login_address_failures: int = 20  # Fehlversuche je Minute und Adresse, danach dieselbe Pause; 0: nicht zählen

    # Anmeldung über OpenID Connect, z. B. Microsoft 365 (Entra ID). Leerer Aussteller = aus.
    oidc_issuer: str = ""  # z. B. https://login.microsoftonline.com/<Mandant>/v2.0
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_scopes: str = "openid profile email"
    oidc_label: str = "Mit Microsoft anmelden"
    oidc_groups_claim: str = "groups"  # Feld im Anmeldetoken mit den Gruppen oder Rollen des Benutzers
    oidc_admin_groups: str = ""  # Werte, die zum Administrator machen (kommagetrennt)
    oidc_editor_groups: str = ""
    oidc_default_role: str = "leser"  # Rolle ohne passende Gruppe; leer: Anmeldung wird abgelehnt
    # false: Microsoft 365 bleibt angebunden (Teams, Telefonliste, Organigramm, Dateien), angemeldet wird aber nicht
    # darüber und Konten kommen nicht von dort, etwa wenn die Anmeldung über das Active Directory läuft (C-143)
    oidc_login: bool = True

    # Microsoft 365 per Anmeldung einrichten (Verwaltung › Anbindungen). Kennung der Einrichtungs-App von NOXIL;
    # sie ist kein Geheimnis und wird in der Verwaltung eingetragen. Leer: Einrichtung nur von Hand.
    m365_setup_client_id: str = ""
    m365_secret_months: int = 24  # Gültigkeit des geheimen Schlüssels; Microsoft erlaubt höchstens 24 Monate
    # Von der Einrichtung gespeichert (Tabelle settings), nicht von Hand zu ändern
    m365_tenant_id: str = ""
    m365_app_object_id: str = ""
    m365_secret_key_id: str = ""
    m365_secret_expires: str = ""  # Datum (JJJJ-MM-TT), an dem der Schlüssel abläuft
    # Dateien aus Microsoft 365 indexieren (Verwaltung › Anbindungen); Abgleich macht der Indexer
    m365_index_sharepoint: bool = False
    m365_exclude_sites: str = ""
    m365_index_onedrive: bool = False
    m365_exclude_users: str = ""
    m365_max_file_mb: int = 50
    m365_sync_minutes: int = 60
    # Organigramm: woher Personen und Abteilungen kommen (m365, ldap, leer: nur von Hand) und wie oft
    org_source: str = ""
    org_sync_time: str = "02:00"  # täglicher Abgleich um diese Uhrzeit (Ortszeit des Servers); leer: nur auf Knopfdruck
    org_exclude_users: str = ""  # nicht ins Organigramm: Teile von Anmeldename, E-Mail oder Name, kommagetrennt
    org_exclude_unlicensed: bool = False  # Microsoft 365: Konten ohne Lizenz nicht ins Organigramm
    # Profilbilder aus dem Verzeichnis in Telefonliste und Organigramm (app/photos.py); in der Vorgabe aus
    directory_photos: bool = False
    # Sicherung und Wartung (Verwaltung › Wartung). BACKUP_DIR leer: Ordner .sicherungen in UPLOAD_DIR
    owners_recert_months: int = 0  # Dateneigentümer bestätigen die Zugriffe alle … Monate (app/recert.py); 0: aus
    totp_required: bool = False  # Zwei-Faktor-Anmeldung ist für lokale Konten Pflicht (app/totp.py)
    totp_mail_fallback: bool = True  # fehlen Telefon und Schlüssel: Code an die E-Mail-Adresse des Kontos (app/mailcode.py)
    # Begrenzung der Anfragen an der Schnittstelle je API-Schlüssel (app/ratelimit.py); 0: unbegrenzt
    api_limit_per_minute: int = 600
    api_limit_search_per_minute: int = 60
    api_auth_failures: int = 10  # ungültige Schlüssel je Minute und Adresse, danach Pause; 0: nicht zählen
    api_auth_lock_minutes: int = 15
    # Schlüssel für ein Konto aus dem Verzeichnis ruht, wenn sich die Person so viele Tage nicht angemeldet hat:
    # Gruppen und Rolle des Kontos stammen von der letzten Anmeldung (C-180); 0: gilt ohne Anmeldung weiter
    api_key_login_days: int = 30
    backup_dir: str = ""
    backup_hours: int = 0  # automatische Sicherung alle … Stunden; 0: aus
    backup_keep: int = 7  # so viele automatische Sicherungen bleiben
    # Zweites Ziel der Sicherung (app/offsite.py): smb | sftp | s3, leer: aus
    backup_target: str = ""
    backup_target_location: str = ""  # \\server\freigabe\ordner, sftp://server/ordner, https://endpunkt/bucket/ordner
    backup_target_user: str = ""  # S3: Zugriffsschlüssel
    backup_target_password: str = ""  # S3: geheimer Schlüssel
    backup_target_region: str = ""  # nur S3; leer: us-east-1
    backup_target_hostkey: str = ""  # nur SFTP: Fingerabdruck des Servers (SHA256:…)
    backup_target_keep: int = 14  # so viele automatische Sicherungen bleiben am Ziel; 0: nie löschen
    backup_passphrase: str = ""  # Kennwort, mit dem die Kopie am Ziel verschlüsselt wird; leer: unverschlüsselt
    maintenance_hours: int = 24  # Datenbank optimieren und verwaiste Einträge entfernen alle … Stunden; 0: aus
    # Design (Verwaltung › Design): Farben als #rrggbb (leer: Vorgabe), Schriften; Felder der Startseite (JSON,
    # im Bearbeiten-Modus der Startseite gespeichert)
    design_accent: str = ""
    design_button: str = ""  # leer: wie die Akzentfarbe
    design_sidebar: str = ""
    design_font: str = "inter"
    design_heading_font: str = "mono"
    start_layout: str = ""
    # Telefonliste (Verwaltung › Telefonliste): Quellen, Durchwahl, Sichtbarkeit
    # IT-Infrastruktur: „Störung melden“ für alle Angemeldeten; aus: Die IT gibt Störungen nur bekannt (C-211)
    it_reports: bool = True
    # Intranet: „Gefällt mir“ und Kommentare an Nachrichten für alle Angemeldeten; aus: Nachrichten nur lesen (C-218)
    news_feedback: bool = True
    owners_m365: bool = False  # Dateneigentümer: Teams, Gruppen und SharePoint-Seiten aus Microsoft 365 abgleichen
    owners_sync_time: str = "03:00"  # täglicher Abgleich um diese Uhrzeit (Ortszeit des Servers); leer: nur auf Knopfdruck
    # Berechtigungsanträge (app/permgroups.py, app/permreq.py): je Bereich ein Schalter
    permreq_ad: bool = False  # Gruppen aus dem Active Directory abgleichen (für Anträge)
    permreq_m365: bool = False  # Teams und Microsoft-365-Gruppen abgleichen (nur mit owners_m365)
    permreq_ad_bases: str = ""  # Organisationseinheiten mit den Berechtigungsgruppen (DN), eine je Zeile; leer: Suchbasis der Anmeldung
    permreq_ad_subtree: bool = True  # gewählte Organisationseinheiten gelten mit allen untergeordneten; aus: nur die Gruppen unmittelbar darin
    # Wer über eine Gruppe entscheidet. verzeichnis: „Verwaltet von“ (managedBy) im Active Directory bzw. der Besitzer
    # der Gruppe in Microsoft 365; modul: der erste Dateneigentümer des Ortes, zu dem die Gruppe gehört
    permreq_owner_source: str = "verzeichnis"
    permreq_hide: str = ""  # Muster (* und ?), eins je Zeile: steht im Antrag nicht zur Wahl
    permreq_never: str = ""  # Muster: nie beantragbar
    permreq_companion: str = ""  # Endungen, eine je Zeile: wird mit beantragt, wenn eine Gruppe gleichen Namensanfangs gewählt ist
    permreq_rename: str = ""  # „von => nach“ je Zeile: Teil des Namens für die Anzeige ersetzen
    # Angaben zu einem neuen Benutzer im Antrag (neben Vorname und Nachname), eine je Zeile:
    # „Bezeichnung | Art | pflicht“, Art text (Vorgabe), janein oder datum; leer: keine weiteren Angaben
    permreq_new_fields: str = "Funktion\nFirma\nPostfach anlegen | janein"
    permreq_sync_time: str = "03:30"  # täglicher Abgleich der Gruppen und Personen; leer: nur auf Knopfdruck
    permreq_remind_days: int = 7  # ausstehende Entscheidungen: Erinnerung nach so vielen Tagen, danach im selben Abstand; 0: aus
    permreq_keep_months: int = 24  # abgeschlossene Anträge nach so vielen Monaten löschen; 0: nie
    phone_m365: bool = False
    phone_ldap: bool = False
    phone_prefer: str = "m365"  # wer gewinnt, wenn ein Konto in beiden Quellen steht (m365, ldap)
    phone_sync_minutes: int = 15  # Abgleich im Hintergrund alle … Minuten; 0: nur auf Knopfdruck
    phone_ext_digits: int = 3  # Durchwahl: die letzten … Ziffern der Festnetznummer
    phone_ext_source: str = "ziffern"  # ziffern | ipphone (Feld ipPhone aus dem Active Directory, wenn gepflegt)
    phone_sort: str = "durchwahl"  # durchwahl | name | abteilung
    phone_group_sites: bool = False
    phone_hide_mobile: bool = True  # Mitarbeitende dürfen ihre Mobilnummer ausblenden
    phone_print: bool = True
    phone_teams: bool = True  # Knopf „Teams-Chat“ am Eintrag; erscheint nur, wenn Microsoft 365 angebunden ist
    # Status aus Teams am Eintrag (app/presence.py); braucht Microsoft 365 und das Recht Presence.Read.All
    phone_presence: bool = False
    phone_exclude_group: str = ""  # Mitglieder dieser Gruppe erscheinen nicht
    # Feld im Verzeichnis für Titel, Position, Abteilung, Standort und Firma; leer: das übliche (app/phones.py, MAPPED)
    phone_attr_m365_honorific: str = ""  # Titel (Dr., Prof.): Microsoft 365 hat kein Feld dafür, ohne Eintrag keiner
    phone_attr_m365_title: str = ""
    phone_attr_m365_department: str = ""
    phone_attr_m365_location: str = ""
    phone_attr_m365_company: str = ""
    phone_attr_m365_fax: str = ""
    phone_attr_m365_speed_dial: str = ""  # Kurzwahl: ohne Feld liest der Abgleich keine
    phone_attr_m365_joined: str = ""  # Eintrittsdatum für „Neu im Team“; leer: employeeHireDate
    phone_attr_ldap_honorific: str = ""  # leer: personalTitle
    phone_attr_ldap_title: str = ""
    phone_attr_ldap_department: str = ""
    phone_attr_ldap_location: str = ""
    phone_attr_ldap_company: str = ""
    phone_attr_ldap_fax: str = ""
    phone_attr_ldap_speed_dial: str = ""
    phone_attr_ldap_joined: str = ""  # ohne Feld gilt aus dem Active Directory niemand als neu
    phone_columns: str = ""  # Spalten der Liste in ihrer Reihenfolge, mit Komma getrennt; leer: die Vorgabe

    # Anmeldung über Active Directory oder ein anderes LDAP-Verzeichnis. Leere Adresse = aus.
    ldap_url: str = ""  # z. B. ldaps://dc01.firma.local:636
    ldap_bind_dn: str = ""  # Dienstkonto zum Suchen der Benutzer
    ldap_bind_password: str = ""
    ldap_base_dn: str = ""
    ldap_user_filter: str = "(&(objectClass=user)(sAMAccountName={username}))"
    # Gruppen, die zum Administrator machen: Namen (CN) kommagetrennt oder ganze Einträge (CN=…,OU=…,DC=…) mit Semikolon
    ldap_admin_groups: str = ""
    ldap_editor_groups: str = ""
    ldap_default_role: str = "leser"  # Rolle ohne passende Gruppe; leer: Anmeldung wird abgelehnt
    ldap_tls_verify: bool = True
    ldap_ca_file: str = ""  # Zertifikat der eigenen Zertifizierungsstelle, falls der Server keins von einer bekannten hat
    ldap_timeout_s: float = 8.0
    # Anmeldung ohne Eingabe über Kerberos (app/auth/kerberos.py): braucht LDAP und die Schlüsseltabelle in KERBEROS_DIR
    kerberos_enabled: bool = False

    # Überprüfungen und Mitteilungen
    review_notice_days: int = 14  # so viele Tage vor dem Termin kommt die Vorankündigung
    review_overdue_repeat_days: int = 7  # Erinnerung an Überfälliges alle so viele Tage; 0: nur einmal
    notify_interval_minutes: int = 15  # so oft werden Termine geprüft und E-Mails verschickt
    notify_mode: str = "an"  # an | ohne_mail (nur in der Anwendung) | aus (keine Mitteilungen, E-Mails, Teams-Karten)
    app_base_url: str = ""  # z. B. https://wissen.example.de; steht als Link in den E-Mails
    smtp_host: str = ""  # leer: kein E-Mail-Versand, Mitteilungen nur in der Anwendung
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True
    smtp_ssl: bool = False
    smtp_timeout_s: float = 20.0
    mail_footer: str = "Diese Nachricht kommt vom NOXIL KnowledgeCenter."  # Schluss jeder E-Mail; leer: keiner (C-174)

    # Suche
    search_fulltext_k: int = 50
    search_max_hits: int = 20

    # KI-Anbindung: drei Dienste, jeder für sich zuschaltbar. Leere Adresse = aus.
    embed_base_url: str = ""  # Bedeutungssuche (Vektoren)
    embed_api: str = "tei"  # tei (Text Embeddings Inference) oder openai (/v1/embeddings)
    embed_model: str = "bge-m3-int8"  # Modellname; muss Vektoren mit 1024 Werten liefern
    embed_api_key: str = ""
    rerank_base_url: str = ""  # Reranker (Schnittstelle von Text Embeddings Inference)
    rerank_api_key: str = ""  # nur nötig, wenn der Reranker auf einem eigenen Server mit Schlüssel läuft
    llm_base_url: str = ""  # Antwort-KI, OpenAI-kompatibel (/v1/chat/completions)
    llm_model: str = ""
    llm_api_key: str = ""
    llm_external: bool = False  # true: Fragen und Textabschnitte gehen an einen Anbieter außer Haus
    llm_provider_name: str = ""  # steht in der Oberfläche neben der Antwort
    llm_extra_body: str = ""  # zusätzliche Felder der Anfrage als JSON, z. B. für den Denkmodus
    llm_parallel: int = 2  # so viele Antworten gleichzeitig; weitere warten
    llm_temperature: float = 0.2
    llm_max_tokens: int = 512
    llm_timeout_s: float = 180.0
    ai_timeout_s: float = 30.0  # Embedding und Reranking je Anfrage

    # Suche mit KI
    search_vector_k: int = 50
    # Vektorsuche: bis zu dieser Zahl von Abschnitten jeden vergleichen, darüber über den Index vorsuchen; 0 = immer genau
    search_vector_index_from: int = 100_000
    search_vector_candidates: int = 800  # so viele Abschnitte holt der Index, bevor genau nachgerechnet wird
    rrf_k: int = 60
    rerank_candidates: int = 30
    # Nachziehen: nach dem Reranking weitere Abschnitte der besten Dokumente ebenfalls bewerten
    search_followup_docs: int = 3  # 0 schaltet das Nachziehen ab
    search_followup_per_doc: int = 8
    search_followup_max: int = 20
    # Höchstens so viele Abschnitte bekommt die Antwort-KI als Quellen. Mehr als drei bringen den richtigen Abschnitt
    # öfter mit, lenken ein kleines Modell aber ab und verlängern die Wartezeit (Messung in docs/KI.md).
    top_k: int = 3
    # Abschnitte, deren Score unter diesem Anteil am Score des besten liegt, bleiben weg (nur mit Reranker); 0 = aus
    context_min_share: float = 0.25
    context_max_chars: int = 9000  # Text aller Quellen zusammen, in Zeichen; 0 = ohne Grenze
    min_rerank_score: float = 0.05  # darunter gilt: nichts Passendes gefunden

    @property
    def allowed_exts(self) -> frozenset[str]:
        return frozenset(e.strip().lower().lstrip(".") for e in self.upload_allowed_exts.split(",") if e.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
