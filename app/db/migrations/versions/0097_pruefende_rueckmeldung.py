"""Überprüfungen: Rückmeldung der Prüfenden (keine Änderungen, Änderungsvorschlag, Entwurf)

result gilt wie checked_at und note für den laufenden Turnus. Leer bei gesetztem checked_at: Vermerk aus der Zeit
davor („geprüft“).

Revision ID: 0097
"""

from alembic import op

revision = "0097"
down_revision = "0096"
branch_labels = None
depends_on = None

CHECK = "CHECK (result IN ('', 'ohne', 'vorschlag', 'entwurf'))"


def upgrade() -> None:
    for table in ("review_reviewers", "review_groups"):
        op.execute(f"ALTER TABLE {table} ADD COLUMN result text NOT NULL DEFAULT '' {CHECK}")


def downgrade() -> None:
    for table in ("review_reviewers", "review_groups"):
        op.execute(f"ALTER TABLE {table} DROP COLUMN result")
