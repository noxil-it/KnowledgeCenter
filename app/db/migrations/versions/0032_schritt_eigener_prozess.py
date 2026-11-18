"""Prozesse: ein Schritt kann auf einen eigenen Prozess verweisen (Teilprozess mit eigenem Ablauf)

Revision ID: 0032
"""

from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Wird der Einzelprozess gelöscht, bleibt der Schritt mit seinen eigenen Angaben stehen.
    op.execute("ALTER TABLE process_steps ADD COLUMN detail_id bigint REFERENCES processes(id) ON DELETE SET NULL")
    op.execute("CREATE INDEX process_steps_detail_idx ON process_steps (detail_id) WHERE detail_id IS NOT NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE process_steps DROP COLUMN detail_id")
