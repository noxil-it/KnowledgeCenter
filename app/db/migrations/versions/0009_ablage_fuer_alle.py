"""Die Ablage ist für alle Angemeldeten sichtbar (Reiter Dokumente)

Revision ID: 0009
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE sources SET min_role = 'leser', allowed_groups = '{}', enabled = true WHERE kind = 'upload'")


def downgrade() -> None:
    pass  # die frühere Einstellung ist nicht bekannt; sichtbar für alle bleibt richtig
