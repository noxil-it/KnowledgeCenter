"""Organigramm: Titel (Dr., Prof.) je Person

Revision ID: 0095
"""

from alembic import op

revision = "0095"
down_revision = "0094"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE org_people ADD COLUMN honorific text NOT NULL DEFAULT ''")


def downgrade() -> None:
    op.execute("ALTER TABLE org_people DROP COLUMN honorific")
