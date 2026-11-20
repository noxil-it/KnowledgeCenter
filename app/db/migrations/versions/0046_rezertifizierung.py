"""Dateneigentümer: Rezertifizierung der Zugriffe mit einstellbarem Turnus (C-62)

Revision ID: 0046
"""

from alembic import op

revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None

UPGRADE = [
    # Turnus dieses Orts in Monaten; NULL: die Vorgabe aus den Einstellungen, 0: nie
    "ALTER TABLE data_locations ADD COLUMN recert_months int CHECK (recert_months BETWEEN 0 AND 120)",
    "ALTER TABLE data_locations ADD COLUMN recert_at timestamptz",
    "ALTER TABLE data_locations ADD COLUMN recert_by text NOT NULL DEFAULT ''",
    "ALTER TABLE data_locations ADD COLUMN recert_reminded date",
    # Verlauf der Bestätigungen (Nachweis)
    """
    CREATE TABLE data_recerts (
      id           bigserial PRIMARY KEY,
      location_id  integer NOT NULL REFERENCES data_locations(id) ON DELETE CASCADE,
      confirmed_at timestamptz NOT NULL DEFAULT now(),
      user_id      bigint REFERENCES users(id) ON DELETE SET NULL,
      name         text NOT NULL,
      note         text NOT NULL DEFAULT ''
    )
    """,
    "CREATE INDEX data_recerts_location ON data_recerts (location_id, confirmed_at)",
]

DOWNGRADE = [
    "DROP TABLE data_recerts",
    "ALTER TABLE data_locations DROP COLUMN recert_reminded",
    "ALTER TABLE data_locations DROP COLUMN recert_by",
    "ALTER TABLE data_locations DROP COLUMN recert_at",
    "ALTER TABLE data_locations DROP COLUMN recert_months",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
