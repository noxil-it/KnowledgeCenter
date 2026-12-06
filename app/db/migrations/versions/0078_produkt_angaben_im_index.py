"""Suche und KI: Nachrichten, Telefonliste und Organigramm als eigene Quellen (C-125)

Revision ID: 0078
"""

from alembic import op

revision = "0078"
down_revision = "0077"
branch_labels = None
depends_on = None

OWN = "('nachricht', 'kontakt', 'organigramm')"


def upgrade() -> None:
    op.execute("ALTER TABLE sources DROP CONSTRAINT sources_kind_check")
    op.execute("ALTER TABLE sources ADD CONSTRAINT sources_kind_check CHECK (kind IN "
               "('upload', 'share', 'm365', 'prozess', 'seite', 'nachricht', 'kontakt', 'organigramm'))")


def downgrade() -> None:
    op.execute(f"DELETE FROM sources WHERE kind IN {OWN}")  # ihre Dokumente und Abschnitte gehen mit
    op.execute("ALTER TABLE sources DROP CONSTRAINT sources_kind_check")
    op.execute("ALTER TABLE sources ADD CONSTRAINT sources_kind_check "
               "CHECK (kind IN ('upload', 'share', 'm365', 'prozess', 'seite'))")
