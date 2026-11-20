"""Sprache der Oberfläche je Konto (C-64)

Revision ID: 0048
"""

from alembic import op

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # leer: die Sprache des Browsers; sonst de oder en
    op.execute("ALTER TABLE users ADD COLUMN lang text NOT NULL DEFAULT '' CHECK (lang IN ('', 'de', 'en'))")


def downgrade() -> None:
    op.execute("ALTER TABLE users DROP COLUMN lang")
