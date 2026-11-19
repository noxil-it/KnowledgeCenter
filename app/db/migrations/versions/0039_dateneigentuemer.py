"""Dateneigentümer: Orte (Verzeichnisse, SharePoint-Seiten, Teams, Microsoft-365-Gruppen) und ihre Eigentümer

Revision ID: 0039
"""

from alembic import op

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # source: woher der Ort kommt (m365: aus dem Abgleich, hand: eingetragen). source_id: die Freigabe, zu der ein
    # von Hand gepflegter Ort gehört; wird die Freigabe entfernt, bleibt der Eintrag stehen.
    op.execute("""
        CREATE TABLE data_locations (
            id serial PRIMARY KEY,
            source text NOT NULL CHECK (source IN ('m365', 'hand')),
            external_key text,
            kind text NOT NULL DEFAULT 'verzeichnis' CHECK (kind IN ('verzeichnis', 'sharepoint', 'team', 'gruppe')),
            name text NOT NULL,
            path text NOT NULL DEFAULT '',
            note text NOT NULL DEFAULT '',
            source_id bigint UNIQUE REFERENCES sources(id) ON DELETE SET NULL,
            hidden boolean NOT NULL DEFAULT false,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            updated_by integer REFERENCES users(id) ON DELETE SET NULL,
            synced_at timestamptz,
            UNIQUE (source, external_key)
        )""")
    op.execute("""
        CREATE TABLE data_owners (
            id serial PRIMARY KEY,
            location_id integer NOT NULL REFERENCES data_locations(id) ON DELETE CASCADE,
            source text NOT NULL CHECK (source IN ('m365', 'hand')),
            external_key text,
            name text NOT NULL,
            email text NOT NULL DEFAULT '',
            phone text NOT NULL DEFAULT '',
            mobile text NOT NULL DEFAULT '',
            position integer NOT NULL DEFAULT 0,
            UNIQUE (location_id, source, external_key)
        )""")
    op.execute("CREATE INDEX data_owners_location ON data_owners (location_id)")


def downgrade() -> None:
    op.execute("DROP TABLE data_owners")
    op.execute("DROP TABLE data_locations")
