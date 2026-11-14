"""Einstellungen in der Verwaltung, Freigaben direkt über SMB

Revision ID: 0005
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

UPGRADE = [
    # In der Verwaltung gespeicherte Einstellungen; sie gelten statt der Werte aus .env.
    # Kennwörter und Schlüssel (secret) sind mit SETTINGS_KEY aus .env verschlüsselt.
    """
    CREATE TABLE settings (
      key        text PRIMARY KEY,
      value      text NOT NULL,
      secret     boolean NOT NULL DEFAULT false,
      updated_at timestamptz NOT NULL DEFAULT now(),
      updated_by bigint REFERENCES users(id) ON DELETE SET NULL
    )
    """,
    # Wer wann was geändert hat; ohne Werte, damit hier nie ein Kennwort steht
    """
    CREATE TABLE settings_log (
      id         bigserial PRIMARY KEY,
      changed_at timestamptz NOT NULL DEFAULT now(),
      changed_by bigint REFERENCES users(id) ON DELETE SET NULL,
      area       text NOT NULL,
      keys       text[] NOT NULL DEFAULT '{}'
    )
    """,
    # Freigaben: eingehängter Ordner unterhalb von SHARES_DIR (mount) oder direkt über SMB (smb)
    "ALTER TABLE sources ADD COLUMN access text NOT NULL DEFAULT 'mount' CHECK (access IN ('mount', 'smb'))",
    # Server, Freigabe, Ordner, Benutzer, Domäne, Port und das verschlüsselte Kennwort
    "ALTER TABLE sources ADD COLUMN smb jsonb",
]

DOWNGRADE = [
    "ALTER TABLE sources DROP COLUMN smb",
    "ALTER TABLE sources DROP COLUMN access",
    "DROP TABLE settings_log",
    "DROP TABLE settings",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
