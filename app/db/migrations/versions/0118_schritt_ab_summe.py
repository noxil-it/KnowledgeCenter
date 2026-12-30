"""Anträge (C-269): ein Schritt des Ablaufs gilt nur ab einer Summe

Revision ID: 0118
"""

from alembic import op

revision = "0118"
down_revision = "0117"
branch_labels = None
depends_on = None

UPGRADE = [
    # Genehmigung und Kenntnisnahme: Der Schritt gilt erst, wenn die Summe des Antrags (Menge × Einzelpreis seiner
    # Positionen, ohne Abgelehntes und Gestrichenes) diesen Betrag in Cent erreicht; NULL: immer
    "ALTER TABLE form_steps ADD COLUMN min_total_cents integer CHECK (min_total_cents > 0)",
]

# Zurück gilt jeder Schritt wieder für jeden Antrag: Was unter der Summe lag, ging an ihm vorbei und bleibt, wo es ist.
DOWNGRADE = [
    "DELETE FROM form_response_events WHERE action = 'entfaellt'",
    "ALTER TABLE form_steps DROP COLUMN min_total_cents",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
