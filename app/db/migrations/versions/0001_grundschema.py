"""Grundschema: Benutzer, Sitzungen, Quellen, Ordner, Dokumente, Abschnitte, Aufträge

Revision ID: 0001
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

ROLES = "('leser', 'redakteur', 'admin')"

UPGRADE = [
    "CREATE EXTENSION IF NOT EXISTS vector",
    f"""
    CREATE TABLE users (
      id            bigserial PRIMARY KEY,
      username      text UNIQUE NOT NULL,          -- klein geschrieben
      display_name  text NOT NULL,
      email         text,
      password_hash text,                          -- NULL bei Anmeldung über einen externen Dienst
      role          text NOT NULL CHECK (role IN {ROLES}),
      auth_provider text NOT NULL DEFAULT 'local', -- später: entra, ldap
      external_id   text,
      active        boolean NOT NULL DEFAULT true,
      must_change_password boolean NOT NULL DEFAULT false,
      created_at    timestamptz NOT NULL DEFAULT now(),
      last_login_at timestamptz,
      UNIQUE (auth_provider, external_id)
    )
    """,
    """
    CREATE TABLE sessions (
      token_hash   text PRIMARY KEY,               -- SHA-256 des Cookie-Werts
      user_id      bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      csrf_token   text NOT NULL,
      created_at   timestamptz NOT NULL DEFAULT now(),
      last_seen_at timestamptz NOT NULL DEFAULT now(),
      expires_at   timestamptz NOT NULL
    )
    """,
    "CREATE INDEX sessions_user_idx ON sessions (user_id)",
    f"""
    CREATE TABLE sources (
      id         bigserial PRIMARY KEY,
      kind       text NOT NULL CHECK (kind IN ('upload', 'share')),
      name       text UNIQUE NOT NULL,
      root       text NOT NULL DEFAULT '',         -- Freigabe: Ordnername unterhalb von SHARES_DIR
      min_role   text NOT NULL DEFAULT 'admin' CHECK (min_role IN {ROLES}),
      enabled    boolean NOT NULL DEFAULT true,
      created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE UNIQUE INDEX sources_one_upload ON sources (kind) WHERE kind = 'upload'",
    "INSERT INTO sources (kind, name, min_role) VALUES ('upload', 'Ablage', 'leser')",
    """
    CREATE TABLE folders (
      id         bigserial PRIMARY KEY,
      parent_id  bigint REFERENCES folders(id) ON DELETE RESTRICT,   -- NULL nur beim Wurzelordner
      name       text NOT NULL,
      created_by bigint REFERENCES users(id) ON DELETE SET NULL,
      created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE UNIQUE INDEX folders_name_idx ON folders (COALESCE(parent_id, 0), lower(name))",
    "INSERT INTO folders (name) VALUES ('Ablage')",
    """
    CREATE TABLE documents (
      id          bigserial PRIMARY KEY,
      source_id   bigint NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
      path        text NOT NULL,          -- Freigabe: Pfad unterhalb der Freigabe; Ablage: Speicherort der aktuellen Version
      folder_id   bigint REFERENCES folders(id) ON DELETE RESTRICT,   -- nur Ablage
      filename    text NOT NULL,
      ext         text NOT NULL,
      size_bytes  bigint NOT NULL,
      mtime       timestamptz NOT NULL,
      sha256      text NOT NULL,
      version     int NOT NULL DEFAULT 1,
      uploaded_by bigint REFERENCES users(id) ON DELETE SET NULL,
      allow_sids  text[] NOT NULL DEFAULT '{}',   -- Rechte aus dem Verzeichnisdienst, für die spätere AD-Anbindung
      deny_sids   text[] NOT NULL DEFAULT '{}',
      status      text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'ok', 'error', 'skipped')),
      error       text,
      created_at  timestamptz NOT NULL DEFAULT now(),
      indexed_at  timestamptz,
      UNIQUE (source_id, path)
    )
    """,
    "CREATE UNIQUE INDEX documents_folder_name_idx ON documents (folder_id, lower(filename)) WHERE folder_id IS NOT NULL",
    "CREATE INDEX documents_allow_gin ON documents USING gin (allow_sids)",
    "CREATE INDEX documents_sha_idx ON documents (sha256)",
    """
    CREATE TABLE document_versions (
      id          bigserial PRIMARY KEY,
      document_id bigint NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
      version     int NOT NULL,
      path        text NOT NULL,          -- Speicherort unterhalb von UPLOAD_DIR
      filename    text NOT NULL,
      size_bytes  bigint NOT NULL,
      sha256      text NOT NULL,
      uploaded_by bigint REFERENCES users(id) ON DELETE SET NULL,
      uploaded_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (document_id, version)
    )
    """,
    """
    CREATE TABLE chunks (
      id           bigserial PRIMARY KEY,
      document_id  bigint NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
      ord          int NOT NULL,           -- Reihenfolge im Dokument
      heading_path text,                   -- z. B. "Kapitel 3 > Berechtigungen"
      page         int,
      text         text NOT NULL,
      token_count  int NOT NULL,
      embedding    vector(1024),           -- leer, solange keine KI verbunden ist
      tsv          tsvector GENERATED ALWAYS AS (to_tsvector('german', text)) STORED
    )
    """,
    "CREATE INDEX chunks_document_id_idx ON chunks (document_id)",
    "CREATE INDEX chunks_tsv_gin ON chunks USING gin (tsv)",
    "CREATE INDEX chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops)",
    """
    CREATE TABLE jobs (
      id          bigserial PRIMARY KEY,
      kind        text NOT NULL CHECK (kind IN ('index', 'scan')),
      document_id bigint REFERENCES documents(id) ON DELETE CASCADE,
      source_id   bigint REFERENCES sources(id) ON DELETE CASCADE,
      status      text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'error')),
      priority    int NOT NULL DEFAULT 0,    -- höher kommt zuerst: Uploads vor dem Abgleich großer Freigaben
      attempts    int NOT NULL DEFAULT 0,
      error       text,
      created_at  timestamptz NOT NULL DEFAULT now(),
      started_at  timestamptz,
      finished_at timestamptz
    )
    """,
    "CREATE INDEX jobs_queue_idx ON jobs (priority DESC, id) WHERE status = 'queued'",
    """
    CREATE TABLE index_runs (
      id              bigserial PRIMARY KEY,
      source_id       bigint REFERENCES sources(id) ON DELETE CASCADE,
      started_at      timestamptz NOT NULL DEFAULT now(),
      finished_at     timestamptz,
      status          text NOT NULL DEFAULT 'running',   -- running | ok | error
      error           text,
      files_found     int NOT NULL DEFAULT 0,
      files_skipped   int NOT NULL DEFAULT 0,
      files_unchanged int NOT NULL DEFAULT 0,
      files_queued    int NOT NULL DEFAULT 0,
      files_deleted   int NOT NULL DEFAULT 0
    )
    """,
    """
    CREATE TABLE query_log (
      id          bigserial PRIMARY KEY,
      created_at  timestamptz NOT NULL DEFAULT now(),
      user_id     bigint REFERENCES users(id) ON DELETE SET NULL,
      question    text NOT NULL,
      t_search_ms int,
      hits        int
    )
    """,
]

DOWNGRADE = [
    "DROP TABLE query_log", "DROP TABLE index_runs", "DROP TABLE jobs", "DROP TABLE chunks",
    "DROP TABLE document_versions", "DROP TABLE documents", "DROP TABLE folders", "DROP TABLE sources",
    "DROP TABLE sessions", "DROP TABLE users",
    # die Erweiterung vector bleibt bestehen
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
