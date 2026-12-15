"""Telefonliste: Titel (Dr., Prof.) je Eintrag

Revision ID: 0094
"""

from alembic import op

revision = "0094"
down_revision = "0093"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE phone_entries ADD COLUMN honorific text NOT NULL DEFAULT ''")


def downgrade() -> None:
    op.execute("ALTER TABLE phone_entries DROP COLUMN honorific")
