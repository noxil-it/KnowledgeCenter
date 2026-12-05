"""Berechtigungen über die Abteilung: Abteilungen als Mitglieder einer Gruppe und als Inhaber eines Rechts (C-111)

Revision ID: 0071
"""

from alembic import op

revision = "0071"
down_revision = "0070"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Wer zu einer der Abteilungen gehört (Organigramm, sonst Telefonliste, über die E-Mail-Adresse des Kontos), ist
    # Mitglied der Gruppe. Der Name steht, wie er eingetragen wurde; verglichen wird ohne Groß- und Kleinschreibung.
    op.execute("""
        CREATE TABLE user_group_departments (
            group_id integer NOT NULL REFERENCES user_groups(id) ON DELETE CASCADE,
            department text NOT NULL,
            PRIMARY KEY (group_id, department)
        )""")
    # Ein Recht geht auch direkt an eine Abteilung: kind 'abteilung', value ihr Name
    op.execute("ALTER TABLE right_grants DROP CONSTRAINT right_grants_kind_check")
    op.execute("ALTER TABLE right_grants ADD CONSTRAINT right_grants_kind_check "
               "CHECK (kind IN ('rolle', 'gruppe', 'benutzer', 'abteilung'))")


def downgrade() -> None:
    op.execute("DELETE FROM right_grants WHERE kind = 'abteilung'")
    op.execute("ALTER TABLE right_grants DROP CONSTRAINT right_grants_kind_check")
    op.execute("ALTER TABLE right_grants ADD CONSTRAINT right_grants_kind_check "
               "CHECK (kind IN ('rolle', 'gruppe', 'benutzer'))")
    op.execute("DROP TABLE user_group_departments")
