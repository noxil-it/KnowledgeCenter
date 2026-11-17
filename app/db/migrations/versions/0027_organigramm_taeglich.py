"""Organigramm: der Abgleich läuft täglich zu einer Uhrzeit (Vorgabe 02:00) statt alle … Stunden

Revision ID: 0027
"""

from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # die alte Einstellung in Stunden gibt es nicht mehr; 0 hieß „nur auf Knopfdruck“ und bleibt das (leere Uhrzeit)
    op.execute("INSERT INTO settings (key, value) SELECT 'org_sync_time', '' FROM settings "
               "WHERE key = 'org_sync_hours' AND value = '0' ON CONFLICT (key) DO NOTHING")
    op.execute("DELETE FROM settings WHERE key = 'org_sync_hours'")


def downgrade() -> None:
    op.execute("DELETE FROM settings WHERE key = 'org_sync_time'")
