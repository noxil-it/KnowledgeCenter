"""Termine entfernt (C-230): Tabellen, Recht, Quelle im Index, Modul und Feld der Startseite

Revision ID: 0107
"""

from alembic import op

revision = "0107"
down_revision = "0106"
branch_labels = None
depends_on = None

KINDS = ("('upload', 'share', 'm365', 'prozess', 'seite', 'nachricht', 'kontakt', 'organigramm', 'formular', "
         "'eigentuemer', 'it')")

UPGRADE = [
    "DELETE FROM sources WHERE kind = 'termin'",  # ihre Dokumente und Abschnitte gehen mit
    "ALTER TABLE sources DROP CONSTRAINT sources_kind_check",
    f"ALTER TABLE sources ADD CONSTRAINT sources_kind_check CHECK (kind IN {KINDS})",
    "DROP TABLE event_signups",
    "DROP TABLE events",
    "DELETE FROM right_grants WHERE right_key = 'events.write'",
    "DELETE FROM modules WHERE key = 'termine'",
    "DELETE FROM mail_templates WHERE key IN ('termin', 'termin_erinnerung', 'termin_abgesagt')",
    # Mitteilungen zu Terminen führten ins Leere
    "DELETE FROM notifications WHERE link LIKE '/termine/%'",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    """Die Termine kommen nicht zurück: Die Tabellen entstehen leer wieder, damit 0106 bis 0100 zurücklaufen."""
    op.execute("ALTER TABLE sources DROP CONSTRAINT sources_kind_check")
    op.execute(f"ALTER TABLE sources ADD CONSTRAINT sources_kind_check CHECK (kind IN ({KINDS[1:-1]}, 'termin'))")
    op.execute("""
        CREATE TABLE events (
          id bigserial PRIMARY KEY, title text NOT NULL, description text NOT NULL DEFAULT '',
          location text NOT NULL DEFAULT '', starts_at timestamptz NOT NULL, ends_at timestamptz,
          all_day boolean NOT NULL DEFAULT false,
          audience text NOT NULL DEFAULT 'alle' CHECK (audience IN ('alle', 'abteilung', 'standort')),
          audience_value text NOT NULL DEFAULT '', signup boolean NOT NULL DEFAULT false,
          seats integer CHECK (seats IS NULL OR seats > 0), signup_until date,
          cancelled boolean NOT NULL DEFAULT false, reminded_at timestamptz, notified_at timestamptz,
          author_id bigint REFERENCES users(id) ON DELETE SET NULL, created_at timestamptz NOT NULL DEFAULT now())""")
    op.execute("CREATE INDEX events_starts ON events (starts_at)")
    op.execute("""
        CREATE TABLE event_signups (
          event_id bigint NOT NULL REFERENCES events(id) ON DELETE CASCADE,
          user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          answer text NOT NULL CHECK (answer IN ('zu', 'ab')), note text NOT NULL DEFAULT '',
          created_at timestamptz NOT NULL DEFAULT now(), reminded_at timestamptz, PRIMARY KEY (event_id, user_id))""")
    op.execute("CREATE INDEX event_signups_user ON event_signups (user_id)")
