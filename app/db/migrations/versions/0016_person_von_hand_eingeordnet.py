"""Personen aus dem Verzeichnis lassen sich von Hand in eine Abteilung und Stelle einordnen

Revision ID: 0016
"""

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # von Hand eingeordnet: Abteilung und Stelle bleiben beim Abgleich, alles andere kommt weiter aus dem Verzeichnis
    op.execute("ALTER TABLE org_people ADD COLUMN placed boolean NOT NULL DEFAULT false")


def downgrade() -> None:
    op.execute("ALTER TABLE org_people DROP COLUMN placed")
