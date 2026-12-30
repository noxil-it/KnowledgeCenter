"""Anträge (C-299): Personen aus Active Directory und Microsoft 365 einander zuordnen

Revision ID: 0126
"""

from alembic import op

revision = "0126"
down_revision = "0125"
branch_labels = None
depends_on = None

UPGRADE = [
    # Kennung des Kontos aus dem Active Directory (objectSid; in Microsoft 365 onPremisesSecurityIdentifier): Daran
    # findet sich dasselbe Konto im anderen Verzeichnis. Leer, bis der nächste Abgleich sie liest.
    "ALTER TABLE permission_people ADD COLUMN sid text NOT NULL DEFAULT ''",
]
DOWNGRADE = [
    "ALTER TABLE permission_people DROP COLUMN sid",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
