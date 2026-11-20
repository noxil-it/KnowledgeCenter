"""Indexer: Abschnitte ohne Vektor schnell finden (C-68)

Revision ID: 0051
"""

from alembic import op

revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Der Indexer rechnet Vektoren in einem eigenen Faden und fragt dafür laufend nach Abschnitten ohne Vektor.
    # Ohne diesen Index liest jede Nachfrage alle Abschnitte.
    op.execute("CREATE INDEX chunks_no_embedding_idx ON chunks (id) WHERE embedding IS NULL")


def downgrade() -> None:
    op.execute("DROP INDEX chunks_no_embedding_idx")
