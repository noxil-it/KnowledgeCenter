"""Anträge (C-288): Zustände je Position an einer Umsetzung und die Abhol-Mitteilung auf Knopfdruck

Revision ID: 0124
"""

from alembic import op

revision = "0124"
down_revision = "0123"
branch_labels = None
depends_on = None

UPGRADE = [
    # die Zustände eines Schritts „Umsetzung“ in ihrer Reihenfolge: [{"name": "geprüft", "ready": true}, …];
    # ready: Was so steht, nennt die Abhol-Mitteilung
    "ALTER TABLE form_steps ADD COLUMN stages jsonb NOT NULL DEFAULT '[]'",
    # der Zustand der Position an ihrem Schritt (der Name, wie er beim Setzen hieß), wer ihn gesetzt hat und wann;
    # told_at: mit diesem Zustand zur Abholung gemeldet
    "ALTER TABLE form_items ADD COLUMN stage text NOT NULL DEFAULT ''",
    "ALTER TABLE form_items ADD COLUMN stage_by_name text NOT NULL DEFAULT ''",
    "ALTER TABLE form_items ADD COLUMN stage_at timestamptz",
    "ALTER TABLE form_items ADD COLUMN told_at timestamptz",
]
DOWNGRADE = [
    "ALTER TABLE form_items DROP COLUMN told_at",
    "ALTER TABLE form_items DROP COLUMN stage_at",
    "ALTER TABLE form_items DROP COLUMN stage_by_name",
    "ALTER TABLE form_items DROP COLUMN stage",
    "ALTER TABLE form_steps DROP COLUMN stages",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
