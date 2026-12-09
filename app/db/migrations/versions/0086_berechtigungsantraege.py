"""Berechtigungsanträge: Antrag und seine Gruppen (C-149 bis C-151)

Revision ID: 0086
"""

from alembic import op

revision = "0086"
down_revision = "0085"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Ein Antrag gilt für einen Bereich und eine Person. Antragsteller und Empfänger stehen mit ihren Angaben vom Tag
    # des Antrags da: Wird ein Konto gelöscht oder eine Person im Verzeichnis umbenannt, bleibt der Antrag lesbar.
    op.execute("""
        CREATE TABLE permission_requests (
            id bigserial PRIMARY KEY,
            area text NOT NULL CHECK (area IN ('ad', 'm365')),
            created_by integer REFERENCES users(id) ON DELETE SET NULL,
            requester_name text NOT NULL DEFAULT '',
            requester_email text NOT NULL DEFAULT '',
            recipient_key text NOT NULL,
            recipient_name text NOT NULL,
            recipient_email text NOT NULL DEFAULT '',
            recipient_login text NOT NULL DEFAULT '',
            recipient_dn text NOT NULL DEFAULT '',
            recipient_title text NOT NULL DEFAULT '',
            recipient_department text NOT NULL DEFAULT '',
            kind text NOT NULL DEFAULT 'einzeln' CHECK (kind IN ('einzeln', 'wie')),
            template_name text NOT NULL DEFAULT '',
            reason text NOT NULL DEFAULT '',
            state text NOT NULL DEFAULT 'offen' CHECK (state IN ('offen', 'abgeschlossen', 'zurueckgezogen')),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            requester_reminded date
        )
    """)
    op.execute("CREATE INDEX permission_requests_state ON permission_requests (state, updated_at)")
    op.execute("CREATE INDEX permission_requests_creator ON permission_requests (created_by)")
    # Je beantragter Gruppe eine Zeile, mit Name, Eintrag und entscheidender Person vom Tag des Antrags.
    # follows: Begleitgruppe („wird mit beantragt“) – sie folgt der Entscheidung über diese Zeilen.
    op.execute("""
        CREATE TABLE permission_request_items (
            id bigserial PRIMARY KEY,
            request_id bigint NOT NULL REFERENCES permission_requests(id) ON DELETE CASCADE,
            group_key text NOT NULL,
            group_name text NOT NULL,
            group_raw text NOT NULL,
            group_dn text NOT NULL DEFAULT '',
            group_path text NOT NULL DEFAULT '',
            follows bigint[] NOT NULL DEFAULT '{}',
            owner_name text NOT NULL DEFAULT '',
            owner_email text NOT NULL DEFAULT '',
            state text NOT NULL DEFAULT 'ausstehend'
                CHECK (state IN ('ausstehend', 'genehmigt', 'abgelehnt', 'umgesetzt', 'gestrichen', 'zurueckgezogen')),
            note text NOT NULL DEFAULT '',
            decided_by_name text NOT NULL DEFAULT '',
            decided_at timestamptz,
            it_note text NOT NULL DEFAULT '',
            done_by_name text NOT NULL DEFAULT '',
            done_at timestamptz,
            reminded_on date
        )
    """)
    op.execute("CREATE INDEX permission_request_items_request ON permission_request_items (request_id)")
    op.execute("CREATE INDEX permission_request_items_open ON permission_request_items (lower(owner_email)) "
               "WHERE state = 'ausstehend'")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS permission_request_items")
    op.execute("DROP TABLE IF EXISTS permission_requests")
