from pydantic_settings import BaseSettings, SettingsConfigDict


class IndexerSettings(BaseSettings):
    """Einstellungen des Indexers (siehe .env.example)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    log_level: str = "INFO"
    database_url: str
    settings_key: str = ""  # entschlüsselt in der Verwaltung gespeicherte Kennwörter (SMB, Embedding)
    settings_check_seconds: float = 15.0  # so oft wird geprüft, ob sich Einstellungen in der Verwaltung geändert haben
    upload_dir: str = "/data/uploads"
    shares_dir: str = "/data/shares"

    poll_seconds: float = 2.0
    max_attempts: int = 2  # so oft wird ein Auftrag begonnen, bevor er als fehlgeschlagen gilt
    # Leseprozesse: So viele Dateien werden gleichzeitig gelesen. Jeder hält eigene Modelle im Speicher.
    indexer_workers: int = 1
    # Kommt ein Leseprozess so lange an einer Datei nicht voran, beendet ihn die Aufsicht (parse_timeout_s greift nur
    # zwischen Seiten). Wer eine sehr große Datei liest und dabei Abschnitte schreibt, gilt nicht als hängend.
    job_timeout_s: float = 1800.0
    # Dateien von einem Dateiserver oder aus Microsoft 365 liegen zum Lesen kurz in der Zwischenablage (/tmp). So viel
    # Platz bleibt dort immer frei: Eine Datei, die nicht daneben passt, wird nicht geholt und bekommt einen Fehler.
    temp_reserve_mb: int = 1024
    # Dokumente mit Fehler von selbst erneut lesen: erster Versuch nach so vielen Minuten, danach jeweils doppelt so
    # spät, höchstens täglich; 0 schaltet das ab. Kam der Indexer gar nicht an die Datei (Dateiserver, Microsoft 365
    # nicht erreichbar), wiederholt er ohne Grenze; scheitert er am Inhalt, höchstens error_retry_max-mal.
    error_retry_minutes: int = 60
    error_retry_max: int = 3
    # Freigaben regelmäßig abgleichen; 0 schaltet den Zeitplan ab (dann nur auf Knopfdruck)
    scan_interval_minutes: int = 60
    # Ordnernamen, die beim Abgleich ausgelassen werden (kommagetrennt), zusätzlich zu versteckten Ordnern
    scan_exclude_dirs: str = "#recycle,@eaDir,$RECYCLE.BIN,System Volume Information"

    # Tokenizer zum Zählen der Abschnittslänge; liegt im Image
    tokenizer_file: str = "/opt/tokenizer.json"
    chunk_max_tokens: int = 420
    chunk_min_tokens: int = 120
    chunk_overlap_tokens: int = 50

    # Embedding (optional): leer = keine Vektoren, die Suche läuft über Volltext
    embed_base_url: str = ""
    embed_api: str = "tei"  # tei oder openai
    embed_model: str = "bge-m3-int8"  # auch Kennung des Bestands: ändert sie sich, werden alle Vektoren neu gerechnet
    embed_api_key: str = ""
    embed_batch_size: int = 1  # Abschnitte je Anfrage; 8-Bit-Modelle brauchen 1 (sonst hängt der Vektor vom Stapel ab)
    embed_timeout_s: float = 300.0

    # Microsoft 365 (Werte aus der Verwaltung, Tabelle settings; hier nur die Vorgaben)
    oidc_issuer: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    m365_tenant_id: str = ""
    m365_exclude_sites: str = ""  # Seiten, die nicht indexiert werden: Teile von Adresse oder Name, kommagetrennt
    m365_exclude_users: str = ""  # Benutzer, deren OneDrive nicht indexiert wird: Teile von Anmeldename, E-Mail, Name
    m365_max_file_mb: int = 50
    m365_sync_minutes: int = 60  # so oft wird Microsoft 365 abgeglichen; 0: nur auf Knopfdruck
    m365_permission_refresh_days: int = 7  # so oft werden die Rechte aller Dateien neu gelesen

    docling_artifacts_path: str | None = "/opt/docling"
    indexer_threads: int = 4
    ocr_enabled: bool = True
    ocr_langs: str = "deu,eng"  # Tesseract-Sprachen, kommagetrennt
    ocr_jobs: int = 4  # so viele Bildbereiche erkennt ein Leseprozess gleichzeitig, je mit einem Kern; 1 = nacheinander
    parse_timeout_s: float = 600.0
    # Gleiche Datei an zweitem Ort (Prüfsumme und Name gleich): Abschnitte übernehmen statt neu rechnen
    reuse_identical_files: bool = True
