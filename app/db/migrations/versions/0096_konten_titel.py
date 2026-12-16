"""Konten: Titel (Dr., Prof.) vor dem Namen

Der gepflegte Name heißt jetzt plain_name; display_name setzt die Datenbank aus Titel und Name zusammen, damit jede
Anzeige den Titel trägt. Sortiert und verglichen wird nach plain_name.

Revision ID: 0096
"""

from alembic import op

revision = "0096"
down_revision = "0095"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE users RENAME COLUMN display_name TO plain_name")
    op.execute("ALTER TABLE users ADD COLUMN honorific text NOT NULL DEFAULT ''")
    op.execute(
        "ALTER TABLE users ADD COLUMN display_name text GENERATED ALWAYS AS (CASE WHEN honorific = '' "
        "OR left(lower(plain_name), length(honorific)) = lower(honorific) THEN plain_name "
        "ELSE honorific || ' ' || plain_name END) STORED")
    # Titel, die Telefonliste und Organigramm schon kennen, gleich übernehmen
    op.execute(
        "UPDATE users u SET honorific = coalesce("
        "(SELECT e.honorific FROM phone_entries e WHERE e.source <> 'hand' AND e.honorific <> '' "
        "AND lower(e.email) = lower(u.email) ORDER BY e.id LIMIT 1), "
        "(SELECT p.honorific FROM org_people p WHERE p.source IN ('m365', 'ldap') AND p.honorific <> '' "
        "AND lower(p.email) = lower(u.email) ORDER BY p.id LIMIT 1), '') "
        "WHERE u.auth_provider IN ('ldap', 'oidc') AND NOT u.email_self AND coalesce(u.email, '') <> ''")


def downgrade() -> None:
    op.execute("ALTER TABLE users DROP COLUMN display_name")
    op.execute("ALTER TABLE users DROP COLUMN honorific")
    op.execute("ALTER TABLE users RENAME COLUMN plain_name TO display_name")
