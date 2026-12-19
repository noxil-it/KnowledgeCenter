"""Nachrichten: zu einem Zeitpunkt veröffentlichen (C-227)

Revision ID: 0105
"""

from alembic import op

revision = "0105"
down_revision = "0104"
branch_labels = None
depends_on = None

UPGRADE = [
    # gesetzt: Die Nachricht ist geplant und erscheint zu diesem Zeitpunkt; leer: Sie ist veröffentlicht
    "ALTER TABLE news ADD COLUMN publish_at timestamptz",
    # beim Erscheinen die Zielgruppe benachrichtigen (das Kästchen des Formulars, für später gemerkt)
    "ALTER TABLE news ADD COLUMN notify_on_publish boolean NOT NULL DEFAULT false",
    "CREATE INDEX news_publish_at ON news (publish_at) WHERE publish_at IS NOT NULL",
]
DOWNGRADE = [
    "DELETE FROM news WHERE publish_at IS NOT NULL",  # was nie erschienen ist, wäre sonst mit einem Mal sichtbar
    "ALTER TABLE news DROP COLUMN notify_on_publish",
    "ALTER TABLE news DROP COLUMN publish_at",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
