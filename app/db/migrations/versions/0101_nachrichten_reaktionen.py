"""Nachrichten: „Gefällt mir“ und Kommentare (C-218)

Revision ID: 0101
"""

from alembic import op

revision = "0101"
down_revision = "0100"
branch_labels = None
depends_on = None

UPGRADE = [
    """
    CREATE TABLE news_likes (
      news_id    integer NOT NULL REFERENCES news(id) ON DELETE CASCADE,
      user_id    bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (news_id, user_id)
    )
    """,
    "CREATE INDEX news_likes_user ON news_likes (user_id)",
    """
    CREATE TABLE news_comments (
      id         bigserial PRIMARY KEY,
      news_id    integer NOT NULL REFERENCES news(id) ON DELETE CASCADE,
      user_id    bigint REFERENCES users(id) ON DELETE SET NULL,
      body       text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX news_comments_news ON news_comments (news_id, id)",
    "CREATE INDEX news_comments_user ON news_comments (user_id)",
    # je Nachricht abschaltbar (Ankündigungen, zu denen es nichts zu sagen gibt)
    "ALTER TABLE news ADD COLUMN feedback_off boolean NOT NULL DEFAULT false",
]

DOWNGRADE = ["ALTER TABLE news DROP COLUMN feedback_off", "DROP TABLE news_comments", "DROP TABLE news_likes"]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
