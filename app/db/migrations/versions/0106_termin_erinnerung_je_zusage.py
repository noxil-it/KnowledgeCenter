"""Termine: Erinnerung je Zusage vermerken statt je Termin (C-229)

Revision ID: 0106
"""

from alembic import op

revision = "0106"
down_revision = "0105"
branch_labels = None
depends_on = None

UPGRADE = [
    "ALTER TABLE event_signups ADD COLUMN reminded_at timestamptz",
    # wer zu einem schon erinnerten Termin zugesagt hatte, gilt als erinnert
    "UPDATE event_signups s SET reminded_at = e.reminded_at FROM events e WHERE e.id = s.event_id AND e.reminded_at IS NOT NULL",
]
DOWNGRADE = ["ALTER TABLE event_signups DROP COLUMN reminded_at"]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
