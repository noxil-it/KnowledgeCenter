"""Konten: merken, ob die E-Mail-Adresse unter „Mein Konto“ selbst eingetragen wurde (B-41)

Revision ID: 0092
"""

from alembic import op

revision = "0092"
down_revision = "0091"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Bestehende Adressen gelten als vom Verzeichnis oder der Verwaltung eingetragen: Woher sie stammen, ist nicht
    # mehr festzustellen, und sonst verlöre die Anmeldung über den zweiten Weg ihr Konto (C-144)
    op.execute("ALTER TABLE users ADD COLUMN email_self boolean NOT NULL DEFAULT false")


def downgrade() -> None:
    op.execute("ALTER TABLE users DROP COLUMN email_self")
