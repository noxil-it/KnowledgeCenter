"""Berechtigungsanträge: Antrag für eine Person, die noch kein Konto hat (C-163)

Revision ID: 0088
"""

from alembic import op

revision = "0088"
down_revision = "0087"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # new_user: Die Person stand beim Antrag nicht im Verzeichnis. Die IT legt das Konto an und ordnet es dem
    # Antrag zu; bis dahin sind recipient_key, recipient_dn, recipient_login und recipient_email leer.
    op.execute("""
        ALTER TABLE permission_requests
            ADD COLUMN new_user boolean NOT NULL DEFAULT false,
            ADD COLUMN recipient_company text NOT NULL DEFAULT '',
            ADD COLUMN new_mailbox boolean NOT NULL DEFAULT false,
            ADD COLUMN account_by_name text NOT NULL DEFAULT '',
            ADD COLUMN account_at timestamptz,
            ALTER COLUMN recipient_key SET DEFAULT ''""")


def downgrade() -> None:
    op.execute("""
        ALTER TABLE permission_requests
            DROP COLUMN new_user, DROP COLUMN recipient_company, DROP COLUMN new_mailbox,
            DROP COLUMN account_by_name, DROP COLUMN account_at,
            ALTER COLUMN recipient_key DROP DEFAULT""")
