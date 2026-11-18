"""Standardgruppen statt Rollen (C-42): Leser, Redakteure und Administratoren sind Gruppen wie alle anderen

Die drei Gruppen tragen ein Kennzeichen (system_key). Wer dazugehört, steht weiter am Konto (users.role): Zu „Leser“
gehören alle, zu den beiden anderen, wer dort eingetragen ist. Rechte, die bisher an einer Rolle hingen, hängen jetzt
an der Gruppe.

Revision ID: 0036
"""

from alembic import op

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None

GROUPS = (("leser", "Leser", "Alle angemeldeten Benutzer"),
          ("redakteur", "Redakteure", "Pflegen Inhalte"),
          ("admin", "Administratoren", "Haben immer alle Rechte und verwalten die Anwendung"))


def upgrade() -> None:
    op.execute("ALTER TABLE user_groups ADD COLUMN system_key text NOT NULL DEFAULT ''")
    op.execute("CREATE UNIQUE INDEX user_groups_system_key ON user_groups (system_key) WHERE system_key <> ''")
    for key, name, description in GROUPS:  # gibt es den Namen schon als eigene Gruppe, bekommt die neue einen Zusatz
        op.execute(f"""
        INSERT INTO user_groups (name, description, system_key)
        SELECT CASE WHEN EXISTS (SELECT 1 FROM user_groups WHERE name = '{name}') THEN '{name} (Standard)' ELSE '{name}' END,
               '{description}', '{key}'""")
    op.execute("""
    INSERT INTO right_grants (right_key, kind, value)
    SELECT r.right_key, 'gruppe', CAST(g.id AS text) FROM right_grants r JOIN user_groups g ON g.system_key = r.value
    WHERE r.kind = 'rolle' ON CONFLICT DO NOTHING""")
    op.execute("DELETE FROM right_grants WHERE kind = 'rolle'")


def downgrade() -> None:
    op.execute("""
    INSERT INTO right_grants (right_key, kind, value)
    SELECT r.right_key, 'rolle', g.system_key FROM right_grants r JOIN user_groups g ON CAST(g.id AS text) = r.value
    WHERE r.kind = 'gruppe' AND g.system_key IN ('leser', 'redakteur') ON CONFLICT DO NOTHING""")
    op.execute("DELETE FROM right_grants r USING user_groups g WHERE r.kind = 'gruppe' AND CAST(g.id AS text) = r.value "
               "AND g.system_key <> ''")
    op.execute("DELETE FROM user_groups WHERE system_key <> ''")
    op.execute("DROP INDEX user_groups_system_key")
    op.execute("ALTER TABLE user_groups DROP COLUMN system_key")
