"""Kenntnisnahme für Prozesse und Dokumente als zuschaltbares Modul (C-58)

Revision ID: 0043
"""

from alembic import op

revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None

UPGRADE = [
    # Eine Anforderung: Wer zur Zielgruppe gehört, soll den Prozess oder das Dokument zur Kenntnis nehmen
    """
    CREATE TABLE ack_requests (
      id          bigserial PRIMARY KEY,
      kind        text NOT NULL CHECK (kind IN ('prozess', 'dokument')),
      ref_id      bigint NOT NULL,
      title       text NOT NULL,           -- Name beim Anlegen; bleibt lesbar, wenn es das Ziel nicht mehr gibt
      note        text NOT NULL DEFAULT '',
      due_on      date,
      created_by  bigint REFERENCES users(id) ON DELETE SET NULL,
      created_at  timestamptz NOT NULL DEFAULT now(),
      reminded_at timestamptz,
      closed_at   timestamptz
    )
    """,
    "CREATE INDEX ack_requests_ref ON ack_requests (kind, ref_id)",
    """
    CREATE TABLE ack_audience (
      request_id bigint NOT NULL REFERENCES ack_requests(id) ON DELETE CASCADE,
      kind       text NOT NULL,
      value      text NOT NULL DEFAULT '',
      PRIMARY KEY (request_id, kind, value)
    )
    """,
    """
    CREATE TABLE ack_confirms (
      request_id   bigint NOT NULL REFERENCES ack_requests(id) ON DELETE CASCADE,
      user_id      bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      confirmed_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (request_id, user_id)
    )
    """,
    # zuschaltbar: zunächst aus
    "INSERT INTO modules (key, state) VALUES ('kenntnisnahme', 'aus') ON CONFLICT (key) DO NOTHING",
    "INSERT INTO right_grants (right_key, kind, value) SELECT 'ack.manage', 'gruppe', CAST(id AS text) FROM user_groups "
    "WHERE system_key = 'redakteur'",
]

DOWNGRADE = [
    "DELETE FROM right_grants WHERE right_key = 'ack.manage'",
    "DELETE FROM modules WHERE key = 'kenntnisnahme'",
    "DROP TABLE ack_confirms",
    "DROP TABLE ack_audience",
    "DROP TABLE ack_requests",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
