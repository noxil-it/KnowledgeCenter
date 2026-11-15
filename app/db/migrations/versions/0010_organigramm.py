"""Organigramm: Personen und Abteilungen aus Microsoft 365 oder Active Directory, von Hand ergänzt

Revision ID: 0010
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

UPGRADE = [
    # Personen: aus dem Verzeichnis (source m365 oder ldap, external_key = Objekt-ID bzw. DN) oder von Hand angelegt
    # (source hand, z. B. eine offene Position). manager_key verweist auf external_key der vorgesetzten Person.
    """
    CREATE TABLE org_people (
      id           bigserial PRIMARY KEY,
      source       text NOT NULL CHECK (source IN ('m365', 'ldap', 'hand')),
      external_key text,
      name         text NOT NULL,
      title        text NOT NULL DEFAULT '',
      department   text NOT NULL DEFAULT '',
      location     text NOT NULL DEFAULT '',
      email        text NOT NULL DEFAULT '',
      phone        text NOT NULL DEFAULT '',
      manager_key  text,
      unit_id      bigint,
      synced_at    timestamptz,
      UNIQUE (source, external_key)
    )
    """,
    # Abteilungen. Aus dem Verzeichnis entstehen sie aus der Angabe „Abteilung“ der Personen; Leitung und
    # Oberabteilung ergeben sich aus den Vorgesetzten, außer sie sind von Hand festgelegt (*_fixed).
    # Stellvertretung, Standort und Beschreibung pflegt man nur hier; der Abgleich lässt sie stehen.
    """
    CREATE TABLE org_units (
      id           bigserial PRIMARY KEY,
      name         text NOT NULL UNIQUE,
      source       text NOT NULL CHECK (source IN ('verzeichnis', 'hand')),
      parent_id    bigint REFERENCES org_units(id) ON DELETE SET NULL,
      parent_fixed boolean NOT NULL DEFAULT false,
      lead_id      bigint REFERENCES org_people(id) ON DELETE SET NULL,
      lead_fixed   boolean NOT NULL DEFAULT false,
      deputy_id    bigint REFERENCES org_people(id) ON DELETE SET NULL,
      location     text NOT NULL DEFAULT '',
      description  text NOT NULL DEFAULT ''
    )
    """,
    "ALTER TABLE org_people ADD CONSTRAINT org_people_unit FOREIGN KEY (unit_id) REFERENCES org_units(id) "
    "ON DELETE SET NULL",
    "CREATE INDEX org_people_unit_idx ON org_people (unit_id)",
    # Wofür eine Abteilung zuständig ist: Dokumente (später auch Prozesse)
    """
    CREATE TABLE org_links (
      id          bigserial PRIMARY KEY,
      unit_id     bigint NOT NULL REFERENCES org_units(id) ON DELETE CASCADE,
      document_id bigint REFERENCES documents(id) ON DELETE CASCADE,
      UNIQUE (unit_id, document_id)
    )
    """,
]

DOWNGRADE = ["DROP TABLE org_links", "ALTER TABLE org_people DROP CONSTRAINT org_people_unit",
             "DROP TABLE org_units", "DROP TABLE org_people"]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
