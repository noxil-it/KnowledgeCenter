"""Ablage: Ordner auf Abteilungen einschränken (C-108)

Revision ID: 0069
"""

from alembic import op

revision = "0069"
down_revision = "0068"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Ein Ordner ohne Eintrag ist für alle sichtbar. Mit Einträgen sieht ihn (samt allem darunter) nur, auf wen
    # einer zutrifft. kind/value wie bei den Zielgruppen (app/audience.py); die Oberfläche vergibt 'abteilung'.
    op.execute("""
        CREATE TABLE folder_access (
            folder_id bigint NOT NULL REFERENCES folders(id) ON DELETE CASCADE,
            kind text NOT NULL,
            value text NOT NULL,
            PRIMARY KEY (folder_id, kind, value)
        )""")


def downgrade() -> None:
    # Die Einschränkungen entfallen: Die Ordner sind wieder für alle sichtbar.
    op.execute("DROP TABLE folder_access")
