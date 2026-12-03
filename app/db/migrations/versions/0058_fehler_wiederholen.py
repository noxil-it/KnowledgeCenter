"""Dokumente mit Fehler von selbst erneut lesen (C-85)

Revision ID: 0058
"""

from alembic import op

revision = "0058"
down_revision = "0057"
branch_labels = None
depends_on = None

UPGRADE = [
    # retries: so oft hat der Indexer das Dokument seit dem letzten Erfolg von selbst erneut versucht.
    # retry_at: Zeitpunkt des nächsten Versuchs; leer heißt, es ist keiner (mehr) vorgesehen.
    "ALTER TABLE documents ADD COLUMN retries smallint NOT NULL DEFAULT 0",
    "ALTER TABLE documents ADD COLUMN retry_at timestamptz",
    "CREATE INDEX documents_retry_at_idx ON documents (retry_at) WHERE retry_at IS NOT NULL",
    # Was beim Update schon mit Fehler dasteht, bekommt gleich einen ersten Versuch; ausgenommen sind Dateien, an
    # denen ein Leseprozess abgestürzt ist oder hing.
    "UPDATE documents SET retry_at = now() WHERE status = 'error' "
    "AND error NOT LIKE 'Verarbeitung nicht abgeschlossen%'",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP INDEX documents_retry_at_idx")
    op.execute("ALTER TABLE documents DROP COLUMN retry_at")
    op.execute("ALTER TABLE documents DROP COLUMN retries")
