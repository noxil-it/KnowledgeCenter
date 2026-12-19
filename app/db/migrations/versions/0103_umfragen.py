"""Umfragen: eine Frage mit Antworten zur Wahl, Ergebnis als Zahlen (C-222)

Revision ID: 0103
"""

from alembic import op

revision = "0103"
down_revision = "0102"
branch_labels = None
depends_on = None

UPGRADE = [
    """
    CREATE TABLE polls (
      id         serial PRIMARY KEY,
      question   text NOT NULL,
      options    text[] NOT NULL,
      multiple   boolean NOT NULL DEFAULT false,
      closes_on  date,
      closed_at  timestamptz,
      author_id  bigint REFERENCES users(id) ON DELETE SET NULL,
      created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE poll_votes (
      poll_id    integer NOT NULL REFERENCES polls(id) ON DELETE CASCADE,
      user_id    bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      choice     smallint NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (poll_id, user_id, choice)
    )
    """,
    "CREATE INDEX poll_votes_user ON poll_votes (user_id)",
    "INSERT INTO right_grants (right_key, kind, value) SELECT 'polls.write', 'gruppe', CAST(id AS text) "
    "FROM user_groups WHERE system_key = 'redakteur'",
]

DOWNGRADE = ["DELETE FROM right_grants WHERE right_key = 'polls.write'", "DROP TABLE poll_votes", "DROP TABLE polls"]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
