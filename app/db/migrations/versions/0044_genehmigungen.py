"""Formulare mit Genehmigung durch die vorgesetzte Person, Genehmigungsrecht im Organigramm (C-59)

Revision ID: 0044
"""

from alembic import op

revision = "0044"
down_revision = "0043"
branch_labels = None
depends_on = None

UPGRADE = [
    # Wer Anträge der ihm unterstellten Personen genehmigen darf; der Abgleich mit dem Verzeichnis lässt es stehen
    "ALTER TABLE org_people ADD COLUMN can_approve boolean NOT NULL DEFAULT false",
    # Formular als Antrag: jede Antwort braucht eine Genehmigung und lässt sich beliebig oft stellen
    "ALTER TABLE forms ADD COLUMN approval boolean NOT NULL DEFAULT false",
    "ALTER TABLE form_responses ADD COLUMN approval text CHECK (approval IN ('offen', 'genehmigt', 'abgelehnt'))",
    # bei wem der Antrag liegt; NULL: niemand Vorgesetztes mit Genehmigungsrecht gefunden, dann entscheidet,
    # wem das Formular gehört
    "ALTER TABLE form_responses ADD COLUMN approver_id integer REFERENCES users(id) ON DELETE SET NULL",
    "ALTER TABLE form_responses ADD COLUMN decided_by integer REFERENCES users(id) ON DELETE SET NULL",
    "ALTER TABLE form_responses ADD COLUMN decided_at timestamptz",
    "ALTER TABLE form_responses ADD COLUMN decision_note text NOT NULL DEFAULT ''",
    "CREATE INDEX form_responses_approver ON form_responses (approver_id) WHERE approval = 'offen'",
]

DOWNGRADE = [
    "DROP INDEX form_responses_approver",
    "ALTER TABLE form_responses DROP COLUMN decision_note",
    "ALTER TABLE form_responses DROP COLUMN decided_at",
    "ALTER TABLE form_responses DROP COLUMN decided_by",
    "ALTER TABLE form_responses DROP COLUMN approver_id",
    "ALTER TABLE form_responses DROP COLUMN approval",
    "ALTER TABLE forms DROP COLUMN approval",
    "ALTER TABLE org_people DROP COLUMN can_approve",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
