"""Index für Verweise auf Dokumente: Entfernen einer Freigabe dauert sonst Minuten (B-18)

Revision ID: 0055
"""

from alembic import op

revision = "0055"
down_revision = "0054"
branch_labels = None
depends_on = None

UPGRADE = [
    # Wird ein Dokument gelöscht, sucht die Datenbank in jeder Tabelle, die auf Dokumente verweist, nach dessen
    # Zeilen. Ohne Index liest sie dafür je Dokument die ganze Tabelle: bei einer Freigabe mit 50.000 Dokumenten und
    # ebenso vielen Aufträgen 50.000-mal. jobs_running_idx hilft dabei nicht, er gilt nur für laufende Aufträge.
    "CREATE INDEX jobs_document_id_idx ON jobs (document_id)",
    "CREATE INDEX org_links_document_id_idx ON org_links (document_id)",
    "CREATE INDEX process_documents_document_id_idx ON process_documents (document_id)",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP INDEX process_documents_document_id_idx")
    op.execute("DROP INDEX org_links_document_id_idx")
    op.execute("DROP INDEX jobs_document_id_idx")
