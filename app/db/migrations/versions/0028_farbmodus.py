"""Benutzer: gewählter Farbmodus (System, Hell, Dunkel), damit er auf jedem Gerät gilt

Revision ID: 0028
"""

from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # leer: noch nichts gewählt, es gilt die Einstellung des Systems
    op.execute("ALTER TABLE users ADD COLUMN theme text NOT NULL DEFAULT '' "
               "CHECK (theme IN ('', 'system', 'light', 'dark'))")


def downgrade() -> None:
    op.execute("ALTER TABLE users DROP COLUMN theme")
