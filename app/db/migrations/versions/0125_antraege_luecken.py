"""Anträge (C-292–C-297): betroffene Person, Zurückziehen durch Zuständige, Protokoll der Verwaltung

Revision ID: 0125
"""

from alembic import op

revision = "0125"
down_revision = "0124"
branch_labels = None
depends_on = None

UPGRADE = [
    # die Person aus dieser Frage sieht den Antrag und erfährt das Ergebnis (C-292); steht mit dem Absenden fest
    "ALTER TABLE form_response_people ADD COLUMN informed boolean NOT NULL DEFAULT false",
    "CREATE INDEX form_response_people_informed ON form_response_people (response_id) WHERE informed",
    # wer an dieser Umsetzung zuständig ist, darf den ganzen Antrag zurückziehen (C-296)
    "ALTER TABLE form_steps ADD COLUMN can_withdraw boolean NOT NULL DEFAULT false",
    # was an den Anträgen dieses Formulars geschieht, steht auch im Protokoll der Verwaltung (C-295)
    "ALTER TABLE forms ADD COLUMN audited boolean NOT NULL DEFAULT false",
]
DOWNGRADE = [
    "ALTER TABLE forms DROP COLUMN audited",
    "ALTER TABLE form_steps DROP COLUMN can_withdraw",
    "DROP INDEX form_response_people_informed",
    "ALTER TABLE form_response_people DROP COLUMN informed",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
