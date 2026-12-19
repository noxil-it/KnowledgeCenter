"""Schwarzes Brett als Anzeige (C-234–C-236): Seiten mit Fenstern statt Anzeigen der Belegschaft

Revision ID: 0110
"""

from alembic import op

revision = "0110"
down_revision = "0109"
branch_labels = None
depends_on = None

UPGRADE = [
    "DROP TABLE board_posts",
    "DELETE FROM notifications WHERE link LIKE '/brett/%'",
    # wer das Brett betreute, verwaltet es jetzt
    "UPDATE right_grants SET right_key = 'board.edit' WHERE right_key = 'board.moderate'",
    # Seite: eine Darstellung mit eigener Dauer; gezeigt in der Reihenfolge von position
    """
    CREATE TABLE board_slides (
      id         serial PRIMARY KEY,
      title      text NOT NULL DEFAULT '',
      position   integer NOT NULL DEFAULT 0,
      seconds    integer NOT NULL DEFAULT 20 CHECK (seconds BETWEEN 5 AND 604800),
      active     boolean NOT NULL DEFAULT true,
      show_from  date,
      show_until date,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      updated_by bigint REFERENCES users(id) ON DELETE SET NULL
    )
    """,
    # Datei eines Fensters. Das Original liegt unter UPLOAD_DIR (storage_key); der Indexer wandelt es in Seitenbilder
    # um (state wartet -> laeuft -> fertig | fehler). revision zählt mit jedem Umwandeln hoch und steht in der Adresse
    # der Bilder, damit Browser sie beliebig lange behalten dürfen.
    """
    CREATE TABLE board_files (
      id          serial PRIMARY KEY,
      name        text NOT NULL,
      ext         text NOT NULL,
      storage_key text NOT NULL,
      size        bigint NOT NULL,
      sheet       text NOT NULL DEFAULT '',
      cell_range  text NOT NULL DEFAULT '',
      state       text NOT NULL DEFAULT 'wartet' CHECK (state IN ('wartet', 'laeuft', 'fertig', 'fehler')),
      error       text NOT NULL DEFAULT '',
      pages       integer NOT NULL DEFAULT 0,
      sheets      jsonb NOT NULL DEFAULT '[]',
      revision    integer NOT NULL DEFAULT 0,
      claimed_at  timestamptz,
      created_at  timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX board_files_waiting ON board_files (id) WHERE state IN ('wartet', 'laeuft')",
    """
    CREATE TABLE board_file_pages (
      file_id integer NOT NULL REFERENCES board_files(id) ON DELETE CASCADE,
      page    integer NOT NULL,
      image   bytea NOT NULL,
      width   integer NOT NULL,
      height  integer NOT NULL,
      PRIMARY KEY (file_id, page)
    )
    """,
    # Fenster: ein Rechteck der Seite (Angaben in Prozent) mit einem Inhalt
    """
    CREATE TABLE board_windows (
      id           serial PRIMARY KEY,
      slide_id     integer NOT NULL REFERENCES board_slides(id) ON DELETE CASCADE,
      position     integer NOT NULL DEFAULT 0,
      x            numeric(5,2) NOT NULL CHECK (x BETWEEN 0 AND 100),
      y            numeric(5,2) NOT NULL CHECK (y BETWEEN 0 AND 100),
      w            numeric(5,2) NOT NULL CHECK (w > 0 AND x + w <= 100),
      h            numeric(5,2) NOT NULL CHECK (h > 0 AND y + h <= 100),
      kind         text NOT NULL DEFAULT 'leer' CHECK (kind IN ('leer', 'datei', 'web', 'text')),
      file_id      integer REFERENCES board_files(id) ON DELETE SET NULL,
      url          text NOT NULL DEFAULT '',
      title        text NOT NULL DEFAULT '',
      body         text NOT NULL DEFAULT '',
      page_seconds integer NOT NULL DEFAULT 10 CHECK (page_seconds BETWEEN 3 AND 600)
    )
    """,
    "CREATE INDEX board_windows_slide ON board_windows (slide_id)",
    "CREATE INDEX board_windows_file ON board_windows (file_id) WHERE file_id IS NOT NULL",
    # Anzeige ohne Anmeldung: Es gibt sie nur, solange hier eine Adresse steht
    """
    CREATE TABLE board_displays (
      id         serial PRIMARY KEY,
      token      text NOT NULL UNIQUE,
      created_at timestamptz NOT NULL DEFAULT now(),
      created_by bigint REFERENCES users(id) ON DELETE SET NULL
    )
    """,
]

DOWNGRADE = [
    "DROP TABLE board_displays", "DROP TABLE board_windows", "DROP TABLE board_file_pages", "DROP TABLE board_files",
    "DROP TABLE board_slides",
    "UPDATE right_grants SET right_key = 'board.moderate' WHERE right_key = 'board.edit'",
    # die Anzeigen kommen nicht zurück: Die Tabelle entsteht leer wieder, damit 0102 zurückläuft
    """
    CREATE TABLE board_posts (
      id serial PRIMARY KEY, kind text NOT NULL CHECK (kind IN ('biete', 'suche', 'verschenke', 'sonstiges')),
      title text NOT NULL, body text NOT NULL DEFAULT '', price text NOT NULL DEFAULT '',
      contact text NOT NULL DEFAULT '', expires_on date NOT NULL, done boolean NOT NULL DEFAULT false,
      image bytea, image_type text, author_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX board_posts_open ON board_posts (expires_on) WHERE NOT done",
    "CREATE INDEX board_posts_author ON board_posts (author_id)",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
