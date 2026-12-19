"""Anträge (C-232, C-233): wer genehmigt, je Antragsformular und Gesellschaft; Kenntnisnahme als Frage

Revision ID: 0109
"""

from alembic import op

revision = "0109"
down_revision = "0108"
branch_labels = None
depends_on = None

KINDS = "'auswahl', 'mehrfach', 'text', 'bewertung', 'janein', 'datum', 'abschnitt'"

UPGRADE = [
    # fuehrungskraft: die nächste vorgesetzte Person mit Genehmigungsrecht (wie bisher); position: wer in der
    # Gesellschaft der antragstellenden Person diese Stelle hat; person: die je Gesellschaft eingetragenen Konten
    "ALTER TABLE forms ADD COLUMN approver_kind text NOT NULL DEFAULT 'fuehrungskraft' "
    "CHECK (approver_kind IN ('fuehrungskraft', 'position', 'person'))",
    "ALTER TABLE forms ADD COLUMN approver_position text NOT NULL DEFAULT ''",
    """
    CREATE TABLE form_approvers (
      form_id    integer NOT NULL REFERENCES forms(id) ON DELETE CASCADE,
      company_id bigint REFERENCES org_companies(id) ON DELETE CASCADE,  -- NULL: für alle übrigen
      user_id    bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE
    )
    """,
    "CREATE UNIQUE INDEX form_approvers_once ON form_approvers (form_id, coalesce(company_id, 0), user_id)",
    # bei wem ein gestellter Antrag liegt: auch mehrere (zwei Personen mit derselben Stelle)
    """
    CREATE TABLE form_response_approvers (
      response_id integer NOT NULL REFERENCES form_responses(id) ON DELETE CASCADE,
      user_id     bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      PRIMARY KEY (response_id, user_id)
    )
    """,
    "CREATE INDEX form_response_approvers_user ON form_response_approvers (user_id)",
    "INSERT INTO form_response_approvers (response_id, user_id) SELECT r.id, r.approver_id FROM form_responses r "
    "JOIN users u ON u.id = r.approver_id",
    # Kenntnisnahme: ein Text, den die Person vor dem Absenden bestätigt
    "ALTER TABLE form_questions ADD COLUMN body text NOT NULL DEFAULT ''",
    "ALTER TABLE form_questions DROP CONSTRAINT form_questions_kind_check",
    f"ALTER TABLE form_questions ADD CONSTRAINT form_questions_kind_check CHECK (kind IN ({KINDS}, 'kenntnis'))",
]

DOWNGRADE = [
    "DELETE FROM form_questions WHERE kind = 'kenntnis'",
    "ALTER TABLE form_questions DROP CONSTRAINT form_questions_kind_check",
    f"ALTER TABLE form_questions ADD CONSTRAINT form_questions_kind_check CHECK (kind IN ({KINDS}))",
    "ALTER TABLE form_questions DROP COLUMN body",
    "DROP TABLE form_response_approvers",
    "DROP TABLE form_approvers",
    "ALTER TABLE forms DROP COLUMN approver_position",
    "ALTER TABLE forms DROP COLUMN approver_kind",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
