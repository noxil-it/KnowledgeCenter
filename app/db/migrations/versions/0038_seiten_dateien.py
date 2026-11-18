"""Dateien als Inhalt einer Seite der Bereiche (C-45): PDF, Word oder Excel statt Text

page_files hält je Seite höchstens eine Datei: wo sie liegt (wie die Dateien der Ablage unter UPLOAD_DIR), dazu
das beim Hochladen erzeugte HTML (Word, Excel) und den Text für die Suche. page_versions merkt sich, dass eine
Version aus einer Datei bestand; aufbewahrt wird nur die jeweils aktuelle Datei.

Revision ID: 0038
"""

from alembic import op

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE page_files (
      page_id     integer PRIMARY KEY REFERENCES pages(id) ON DELETE CASCADE,
      filename    text NOT NULL,
      ext         text NOT NULL CHECK (ext IN ('pdf', 'docx', 'xlsx')),
      size_bytes  bigint NOT NULL,
      sha256      text NOT NULL,
      storage_key text NOT NULL,                 -- Ort unter UPLOAD_DIR
      html        text NOT NULL DEFAULT '',      -- Word und Excel: der Inhalt zum Anzeigen
      content     text NOT NULL DEFAULT '',      -- der Text für die Suche
      uploaded_by integer REFERENCES users(id) ON DELETE SET NULL,
      uploaded_at timestamptz NOT NULL DEFAULT now()
    )""")
    op.execute("ALTER TABLE page_versions ADD COLUMN file_name text NOT NULL DEFAULT ''")


def downgrade() -> None:
    op.execute("ALTER TABLE page_versions DROP COLUMN file_name")
    op.execute("DROP TABLE page_files")
