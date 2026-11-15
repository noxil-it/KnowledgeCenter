"""Rolle je Benutzer fest vergeben, Benutzer aus Microsoft 365 vorab übernehmen

Revision ID: 0007
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

UPGRADE = [
    # Benutzer aus einem Verzeichnis: true heißt, die Verwaltung hat die Rolle fest vergeben; die Gruppen bei der
    # Anmeldung ändern sie dann nicht mehr. Vorab übernommene Benutzer (noch ohne Anmeldung) haben external_id NULL
    # und werden bei der ersten Anmeldung über m365_oid gefunden.
    "ALTER TABLE users ADD COLUMN role_fixed boolean NOT NULL DEFAULT false",
    "CREATE UNIQUE INDEX users_m365_oid ON users (m365_oid) WHERE m365_oid IS NOT NULL",
]

DOWNGRADE = [
    "DROP INDEX users_m365_oid",
    "ALTER TABLE users DROP COLUMN role_fixed",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
