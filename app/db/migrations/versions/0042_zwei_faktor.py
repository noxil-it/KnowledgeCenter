"""Zwei-Faktor-Anmeldung für lokale Konten (C-57)

Revision ID: 0042
"""

from alembic import op

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None

UPGRADE = [
    # Schlüssel der Authenticator-App (mit SETTINGS_KEY verschlüsselt: Vorsatz enc:); eingeschaltet erst nach dem
    # ersten richtigen Code
    "ALTER TABLE users ADD COLUMN totp_secret text",
    "ALTER TABLE users ADD COLUMN totp_enabled_at timestamptz",
    "ALTER TABLE users ADD COLUMN totp_last_step bigint NOT NULL DEFAULT 0",
    "ALTER TABLE users ADD COLUMN totp_recovery text[] NOT NULL DEFAULT '{}'",
]

DOWNGRADE = [
    "ALTER TABLE users DROP COLUMN totp_recovery",
    "ALTER TABLE users DROP COLUMN totp_last_step",
    "ALTER TABLE users DROP COLUMN totp_enabled_at",
    "ALTER TABLE users DROP COLUMN totp_secret",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
