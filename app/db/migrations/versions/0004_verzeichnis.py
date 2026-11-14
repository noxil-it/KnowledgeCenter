"""Anmeldung über Verzeichnisdienste: Gruppen der Benutzer, Sichtbarkeit von Quellen über Gruppen

Revision ID: 0004
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

UPGRADE = [
    # Gruppen aus dem Verzeichnis (klein geschrieben), bei jeder Anmeldung aktualisiert
    "ALTER TABLE users ADD COLUMN groups text[] NOT NULL DEFAULT '{}'",
    # Mitglieder dieser Gruppen sehen die Quelle auch dann, wenn ihre Rolle unter min_role liegt
    "ALTER TABLE sources ADD COLUMN allowed_groups text[] NOT NULL DEFAULT '{}'",
]

DOWNGRADE = [
    "ALTER TABLE sources DROP COLUMN allowed_groups",
    "ALTER TABLE users DROP COLUMN groups",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
