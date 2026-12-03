"""Telefonliste: Kurzwahl und Fax je Eintrag

Revision ID: 0062
"""

from alembic import op

revision = "0062"
down_revision = "0061"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE phone_entries ADD COLUMN speed_dial text NOT NULL DEFAULT ''")
    op.execute("ALTER TABLE phone_entries ADD COLUMN fax text NOT NULL DEFAULT ''")


def downgrade() -> None:
    op.execute("ALTER TABLE phone_entries DROP COLUMN fax")
    op.execute("ALTER TABLE phone_entries DROP COLUMN speed_dial")
