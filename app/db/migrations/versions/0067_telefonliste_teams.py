"""Telefonliste: Adresse für den Chat in Teams je Eintrag

Revision ID: 0067
"""

from alembic import op

revision = "0067"
down_revision = "0066"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # der Anmeldename in Microsoft 365; der nächste Abgleich trägt ihn ein
    op.execute("ALTER TABLE phone_entries ADD COLUMN teams text NOT NULL DEFAULT ''")


def downgrade() -> None:
    op.execute("ALTER TABLE phone_entries DROP COLUMN teams")
