"""Unternehmensgruppe und anpassbare Prozesslandkarte: Gesellschaften mit Beteiligungsquote, fachliche
Zuständigkeiten (Matrix), Managementsysteme und Prozessgruppen als Tabellen, Geltungsbereich und Varianten je
Gesellschaft

Revision ID: 0013
"""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

UPGRADE = [
    # Managementsysteme: key bleibt fest (steht in processes.systems), Name und Farbe sind änderbar
    """
    CREATE TABLE process_systems (
      id       bigserial PRIMARY KEY,
      key      text NOT NULL UNIQUE,
      name     text NOT NULL UNIQUE,
      color    text NOT NULL,
      position int NOT NULL DEFAULT 0
    )
    """,
    "INSERT INTO process_systems (key, name, color, position) VALUES "
    "('qualitaet', 'Qualität', '#60a5fa', 1), ('arbeitssicherheit', 'Arbeitssicherheit', '#facc15', 2), "
    "('umwelt', 'Umwelt', '#4ade80', 3), ('energie', 'Energie', '#fb923c', 4), "
    "('informationssicherheit', 'Informationssicherheit', '#a78bfa', 5)",
    # Prozessgruppen unter Führung, Kern und Unterstützung (auch verschachtelt)
    """
    CREATE TABLE process_groups (
      id        bigserial PRIMARY KEY,
      category  text NOT NULL CHECK (category IN ('fuehrung', 'kern', 'unterstuetzung')),
      parent_id bigint REFERENCES process_groups(id) ON DELETE SET NULL,
      name      text NOT NULL,
      position  int NOT NULL DEFAULT 0
    )
    """,
    "ALTER TABLE processes ADD COLUMN group_id bigint REFERENCES process_groups(id) ON DELETE SET NULL",
    # Variante eines Prozesses für eine Gesellschaft (wird der Ausgangsprozess gelöscht, bleibt sie eigenständig)
    "ALTER TABLE processes ADD COLUMN variant_of bigint REFERENCES processes(id) ON DELETE SET NULL",
    # Gesellschaften der Unternehmensgruppe; share: Beteiligungsquote der Muttergesellschaft (optional)
    """
    CREATE TABLE org_companies (
      id           bigserial PRIMARY KEY,
      name         text NOT NULL UNIQUE,
      source       text NOT NULL CHECK (source IN ('verzeichnis', 'hand')),
      parent_id    bigint REFERENCES org_companies(id) ON DELETE SET NULL,
      share        numeric(5, 2) CHECK (share > 0 AND share <= 100),
      location     text NOT NULL DEFAULT '',
      description  text NOT NULL DEFAULT '',
      position     int NOT NULL DEFAULT 0
    )
    """,
    "ALTER TABLE org_units ADD COLUMN company_id bigint REFERENCES org_companies(id) ON DELETE SET NULL",
    "ALTER TABLE org_units ADD COLUMN company_fixed boolean NOT NULL DEFAULT false",
    "ALTER TABLE org_people ADD COLUMN company text NOT NULL DEFAULT ''",
    # Fachliche Zuständigkeit (Matrix) einer Abteilung für eine andere Abteilung oder eine Gesellschaft (optional)
    """
    CREATE TABLE org_matrix (
      id                bigserial PRIMARY KEY,
      unit_id           bigint NOT NULL REFERENCES org_units(id) ON DELETE CASCADE,
      target_unit_id    bigint REFERENCES org_units(id) ON DELETE CASCADE,
      target_company_id bigint REFERENCES org_companies(id) ON DELETE CASCADE,
      label             text NOT NULL DEFAULT '',
      CHECK (num_nonnulls(target_unit_id, target_company_id) = 1)
    )
    """,
    # Geltungsbereich: keine Zeile heißt „ganze Gruppe“
    """
    CREATE TABLE process_companies (
      process_id bigint NOT NULL REFERENCES processes(id) ON DELETE CASCADE,
      company_id bigint NOT NULL REFERENCES org_companies(id) ON DELETE CASCADE,
      PRIMARY KEY (process_id, company_id)
    )
    """,
]

DOWNGRADE = [
    "DROP TABLE process_companies",
    "DROP TABLE org_matrix",
    "ALTER TABLE org_people DROP COLUMN company",
    "ALTER TABLE org_units DROP COLUMN company_fixed",
    "ALTER TABLE org_units DROP COLUMN company_id",
    "DROP TABLE org_companies",
    "ALTER TABLE processes DROP COLUMN variant_of",
    "ALTER TABLE processes DROP COLUMN group_id",
    "DROP TABLE process_groups",
    "DROP TABLE process_systems",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
