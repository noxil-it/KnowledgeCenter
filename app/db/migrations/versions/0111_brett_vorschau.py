"""Schwarzes Brett (C-237): kleine Vorschau je Seite und Zellen der Excel-Blätter zum Wählen eines Bereichs

Revision ID: 0111
"""

from alembic import op

revision = "0111"
down_revision = "0110"
branch_labels = None
depends_on = None

UPGRADE = [
    "ALTER TABLE board_file_pages ADD COLUMN thumb bytea",
    # je sichtbarem Blatt {"name", "rows", "more"}: der Anfang der Zellen als Text
    "ALTER TABLE board_files ADD COLUMN cells jsonb",
    # vorhandene Dateien noch einmal umwandeln: Sie bekommen Vorschau und Zellen. Bis dahin zeigt das Brett die
    # bisherigen Seiten weiter
    "UPDATE board_files SET state = 'wartet' WHERE state = 'fertig'",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("ALTER TABLE board_files DROP COLUMN cells")
    op.execute("ALTER TABLE board_file_pages DROP COLUMN thumb")
