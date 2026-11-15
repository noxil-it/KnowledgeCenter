"""Logo je Gesellschaft (für die Prozessübersicht und das Organigramm)

Revision ID: 0015
"""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

UPGRADE = [
    "ALTER TABLE org_companies ADD COLUMN logo bytea",
    "ALTER TABLE org_companies ADD COLUMN logo_type text NOT NULL DEFAULT ''",
    # steigt mit jedem neuen Logo: steht in der Adresse des Bildes, damit der Browser das alte nicht weiter zeigt
    "ALTER TABLE org_companies ADD COLUMN logo_version int NOT NULL DEFAULT 0",
]

DOWNGRADE = [
    "ALTER TABLE org_companies DROP COLUMN logo_version",
    "ALTER TABLE org_companies DROP COLUMN logo_type",
    "ALTER TABLE org_companies DROP COLUMN logo",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
