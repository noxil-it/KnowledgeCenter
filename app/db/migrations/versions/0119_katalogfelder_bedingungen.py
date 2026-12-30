"""Anträge (C-272, C-273): eigene Felder je Katalog, Bedingungen an den Schritten des Ablaufs

Revision ID: 0119
"""

from alembic import op

revision = "0119"
down_revision = "0118"
branch_labels = None
depends_on = None

UPGRADE = [
    # eigene Angaben eines Katalogs (Hersteller, Laufzeit, „Leihgerät“): Name, Art und bei „Auswahl“ die Werte
    """
    CREATE TABLE catalog_fields (
      id         serial PRIMARY KEY,
      catalog_id integer NOT NULL REFERENCES catalogs(id) ON DELETE CASCADE,
      position   integer NOT NULL DEFAULT 0,
      name       text NOT NULL,
      kind       text NOT NULL CHECK (kind IN ('text', 'zahl', 'auswahl', 'janein')),
      options    jsonb NOT NULL DEFAULT '[]',
      -- false: steht nur im Katalog und für Bedingungen bereit, nicht im Antrag
      shown      boolean NOT NULL DEFAULT true
    )
    """,
    "CREATE INDEX catalog_fields_catalog ON catalog_fields (catalog_id, position)",
    # die Werte eines Eintrags: {"<Nummer des Felds>": Wert}
    "ALTER TABLE catalog_entries ADD COLUMN data jsonb NOT NULL DEFAULT '{}'",
    # was beim Absenden am Eintrag stand: [{"id", "name", "kind", "value", "shown"}]
    "ALTER TABLE form_items ADD COLUMN fields jsonb NOT NULL DEFAULT '[]'",
    # wann ein Schritt gilt: immer, nur wenn seine Bedingungen zutreffen (match: alle oder eine), oder sonst – wenn
    # der Schritt davor nicht galt. conditions: [{"on", "op", "value"}]
    "ALTER TABLE form_steps ADD COLUMN applies text NOT NULL DEFAULT 'immer' CHECK (applies IN ('immer', 'wenn', 'sonst'))",
    "ALTER TABLE form_steps ADD COLUMN match text NOT NULL DEFAULT 'alle' CHECK (match IN ('alle', 'eine'))",
    "ALTER TABLE form_steps ADD COLUMN conditions jsonb NOT NULL DEFAULT '[]'",
    # „Nur ab Summe“ (C-269) ist jetzt eine Bedingung
    """
    UPDATE form_steps SET applies = 'wenn', conditions = jsonb_build_array(
      jsonb_build_object('on', 'summe', 'op', 'ab', 'value', min_total_cents::text))
    WHERE min_total_cents IS NOT NULL
    """,
    "ALTER TABLE form_steps DROP COLUMN min_total_cents",
]

# Zurück bleibt von den Bedingungen nur „Summe ab“, wenn sie allein steht; jeder andere Schritt gilt wieder immer.
DOWNGRADE = [
    "ALTER TABLE form_steps ADD COLUMN min_total_cents integer CHECK (min_total_cents > 0)",
    """
    UPDATE form_steps SET min_total_cents = (conditions -> 0 ->> 'value')::integer
    WHERE applies = 'wenn' AND jsonb_array_length(conditions) = 1 AND conditions -> 0 ->> 'on' = 'summe'
      AND conditions -> 0 ->> 'op' = 'ab' AND conditions -> 0 ->> 'value' ~ '^[1-9][0-9]{0,8}$'
    """,
    "ALTER TABLE form_steps DROP COLUMN conditions",
    "ALTER TABLE form_steps DROP COLUMN match",
    "ALTER TABLE form_steps DROP COLUMN applies",
    "ALTER TABLE form_items DROP COLUMN fields",
    "ALTER TABLE catalog_entries DROP COLUMN data",
    "DROP TABLE catalog_fields",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
