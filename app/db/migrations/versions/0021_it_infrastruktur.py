"""IT-Infrastruktur: Systeme, Störungen und Wartungen mit Beginn und Ende

Revision ID: 0021
"""

from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE it_systems (
            id serial PRIMARY KEY,
            name text NOT NULL UNIQUE,
            category text NOT NULL DEFAULT '',
            description text NOT NULL DEFAULT '',
            active boolean NOT NULL DEFAULT true,
            created_at timestamptz NOT NULL DEFAULT now()
        )""")
    op.execute("""
        CREATE TABLE it_incidents (
            id serial PRIMARY KEY,
            system_id integer NOT NULL REFERENCES it_systems(id) ON DELETE CASCADE,
            kind text NOT NULL CHECK (kind IN ('ausfall', 'beeintraechtigung', 'wartung')),
            title text NOT NULL,
            description text NOT NULL DEFAULT '',
            started_at timestamptz NOT NULL,
            ended_at timestamptz,
            created_by integer REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            CHECK (ended_at IS NULL OR ended_at >= started_at)
        )""")
    op.execute("CREATE INDEX it_incidents_system_idx ON it_incidents (system_id, started_at)")
    # der von Hand gesetzte Systemstatus der Startseite entfällt: Er ergibt sich jetzt aus den Störungen
    op.execute("DELETE FROM meta WHERE key LIKE 'intranet_status%'")


def downgrade() -> None:
    op.execute("DROP TABLE it_incidents")
    op.execute("DROP TABLE it_systems")
