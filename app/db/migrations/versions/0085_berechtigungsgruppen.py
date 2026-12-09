"""Berechtigungsgruppen aus Active Directory und Microsoft 365, Personen dazu, Zuordnung zum Ort (C-148)

Revision ID: 0085
"""

from alembic import op

revision = "0085"
down_revision = "0084"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Gruppen, über die Zugriff vergeben wird. external_key: im Active Directory die objectGUID (bleibt beim
    # Umbenennen und Verschieben), in Microsoft 365 die Nummer der Gruppe. owner_*: aus dem Verzeichnis
    # („Verwaltet von“ bzw. der erste Besitzer). location_id: von Hand einem Ort der Dateneigentümer zugeordnet.
    op.execute("""
        CREATE TABLE permission_groups (
            id bigserial PRIMARY KEY,
            area text NOT NULL CHECK (area IN ('ad', 'm365')),
            external_key text NOT NULL,
            name text NOT NULL,
            dn text NOT NULL DEFAULT '',
            path text NOT NULL DEFAULT '',
            description text NOT NULL DEFAULT '',
            owner_name text NOT NULL DEFAULT '',
            owner_email text NOT NULL DEFAULT '',
            location_id integer REFERENCES data_locations(id) ON DELETE SET NULL,
            synced_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (area, external_key)
        )""")
    op.execute("CREATE INDEX permission_groups_location ON permission_groups (location_id)")
    # Personen, für die sich Zugriff beantragen lässt. external_key: DN klein geschrieben bzw. Nummer des Kontos
    op.execute("""
        CREATE TABLE permission_people (
            id bigserial PRIMARY KEY,
            area text NOT NULL CHECK (area IN ('ad', 'm365')),
            external_key text NOT NULL,
            name text NOT NULL,
            email text NOT NULL DEFAULT '',
            login text NOT NULL DEFAULT '',
            title text NOT NULL DEFAULT '',
            department text NOT NULL DEFAULT '',
            dn text NOT NULL DEFAULT '',
            synced_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (area, external_key)
        )""")
    # Gruppen, deren Name so beginnt, gehören zu diesem Ort (auch später angelegte)
    op.execute("ALTER TABLE data_locations ADD COLUMN group_prefix text NOT NULL DEFAULT ''")
    # „Berechtigungen beantragen“ haben in der Vorgabe alle Angemeldeten (Standardgruppe Leser)
    op.execute("INSERT INTO right_grants (right_key, kind, value) SELECT 'permreq.create', 'gruppe', CAST(id AS text) "
               "FROM user_groups WHERE system_key = 'leser' ON CONFLICT DO NOTHING")


def downgrade() -> None:
    op.execute("DELETE FROM right_grants WHERE right_key IN ('permreq.create', 'permreq.manage')")
    op.execute("ALTER TABLE data_locations DROP COLUMN group_prefix")
    op.execute("DROP TABLE permission_people")
    op.execute("DROP TABLE permission_groups")
