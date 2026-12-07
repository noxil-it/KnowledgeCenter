"""Abteilungen aus dem Verzeichnis dürfen gleich heißen, wenn sie zu verschiedenen Gesellschaften gehören (C-132)

Revision ID: 0080
"""

from alembic import op

revision = "0080"
down_revision = "0079"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Bisher gab es je Name höchstens eine Abteilung aus dem Verzeichnis. Jetzt bestimmt sie Name und Gesellschaft;
    # welche zu welcher Gesellschaft gehört, hält der Abgleich selbst auseinander (app/org.py, store).
    op.execute("DROP INDEX org_units_directory_name")
    op.execute("CREATE INDEX org_units_directory_name ON org_units (name) WHERE source = 'verzeichnis'")


def downgrade() -> None:
    # gelingt nur, solange keine zwei Abteilungen aus dem Verzeichnis gleich heißen
    op.execute("DROP INDEX org_units_directory_name")
    op.execute("CREATE UNIQUE INDEX org_units_directory_name ON org_units (name) WHERE source = 'verzeichnis'")
