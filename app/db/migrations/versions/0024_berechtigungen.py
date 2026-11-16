"""Berechtigungen: Gruppen, einzeln vergebbare Rechte, Module mit Ein/Aus/Testbetrieb, Gruppen als Prüfende

Revision ID: 0024
"""

from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

# Vorgabe: Was bisher an der Rolle Redakteur hing, bleibt bei ihr; die Telefonliste exportieren dürfen alle.
# Rechte ohne Zeile (IT-Infrastruktur, Prozesse) haben zunächst nur Administratoren.
DEFAULT_GRANTS = (("forms.create", "redakteur"), ("docs.edit", "redakteur"), ("docs.responsible", "redakteur"),
                  ("news.write", "redakteur"), ("phones.edit", "redakteur"), ("phones.export", "leser"),
                  ("org.edit", "redakteur"))


def upgrade() -> None:
    op.execute("""
        CREATE TABLE user_groups (
            id serial PRIMARY KEY,
            name text NOT NULL UNIQUE,
            description text NOT NULL DEFAULT '',
            directory_key text NOT NULL DEFAULT '',
            created_at timestamptz NOT NULL DEFAULT now()
        )""")
    op.execute("""
        CREATE TABLE user_group_members (
            group_id integer NOT NULL REFERENCES user_groups(id) ON DELETE CASCADE,
            user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            PRIMARY KEY (group_id, user_id)
        )""")
    op.execute("""
        CREATE TABLE right_grants (
            right_key text NOT NULL,
            kind text NOT NULL CHECK (kind IN ('rolle', 'gruppe', 'benutzer')),
            value text NOT NULL,
            PRIMARY KEY (right_key, kind, value)
        )""")
    op.execute("""
        CREATE TABLE modules (
            key text PRIMARY KEY,
            state text NOT NULL DEFAULT 'an' CHECK (state IN ('an', 'test', 'aus'))
        )""")
    op.execute("""
        CREATE TABLE review_groups (
            document_id bigint NOT NULL REFERENCES reviews(document_id) ON DELETE CASCADE,
            group_id integer NOT NULL REFERENCES user_groups(id) ON DELETE CASCADE,
            checked_at timestamptz,
            checked_by bigint REFERENCES users(id) ON DELETE SET NULL,
            note text NOT NULL DEFAULT '',
            PRIMARY KEY (document_id, group_id)
        )""")
    for right, role in DEFAULT_GRANTS:
        op.execute(f"INSERT INTO right_grants (right_key, kind, value) VALUES ('{right}', 'rolle', '{role}')")


def downgrade() -> None:
    for table in ("review_groups", "modules", "right_grants", "user_group_members", "user_groups"):
        op.execute(f"DROP TABLE {table}")
