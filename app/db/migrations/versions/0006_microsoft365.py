"""Dateien aus Microsoft 365 (SharePoint, Teams, OneDrive) mit Rechten je Dokument

Revision ID: 0006
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

UPGRADE = [
    "ALTER TABLE sources DROP CONSTRAINT sources_kind_check",
    "ALTER TABLE sources ADD CONSTRAINT sources_kind_check CHECK (kind IN ('upload', 'share', 'm365'))",
    # Zwei feste Quellen; eingeschaltet werden sie unter Anbindungen › Microsoft 365
    "INSERT INTO sources (kind, name, root, min_role, enabled) VALUES "
    "('m365', 'SharePoint und Teams', 'sharepoint', 'leser', false), ('m365', 'OneDrive', 'onedrive', 'leser', false)",
    # Dokumente aus Microsoft 365: path ist "<Laufwerk>/<Element>", location der Ort zum Anzeigen, web_url der Link
    # zum Öffnen in Microsoft 365 (dort gelten die Rechte von Microsoft noch einmal)
    "ALTER TABLE documents ADD COLUMN location text",
    "ALTER TABLE documents ADD COLUMN web_url text",
    # Wer ein Dokument sehen darf, übernommen aus Microsoft 365. Kennungen: u:<Benutzer>, g:<Gruppe>, org (alle im
    # Mandanten). Ohne Zeile sieht es niemand. Gilt nur für Quellen der Art m365.
    """
    CREATE TABLE document_access (
      document_id bigint NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
      principal   text NOT NULL,
      PRIMARY KEY (document_id, principal)
    )
    """,
    "CREATE INDEX document_access_principal ON document_access (principal)",
    # Rechte, die sich nicht auflösen ließen (z. B. eigene SharePoint-Gruppen); nur zum Zählen in der Übersicht
    "ALTER TABLE documents ADD COLUMN access_unresolved int NOT NULL DEFAULT 0",
    # Benutzer aus Microsoft 365: Objekt-ID und alle Kennungen, mit denen er Dokumente sieht (er selbst, seine
    # Gruppen auch über mehrere Stufen, org)
    "ALTER TABLE users ADD COLUMN m365_oid text",
    "ALTER TABLE users ADD COLUMN m365_principals text[] NOT NULL DEFAULT '{}'",
    "ALTER TABLE users ADD COLUMN m365_principals_at timestamptz",
    # Laufwerke (Dokumentbibliotheken, OneDrive) mit dem Stand des Abgleichs
    """
    CREATE TABLE m365_drives (
      drive_id      text PRIMARY KEY,
      source_id     bigint NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
      site_id       text,
      name          text NOT NULL,
      location      text NOT NULL,
      web_url       text,
      delta_link    text,
      full_sync_at  timestamptz,
      last_sync_at  timestamptz,
      last_error    text,
      seen_at       timestamptz NOT NULL DEFAULT now()
    )
    """,
]

DOWNGRADE = [
    "DROP TABLE m365_drives",
    "ALTER TABLE users DROP COLUMN m365_principals_at",
    "ALTER TABLE users DROP COLUMN m365_principals",
    "ALTER TABLE users DROP COLUMN m365_oid",
    "ALTER TABLE documents DROP COLUMN access_unresolved",
    "DROP TABLE document_access",
    "ALTER TABLE documents DROP COLUMN web_url",
    "ALTER TABLE documents DROP COLUMN location",
    "DELETE FROM sources WHERE kind = 'm365'",
    "ALTER TABLE sources DROP CONSTRAINT sources_kind_check",
    "ALTER TABLE sources ADD CONSTRAINT sources_kind_check CHECK (kind IN ('upload', 'share'))",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
