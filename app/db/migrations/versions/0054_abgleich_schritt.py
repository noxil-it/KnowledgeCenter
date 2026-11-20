"""Abgleich: Schritt und Stand für die Übersicht (C-75)

Revision ID: 0054
"""

from alembic import op

revision = "0054"
down_revision = "0053"
branch_labels = None
depends_on = None

UPGRADE = [
    # woran ein laufender Abgleich gerade arbeitet (ordner, vergleich, rechte) und wie weit er ist
    "ALTER TABLE index_runs ADD COLUMN step text",
    "ALTER TABLE index_runs ADD COLUMN step_done integer",
    "ALTER TABLE index_runs ADD COLUMN step_total integer",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("ALTER TABLE index_runs DROP COLUMN step_total")
    op.execute("ALTER TABLE index_runs DROP COLUMN step_done")
    op.execute("ALTER TABLE index_runs DROP COLUMN step")
