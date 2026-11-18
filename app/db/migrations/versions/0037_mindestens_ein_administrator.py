"""Es bleibt immer mindestens ein aktiver Administrator (C-44)

Letzte Sicherung in der Datenbank selbst: Keine Änderung und kein Löschen darf den letzten aktiven Administrator
wegnehmen, gleich auf welchem Weg (Verwaltung, Abgleich mit dem Verzeichnis, Anmeldung, künftiger Code). Die
Anwendung fängt die bekannten Wege vorher ab und meldet es verständlich; der Auslöser greift, wenn doch einer
durchrutscht. Solange es noch gar keinen Administrator gibt, verhindert er nichts.

Revision ID: 0037
"""

from alembic import op

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # OR REPLACE: Beim Zurückspielen einer älteren Sicherung fallen die Tabellen weg, die Funktion bleibt stehen
    op.execute("""
    CREATE OR REPLACE FUNCTION users_keep_one_admin() RETURNS trigger AS $$
    BEGIN
      IF OLD.role = 'admin' AND OLD.active AND NOT EXISTS (SELECT 1 FROM users WHERE role = 'admin' AND active) THEN
        RAISE EXCEPTION 'Es muss mindestens ein aktiver Administrator bleiben.'
          USING ERRCODE = 'check_violation', CONSTRAINT = 'users_keep_one_admin';
      END IF;
      RETURN NULL;
    END $$ LANGUAGE plpgsql""")
    # nach der ganzen Anweisung geprüft: Ein Tausch in einer Anweisung ist erlaubt, solange am Ende einer bleibt
    op.execute("""
    CREATE TRIGGER users_keep_one_admin AFTER UPDATE OF role, active OR DELETE ON users
    FOR EACH ROW EXECUTE FUNCTION users_keep_one_admin()""")


def downgrade() -> None:
    op.execute("DROP TRIGGER users_keep_one_admin ON users")
    op.execute("DROP FUNCTION users_keep_one_admin()")
