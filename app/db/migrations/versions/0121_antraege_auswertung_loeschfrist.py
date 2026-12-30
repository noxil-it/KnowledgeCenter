"""Anträge (C-279, C-280): Löschfrist und Auswertung mit Jahresbericht, je Antragsformular einschaltbar

Revision ID: 0121
"""

from alembic import op

revision = "0121"
down_revision = "0120"
branch_labels = None
depends_on = None

UPGRADE = [
    # abgeschlossene Anträge dieses Formulars nach so vielen Monaten löschen; 0: nie
    "ALTER TABLE forms ADD COLUMN keep_months integer NOT NULL DEFAULT 0 CHECK (keep_months BETWEEN 0 AND 120)",
    "ALTER TABLE forms ADD COLUMN report boolean NOT NULL DEFAULT false",
]
DOWNGRADE = [
    "ALTER TABLE forms DROP COLUMN report",
    "ALTER TABLE forms DROP COLUMN keep_months",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
