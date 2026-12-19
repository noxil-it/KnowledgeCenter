"""Suche und KI: kommende Termine als eigene Quelle (C-223)

Revision ID: 0104
"""

from alembic import op

revision = "0104"
down_revision = "0103"
branch_labels = None
depends_on = None

BEFORE = ("('upload', 'share', 'm365', 'prozess', 'seite', 'nachricht', 'kontakt', 'organigramm', 'formular', "
          "'eigentuemer', 'it')")
NEW = "('termin')"


def upgrade() -> None:
    op.execute("ALTER TABLE sources DROP CONSTRAINT sources_kind_check")
    op.execute(f"ALTER TABLE sources ADD CONSTRAINT sources_kind_check CHECK (kind IN ({BEFORE[1:-1]}, {NEW[1:-1]}))")


def downgrade() -> None:
    op.execute(f"DELETE FROM sources WHERE kind IN {NEW}")  # ihre Dokumente und Abschnitte gehen mit
    op.execute("ALTER TABLE sources DROP CONSTRAINT sources_kind_check")
    op.execute(f"ALTER TABLE sources ADD CONSTRAINT sources_kind_check CHECK (kind IN {BEFORE})")
