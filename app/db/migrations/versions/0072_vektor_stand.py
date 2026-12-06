"""Bedeutungssuche: Stand des Vektors je Abschnitt, damit der Ordnerpfad nachgerechnet werden kann (C-114)

Revision ID: 0072
"""

from alembic import op

revision = "0072"
down_revision = "0071"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 0 = Vektor mit einem älteren Eingabetext oder für einen anderen Ort gerechnet. Die vorhandenen Vektoren gelten
    # weiter, der Indexer ersetzt sie im Hintergrund (shared/passage.py). Die Spalte kommt ohne Umschreiben der
    # Tabelle dazu; der Index hält die Nachfrage nach veralteten Vektoren klein, sobald keine mehr da sind.
    op.execute("ALTER TABLE chunks ADD COLUMN embed_v smallint NOT NULL DEFAULT 0")
    op.execute("CREATE INDEX chunks_embed_stale_idx ON chunks (id) WHERE embedding IS NOT NULL AND embed_v < 1")


def downgrade() -> None:
    op.execute("DROP INDEX chunks_embed_stale_idx")
    op.execute("ALTER TABLE chunks DROP COLUMN embed_v")
