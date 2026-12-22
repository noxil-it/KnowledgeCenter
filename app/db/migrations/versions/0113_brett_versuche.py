"""Schwarzes Brett (B-78): Versuche je Datei zählen – eine Datei, an der das Umwandeln abbricht, kommt nicht endlos wieder

Revision ID: 0113
"""

from alembic import op

revision = "0113"
down_revision = "0112"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE board_files ADD COLUMN attempts integer NOT NULL DEFAULT 0")


def downgrade() -> None:
    op.execute("ALTER TABLE board_files DROP COLUMN attempts")
