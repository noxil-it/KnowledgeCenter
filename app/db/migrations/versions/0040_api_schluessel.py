"""API-Schlüssel: Zugang zur Schnittstelle /api/v1 für andere Programme

Ein Schlüssel handelt als ein Konto (`user_id`): ein vorhandener Benutzer oder ein Dienstkonto, das nur für die
Schnittstelle besteht (`users.auth_provider = 'api'`, ohne Kennwort, meldet sich nie an der Oberfläche an). Damit
gelten Gruppen, Rechte und Module für einen Schlüssel genau wie für einen Benutzer. Gespeichert wird nur der
SHA-256 des Schlüssels; `prefix` sind seine ersten Zeichen, damit man ihn in der Liste wiedererkennt.

Revision ID: 0040
"""

from alembic import op

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE api_keys (
            id serial PRIMARY KEY,
            name text NOT NULL,
            prefix text NOT NULL,
            token_hash text NOT NULL UNIQUE,
            user_id integer NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            read_only boolean NOT NULL DEFAULT false,
            active boolean NOT NULL DEFAULT true,
            expires_on date,
            created_at timestamptz NOT NULL DEFAULT now(),
            created_by integer REFERENCES users(id) ON DELETE SET NULL,
            last_used_at timestamptz,
            last_used_ip text NOT NULL DEFAULT ''
        )""")
    op.execute("CREATE INDEX api_keys_user ON api_keys (user_id)")


def downgrade() -> None:
    op.execute("DROP TABLE api_keys")
    op.execute("UPDATE users SET active = false WHERE auth_provider = 'api'")
