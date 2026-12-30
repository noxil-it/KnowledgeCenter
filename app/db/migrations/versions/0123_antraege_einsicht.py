"""Anträge (C-287): Einsicht je Antragsformular – wer neben dem Eigentümer alle Anträge und die Auswertung sieht

Revision ID: 0123
"""

from alembic import op

revision = "0123"
down_revision = "0122"
branch_labels = None
depends_on = None

UPGRADE = [
    # gebaut wie form_recipients (app/audience.py), ohne „alle“
    """CREATE TABLE form_viewers (
        form_id integer NOT NULL REFERENCES forms(id) ON DELETE CASCADE,
        kind text NOT NULL CHECK (kind IN ('abteilung', 'standort', 'gruppe', 'benutzer')),
        value text NOT NULL,
        PRIMARY KEY (form_id, kind, value)
    )""",
]
DOWNGRADE = [
    "DROP TABLE form_viewers",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
