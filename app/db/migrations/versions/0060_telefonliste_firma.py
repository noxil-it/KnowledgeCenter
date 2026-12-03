"""Telefonliste: Firma je Eintrag

Revision ID: 0060
"""

from alembic import op

revision = "0060"
down_revision = "0059"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE phone_entries ADD COLUMN company text NOT NULL DEFAULT ''")


def downgrade() -> None:
    op.execute("ALTER TABLE phone_entries DROP COLUMN company")
