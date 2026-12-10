"""Berechtigungsanträge: Angaben zu einem neuen Benutzer als einstellbare Felder (C-167)

Revision ID: 0089
"""

from alembic import op

revision = "0089"
down_revision = "0088"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # new_fields: die Angaben zum neuen Benutzer vom Tag des Antrags, [{"label": …, "value": …}], in der Reihenfolge
    # der Einstellung. Funktion, Firma und „Postfach anlegen“ aus 0088 wandern hinein.
    op.execute("ALTER TABLE permission_requests ADD COLUMN new_fields jsonb NOT NULL DEFAULT '[]'")
    op.execute("""
        UPDATE permission_requests r SET recipient_title = '', new_fields = (
            SELECT coalesce(jsonb_agg(jsonb_build_object('label', f.label, 'value', f.value) ORDER BY f.n), '[]'::jsonb)
            FROM (VALUES (1, 'Funktion', r.recipient_title), (2, 'Firma', r.recipient_company),
                         (3, 'Postfach anlegen', CASE WHEN r.new_mailbox THEN 'ja' ELSE 'nein' END)) AS f(n, label, value)
            WHERE f.value <> '')
        WHERE r.new_user""")
    op.execute("ALTER TABLE permission_requests DROP COLUMN recipient_company, DROP COLUMN new_mailbox")


def downgrade() -> None:
    op.execute("""
        ALTER TABLE permission_requests
            ADD COLUMN recipient_company text NOT NULL DEFAULT '',
            ADD COLUMN new_mailbox boolean NOT NULL DEFAULT false,
            DROP COLUMN new_fields""")
