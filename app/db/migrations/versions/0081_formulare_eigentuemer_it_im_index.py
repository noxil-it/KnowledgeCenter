"""Suche und KI: laufende Formulare, Dateneigentümer und IT-Infrastruktur als eigene Quellen (C-138)

Revision ID: 0081
"""

from alembic import op

revision = "0081"
down_revision = "0080"
branch_labels = None
depends_on = None

BEFORE = "('upload', 'share', 'm365', 'prozess', 'seite', 'nachricht', 'kontakt', 'organigramm')"
NEW = "('formular', 'eigentuemer', 'it')"


def upgrade() -> None:
    op.execute("ALTER TABLE sources DROP CONSTRAINT sources_kind_check")
    op.execute(f"ALTER TABLE sources ADD CONSTRAINT sources_kind_check CHECK (kind IN ({BEFORE[1:-1]}, {NEW[1:-1]}))")


def downgrade() -> None:
    op.execute(f"DELETE FROM sources WHERE kind IN {NEW}")  # ihre Dokumente und Abschnitte gehen mit
    op.execute("ALTER TABLE sources DROP CONSTRAINT sources_kind_check")
    op.execute(f"ALTER TABLE sources ADD CONSTRAINT sources_kind_check CHECK (kind IN {BEFORE})")
