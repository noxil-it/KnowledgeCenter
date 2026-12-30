"""Kataloge (C-267, C-268): Preis, Höchstmenge und Bild je Eintrag; Menge und Einzelpreis an der Position

Revision ID: 0117
"""

from alembic import op

revision = "0117"
down_revision = "0116"
branch_labels = None
depends_on = None

UPGRADE = [
    # was ein Katalog über Bezeichnung und Zuständige hinaus führt; ausgeschaltet bleiben die Angaben gespeichert
    "ALTER TABLE catalogs ADD COLUMN with_prices boolean NOT NULL DEFAULT false",
    "ALTER TABLE catalogs ADD COLUMN with_quantities boolean NOT NULL DEFAULT false",
    "ALTER TABLE catalogs ADD COLUMN with_images boolean NOT NULL DEFAULT false",
    "ALTER TABLE catalogs ADD COLUMN currency text NOT NULL DEFAULT '€'",
    # Bilder liegen in der Datenbank (wie die der Nachrichten); ein neues Bild ist eine neue Zeile, so ändert sich
    # seine Adresse und der Browser darf es lange behalten
    """
    CREATE TABLE catalog_images (
      id         serial PRIMARY KEY,
      catalog_id integer NOT NULL REFERENCES catalogs(id) ON DELETE CASCADE,
      media_type text NOT NULL,
      data       bytea NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX catalog_images_catalog ON catalog_images (catalog_id)",
    # Preis in der kleinsten Einheit (Cent); NULL: ohne Preis. max_quantity NULL: bis zur allgemeinen Grenze
    "ALTER TABLE catalog_entries ADD COLUMN price_cents integer",
    "ALTER TABLE catalog_entries ADD COLUMN max_quantity integer",
    "ALTER TABLE catalog_entries ADD COLUMN image_id integer REFERENCES catalog_images(id) ON DELETE SET NULL",
    # die Position behält, was beim Absenden galt
    "ALTER TABLE form_items ADD COLUMN quantity integer NOT NULL DEFAULT 1",
    "ALTER TABLE form_items ADD COLUMN price_cents integer",
    "ALTER TABLE form_items ADD COLUMN currency text NOT NULL DEFAULT ''",
]

DOWNGRADE = [
    "ALTER TABLE form_items DROP COLUMN currency",
    "ALTER TABLE form_items DROP COLUMN price_cents",
    "ALTER TABLE form_items DROP COLUMN quantity",
    "ALTER TABLE catalog_entries DROP COLUMN image_id",
    "ALTER TABLE catalog_entries DROP COLUMN max_quantity",
    "ALTER TABLE catalog_entries DROP COLUMN price_cents",
    "DROP TABLE catalog_images",
    "ALTER TABLE catalogs DROP COLUMN currency",
    "ALTER TABLE catalogs DROP COLUMN with_images",
    "ALTER TABLE catalogs DROP COLUMN with_quantities",
    "ALTER TABLE catalogs DROP COLUMN with_prices",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
