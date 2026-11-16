"""Bereiche: Seiten mit Versionen, Rechten, Aufgaben, Kommentaren und Verknüpfungen; Quelle für die Suche

Revision ID: 0020
"""

from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

KINDS = "('alle', 'abteilung', 'standort', 'gruppe', 'benutzer')"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE spaces (
            id serial PRIMARY KEY,
            name text NOT NULL UNIQUE,
            description text NOT NULL DEFAULT '',
            created_by integer REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )""")
    op.execute(f"""
        CREATE TABLE space_access (
            space_id integer NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
            level text NOT NULL CHECK (level IN ('lesen', 'bearbeiten')),
            kind text NOT NULL CHECK (kind IN {KINDS}),
            value text NOT NULL DEFAULT '',
            PRIMARY KEY (space_id, level, kind, value)
        )""")
    op.execute("""
        CREATE TABLE pages (
            id serial PRIMARY KEY,
            space_id integer NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
            parent_id integer REFERENCES pages(id) ON DELETE CASCADE,
            title text NOT NULL,
            body text NOT NULL DEFAULT '',
            version integer NOT NULL DEFAULT 1,
            must_confirm boolean NOT NULL DEFAULT false,
            read_by date,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            updated_by integer REFERENCES users(id) ON DELETE SET NULL
        )""")
    op.execute("CREATE INDEX pages_space_idx ON pages (space_id, parent_id)")
    op.execute("""
        CREATE TABLE page_versions (
            page_id integer NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
            version integer NOT NULL,
            title text NOT NULL,
            body text NOT NULL,
            author_id integer REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (page_id, version)
        )""")
    for table in ("page_watchers", "page_reads"):
        op.execute(f"""
            CREATE TABLE {table} (
                page_id integer NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
                user_id integer NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (page_id, user_id)
            )""")
    op.execute("""
        CREATE TABLE page_tasks (
            id serial PRIMARY KEY,
            page_id integer NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
            text text NOT NULL,
            assignee_id integer REFERENCES users(id) ON DELETE SET NULL,
            due date,
            done boolean NOT NULL DEFAULT false
        )""")
    op.execute("""
        CREATE TABLE page_comments (
            id serial PRIMARY KEY,
            page_id integer NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
            user_id integer REFERENCES users(id) ON DELETE SET NULL,
            body text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )""")
    op.execute("""
        CREATE TABLE page_links (
            id serial PRIMARY KEY,
            page_id integer NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
            kind text NOT NULL CHECK (kind IN ('dokument', 'prozess', 'formular')),
            target_id integer NOT NULL,
            UNIQUE (page_id, kind, target_id)
        )""")
    op.execute("ALTER TABLE sources DROP CONSTRAINT sources_kind_check")
    op.execute("ALTER TABLE sources ADD CONSTRAINT sources_kind_check "
               "CHECK (kind IN ('upload', 'share', 'm365', 'prozess', 'seite'))")


def downgrade() -> None:
    op.execute("DELETE FROM sources WHERE kind = 'seite'")
    op.execute("ALTER TABLE sources DROP CONSTRAINT sources_kind_check")
    op.execute("ALTER TABLE sources ADD CONSTRAINT sources_kind_check "
               "CHECK (kind IN ('upload', 'share', 'm365', 'prozess'))")
    for table in ("page_links", "page_comments", "page_tasks", "page_reads", "page_watchers", "page_versions", "pages",
                  "space_access", "spaces"):
        op.execute(f"DROP TABLE {table}")
