"""Quellen: Stufe je Freigabe (nur Titel, Volltext, Volltext und KI) und Regeln, die Dateien hochstufen (C-122)

Revision ID: 0076
"""

from alembic import op

revision = "0076"
down_revision = "0075"
branch_labels = None
depends_on = None

DEPTHS = "('titel', 'volltext', 'ki')"


def upgrade() -> None:
    # Bestehende Quellen und Dokumente bleiben auf "ki": Am Verhalten ändert sich nichts, bis jemand die Stufe wählt.
    op.execute(f"ALTER TABLE sources ADD COLUMN depth text NOT NULL DEFAULT 'ki' CHECK (depth IN {DEPTHS})")
    op.execute(f"ALTER TABLE documents ADD COLUMN depth text NOT NULL DEFAULT 'ki' CHECK (depth IN {DEPTHS})")
    # "titel": Das Dokument ist nur mit Namen und Ort bekannt und wird nicht gelesen.
    op.execute("ALTER TABLE documents DROP CONSTRAINT IF EXISTS documents_status_check")
    op.execute("ALTER TABLE documents ADD CONSTRAINT documents_status_check "
               "CHECK (status IN ('pending', 'ok', 'error', 'skipped', 'titel'))")
    # vec: Der Abschnitt soll einen Vektor bekommen. Bei der Stufe "volltext" nicht; der Indexer fragt laufend nach
    # den nächsten Abschnitten ohne Vektor, und der Index dafür enthält nur die, die einen brauchen.
    op.execute("ALTER TABLE chunks ADD COLUMN vec boolean NOT NULL DEFAULT true")
    op.execute("DROP INDEX IF EXISTS chunks_no_embedding_idx")
    op.execute("CREATE INDEX chunks_no_embedding_idx ON chunks ((ord / 200), id) WHERE embedding IS NULL AND vec")
    op.execute(
        """
        CREATE TABLE source_rules (
          id          bigserial PRIMARY KEY,
          source_id   bigint NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
          kind        text NOT NULL CHECK (kind IN ('ordner', 'datei')),
          folder      text NOT NULL DEFAULT '',   -- ordner: Ordner relativ zur Quelle; datei: Pfad der Datei
          pattern     text NOT NULL DEFAULT '',   -- ordner: Muster für den Dateinamen, mehrere mit Komma
          depth       text NOT NULL CHECK (depth IN ('volltext', 'ki')),
          created_by  bigint REFERENCES users(id) ON DELETE SET NULL,
          created_at  timestamptz NOT NULL DEFAULT now(),
          UNIQUE (source_id, kind, folder, pattern)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS source_rules")
    op.execute("DROP INDEX IF EXISTS chunks_no_embedding_idx")
    op.execute("CREATE INDEX chunks_no_embedding_idx ON chunks ((ord / 200), id) WHERE embedding IS NULL")
    op.execute("ALTER TABLE chunks DROP COLUMN IF EXISTS vec")
    op.execute("DELETE FROM documents WHERE status = 'titel'")
    op.execute("ALTER TABLE documents DROP CONSTRAINT IF EXISTS documents_status_check")
    op.execute("ALTER TABLE documents ADD CONSTRAINT documents_status_check "
               "CHECK (status IN ('pending', 'ok', 'error', 'skipped'))")
    op.execute("ALTER TABLE documents DROP COLUMN IF EXISTS depth")
    op.execute("ALTER TABLE sources DROP COLUMN IF EXISTS depth")
