"""Indexer: Abschnitte ohne Vektor stufenweise finden – erst die ersten 200 jedes Dokuments (C-118)

Revision ID: 0074
"""

from alembic import op

revision = "0074"
down_revision = "0073"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Der Indexer fragt laufend nach den nächsten Abschnitten ohne Vektor, jetzt in der Reihenfolge "Stufe, dann
    # Lesereihenfolge" (indexer/service.py, VECTOR_TIER). Der Index liefert sie in genau dieser Reihenfolge.
    op.execute("DROP INDEX IF EXISTS chunks_no_embedding_idx")
    op.execute("CREATE INDEX chunks_no_embedding_idx ON chunks ((ord / 200), id) WHERE embedding IS NULL")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS chunks_no_embedding_idx")
    op.execute("CREATE INDEX chunks_no_embedding_idx ON chunks (id) WHERE embedding IS NULL")
