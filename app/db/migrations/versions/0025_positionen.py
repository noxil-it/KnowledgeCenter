"""Organigramm: Positionen (einzelne Rolle mit höchstens einer Person, ohne eigene Abteilung)

Revision ID: 0025
"""

from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

UPGRADE = [
    # Hängt unter einer Abteilung, unter einer Gesellschaft oder steht ganz oben (beides leer). Ohne Person gilt
    # sie als unbesetzt; verschwindet die Person aus dem Verzeichnis, bleibt die Position stehen.
    """
    CREATE TABLE org_positions (
      id         bigserial PRIMARY KEY,
      name       text NOT NULL,
      unit_id    bigint REFERENCES org_units(id) ON DELETE SET NULL,
      company_id bigint REFERENCES org_companies(id) ON DELETE SET NULL,
      person_id  bigint REFERENCES org_people(id) ON DELETE SET NULL,
      position   int NOT NULL DEFAULT 0,
      CHECK (unit_id IS NULL OR company_id IS NULL)
    )
    """,
    "CREATE INDEX org_positions_unit_idx ON org_positions (unit_id)",
    "CREATE INDEX org_positions_company_idx ON org_positions (company_id)",
    "CREATE INDEX org_positions_person_idx ON org_positions (person_id)",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE org_positions")
