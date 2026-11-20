"""Abgleich: verschobene und umbenannte Dateien je Lauf zählen (C-70)

Revision ID: 0052
"""

from alembic import op

revision = "0052"
down_revision = "0051"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE index_runs ADD COLUMN files_moved integer NOT NULL DEFAULT 0")


def downgrade() -> None:
    op.execute("ALTER TABLE index_runs DROP COLUMN files_moved")
