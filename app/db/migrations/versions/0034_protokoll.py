"""Protokoll sicherheitsrelevanter Ereignisse (C-31); settings_log geht darin auf

Revision ID: 0034
"""

from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE audit_log (
      id      bigserial PRIMARY KEY,
      at      timestamptz NOT NULL DEFAULT now(),
      user_id bigint REFERENCES users(id) ON DELETE SET NULL,  -- wer gehandelt hat; leer: System oder unbekannt
      actor   text NOT NULL DEFAULT '',  -- Name zum Zeitpunkt des Ereignisses (bleibt, auch wenn das Konto geht)
      event   text NOT NULL,             -- Schlüssel aus app.audit.EVENTS
      target  text NOT NULL DEFAULT '',  -- betroffenes Objekt, lesbar
      detail  jsonb NOT NULL DEFAULT '{}',
      ip      text NOT NULL DEFAULT ''
    )""")
    op.execute("CREATE INDEX audit_log_at ON audit_log (at DESC)")
    op.execute("CREATE INDEX audit_log_event ON audit_log (event, at DESC)")
    op.execute("CREATE INDEX audit_log_user ON audit_log (user_id, at DESC)")
    op.execute("""
    INSERT INTO audit_log (at, user_id, actor, event, target, detail)
    SELECT l.changed_at, l.changed_by, COALESCE(u.display_name, ''), 'einstellung.geaendert', l.area,
           jsonb_build_object('felder', to_jsonb(l.keys))
    FROM settings_log l LEFT JOIN users u ON u.id = l.changed_by ORDER BY l.id""")
    op.execute("DROP TABLE settings_log")


def downgrade() -> None:
    op.execute("""
    CREATE TABLE settings_log (
      id         bigserial PRIMARY KEY,
      changed_at timestamptz NOT NULL DEFAULT now(),
      changed_by bigint REFERENCES users(id) ON DELETE SET NULL,
      area       text NOT NULL,
      keys       text[] NOT NULL DEFAULT '{}'
    )""")
    op.execute("""
    INSERT INTO settings_log (changed_at, changed_by, area, keys)
    SELECT at, user_id, target, COALESCE(ARRAY(SELECT jsonb_array_elements_text(detail->'felder')), '{}')
    FROM audit_log WHERE event = 'einstellung.geaendert' ORDER BY id""")
    op.execute("DROP TABLE audit_log")
