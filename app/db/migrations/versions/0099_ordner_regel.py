"""Überprüfungen: Regel am Ordner für später hochgeladene Dokumente

Die Einrichtung je Ordner (C-214) galt nur für die Dokumente, die schon da waren. Die Regel hält Turnus,
verantwortliche Person und Prüfende am Ordner fest: Ein Dokument, das neu in den Ordner kommt, bekommt sie.
subfolders: gilt auch für die Ordner darunter, soweit dort keine eigene Regel steht.

Revision ID: 0099
"""

from alembic import op

revision = "0099"
down_revision = "0098"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE folder_reviews (
            folder_id bigint PRIMARY KEY REFERENCES folders(id) ON DELETE CASCADE,
            interval_months int NOT NULL CHECK (interval_months BETWEEN 1 AND 120),
            responsible_id bigint REFERENCES users(id) ON DELETE SET NULL,
            subfolders boolean NOT NULL DEFAULT false,
            created_by bigint REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )""")
    op.execute("""
        CREATE TABLE folder_review_users (
            folder_id bigint NOT NULL REFERENCES folder_reviews(folder_id) ON DELETE CASCADE,
            user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            PRIMARY KEY (folder_id, user_id)
        )""")
    op.execute("""
        CREATE TABLE folder_review_groups (
            folder_id bigint NOT NULL REFERENCES folder_reviews(folder_id) ON DELETE CASCADE,
            group_id integer NOT NULL REFERENCES user_groups(id) ON DELETE CASCADE,
            PRIMARY KEY (folder_id, group_id)
        )""")


def downgrade() -> None:
    for table in ("folder_review_groups", "folder_review_users", "folder_reviews"):
        op.execute(f"DROP TABLE {table}")
