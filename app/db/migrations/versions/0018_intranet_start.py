"""Startseite: Nachrichten mit Zielgruppe und Lesebestätigung, Anwendungs-Kacheln

Revision ID: 0018
"""

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE news (
            id serial PRIMARY KEY,
            title text NOT NULL,
            body text NOT NULL DEFAULT '',
            audience text NOT NULL DEFAULT 'alle' CHECK (audience IN ('alle', 'abteilung', 'standort')),
            audience_value text NOT NULL DEFAULT '',
            must_confirm boolean NOT NULL DEFAULT false,
            link_url text NOT NULL DEFAULT '',
            link_label text NOT NULL DEFAULT '',
            expires_on date,
            author_id integer REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )""")
    op.execute("""
        CREATE TABLE news_reads (
            news_id integer NOT NULL REFERENCES news(id) ON DELETE CASCADE,
            user_id integer NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            confirmed_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (news_id, user_id)
        )""")
    op.execute("""
        CREATE TABLE app_tiles (
            id serial PRIMARY KEY,
            name text NOT NULL,
            hint text NOT NULL DEFAULT '',
            url text NOT NULL,
            department text NOT NULL DEFAULT '',
            user_id integer REFERENCES users(id) ON DELETE CASCADE,
            position integer NOT NULL DEFAULT 0
        )""")


def downgrade() -> None:
    op.execute("DROP TABLE app_tiles")
    op.execute("DROP TABLE news_reads")
    op.execute("DROP TABLE news")
