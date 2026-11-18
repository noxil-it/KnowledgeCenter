"""Organigramm: Personen, Abteilungen und Gesellschaften aus dem Verzeichnis lassen sich ausblenden

Revision ID: 0029
"""

from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None

TABLES = ("org_people", "org_units", "org_companies")


def upgrade() -> None:
    # Was aus dem Verzeichnis kommt, käme nach dem Löschen mit dem nächsten Abgleich zurück. „Entfernen“ blendet es
    # deshalb aus: Der Eintrag bleibt, der Abgleich pflegt ihn weiter, das Organigramm zeigt ihn nicht.
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ADD COLUMN hidden boolean NOT NULL DEFAULT false")


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} DROP COLUMN hidden")
