"""Maßnahmenliste: Maßnahmen mit verantwortlicher Person, Frist und Stand (C-61)

Revision ID: 0045
"""

from alembic import op

revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None

UPGRADE = [
    """
    CREATE TABLE actions (
      id             bigserial PRIMARY KEY,
      title          text NOT NULL,
      description    text NOT NULL DEFAULT '',
      -- woraus die Maßnahme entstand: frei, aus einem Risiko (source_ref = Prozess), einer Überprüfung
      -- (Dokument) oder einer Störung (Eintrag der IT-Infrastruktur)
      source_kind    text NOT NULL DEFAULT 'frei' CHECK (source_kind IN ('frei', 'risiko', 'ueberpruefung', 'stoerung')),
      source_ref     bigint,
      source_label   text NOT NULL DEFAULT '',
      responsible_id bigint REFERENCES users(id) ON DELETE SET NULL,
      due_on         date,
      status         text NOT NULL DEFAULT 'offen' CHECK (status IN ('offen', 'in_arbeit', 'erledigt', 'verworfen')),
      done_at        timestamptz,
      done_note      text NOT NULL DEFAULT '',
      reminded_on    date,
      created_by     bigint REFERENCES users(id) ON DELETE SET NULL,
      created_at     timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX actions_open ON actions (responsible_id, due_on) WHERE status IN ('offen', 'in_arbeit')",
    "INSERT INTO right_grants (right_key, kind, value) SELECT 'actions.manage', 'gruppe', CAST(id AS text) "
    "FROM user_groups WHERE system_key = 'redakteur'",
]

DOWNGRADE = ["DELETE FROM right_grants WHERE right_key = 'actions.manage'", "DROP TABLE actions"]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
