"""Indexer: mehrere Leseprozesse (C-73)

Revision ID: 0053
"""

from alembic import op

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None

UPGRADE = [
    # welcher Leseprozess den Auftrag ausführt: Endet einer, werden nur seine Aufträge wieder aufgenommen
    "ALTER TABLE jobs ADD COLUMN worker integer",
    # nie zwei Aufträge gleichzeitig am selben Dokument
    "CREATE INDEX jobs_running_idx ON jobs (document_id) WHERE status = 'running'",
    # gerade hochgeladene Dokumente bekommen ihre Vektoren zuerst
    "CREATE INDEX jobs_done_uploads_idx ON jobs (finished_at) WHERE status = 'done' AND priority >= 10",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP INDEX jobs_done_uploads_idx")
    op.execute("DROP INDEX jobs_running_idx")
    op.execute("ALTER TABLE jobs DROP COLUMN worker")
