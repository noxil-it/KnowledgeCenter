"""Passkeys und FIDO2-Sicherheitsschlüssel für lokale Konten (C-66)

Revision ID: 0050
"""

from alembic import op

revision = "0050"
down_revision = "0049"
branch_labels = None
depends_on = None

UPGRADE = [
    """
    CREATE TABLE webauthn_credentials (
      id            bigserial PRIMARY KEY,
      user_id       bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      credential_id bytea NOT NULL UNIQUE,         -- Kennung des Schlüssels, vom Schlüssel selbst vergeben
      public_key    bytea NOT NULL,                -- öffentlicher Teil (COSE); der geheime bleibt im Schlüssel
      sign_count    bigint NOT NULL DEFAULT 0,     -- Zähler des Schlüssels: geht er zurück, gibt es eine Kopie
      name          text NOT NULL,
      transports    text[] NOT NULL DEFAULT '{}',  -- usb, nfc, ble, internal, hybrid
      passkey       boolean NOT NULL DEFAULT false, -- prüft den Benutzer und kennt das Konto: Anmeldung ohne Kennwort
      synced        boolean NOT NULL DEFAULT false, -- liegt gesichert bei einem Anbieter (wandert zwischen Geräten)
      created_at    timestamptz NOT NULL DEFAULT now(),
      last_used_at  timestamptz
    )
    """,
    "CREATE INDEX webauthn_credentials_user ON webauthn_credentials (user_id)",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE webauthn_credentials")
