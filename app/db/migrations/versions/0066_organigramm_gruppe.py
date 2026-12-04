"""Organigramm: Gruppe, die Gesellschaften zusammenfasst

Revision ID: 0066
"""

from alembic import op

revision = "0066"
down_revision = "0065"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # eine Gruppe ist ein von Hand angelegter Knoten über Gesellschaften; die Gesellschaften darunter pflegt weiter
    # der Abgleich
    op.execute("ALTER TABLE org_companies ADD COLUMN is_group boolean NOT NULL DEFAULT false")


def downgrade() -> None:
    op.execute("ALTER TABLE org_companies DROP COLUMN is_group")
