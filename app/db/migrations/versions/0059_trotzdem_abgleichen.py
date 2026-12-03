"""Abgleich: angehaltene Massenlöschung bestätigen (C-88)

Revision ID: 0059
"""

from alembic import op

revision = "0059"
down_revision = "0058"
branch_labels = None
depends_on = None

UPGRADE = [
    # wie viele Dateien gefehlt haben, als der Abgleich nichts gelöscht hat (sonst leer)
    "ALTER TABLE index_runs ADD COLUMN files_missing integer",
    # so viele fehlende Dateien darf dieser Abgleich löschen, weil jemand die Zahl bestätigt hat
    "ALTER TABLE jobs ADD COLUMN mass_delete_limit integer NOT NULL DEFAULT 0",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("ALTER TABLE jobs DROP COLUMN mass_delete_limit")
    op.execute("ALTER TABLE index_runs DROP COLUMN files_missing")
