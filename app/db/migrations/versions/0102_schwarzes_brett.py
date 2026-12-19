"""Schwarzes Brett: Anzeigen der Belegschaft (C-221)

Revision ID: 0102
"""

from alembic import op

revision = "0102"
down_revision = "0101"
branch_labels = None
depends_on = None

UPGRADE = [
    """
    CREATE TABLE board_posts (
      id         serial PRIMARY KEY,
      kind       text NOT NULL CHECK (kind IN ('biete', 'suche', 'verschenke', 'sonstiges')),
      title      text NOT NULL,
      body       text NOT NULL DEFAULT '',
      price      text NOT NULL DEFAULT '',
      contact    text NOT NULL DEFAULT '',
      expires_on date NOT NULL,
      done       boolean NOT NULL DEFAULT false,
      image      bytea,
      image_type text,
      author_id  bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX board_posts_open ON board_posts (expires_on) WHERE NOT done",
    "CREATE INDEX board_posts_author ON board_posts (author_id)",
    "INSERT INTO right_grants (right_key, kind, value) SELECT 'board.moderate', 'gruppe', CAST(id AS text) "
    "FROM user_groups WHERE system_key = 'redakteur'",
]

DOWNGRADE = ["DELETE FROM right_grants WHERE right_key = 'board.moderate'", "DROP TABLE board_posts"]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
