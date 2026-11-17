"""Telefonliste: der Abgleich im Hintergrund läuft in Minuten (Vorgabe 15) statt in Stunden

Revision ID: 0026
"""

from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # die alte Einstellung in Stunden gibt es nicht mehr; es gilt die neue Vorgabe, bis jemand sie ändert
    op.execute("DELETE FROM settings WHERE key = 'phone_sync_hours'")


def downgrade() -> None:
    op.execute("DELETE FROM settings WHERE key = 'phone_sync_minutes'")
