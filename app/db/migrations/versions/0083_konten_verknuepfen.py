"""Konten verknüpfen: eine Person, ein Konto, auch wenn sie sich mal über das Active Directory und mal über
Microsoft 365 anmeldet (C-144)

Revision ID: 0083
"""

from alembic import op

revision = "0083"
down_revision = "0082"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # weitere Wege zu einem Konto neben dem, mit dem es angelegt wurde (users.auth_provider, users.external_id)
    op.execute("""
        CREATE TABLE user_links (
            provider text NOT NULL CHECK (provider IN ('oidc', 'ldap')),
            external_id text NOT NULL,
            user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            linked_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (provider, external_id)
        )""")
    op.execute("CREATE INDEX user_links_user ON user_links (user_id)")


def downgrade() -> None:
    op.execute("DROP TABLE user_links")
