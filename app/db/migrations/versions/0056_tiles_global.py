"""Kacheln der Startseite gelten nur noch für alle oder eine Abteilung: eigene Kacheln je Person entfallen (C-78)

Revision ID: 0056
"""

from alembic import op

revision = "0056"
down_revision = "0055"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Eigene Kacheln zeigt seit 0.63.0 niemand mehr an; mit der Spalte verschwindet auch die Unterscheidung.
    op.execute("DELETE FROM app_tiles WHERE user_id IS NOT NULL")
    op.execute("ALTER TABLE app_tiles DROP COLUMN user_id")


def downgrade() -> None:
    # Die gelöschten eigenen Kacheln kommen nicht zurück, nur die Spalte.
    op.execute("ALTER TABLE app_tiles ADD COLUMN user_id integer REFERENCES users(id) ON DELETE CASCADE")
