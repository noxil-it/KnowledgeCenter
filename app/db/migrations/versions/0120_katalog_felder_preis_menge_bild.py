"""Kataloge (C-278): Preis, Menge und Bild sind Felder, die man einem Katalog hinzufügt

Revision ID: 0120
"""

from alembic import op

revision = "0120"
down_revision = "0119"
branch_labels = None
depends_on = None

UPGRADE = [
    "ALTER TABLE catalog_fields DROP CONSTRAINT catalog_fields_kind_check",
    """
    ALTER TABLE catalog_fields ADD CONSTRAINT catalog_fields_kind_check
      CHECK (kind IN ('text', 'zahl', 'auswahl', 'janein', 'preis', 'menge', 'bild'))
    """,
    # was ein Katalog bisher über seine Schalter führte, steht jetzt als Feld vor seinen eigenen Feldern. Die
    # Spalten with_prices, with_quantities, with_images bleiben: Das Speichern eines Katalogs setzt sie aus seinen
    # Feldern.
    "INSERT INTO catalog_fields (catalog_id, position, name, kind) SELECT id, -3, 'Bild', 'bild' FROM catalogs WHERE with_images",
    "INSERT INTO catalog_fields (catalog_id, position, name, kind) SELECT id, -2, 'Preis', 'preis' FROM catalogs WHERE with_prices",
    """
    INSERT INTO catalog_fields (catalog_id, position, name, kind)
    SELECT id, -1, 'Höchstmenge', 'menge' FROM catalogs WHERE with_quantities
    """,
]

DOWNGRADE = [
    "DELETE FROM catalog_fields WHERE kind IN ('preis', 'menge', 'bild')",
    "ALTER TABLE catalog_fields DROP CONSTRAINT catalog_fields_kind_check",
    """
    ALTER TABLE catalog_fields ADD CONSTRAINT catalog_fields_kind_check
      CHECK (kind IN ('text', 'zahl', 'auswahl', 'janein'))
    """,
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
