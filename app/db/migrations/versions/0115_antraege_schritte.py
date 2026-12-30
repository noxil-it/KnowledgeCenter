"""Anträge (C-261–C-264): mehrere Zuständige je Schritt, Kenntnisnahme und Rückfrage, Einstellungen je Schritt

Revision ID: 0115
"""

from alembic import op

revision = "0115"
down_revision = "0114"
branch_labels = None
depends_on = None

WHO = "'fuehrungskraft', 'position', 'person', 'gruppe', 'eintrag'"

UPGRADE = [
    "ALTER TABLE form_steps DROP CONSTRAINT form_steps_kind_check",
    "ALTER TABLE form_steps ADD CONSTRAINT form_steps_kind_check "
    "CHECK (kind IN ('genehmigung', 'umsetzung', 'kenntnisnahme', 'rueckfrage'))",
    # need: Genügt eine Zustimmung, oder müssen alle zustimmen, bei denen die Position liegt?
    "ALTER TABLE form_steps ADD COLUMN need text NOT NULL DEFAULT 'einer' CHECK (need IN ('einer', 'alle'))",
    # hint: Hinweis für alle, die an diesem Schritt handeln; an einer Rückfrage das, was zu ergänzen ist
    "ALTER TABLE form_steps ADD COLUMN hint text NOT NULL DEFAULT ''",
    # eigene Beschriftung der Knöpfe; leer: die übliche
    "ALTER TABLE form_steps ADD COLUMN button_ok text NOT NULL DEFAULT ''",
    "ALTER TABLE form_steps ADD COLUMN button_no text NOT NULL DEFAULT ''",
    "ALTER TABLE form_steps ADD COLUMN note_required boolean NOT NULL DEFAULT false",
    # Erinnerung nach so vielen Tagen ohne Bewegung und Frist in Tagen ab Ankunft am Schritt; 0: keine
    "ALTER TABLE form_steps ADD COLUMN remind_days integer NOT NULL DEFAULT 0",
    "ALTER TABLE form_steps ADD COLUMN due_days integer NOT NULL DEFAULT 0",
    "UPDATE form_steps s SET remind_days = f.flow_remind_days FROM forms f WHERE f.id = s.form_id",
    "ALTER TABLE forms DROP COLUMN flow_remind_days",
    # wer an einem Schritt zuständig ist (role zustaendig) oder von seinem Ergebnis erfährt (role info): beliebig
    # viele Einträge je Schritt. who wie bisher am Schritt; person: Konten je Gesellschaft in form_approvers
    f"""
    CREATE TABLE form_step_parties (
      id        serial PRIMARY KEY,
      step_id   integer NOT NULL REFERENCES form_steps(id) ON DELETE CASCADE,
      position  integer NOT NULL,
      role      text NOT NULL DEFAULT 'zustaendig' CHECK (role IN ('zustaendig', 'info')),
      who       text NOT NULL CHECK (who IN ({WHO})),
      who_value text NOT NULL DEFAULT ''
    )
    """,
    "CREATE INDEX form_step_parties_step ON form_step_parties (step_id, position)",
    "INSERT INTO form_step_parties (step_id, position, who, who_value) SELECT id, 1, who, who_value FROM form_steps",
    "ALTER TABLE form_approvers ADD COLUMN party_id integer REFERENCES form_step_parties(id) ON DELETE CASCADE",
    "UPDATE form_approvers a SET party_id = p.id FROM form_step_parties p WHERE p.step_id = a.step_id",
    "DELETE FROM form_approvers WHERE party_id IS NULL",
    "ALTER TABLE form_approvers ALTER COLUMN party_id SET NOT NULL",
    "DROP INDEX form_approvers_once",
    "ALTER TABLE form_approvers DROP COLUMN step_id",
    "CREATE UNIQUE INDEX form_approvers_once ON form_approvers (party_id, coalesce(company_id, 0), user_id)",
    "ALTER TABLE form_steps DROP COLUMN who",
    "ALTER TABLE form_steps DROP COLUMN who_value",
    # müssen alle zustimmen: wer schon zugestimmt hat
    "ALTER TABLE form_item_assignees ADD COLUMN agreed_at timestamptz",
    # die überschrittene Frist ist gemeldet
    "ALTER TABLE form_items ADD COLUMN overdue_told boolean NOT NULL DEFAULT false",
]

# Zurück gibt es nur einen Zuständigen je Schritt und nur Genehmigung und Umsetzung: Es bleibt der erste Eintrag;
# was an einer Kenntnisnahme oder Rückfrage steht, geht an den nächsten Schritt (ohne Zuweisung: Es handelt, wem das
# Formular gehört), ohne einen solchen gilt es als genehmigt.
DOWNGRADE = [
    "ALTER TABLE form_items DROP COLUMN overdue_told",
    "ALTER TABLE form_item_assignees DROP COLUMN agreed_at",
    "DELETE FROM form_item_assignees a USING form_items i, form_steps s WHERE i.id = a.item_id AND s.id = i.step_id "
    "AND s.kind IN ('kenntnisnahme', 'rueckfrage')",
    "UPDATE form_items i SET step_id = (SELECT n.id FROM form_steps n WHERE n.form_id = s.form_id "
    "AND n.position > s.position AND n.kind IN ('genehmigung', 'umsetzung') ORDER BY n.position LIMIT 1) "
    "FROM form_steps s WHERE s.id = i.step_id AND s.kind IN ('kenntnisnahme', 'rueckfrage')",
    "UPDATE form_items SET state = 'genehmigt' WHERE step_id IS NULL AND state = 'ausstehend'",
    "UPDATE form_responses r SET approval = 'genehmigt', decided_at = now() WHERE r.approval = 'offen' "
    "AND EXISTS (SELECT 1 FROM form_items i WHERE i.response_id = r.id) "
    "AND NOT EXISTS (SELECT 1 FROM form_items i WHERE i.response_id = r.id AND i.step_id IS NOT NULL)",
    "DELETE FROM form_steps WHERE kind IN ('kenntnisnahme', 'rueckfrage')",
    "ALTER TABLE form_steps ADD COLUMN who text NOT NULL DEFAULT 'fuehrungskraft' "
    f"CHECK (who IN ({WHO}))",
    "ALTER TABLE form_steps ALTER COLUMN who DROP DEFAULT",
    "ALTER TABLE form_steps ADD COLUMN who_value text NOT NULL DEFAULT ''",
    "UPDATE form_steps s SET who = p.who, who_value = p.who_value FROM form_step_parties p WHERE p.step_id = s.id "
    "AND p.id = (SELECT x.id FROM form_step_parties x WHERE x.step_id = s.id AND x.role = 'zustaendig' "
    "ORDER BY x.position, x.id LIMIT 1)",
    "ALTER TABLE form_approvers ADD COLUMN step_id integer REFERENCES form_steps(id) ON DELETE CASCADE",
    "UPDATE form_approvers a SET step_id = p.step_id FROM form_step_parties p WHERE p.id = a.party_id "
    "AND p.id = (SELECT x.id FROM form_step_parties x WHERE x.step_id = p.step_id AND x.role = 'zustaendig' "
    "ORDER BY x.position, x.id LIMIT 1)",
    "DELETE FROM form_approvers WHERE step_id IS NULL",
    "ALTER TABLE form_approvers ALTER COLUMN step_id SET NOT NULL",
    "DROP INDEX form_approvers_once",
    "ALTER TABLE form_approvers DROP COLUMN party_id",
    "CREATE UNIQUE INDEX form_approvers_once ON form_approvers (step_id, coalesce(company_id, 0), user_id)",
    "DROP TABLE form_step_parties",
    "ALTER TABLE forms ADD COLUMN flow_remind_days integer NOT NULL DEFAULT 0",
    "UPDATE forms f SET flow_remind_days = (SELECT max(s.remind_days) FROM form_steps s WHERE s.form_id = f.id) "
    "WHERE EXISTS (SELECT 1 FROM form_steps s WHERE s.form_id = f.id)",
    "ALTER TABLE form_steps DROP COLUMN due_days",
    "ALTER TABLE form_steps DROP COLUMN remind_days",
    "ALTER TABLE form_steps DROP COLUMN note_required",
    "ALTER TABLE form_steps DROP COLUMN button_no",
    "ALTER TABLE form_steps DROP COLUMN button_ok",
    "ALTER TABLE form_steps DROP COLUMN hint",
    "ALTER TABLE form_steps DROP COLUMN need",
    "ALTER TABLE form_steps DROP CONSTRAINT form_steps_kind_check",
    "ALTER TABLE form_steps ADD CONSTRAINT form_steps_kind_check CHECK (kind IN ('genehmigung', 'umsetzung'))",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
