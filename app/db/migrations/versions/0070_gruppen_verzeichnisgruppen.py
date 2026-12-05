"""Gruppen: mehrere Gruppen aus dem Verzeichnis je Gruppe (C-110)

Revision ID: 0070
"""

from alembic import op

revision = "0070"
down_revision = "0069"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Bisher trug die Gruppe genau einen Schlüssel (user_groups.directory_key). Mit Active Directory und Microsoft 365
    # zugleich braucht sie mindestens zwei: den Namen aus dem einen und die Objekt-ID aus dem anderen. Der Schlüssel
    # steht klein geschrieben, wie ihn die Anmeldung am Konto ablegt (users.groups); label ist der Name zur Anzeige.
    op.execute("""
        CREATE TABLE user_group_directory (
            group_id integer NOT NULL REFERENCES user_groups(id) ON DELETE CASCADE,
            directory_key text NOT NULL,
            label text NOT NULL DEFAULT '',
            PRIMARY KEY (group_id, directory_key)
        )""")
    op.execute("CREATE INDEX user_group_directory_key ON user_group_directory (directory_key)")
    op.execute("INSERT INTO user_group_directory (group_id, directory_key) "
               "SELECT id, lower(directory_key) FROM user_groups WHERE directory_key <> ''")
    op.execute("ALTER TABLE user_groups DROP COLUMN directory_key")


def downgrade() -> None:
    # Zurück passt nur eine Verzeichnisgruppe je Gruppe: Es bleibt die erste nach dem Schlüssel.
    op.execute("ALTER TABLE user_groups ADD COLUMN directory_key text NOT NULL DEFAULT ''")
    op.execute("UPDATE user_groups g SET directory_key = (SELECT min(d.directory_key) FROM user_group_directory d "
               "WHERE d.group_id = g.id) WHERE EXISTS (SELECT 1 FROM user_group_directory d WHERE d.group_id = g.id)")
    op.execute("DROP TABLE user_group_directory")
