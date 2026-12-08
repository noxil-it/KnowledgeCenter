"""Tätigkeitsfelder je Person und Anlaufstelle je Abteilung (C-146)

Revision ID: 0084
"""

from alembic import op

revision = "0084"
down_revision = "0083"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Tätigkeitsfelder einer Person, zugeordnet über ihre E-Mail-Adresse (klein geschrieben): So gelten sie für
    # Konto, Telefonliste und Organigramm, auch für Personen, die sich noch nie angemeldet haben
    op.execute("""
        CREATE TABLE person_topics (
            email text PRIMARY KEY CHECK (email <> '' AND email = lower(email)),
            topics text[] NOT NULL DEFAULT '{}',
            updated_by bigint REFERENCES users(id) ON DELETE SET NULL,
            updated_at timestamptz NOT NULL DEFAULT now()
        )""")
    # Anlaufstelle einer Abteilung: ein Eintrag der Telefonliste (z. B. „IT-Support“); gilt auch für ihre Unterabteilungen
    op.execute("ALTER TABLE org_units ADD COLUMN contact_entry_id bigint REFERENCES phone_entries(id) ON DELETE SET NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE org_units DROP COLUMN contact_entry_id")
    op.execute("DROP TABLE person_topics")
