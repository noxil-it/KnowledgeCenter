"""Prozesse: Ablauf als Elemente mit Bahnen (Diagramm wird gezeichnet) und freigegebene Prozesse in der Suche

Revision ID: 0012
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

UPGRADE = [
    # Elemente des Ablaufs in ihrer Reihenfolge. lane: Bahn (Rolle). Verbindungen: next_id (bei Entscheidungen
    # yes_id/no_id); leer heißt: zum nächsten Element in der Reihenfolge. step_id verknüpft mit der Prozesskette.
    """
    CREATE TABLE process_flow (
      id          bigserial PRIMARY KEY,
      process_id  bigint NOT NULL REFERENCES processes(id) ON DELETE CASCADE,
      position    int NOT NULL DEFAULT 0,
      kind        text NOT NULL CHECK (kind IN ('start', 'schritt', 'entscheidung', 'ende')),
      lane        text NOT NULL DEFAULT '',
      label       text NOT NULL,
      sublabel    text NOT NULL DEFAULT '',
      description text NOT NULL DEFAULT '',
      next_id     bigint REFERENCES process_flow(id) ON DELETE SET NULL,
      yes_id      bigint REFERENCES process_flow(id) ON DELETE SET NULL,
      no_id       bigint REFERENCES process_flow(id) ON DELETE SET NULL,
      step_id     bigint REFERENCES process_steps(id) ON DELETE SET NULL
    )
    """,
    "CREATE INDEX process_flow_process_idx ON process_flow (process_id, position)",
    # Freigegebene Prozesse als Dokumente einer eigenen Quelle: so finden Suche und KI sie mit demselben Rechtefilter
    "ALTER TABLE sources DROP CONSTRAINT sources_kind_check",
    "ALTER TABLE sources ADD CONSTRAINT sources_kind_check CHECK (kind IN ('upload', 'share', 'm365', 'prozess'))",
    "INSERT INTO sources (kind, name, root, min_role, enabled) SELECT 'prozess', CASE WHEN EXISTS "
    "(SELECT 1 FROM sources WHERE name = 'Prozesse') THEN 'Prozesse (Prozesslandkarte)' ELSE 'Prozesse' END, '', "
    "'leser', true",
]

DOWNGRADE = [
    "DELETE FROM sources WHERE kind = 'prozess'",
    "ALTER TABLE sources DROP CONSTRAINT sources_kind_check",
    "ALTER TABLE sources ADD CONSTRAINT sources_kind_check CHECK (kind IN ('upload', 'share', 'm365'))",
    "DROP TABLE process_flow",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
