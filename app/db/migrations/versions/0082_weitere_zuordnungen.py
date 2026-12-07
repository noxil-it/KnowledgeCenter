"""Organigramm: eine Person an mehreren Stellen und Positionen, mehrere Personen je Position (C-139)

Revision ID: 0082
"""

from alembic import op

revision = "0082"
down_revision = "0081"
branch_labels = None
depends_on = None

UPGRADE = [
    # Wo eine Person außer an ihrem Platz (org_people.unit_id und title, org_positions.person_id) noch steht: an der
    # Stelle einer Abteilung (unit_id mit Bezeichnung title) oder an einer Position (position_id). Ihr Platz bleibt,
    # was er ist; den einer Person aus dem Verzeichnis pflegt weiter der Abgleich.
    """
    CREATE TABLE org_assignments (
      id          bigserial PRIMARY KEY,
      person_id   bigint NOT NULL REFERENCES org_people(id) ON DELETE CASCADE,
      unit_id     bigint REFERENCES org_units(id) ON DELETE CASCADE,
      title       text NOT NULL DEFAULT '',
      position_id bigint REFERENCES org_positions(id) ON DELETE CASCADE,
      CHECK ((unit_id IS NULL) <> (position_id IS NULL))
    )
    """,
    "CREATE UNIQUE INDEX org_assignments_stelle ON org_assignments (person_id, unit_id, lower(title)) "
    "WHERE unit_id IS NOT NULL",
    "CREATE UNIQUE INDEX org_assignments_position ON org_assignments (person_id, position_id) "
    "WHERE position_id IS NOT NULL",
    "CREATE INDEX org_assignments_unit_idx ON org_assignments (unit_id)",
    "CREATE INDEX org_assignments_position_idx ON org_assignments (position_id)",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE org_assignments")
