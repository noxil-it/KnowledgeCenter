"""Umfragen und Anträge (C-231): Das eigene Umfragen-Modul geht in den Formularen auf

Revision ID: 0108
"""

from alembic import op

revision = "0108"
down_revision = "0107"
branch_labels = None
depends_on = None

UPGRADE = [
    # wer geantwortet hat, sieht die Balken der Auswahlfragen
    "ALTER TABLE forms ADD COLUMN show_results boolean NOT NULL DEFAULT false",
    "DROP TABLE poll_votes",
    "DROP TABLE polls",
    "DELETE FROM right_grants WHERE right_key IN ('polls.write', 'modul.umfragen', 'modul.termine')",
    "DELETE FROM modules WHERE key = 'umfragen'",
    "UPDATE sources SET name = 'Umfragen und Anträge' WHERE kind = 'formular' AND name = 'Formulare'",
    # die frühere Liste „Formulare“ gibt es als zwei Reiter
    "UPDATE news SET link_label = 'Zur Umfrage' WHERE link_label = 'Zum Formular' AND link_url LIKE '/formulare/%'",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    """Die Umfragen des eigenen Moduls kommen nicht zurück: Die Tabellen entstehen leer wieder."""
    op.execute("UPDATE sources SET name = 'Formulare' WHERE kind = 'formular' AND name = 'Umfragen und Anträge'")
    op.execute("ALTER TABLE forms DROP COLUMN show_results")
    op.execute("""
        CREATE TABLE polls (
          id serial PRIMARY KEY, question text NOT NULL, options text[] NOT NULL,
          multiple boolean NOT NULL DEFAULT false, closes_on date, closed_at timestamptz,
          author_id bigint REFERENCES users(id) ON DELETE SET NULL, created_at timestamptz NOT NULL DEFAULT now())""")
    op.execute("""
        CREATE TABLE poll_votes (
          poll_id integer NOT NULL REFERENCES polls(id) ON DELETE CASCADE,
          user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          choice smallint NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
          PRIMARY KEY (poll_id, user_id, choice))""")
    op.execute("CREATE INDEX poll_votes_user ON poll_votes (user_id)")
