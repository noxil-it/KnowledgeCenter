"""Telefonliste: Kennung des Kontos in Microsoft 365 je Eintrag, für den Status aus Teams (C-177)

Revision ID: 0091
"""

from alembic import op

revision = "0091"
down_revision = "0090"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE phone_entries ADD COLUMN m365_id text NOT NULL DEFAULT ''")
    # Einträge aus Microsoft 365 tragen die Kennung schon als Schlüssel; Einträge aus dem Active Directory bekommen
    # sie beim nächsten Abgleich von ihrem Konto in Microsoft 365
    op.execute("UPDATE phone_entries SET m365_id = external_key WHERE source = 'm365' AND external_key IS NOT NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE phone_entries DROP COLUMN m365_id")
