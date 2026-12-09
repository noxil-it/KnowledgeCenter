"""Dateneigentümer: eine Reihenfolge je Ort über alle Eigentümer (C-155)

Revision ID: 0087
"""

from alembic import op

revision = "0087"
down_revision = "0086"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Bisher zählte position je Quelle für sich: erst die Besitzer aus Microsoft 365, dann die von Hand. Jetzt ist
    # position der Rang am Ort (0: erster Dateneigentümer), von Hand belegbar. Die bisherige Reihenfolge bleibt.
    op.execute("""
        UPDATE data_owners o SET position = n.pos
        FROM (SELECT id, row_number() OVER (PARTITION BY location_id
                                           ORDER BY source = 'hand', position, lower(name), id) - 1 AS pos
              FROM data_owners) n
        WHERE n.id = o.id AND o.position <> n.pos""")


def downgrade() -> None:
    pass  # die Reihenfolge bleibt lesbar: Die ältere Fassung sortiert zuerst nach Quelle
