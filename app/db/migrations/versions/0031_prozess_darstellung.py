"""Prozesse: Darstellung der Schritte in der Sicht (untereinander oder nebeneinander)

Revision ID: 0031
"""

from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # liste: Schritte untereinander (ein Ablauf); spalten: nebeneinander (Teilprozesse eines Prozesses)
    op.execute("ALTER TABLE processes ADD COLUMN layout text NOT NULL DEFAULT 'liste'")


def downgrade() -> None:
    op.execute("ALTER TABLE processes DROP COLUMN layout")
