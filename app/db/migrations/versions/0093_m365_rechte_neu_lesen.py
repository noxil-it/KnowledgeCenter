"""Microsoft 365: Rechte aller Dateien beim nächsten Abgleich neu lesen (B-42)

Seitengruppen mit Schreib- oder Besitzrecht galten bisher als alle Mitglieder der Microsoft-365-Gruppe der Seite.
Jetzt zählt dafür nur die Mitglieder-Gruppe; die Besitzer-Gruppe steht für die Besitzer, eigene Seitengruppen für
niemanden. Die gespeicherten Rechte stammen noch aus der alten Zuordnung.

Revision ID: 0093
"""

from alembic import op

revision = "0093"
down_revision = "0092"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE m365_drives SET full_sync_at = NULL")
    # die Kennungen der Benutzer (jetzt auch: Besitzer welcher Gruppen) holt derselbe Abgleich
    op.execute("UPDATE users SET m365_principals_at = NULL WHERE m365_oid IS NOT NULL")


def downgrade() -> None:
    pass
