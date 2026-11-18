"""Organigramm: E-Mail-Domains einer Gesellschaft, nach denen der Abgleich Personen und Abteilungen zuordnet

Revision ID: 0030
"""

from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # kommagetrennt, klein geschrieben, ohne @: „firma.de,firma.com“
    op.execute("ALTER TABLE org_companies ADD COLUMN domains text NOT NULL DEFAULT ''")


def downgrade() -> None:
    op.execute("ALTER TABLE org_companies DROP COLUMN domains")
