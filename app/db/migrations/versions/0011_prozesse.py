"""Prozesse: Prozesslandkarte, Steckbrief mit Prozesskette, Versionen und Überprüfung

Revision ID: 0011
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

UPGRADE = [
    # Ein Prozess der Landkarte. category: fuehrung, kern, unterstuetzung; position: Reihenfolge (bei Kernprozessen
    # die Nummer in der Kette). Status entwurf oder freigegeben; „Überprüfung fällig“ ergibt sich aus next_review.
    # Listen (Vorgaben, Risiken) als text[], Kennzahlen als JSON [{name, target, frequency}].
    """
    CREATE TABLE processes (
      id              bigserial PRIMARY KEY,
      title           text NOT NULL,
      category        text NOT NULL CHECK (category IN ('fuehrung', 'kern', 'unterstuetzung')),
      position        int NOT NULL DEFAULT 0,
      owner_unit_id   bigint REFERENCES org_units(id) ON DELETE SET NULL,
      owner_label     text NOT NULL DEFAULT '',
      systems         text[] NOT NULL DEFAULT '{}',
      status          text NOT NULL DEFAULT 'entwurf' CHECK (status IN ('entwurf', 'freigegeben')),
      version         int NOT NULL DEFAULT 0,
      purpose         text NOT NULL DEFAULT '',
      requirements    text[] NOT NULL DEFAULT '{}',
      kpis            jsonb NOT NULL DEFAULT '[]',
      risks           text[] NOT NULL DEFAULT '{}',
      notes           text NOT NULL DEFAULT '',
      review_months   int NOT NULL DEFAULT 12,
      next_review     date,
      updated_at      timestamptz NOT NULL DEFAULT now(),
      updated_by      bigint REFERENCES users(id) ON DELETE SET NULL
    )
    """,
    # Schritte der Prozesskette. Risiken als JSON [{level: niedrig|mittel|hoch, text}].
    """
    CREATE TABLE process_steps (
      id          bigserial PRIMARY KEY,
      process_id  bigint NOT NULL REFERENCES processes(id) ON DELETE CASCADE,
      position    int NOT NULL DEFAULT 0,
      title       text NOT NULL,
      description text NOT NULL DEFAULT '',
      inputs      text[] NOT NULL DEFAULT '{}',
      outputs     text[] NOT NULL DEFAULT '{}',
      roles       text[] NOT NULL DEFAULT '{}',
      tools       text[] NOT NULL DEFAULT '{}',
      risks       jsonb NOT NULL DEFAULT '[]'
    )
    """,
    "CREATE INDEX process_steps_process_idx ON process_steps (process_id, position)",
    # Verknüpfte Dokumente der Ablage, am Prozess oder an einem Schritt
    """
    CREATE TABLE process_documents (
      id          bigserial PRIMARY KEY,
      process_id  bigint NOT NULL REFERENCES processes(id) ON DELETE CASCADE,
      step_id     bigint REFERENCES process_steps(id) ON DELETE CASCADE,
      document_id bigint NOT NULL REFERENCES documents(id) ON DELETE CASCADE
    )
    """,
    "CREATE UNIQUE INDEX process_documents_unique ON process_documents (process_id, COALESCE(step_id, 0), document_id)",
    # Freigegebene Fassungen: der ganze Steckbrief als JSON, zum Nachlesen in der Historie
    """
    CREATE TABLE process_versions (
      id          bigserial PRIMARY KEY,
      process_id  bigint NOT NULL REFERENCES processes(id) ON DELETE CASCADE,
      version     int NOT NULL,
      content     jsonb NOT NULL,
      note        text NOT NULL DEFAULT '',
      released_at timestamptz NOT NULL DEFAULT now(),
      released_by bigint REFERENCES users(id) ON DELETE SET NULL,
      UNIQUE (process_id, version)
    )
    """,
    """
    CREATE TABLE process_reviews (
      id          bigserial PRIMARY KEY,
      process_id  bigint NOT NULL REFERENCES processes(id) ON DELETE CASCADE,
      reviewed_at timestamptz NOT NULL DEFAULT now(),
      reviewed_by bigint REFERENCES users(id) ON DELETE SET NULL,
      note        text NOT NULL DEFAULT ''
    )
    """,
]

DOWNGRADE = ["DROP TABLE process_reviews", "DROP TABLE process_versions", "DROP TABLE process_documents",
             "DROP TABLE process_steps", "DROP TABLE processes"]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
