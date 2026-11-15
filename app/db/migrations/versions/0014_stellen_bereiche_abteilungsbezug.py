"""Organigramm mit Stellen und Geschäftsführung je Gesellschaft, eigene Reihenfolge der Abteilungen; Bereiche der
Prozesslandkarte als Tabelle (erweiterbar); Prozesse auch abteilungsbezogen

Revision ID: 0014
"""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

UPGRADE = [
    "ALTER TABLE org_units ADD COLUMN position int NOT NULL DEFAULT 0",
    # Von Hand angelegte Abteilungen dürfen gleich heißen (z. B. „IT“ in jeder Gesellschaft); Abteilungen aus dem
    # Verzeichnis bleiben über ihren Namen eindeutig
    "ALTER TABLE org_units DROP CONSTRAINT org_units_name_key",
    "CREATE UNIQUE INDEX org_units_directory_name ON org_units (name) WHERE source = 'verzeichnis'",
    # unbesetzte Stelle: zählt nicht als Mitarbeitende
    "ALTER TABLE org_people ADD COLUMN vacant boolean NOT NULL DEFAULT false",
    # Geschäftsführung einer Gesellschaft: Personen aus dem Verzeichnis oder von Hand, mit Bezeichnung der Stelle
    """
    CREATE TABLE org_company_leads (
      id         bigserial PRIMARY KEY,
      company_id bigint NOT NULL REFERENCES org_companies(id) ON DELETE CASCADE,
      person_id  bigint NOT NULL REFERENCES org_people(id) ON DELETE CASCADE,
      title      text NOT NULL DEFAULT 'Geschäftsführung',
      UNIQUE (company_id, person_id)
    )
    """,
    # Bereiche der Landkarte: die drei bisherigen, weitere legt der Administrator an (z. B. Arbeitssicherheit)
    """
    CREATE TABLE process_areas (
      id       bigserial PRIMARY KEY,
      key      text NOT NULL UNIQUE,
      name     text NOT NULL UNIQUE,
      subtitle text NOT NULL DEFAULT '',
      color    text NOT NULL,
      position int NOT NULL DEFAULT 0
    )
    """,
    "INSERT INTO process_areas (key, name, subtitle, color, position) VALUES "
    "('fuehrung', 'Führungsprozesse', 'steuern', '#6d8cff', 1), ('kern', 'Kernprozesse', 'Wertschöpfung', '#8ec5ff', 2), "
    "('unterstuetzung', 'Unterstützungsprozesse', 'ermöglichen', '#7fe3f7', 3)",
    "ALTER TABLE processes DROP CONSTRAINT processes_category_check",
    "ALTER TABLE process_groups DROP CONSTRAINT process_groups_category_check",
    "ALTER TABLE processes ADD CONSTRAINT processes_category_fkey FOREIGN KEY (category) "
    "REFERENCES process_areas(key) ON UPDATE CASCADE",
    "ALTER TABLE process_groups ADD CONSTRAINT process_groups_category_fkey FOREIGN KEY (category) "
    "REFERENCES process_areas(key) ON UPDATE CASCADE",
    # Geltungsbereich Abteilung (zusätzlich zu Gesellschaften; keine Zeile in beiden Tabellen heißt „ganze Gruppe“)
    """
    CREATE TABLE process_units (
      process_id bigint NOT NULL REFERENCES processes(id) ON DELETE CASCADE,
      unit_id    bigint NOT NULL REFERENCES org_units(id) ON DELETE CASCADE,
      PRIMARY KEY (process_id, unit_id)
    )
    """,
]

DOWNGRADE = [
    "DROP TABLE process_units",
    "ALTER TABLE process_groups DROP CONSTRAINT process_groups_category_fkey",
    "ALTER TABLE processes DROP CONSTRAINT processes_category_fkey",
    "UPDATE processes SET category = 'unterstuetzung' WHERE category NOT IN ('fuehrung', 'kern', 'unterstuetzung')",
    "UPDATE process_groups SET category = 'unterstuetzung' WHERE category NOT IN ('fuehrung', 'kern', 'unterstuetzung')",
    "ALTER TABLE processes ADD CONSTRAINT processes_category_check CHECK (category IN ('fuehrung', 'kern', 'unterstuetzung'))",
    "ALTER TABLE process_groups ADD CONSTRAINT process_groups_category_check "
    "CHECK (category IN ('fuehrung', 'kern', 'unterstuetzung'))",
    "DROP TABLE process_areas",
    "DROP TABLE org_company_leads",
    "ALTER TABLE org_people DROP COLUMN vacant",
    "DROP INDEX org_units_directory_name",
    "UPDATE org_units a SET name = a.name || ' (' || a.id || ')' WHERE EXISTS "
    "(SELECT 1 FROM org_units b WHERE b.name = a.name AND b.id < a.id)",
    "ALTER TABLE org_units ADD CONSTRAINT org_units_name_key UNIQUE (name)",
    "ALTER TABLE org_units DROP COLUMN position",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
