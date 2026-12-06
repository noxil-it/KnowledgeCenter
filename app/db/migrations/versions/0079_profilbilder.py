"""Profilbilder aus dem Verzeichnis für Telefonliste und Organigramm (C-127)

Revision ID: 0079
"""

from alembic import op

revision = "0079"
down_revision = "0078"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Je Konto des Verzeichnisses höchstens ein Bild. image ist leer, wenn das Konto keines hat: Der Eintrag hält
    # dann nur fest, wann zuletzt nachgesehen wurde.
    op.execute("""
        CREATE TABLE directory_photos (
          id           bigserial PRIMARY KEY,
          source       text NOT NULL CHECK (source IN ('m365', 'ldap')),
          external_key text NOT NULL,
          image        bytea,
          image_type   text NOT NULL DEFAULT '',
          sha256       text NOT NULL DEFAULT '',
          version      int NOT NULL DEFAULT 1,
          checked_at   timestamptz NOT NULL DEFAULT now(),
          UNIQUE (source, external_key)
        )""")


def downgrade() -> None:
    op.execute("DROP TABLE directory_photos")
