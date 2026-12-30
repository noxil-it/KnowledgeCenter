"""Anträge (C-259, C-260): Ablauf aus Schritten, Positionen mit eigenen Zuständigen, Personen als Antwort

Revision ID: 0114
"""

from alembic import op

revision = "0114"
down_revision = "0113"
branch_labels = None
depends_on = None

KINDS = "'auswahl', 'mehrfach', 'text', 'bewertung', 'janein', 'datum', 'abschnitt', 'kenntnis'"
ITEM_STATES = "'ausstehend', 'genehmigt', 'abgelehnt', 'umgesetzt', 'gestrichen', 'zurueckgezogen'"

UPGRADE = [
    # Ablauf eines Antragsformulars: Schritte in fester Reihenfolge. Jede Position eines Antrags durchläuft sie.
    # who: fuehrungskraft, position (Stelle in who_value), person (form_approvers je Gesellschaft), gruppe (Name in
    # who_value), eintrag (wer an der gewählten Position als zuständig steht)
    """
    CREATE TABLE form_steps (
      id        serial PRIMARY KEY,
      form_id   integer NOT NULL REFERENCES forms(id) ON DELETE CASCADE,
      position  integer NOT NULL,
      kind      text NOT NULL CHECK (kind IN ('genehmigung', 'umsetzung')),
      title     text NOT NULL DEFAULT '',
      who       text NOT NULL CHECK (who IN ('fuehrungskraft', 'position', 'person', 'gruppe', 'eintrag')),
      who_value text NOT NULL DEFAULT ''
    )
    """,
    "CREATE INDEX form_steps_form ON form_steps (form_id, position)",
    "INSERT INTO form_steps (form_id, position, kind, who, who_value) "
    "SELECT id, 1, 'genehmigung', approver_kind, approver_position FROM forms WHERE approval",
    "ALTER TABLE form_approvers ADD COLUMN step_id integer REFERENCES form_steps(id) ON DELETE CASCADE",
    "UPDATE form_approvers a SET step_id = s.id FROM form_steps s WHERE s.form_id = a.form_id",
    "DELETE FROM form_approvers WHERE step_id IS NULL",
    "ALTER TABLE form_approvers ALTER COLUMN step_id SET NOT NULL",
    "DROP INDEX form_approvers_once",
    "CREATE UNIQUE INDEX form_approvers_once ON form_approvers (step_id, coalesce(company_id, 0), user_id)",
    "ALTER TABLE forms DROP COLUMN approver_kind",
    "ALTER TABLE forms DROP COLUMN approver_position",
    # Erinnerung an alle, bei denen ein Antrag liegt, nach so vielen Tagen ohne Bewegung; 0: keine
    "ALTER TABLE forms ADD COLUMN flow_remind_days integer NOT NULL DEFAULT 0",
    # Fragearten „Person“ und „Auswahl mit Zuständigen“; ihre Einstellungen stehen in config
    "ALTER TABLE form_questions ADD COLUMN config jsonb NOT NULL DEFAULT '{}'",
    "ALTER TABLE form_questions DROP CONSTRAINT form_questions_kind_check",
    f"ALTER TABLE form_questions ADD CONSTRAINT form_questions_kind_check CHECK (kind IN ({KINDS}, 'person', 'eintraege'))",
    "ALTER TABLE form_responses DROP CONSTRAINT form_responses_approval_check",
    "ALTER TABLE form_responses ADD CONSTRAINT form_responses_approval_check "
    "CHECK (approval IN ('offen', 'genehmigt', 'abgelehnt', 'umgesetzt', 'zurueckgezogen'))",
    # bei wem der Antrag liegt oder lag: Diese Konten sehen ihn weiter
    "ALTER TABLE form_responses ADD COLUMN held_by integer[] NOT NULL DEFAULT '{}'",
    # die Person aus einer Frage der Art „Person“, wie sie beim Absenden im Verzeichnis stand; is_new: Es gibt sie
    # noch nicht, das Konto ordnet zu, wer umsetzt
    """
    CREATE TABLE form_response_people (
      response_id     integer NOT NULL REFERENCES form_responses(id) ON DELETE CASCADE,
      question_id     integer NOT NULL REFERENCES form_questions(id) ON DELETE CASCADE,
      source          text NOT NULL,
      is_new          boolean NOT NULL DEFAULT false,
      name            text NOT NULL,
      email           text NOT NULL DEFAULT '',
      login           text NOT NULL DEFAULT '',
      external_key    text NOT NULL DEFAULT '',
      dn              text NOT NULL DEFAULT '',
      title           text NOT NULL DEFAULT '',
      department      text NOT NULL DEFAULT '',
      account_by_name text NOT NULL DEFAULT '',
      account_at      timestamptz,
      PRIMARY KEY (response_id, question_id)
    )
    """,
    # Positionen eines Antrags: was in einer „Auswahl mit Zuständigen“ gewählt wurde, sonst eine einzige für den
    # Antrag als Ganzes (question_id NULL). step_id: der Schritt, an dem die Position steht (NULL: durch).
    # follows: Begleitgruppen folgen den Positionen, zu denen sie gehören
    f"""
    CREATE TABLE form_items (
      id              serial PRIMARY KEY,
      response_id     integer NOT NULL REFERENCES form_responses(id) ON DELETE CASCADE,
      question_id     integer REFERENCES form_questions(id) ON DELETE CASCADE,
      label           text NOT NULL,
      raw_name        text NOT NULL DEFAULT '',
      detail          text NOT NULL DEFAULT '',
      source          text NOT NULL DEFAULT '',
      external_key    text NOT NULL DEFAULT '',
      dn              text NOT NULL DEFAULT '',
      owner_name      text NOT NULL DEFAULT '',
      owner_email     text NOT NULL DEFAULT '',
      owner_id        bigint REFERENCES users(id) ON DELETE SET NULL,
      follows         integer[] NOT NULL DEFAULT '{{}}',
      step_id         integer REFERENCES form_steps(id) ON DELETE SET NULL,
      state           text NOT NULL DEFAULT 'ausstehend' CHECK (state IN ({ITEM_STATES})),
      since           timestamptz NOT NULL DEFAULT now(),
      reminded_on     date,
      note            text NOT NULL DEFAULT '',
      decided_by_name text NOT NULL DEFAULT '',
      decided_at      timestamptz,
      done_by_name    text NOT NULL DEFAULT '',
      done_at         timestamptz,
      done_note       text NOT NULL DEFAULT ''
    )
    """,
    "CREATE INDEX form_items_response ON form_items (response_id)",
    "CREATE INDEX form_items_open ON form_items (step_id) WHERE step_id IS NOT NULL",
    # bei wem eine Position an ihrem Schritt liegt
    """
    CREATE TABLE form_item_assignees (
      item_id integer NOT NULL REFERENCES form_items(id) ON DELETE CASCADE,
      user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      PRIMARY KEY (item_id, user_id)
    )
    """,
    "CREATE INDEX form_item_assignees_user ON form_item_assignees (user_id)",
    # Verlauf eines Antrags
    """
    CREATE TABLE form_response_events (
      id          bigserial PRIMARY KEY,
      response_id integer NOT NULL REFERENCES form_responses(id) ON DELETE CASCADE,
      at          timestamptz NOT NULL DEFAULT now(),
      user_id     bigint REFERENCES users(id) ON DELETE SET NULL,
      user_name   text NOT NULL DEFAULT '',
      action      text NOT NULL,
      step_title  text NOT NULL DEFAULT '',
      note        text NOT NULL DEFAULT '',
      labels      text[] NOT NULL DEFAULT '{}'
    )
    """,
    "CREATE INDEX form_response_events_response ON form_response_events (response_id, id)",
    # bisherige Anträge: je Antrag eine Position für den Antrag als Ganzes, offene an ihrem Schritt
    """
    INSERT INTO form_items (response_id, label, step_id, state, since, note, decided_by_name, decided_at)
    SELECT r.id, f.title, CASE WHEN r.approval = 'offen' THEN s.id END,
           CASE r.approval WHEN 'offen' THEN 'ausstehend' ELSE r.approval END, r.created_at, r.decision_note,
           coalesce(d.display_name, ''), r.decided_at
    FROM form_responses r JOIN forms f ON f.id = r.form_id LEFT JOIN form_steps s ON s.form_id = f.id
    LEFT JOIN users d ON d.id = r.decided_by WHERE r.approval IS NOT NULL
    """,
    "INSERT INTO form_item_assignees (item_id, user_id) SELECT i.id, a.user_id FROM form_response_approvers a "
    "JOIN form_items i ON i.response_id = a.response_id WHERE i.state = 'ausstehend'",
    "INSERT INTO form_response_events (response_id, at, user_id, user_name, action) "
    "SELECT r.id, r.created_at, r.user_id, coalesce(u.display_name, ''), 'gestellt' FROM form_responses r "
    "LEFT JOIN users u ON u.id = r.user_id WHERE r.approval IS NOT NULL",
    "INSERT INTO form_response_events (response_id, at, user_id, user_name, action, note) "
    "SELECT r.id, coalesce(r.decided_at, r.created_at), r.decided_by, coalesce(u.display_name, ''), r.approval, "
    "r.decision_note FROM form_responses r LEFT JOIN users u ON u.id = r.decided_by "
    "WHERE r.approval IN ('genehmigt', 'abgelehnt')",
    "UPDATE form_responses r SET held_by = ARRAY(SELECT a.user_id FROM form_response_approvers a "
    "WHERE a.response_id = r.id ORDER BY 1) WHERE r.approval IS NOT NULL",
    "DROP TABLE form_response_approvers",
    "DROP INDEX form_responses_approver",
    "ALTER TABLE form_responses DROP COLUMN approver_id",
]

DOWNGRADE = [
    "ALTER TABLE form_responses ADD COLUMN approver_id integer REFERENCES users(id) ON DELETE SET NULL",
    "CREATE INDEX form_responses_approver ON form_responses (approver_id) WHERE approval = 'offen'",
    """
    CREATE TABLE form_response_approvers (
      response_id integer NOT NULL REFERENCES form_responses(id) ON DELETE CASCADE,
      user_id     bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      PRIMARY KEY (response_id, user_id)
    )
    """,
    "CREATE INDEX form_response_approvers_user ON form_response_approvers (user_id)",
    "INSERT INTO form_response_approvers (response_id, user_id) SELECT DISTINCT i.response_id, a.user_id "
    "FROM form_item_assignees a JOIN form_items i ON i.id = a.item_id WHERE i.state = 'ausstehend'",
    "UPDATE form_responses r SET approver_id = (SELECT min(a.user_id) FROM form_response_approvers a "
    "WHERE a.response_id = r.id) WHERE r.approval = 'offen'",
    # was es vorher nicht gab: umgesetzt gilt als genehmigt, zurückgezogen als abgelehnt
    "UPDATE form_responses SET approval = 'genehmigt' WHERE approval = 'umgesetzt'",
    "UPDATE form_responses SET approval = 'abgelehnt' WHERE approval = 'zurueckgezogen'",
    "ALTER TABLE form_responses DROP CONSTRAINT form_responses_approval_check",
    "ALTER TABLE form_responses ADD CONSTRAINT form_responses_approval_check "
    "CHECK (approval IN ('offen', 'genehmigt', 'abgelehnt'))",
    "ALTER TABLE form_responses DROP COLUMN held_by",
    "DROP TABLE form_response_events",
    "DROP TABLE form_item_assignees",
    "DROP TABLE form_items",
    "DROP TABLE form_response_people",
    "DELETE FROM form_questions WHERE kind IN ('person', 'eintraege')",
    "ALTER TABLE form_questions DROP CONSTRAINT form_questions_kind_check",
    f"ALTER TABLE form_questions ADD CONSTRAINT form_questions_kind_check CHECK (kind IN ({KINDS}))",
    "ALTER TABLE form_questions DROP COLUMN config",
    "ALTER TABLE forms DROP COLUMN flow_remind_days",
    "ALTER TABLE forms ADD COLUMN approver_kind text NOT NULL DEFAULT 'fuehrungskraft' "
    "CHECK (approver_kind IN ('fuehrungskraft', 'position', 'person'))",
    "ALTER TABLE forms ADD COLUMN approver_position text NOT NULL DEFAULT ''",
    # der erste Schritt des Ablaufs wird wieder zur Genehmigung des Formulars
    "UPDATE forms f SET approver_kind = s.who, approver_position = CASE WHEN s.who = 'position' THEN s.who_value ELSE '' END "
    "FROM form_steps s WHERE s.form_id = f.id AND s.who IN ('fuehrungskraft', 'position', 'person') "
    "AND s.position = (SELECT min(x.position) FROM form_steps x WHERE x.form_id = f.id)",
    "DELETE FROM form_approvers a USING form_steps s WHERE s.id = a.step_id "
    "AND s.position > (SELECT min(x.position) FROM form_steps x WHERE x.form_id = s.form_id)",
    "DROP INDEX form_approvers_once",
    "ALTER TABLE form_approvers DROP COLUMN step_id",
    "CREATE UNIQUE INDEX form_approvers_once ON form_approvers (form_id, coalesce(company_id, 0), user_id)",
    "DROP TABLE form_steps",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
