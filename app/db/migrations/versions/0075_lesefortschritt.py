"""Indexer: Aufträge vermerken, dass das Lesen einer sehr großen Datei vorankommt (C-119)

Revision ID: 0075
"""

from alembic import op

revision = "0075"
down_revision = "0074"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Die Aufsicht beendet einen Leseprozess, der zu lange an einer Datei arbeitet. Eine Textdatei mit hunderten
    # Megabyte braucht aber so lange, wie sie braucht: Der Leseprozess trägt hier ein, wann er zuletzt Abschnitte
    # geschrieben hat, und beendet wird nur, wer seit der Zeitgrenze nichts mehr geschrieben hat.
    op.execute("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS progress_at timestamptz")


def downgrade() -> None:
    op.execute("ALTER TABLE jobs DROP COLUMN IF EXISTS progress_at")
