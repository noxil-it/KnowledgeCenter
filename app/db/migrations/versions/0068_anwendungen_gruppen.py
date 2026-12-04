"""Anwendungen der Startseite: Gruppen mit mehreren Verlinkungen (C-107)

Revision ID: 0068
"""

from alembic import op

revision = "0068"
down_revision = "0067"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Eine Gruppe ist ein Eintrag ohne Adresse; ihre Verlinkungen zeigen mit group_id auf sie. Verschwindet die
    # Gruppe, bleiben die Verlinkungen als einzelne Kacheln stehen.
    op.execute("ALTER TABLE app_tiles ADD COLUMN is_group boolean NOT NULL DEFAULT false")
    op.execute("ALTER TABLE app_tiles ADD COLUMN group_id integer REFERENCES app_tiles(id) ON DELETE SET NULL")
    op.execute("ALTER TABLE app_tiles ADD CONSTRAINT app_tiles_group_flat CHECK (NOT (is_group AND group_id IS NOT NULL))")


def downgrade() -> None:
    # Die Gruppen verschwinden, ihre Verlinkungen bleiben als einzelne Kacheln.
    op.execute("DELETE FROM app_tiles WHERE is_group")
    op.execute("ALTER TABLE app_tiles DROP COLUMN group_id")
    op.execute("ALTER TABLE app_tiles DROP COLUMN is_group")
