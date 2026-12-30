"""Anträge (C-281–C-286): Recht für Kataloge, Datum als Feldart, Frist mit Entscheidung, Rückfrage beim Entscheiden

- catalogs.edit: Wer bisher Antragsformulare erstellen durfte (requests.create), pflegte auch die Kataloge – und
  darf es weiter. Danach lassen sich beide Rechte getrennt vergeben.
- catalog_fields.kind kennt „datum“.
- form_steps.due_action: was nach Ablauf der Frist einer Genehmigung von selbst geschieht (leer: nur melden).
- form_items.query…: die Rückfrage, die an der Position offen ist, und wer sie gestellt hat.

Revision ID: 0122
"""

from alembic import op

revision = "0122"
down_revision = "0121"
branch_labels = None
depends_on = None

_KINDS = "'text', 'zahl', 'auswahl', 'janein', 'preis', 'menge', 'bild'"
WITH_DATE = [  # die Arten eigener Felder samt „datum“
    "ALTER TABLE catalog_fields DROP CONSTRAINT catalog_fields_kind_check",
    f"ALTER TABLE catalog_fields ADD CONSTRAINT catalog_fields_kind_check CHECK (kind IN ({_KINDS}, 'datum'))",
]
UPGRADE = [
    "INSERT INTO right_grants (right_key, kind, value) SELECT 'catalogs.edit', kind, value FROM right_grants "
    "WHERE right_key = 'requests.create' ON CONFLICT DO NOTHING",
    *WITH_DATE,
    "ALTER TABLE form_steps ADD COLUMN due_action text NOT NULL DEFAULT '' "
    "CHECK (due_action IN ('', 'genehmigen', 'ablehnen'))",
    "ALTER TABLE form_items ADD COLUMN query text NOT NULL DEFAULT ''",
    "ALTER TABLE form_items ADD COLUMN query_by bigint REFERENCES users(id) ON DELETE SET NULL",
    "ALTER TABLE form_items ADD COLUMN query_by_name text NOT NULL DEFAULT ''",
    "ALTER TABLE form_items ADD COLUMN query_at timestamptz",
]
DOWNGRADE = [
    "ALTER TABLE form_items DROP COLUMN query_at",
    "ALTER TABLE form_items DROP COLUMN query_by_name",
    "ALTER TABLE form_items DROP COLUMN query_by",
    "ALTER TABLE form_items DROP COLUMN query",
    "ALTER TABLE form_steps DROP COLUMN due_action",
    "UPDATE catalog_fields SET kind = 'text' WHERE kind = 'datum'",
    "ALTER TABLE catalog_fields DROP CONSTRAINT catalog_fields_kind_check",
    f"ALTER TABLE catalog_fields ADD CONSTRAINT catalog_fields_kind_check CHECK (kind IN ({_KINDS}))",
    "DELETE FROM right_grants WHERE right_key = 'catalogs.edit'",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
