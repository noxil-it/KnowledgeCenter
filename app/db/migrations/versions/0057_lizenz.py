"""Lizenz: der hinterlegte Lizenzschlüssel (C-81)

Revision ID: 0057
"""

from alembic import op

revision = "0057"
down_revision = "0056"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Höchstens eine Zeile. Der Schlüssel ist signiert; ob er gilt, prüfen App und Indexer bei jedem Lesen selbst.
    op.execute("""
    CREATE TABLE license (
        id smallint PRIMARY KEY DEFAULT 1 CHECK (id = 1),
        key text NOT NULL,
        entered_at timestamptz NOT NULL DEFAULT now(),
        entered_by text NOT NULL DEFAULT ''
    )""")


def downgrade() -> None:
    op.execute("DROP TABLE license")
