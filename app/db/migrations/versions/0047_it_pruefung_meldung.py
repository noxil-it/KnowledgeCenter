"""IT-Infrastruktur: Systeme automatisch prüfen, Störungen melden (C-63)

Revision ID: 0047
"""

from alembic import op

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None

UPGRADE = [
    # Automatische Prüfung eines Systems: http (Adresse) oder tcp (server:port); leer: keine
    "ALTER TABLE it_systems ADD COLUMN check_kind text NOT NULL DEFAULT '' CHECK (check_kind IN ('', 'http', 'tcp'))",
    "ALTER TABLE it_systems ADD COLUMN check_target text NOT NULL DEFAULT ''",
    "ALTER TABLE it_systems ADD COLUMN check_failures int NOT NULL DEFAULT 0",
    "ALTER TABLE it_systems ADD COLUMN check_at timestamptz",
    "ALTER TABLE it_systems ADD COLUMN check_error text NOT NULL DEFAULT ''",
    # der Ausfall, den die Prüfung angelegt hat und wieder schließt
    "ALTER TABLE it_systems ADD COLUMN check_incident_id integer REFERENCES it_incidents(id) ON DELETE SET NULL",
    # Meldungen der Benutzer („Störung melden“); die IT übernimmt sie als Störung oder schließt sie
    """
    CREATE TABLE it_reports (
      id          serial PRIMARY KEY,
      system_id   integer REFERENCES it_systems(id) ON DELETE SET NULL,
      title       text NOT NULL,
      description text NOT NULL DEFAULT '',
      reporter_id bigint REFERENCES users(id) ON DELETE SET NULL,
      created_at  timestamptz NOT NULL DEFAULT now(),
      status      text NOT NULL DEFAULT 'neu' CHECK (status IN ('neu', 'uebernommen', 'erledigt')),
      incident_id integer REFERENCES it_incidents(id) ON DELETE SET NULL,
      closed_at   timestamptz
    )
    """,
]

DOWNGRADE = [
    "DROP TABLE it_reports",
    "ALTER TABLE it_systems DROP COLUMN check_incident_id",
    "ALTER TABLE it_systems DROP COLUMN check_error",
    "ALTER TABLE it_systems DROP COLUMN check_at",
    "ALTER TABLE it_systems DROP COLUMN check_failures",
    "ALTER TABLE it_systems DROP COLUMN check_target",
    "ALTER TABLE it_systems DROP COLUMN check_kind",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
