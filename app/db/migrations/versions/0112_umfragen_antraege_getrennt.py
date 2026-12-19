"""Umfragen und Anträge als zwei Module mit je einem Recht (C-248)

Das Modul „formulare“ wird zu „umfragen“ und „antraege“: Beide übernehmen seinen Stand (an, Testbetrieb, aus) und
seine Tester. Wer bisher Umfragen und Antragsformulare erstellen durfte (forms.create), darf weiter beides:
forms.create gilt nur noch für Umfragen, requests.create für Antragsformulare.

Revision ID: 0112
"""

from alembic import op

revision = "0112"
down_revision = "0111"
branch_labels = None
depends_on = None

UPGRADE = [
    "INSERT INTO modules (key, state) SELECT v.key, m.state FROM modules m, (VALUES ('umfragen'), ('antraege')) AS v(key) "
    "WHERE m.key = 'formulare' ON CONFLICT (key) DO NOTHING",
    "DELETE FROM modules WHERE key = 'formulare'",
    "INSERT INTO right_grants (right_key, kind, value) SELECT v.key, g.kind, g.value FROM right_grants g, "
    "(VALUES ('modul.umfragen'), ('modul.antraege')) AS v(key) WHERE g.right_key = 'modul.formulare' ON CONFLICT DO NOTHING",
    "DELETE FROM right_grants WHERE right_key = 'modul.formulare'",
    "INSERT INTO right_grants (right_key, kind, value) SELECT 'requests.create', kind, value FROM right_grants "
    "WHERE right_key = 'forms.create' ON CONFLICT DO NOTHING",
]
# zurück gilt für das gemeinsame Modul, was für die Umfragen galt
DOWNGRADE = [
    "INSERT INTO modules (key, state) SELECT 'formulare', state FROM modules WHERE key = 'umfragen' ON CONFLICT (key) DO NOTHING",
    "DELETE FROM modules WHERE key IN ('umfragen', 'antraege')",
    "INSERT INTO right_grants (right_key, kind, value) SELECT 'modul.formulare', kind, value FROM right_grants "
    "WHERE right_key = 'modul.umfragen' ON CONFLICT DO NOTHING",
    "DELETE FROM right_grants WHERE right_key IN ('modul.umfragen', 'modul.antraege', 'requests.create')",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
