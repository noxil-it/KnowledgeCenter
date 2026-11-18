"""Mitteilungen in Teams-Kanäle (C-32): Kanäle mit Workflow-Webhook und Warteschlange der Karten

Revision ID: 0035
"""

from alembic import op

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE teams_channels (
      id            serial PRIMARY KEY,
      name          text NOT NULL,
      url           text NOT NULL,                  -- Adresse des Webhooks, verschlüsselt (SETTINGS_KEY)
      topics        text[] NOT NULL DEFAULT '{}',   -- Schlüssel aus app.teams.TOPICS
      restricted    boolean NOT NULL DEFAULT false, -- auch Inhalte mit eingeschränkter Zielgruppe
      created_at    timestamptz NOT NULL DEFAULT now(),
      last_ok_at    timestamptz,
      last_error    text NOT NULL DEFAULT '',
      last_error_at timestamptz
    )""")
    op.execute("""
    CREATE TABLE teams_outbox (
      id          bigserial PRIMARY KEY,
      channel_id  int NOT NULL REFERENCES teams_channels(id) ON DELETE CASCADE,
      topic       text NOT NULL,
      title       text NOT NULL,
      body        text NOT NULL DEFAULT '',
      link        text NOT NULL DEFAULT '',
      created_at  timestamptz NOT NULL DEFAULT now(),
      tries       int NOT NULL DEFAULT 0,
      next_try_at timestamptz NOT NULL DEFAULT now(),
      sent_at     timestamptz,
      error       text NOT NULL DEFAULT ''
    )""")
    op.execute("CREATE INDEX teams_outbox_pending ON teams_outbox (next_try_at) WHERE sent_at IS NULL")


def downgrade() -> None:
    op.execute("DROP TABLE teams_outbox")
    op.execute("DROP TABLE teams_channels")
