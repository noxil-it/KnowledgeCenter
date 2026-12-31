"""Modul Berechtigungsanträge entfernt (C-306): Tabellen, Rechte, Einstellungen und Mitteilungen des Moduls

Berechtigungen beantragt man über ein Antragsformular (Vorlage „Berechtigung beantragen“ aus 0127). Die Gruppen
aus dem Verzeichnis (permission_groups, permission_people) bleiben: Sie sind die Datengrundlage der Anträge.

Revision ID: 0128
"""

from alembic import op

revision = "0128"
down_revision = "0127"
branch_labels = None
depends_on = None

UPGRADE = [
    # Die Anträge des Moduls mit ihren Gruppen und Entscheidungen. Das Protokoll (audit_log) behält seine Einträge.
    "DROP TABLE IF EXISTS permission_request_items",
    "DROP TABLE IF EXISTS permission_requests",
    # Mitteilungen verwiesen auf die Seite des Antrags, die es nicht mehr gibt
    "DELETE FROM notifications WHERE kind = 'berechtigungsantrag'",
    "DELETE FROM mail_templates WHERE key LIKE 'berechtigungsantrag%'",
    "DELETE FROM right_grants WHERE right_key IN ('permreq.create', 'permreq.manage')",
    "DELETE FROM modules WHERE key = 'berechtigungsantraege'",
    # Was nur das Modul brauchte; die Angaben zu den Berechtigungsgruppen (permreq_ad, permreq_ad_bases …) bleiben
    "DELETE FROM settings WHERE key IN ('permreq_new_fields', 'permreq_remind_days', 'permreq_keep_months')",
]
# Zurück kommen die leeren Tabellen im Stand von 0089 und das Recht zum Beantragen für die Leser (wie 0085); die
# gelöschten Anträge, Mitteilungen und Einstellungen nicht.
DOWNGRADE = [
    """
    CREATE TABLE permission_requests (
        id bigserial PRIMARY KEY,
        area text NOT NULL CHECK (area IN ('ad', 'm365')),
        created_by integer REFERENCES users(id) ON DELETE SET NULL,
        requester_name text NOT NULL DEFAULT '',
        requester_email text NOT NULL DEFAULT '',
        recipient_key text NOT NULL DEFAULT '',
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
        requester_reminded date,
        new_user boolean NOT NULL DEFAULT false,
        account_by_name text NOT NULL DEFAULT '',
        account_at timestamptz,
        new_fields jsonb NOT NULL DEFAULT '[]'
    )
    """,
    "CREATE INDEX permission_requests_state ON permission_requests (state, updated_at)",
    "CREATE INDEX permission_requests_creator ON permission_requests (created_by)",
    """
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
    """,
    "CREATE INDEX permission_request_items_request ON permission_request_items (request_id)",
    "CREATE INDEX permission_request_items_open ON permission_request_items (lower(owner_email)) "
    "WHERE state = 'ausstehend'",
    "INSERT INTO right_grants (right_key, kind, value) SELECT 'permreq.create', 'gruppe', CAST(id AS text) "
    "FROM user_groups WHERE system_key = 'leser' ON CONFLICT DO NOTHING",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
