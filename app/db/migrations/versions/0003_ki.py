"""KI-Anbindung: Messwerte der Antworten im query_log, Kennung des Embedding-Modells

Revision ID: 0003
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

UPGRADE = [
    """
    ALTER TABLE query_log
      ADD COLUMN mode text,                -- volltext | hybrid, jeweils mit "+rerank"
      ADD COLUMN t_rerank_ms int,
      ADD COLUMN t_first_token_ms int,
      ADD COLUMN t_total_ms int,
      ADD COLUMN prompt_tokens int,
      ADD COLUMN completion_tokens int,
      ADD COLUMN source_ids bigint[],      -- Abschnitte, die die Antwort-KI bekommen hat
      ADD COLUMN model text,
      ADD COLUMN feedback smallint         -- 1 hilfreich, -1 nicht hilfreich
    """,
    """
    CREATE TABLE meta (
      key   text PRIMARY KEY,
      value text NOT NULL
    )
    """,
]

DOWNGRADE = [
    "DROP TABLE meta",
    "ALTER TABLE query_log DROP COLUMN mode, DROP COLUMN t_rerank_ms, DROP COLUMN t_first_token_ms, "
    "DROP COLUMN t_total_ms, DROP COLUMN prompt_tokens, DROP COLUMN completion_tokens, DROP COLUMN source_ids, "
    "DROP COLUMN model, DROP COLUMN feedback",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
