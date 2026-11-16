"""Telefonliste: Einträge aus Microsoft 365, Active Directory und von Hand, Favoriten, ausgeblendete Mobilnummer

Revision ID: 0017
"""

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE phone_entries (
            id serial PRIMARY KEY,
            source text NOT NULL CHECK (source IN ('m365', 'ldap', 'hand')),
            external_key text,
            kind text NOT NULL DEFAULT 'person' CHECK (kind IN ('person', 'raum', 'funktion')),
            name text NOT NULL,
            title text NOT NULL DEFAULT '',
            department text NOT NULL DEFAULT '',
            location text NOT NULL DEFAULT '',
            landline text NOT NULL DEFAULT '',
            mobile text NOT NULL DEFAULT '',
            extension text NOT NULL DEFAULT '',
            email text NOT NULL DEFAULT '',
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            updated_by integer REFERENCES users(id) ON DELETE SET NULL,
            synced_at timestamptz,
            UNIQUE (source, external_key)
        )""")
    op.execute("""
        CREATE TABLE phone_favorites (
            user_id integer NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            entry_id integer NOT NULL REFERENCES phone_entries(id) ON DELETE CASCADE,
            PRIMARY KEY (user_id, entry_id)
        )""")
    op.execute("ALTER TABLE users ADD COLUMN hide_mobile boolean NOT NULL DEFAULT false")


def downgrade() -> None:
    op.execute("ALTER TABLE users DROP COLUMN hide_mobile")
    op.execute("DROP TABLE phone_favorites")
    op.execute("DROP TABLE phone_entries")
