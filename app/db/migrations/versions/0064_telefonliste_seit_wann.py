"""Telefonliste: seit wann es die Person im Verzeichnis gibt (für „Neu im Team“)

Revision ID: 0064
"""

from alembic import op

revision = "0064"
down_revision = "0063"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # leer, bis der nächste Abgleich die Angabe aus dem Verzeichnis holt; bis dahin gilt niemand als neu
    op.execute("ALTER TABLE phone_entries ADD COLUMN joined_at timestamptz")


def downgrade() -> None:
    op.execute("ALTER TABLE phone_entries DROP COLUMN joined_at")
