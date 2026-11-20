"""Freigaben über SMB: Rechte je Datei wie auf dem Server (B-17)

Revision ID: 0041
"""

from alembic import op

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None

UPGRADE = [
    # quelle: wer die Freigabe sehen darf, findet alles darin. datei: zusätzlich braucht es je Datei ein Leserecht
    # auf dem Server (document_access: s:<SID> darf lesen, x:<SID> darf nicht).
    "ALTER TABLE sources ADD COLUMN acl text NOT NULL DEFAULT 'quelle' CHECK (acl IN ('quelle', 'datei'))",
    # Freigaben über SMB gelten ab jetzt je Datei; bis zum nächsten Abgleich zeigt die Suche aus ihnen nichts
    "UPDATE sources SET acl = 'datei' WHERE kind = 'share' AND access = 'smb'",
    "INSERT INTO jobs (kind, source_id, priority) SELECT 'scan', id, 5 FROM sources WHERE kind = 'share' "
    "AND access = 'smb' AND enabled",
    # Kennungen (SID), unter denen ein Konto auf einem Windows-Server gilt: es selbst, seine Gruppen, feste Gruppen
    "ALTER TABLE users ADD COLUMN sids text[] NOT NULL DEFAULT '{}'",
    # Fingerabdruck der zuletzt gelesenen Rechte; ändert er sich nicht, bleibt document_access, wie es ist
    "ALTER TABLE documents ADD COLUMN acl_key text",
]

DOWNGRADE = [
    "DELETE FROM document_access WHERE principal LIKE 's:%' OR principal LIKE 'x:%'",
    "ALTER TABLE documents DROP COLUMN acl_key",
    "ALTER TABLE users DROP COLUMN sids",
    "ALTER TABLE sources DROP COLUMN acl",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
