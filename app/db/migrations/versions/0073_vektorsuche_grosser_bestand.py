"""Bedeutungssuche für große Bestände: Index auf halbgenauen Vektoren, Kurz-Vektoren je Abschnitt (C-117)

Revision ID: 0073
"""

from alembic import op

revision = "0073"
down_revision = "0072"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Den Index aus dem Grundschema nahm die Suche in der Vorgabe nicht, und mit SEARCH_VECTOR_EXACT=false wählte
    # ihn der Planer für die Abfrage mit Rechtefilter ebenfalls nicht (gemessen). Er kostete Platz und Zeit bei
    # jedem neuen Vektor. Er fällt zuerst weg, damit ihn der nächste Schritt nicht neu aufbaut.
    op.execute("DROP INDEX IF EXISTS chunks_embedding_hnsw")
    # Kurz-Vektor: 1 Bit je Wert des Vektors (128 Byte statt 4 KB). Die Datenbank hält ihn selbst aktuell. Die Spalte
    # schreibt die Tabelle einmal neu; so lange warten Suche und Indexer.
    op.execute(
        "ALTER TABLE chunks ADD COLUMN embedding_bits bit(1024) "
        "GENERATED ALWAYS AS (binary_quantize(embedding)::bit(1024)) STORED"
    )
    # Vorauswahl über alle sichtbaren Abschnitte, ohne die Tabelle zu lesen: je Dokument die Kurz-Vektoren.
    op.execute(
        "CREATE INDEX chunks_embedding_bits_idx ON chunks (document_id) INCLUDE (id, embedding_bits) "
        "WHERE embedding_bits IS NOT NULL"
    )
    # Vorauswahl über den ganzen Bestand. Halbe Genauigkeit braucht ein Drittel des Platzes (rund 2,5 statt 7,4 GB je
    # Million Abschnitte); die dichtere Verknüpfung (m, ef_construction) findet die nächsten Abschnitte sicherer.
    # Die Abstände rechnet die Suche mit den vollen Vektoren nach (app/search/hybrid.py).
    op.execute(
        "CREATE INDEX IF NOT EXISTS chunks_embedding_half_hnsw ON chunks "
        "USING hnsw ((embedding::halfvec(1024)) halfvec_cosine_ops) WITH (m = 32, ef_construction = 200)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS chunks_embedding_half_hnsw")
    op.execute("DROP INDEX IF EXISTS chunks_embedding_bits_idx")
    op.execute("ALTER TABLE chunks DROP COLUMN embedding_bits")
    op.execute("CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops)")
