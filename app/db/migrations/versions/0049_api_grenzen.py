"""Schnittstelle: eigene Grenze der Anfragen je API-Schlüssel (C-65)

Revision ID: 0049
"""

from alembic import op

revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Anfragen je Minute; leer: die Vorgabe der Verwaltung, 0: unbegrenzt
    op.execute("ALTER TABLE api_keys ADD COLUMN rate_limit integer CHECK (rate_limit >= 0), "
               "ADD COLUMN search_limit integer CHECK (search_limit >= 0)")


def downgrade() -> None:
    op.execute("ALTER TABLE api_keys DROP COLUMN rate_limit, DROP COLUMN search_limit")
