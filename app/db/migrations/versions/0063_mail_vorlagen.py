"""E-Mail-Vorlagen je Ereignis; Mitteilungen merken Ereignis und Werte der Platzhalter

Revision ID: 0063
"""

from alembic import op

revision = "0063"
down_revision = "0062"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE TABLE mail_templates (key text PRIMARY KEY, subject text NOT NULL, body text NOT NULL, "
               "updated_at timestamptz NOT NULL DEFAULT now())")
    op.execute("ALTER TABLE notifications ADD COLUMN template text NOT NULL DEFAULT ''")
    op.execute("ALTER TABLE notifications ADD COLUMN data jsonb NOT NULL DEFAULT '{}'")


def downgrade() -> None:
    op.execute("ALTER TABLE notifications DROP COLUMN data")
    op.execute("ALTER TABLE notifications DROP COLUMN template")
    op.execute("DROP TABLE mail_templates")
