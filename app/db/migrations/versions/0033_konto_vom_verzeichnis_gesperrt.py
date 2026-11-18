"""Benutzer: vom Verzeichnisabgleich gesperrt (B-12)

Revision ID: 0033
"""

from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # gesetzt, wenn der Abgleich das Konto gesperrt hat, weil es im Verzeichnis gesperrt oder gelöscht ist; nur solche
    # Konten gibt der Abgleich wieder frei. Von Hand gesperrte Konten (active false, Spalte leer) fasst er nicht an.
    op.execute("ALTER TABLE users ADD COLUMN dir_locked_at timestamptz")


def downgrade() -> None:
    op.execute("ALTER TABLE users DROP COLUMN dir_locked_at")
