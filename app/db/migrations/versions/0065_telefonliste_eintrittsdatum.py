"""Telefonliste: „Neu im Team“ zählt nur noch das Eintrittsdatum, nicht mehr die Anlage des Kontos

Revision ID: 0065
"""

from alembic import op

revision = "0065"
down_revision = "0064"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # bisher stand hier ersatzweise, wann das Konto angelegt wurde; der nächste Abgleich holt das Eintrittsdatum
    op.execute("UPDATE phone_entries SET joined_at = NULL WHERE joined_at IS NOT NULL")


def downgrade() -> None:
    pass
