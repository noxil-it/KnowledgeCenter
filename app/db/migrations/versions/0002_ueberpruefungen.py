"""Turnusmäßige Überprüfungen und Mitteilungen

Revision ID: 0002
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

UPGRADE = [
    """
    CREATE TABLE reviews (
      id                  bigserial PRIMARY KEY,
      document_id         bigint NOT NULL UNIQUE REFERENCES documents(id) ON DELETE CASCADE,
      interval_months     int NOT NULL CHECK (interval_months BETWEEN 1 AND 120),
      responsible_id      bigint REFERENCES users(id) ON DELETE SET NULL,
      next_due            date NOT NULL,
      notified_due        date,   -- für diesen Termin ist die Vorankündigung schon verschickt
      last_overdue_notice date,   -- letzte Erinnerung an eine überfällige Überprüfung
      created_by          bigint REFERENCES users(id) ON DELETE SET NULL,
      created_at          timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX reviews_due_idx ON reviews (next_due)",
    """
    CREATE TABLE review_log (
      id          bigserial PRIMARY KEY,
      document_id bigint NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
      reviewed_by bigint REFERENCES users(id) ON DELETE SET NULL,
      reviewed_at timestamptz NOT NULL DEFAULT now(),
      due         date NOT NULL,   -- der Termin, der damit erledigt wurde
      next_due    date NOT NULL,
      note        text
    )
    """,
    "CREATE INDEX review_log_document_idx ON review_log (document_id, reviewed_at DESC)",
    """
    CREATE TABLE notifications (
      id          bigserial PRIMARY KEY,
      user_id     bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      kind        text NOT NULL,   -- review_due | review_overdue | review_assigned | test
      title       text NOT NULL,
      body        text NOT NULL DEFAULT '',
      link        text,            -- Pfad innerhalb der Anwendung
      created_at  timestamptz NOT NULL DEFAULT now(),
      read_at     timestamptz,
      mail_status text CHECK (mail_status IN ('sent', 'failed', 'skipped')),   -- NULL: noch nicht versucht
      mailed_at   timestamptz
    )
    """,
    "CREATE INDEX notifications_user_idx ON notifications (user_id, created_at DESC)",
    "CREATE INDEX notifications_pending_mail_idx ON notifications (id) WHERE mail_status IS NULL",
]

DOWNGRADE = ["DROP TABLE notifications", "DROP TABLE review_log", "DROP TABLE reviews"]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
