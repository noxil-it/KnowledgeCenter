"""Termine: Firmenkalender mit Zielgruppe und Anmeldung (C-217)

Revision ID: 0100
"""

from alembic import op

revision = "0100"
down_revision = "0099"
branch_labels = None
depends_on = None

UPGRADE = [
    """
    CREATE TABLE events (
      id             bigserial PRIMARY KEY,
      title          text NOT NULL,
      description    text NOT NULL DEFAULT '',
      location       text NOT NULL DEFAULT '',
      starts_at      timestamptz NOT NULL,
      ends_at        timestamptz,
      all_day        boolean NOT NULL DEFAULT false,
      audience       text NOT NULL DEFAULT 'alle' CHECK (audience IN ('alle', 'abteilung', 'standort')),
      audience_value text NOT NULL DEFAULT '',
      -- Anmeldung: Zu- und Absagen, auf Wunsch mit begrenzten Plätzen und Anmeldeschluss
      signup         boolean NOT NULL DEFAULT false,
      seats          integer CHECK (seats IS NULL OR seats > 0),
      signup_until   date,
      cancelled      boolean NOT NULL DEFAULT false,
      reminded_at    timestamptz,
      notified_at    timestamptz,
      author_id      bigint REFERENCES users(id) ON DELETE SET NULL,
      created_at     timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX events_starts ON events (starts_at)",
    """
    CREATE TABLE event_signups (
      event_id   bigint NOT NULL REFERENCES events(id) ON DELETE CASCADE,
      user_id    bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      answer     text NOT NULL CHECK (answer IN ('zu', 'ab')),
      note       text NOT NULL DEFAULT '',
      created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (event_id, user_id)
    )
    """,
    "CREATE INDEX event_signups_user ON event_signups (user_id)",
    "INSERT INTO right_grants (right_key, kind, value) SELECT 'events.write', 'gruppe', CAST(id AS text) "
    "FROM user_groups WHERE system_key = 'redakteur'",
]

DOWNGRADE = ["DELETE FROM right_grants WHERE right_key = 'events.write'", "DROP TABLE event_signups", "DROP TABLE events"]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
