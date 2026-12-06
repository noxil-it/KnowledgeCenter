"""Ablage: Entwürfe neuer Fassungen, Verantwortlicher am Dokument, Übernahme aus Freigaben (C-124)

Revision ID: 0077
"""

from alembic import op

revision = "0077"
down_revision = "0076"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Eine neue Fassung kann als Entwurf warten: Veröffentlicht (gesucht, geöffnet) bleibt die bisherige, bis der
    # Verantwortliche den Entwurf freigibt. Je Dokument höchstens ein Entwurf.
    op.execute("ALTER TABLE document_versions ADD COLUMN state text NOT NULL DEFAULT 'freigegeben' "
               "CHECK (state IN ('freigegeben', 'entwurf'))")
    op.execute("ALTER TABLE document_versions ADD COLUMN released_by bigint REFERENCES users(id) ON DELETE SET NULL")
    op.execute("ALTER TABLE document_versions ADD COLUMN released_at timestamptz")
    op.execute("CREATE UNIQUE INDEX document_versions_draft_idx ON document_versions (document_id) WHERE state = 'entwurf'")
    op.execute("ALTER TABLE documents ADD COLUMN responsible_id bigint REFERENCES users(id) ON DELETE SET NULL")
    # Regeln einer Freigabe können Dateien auch in die Ablage übernehmen: Zielordner und Verantwortlicher statt Stufe.
    op.execute("ALTER TABLE source_rules ADD COLUMN action text NOT NULL DEFAULT 'stufe' CHECK (action IN ('stufe', 'ablage'))")
    op.execute("ALTER TABLE source_rules ADD COLUMN target_folder_id bigint REFERENCES folders(id) ON DELETE CASCADE")
    op.execute("ALTER TABLE source_rules ADD COLUMN responsible_id bigint REFERENCES users(id) ON DELETE SET NULL")
    op.execute("ALTER TABLE source_rules ALTER COLUMN depth DROP NOT NULL")
    op.execute("ALTER TABLE source_rules ADD CONSTRAINT source_rules_target_check CHECK "
               "((action = 'stufe' AND depth IS NOT NULL) OR (action = 'ablage' AND target_folder_id IS NOT NULL))")
    op.execute("ALTER TABLE source_rules DROP CONSTRAINT source_rules_source_id_kind_folder_pattern_key")
    op.execute("ALTER TABLE source_rules ADD CONSTRAINT source_rules_unique UNIQUE (source_id, action, kind, folder, pattern)")
    # Woher ein Dokument der Ablage stammt und welchen Stand der Datei die Ablage zuletzt übernommen hat. Fällt die
    # Datei auf der Freigabe weg, bleibt das Dokument; fällt die Regel weg, endet nur die Verbindung.
    op.execute(
        """
        CREATE TABLE document_origins (
          document_id bigint PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
          origin_id   bigint UNIQUE REFERENCES documents(id) ON DELETE SET NULL,
          rule_id     bigint NOT NULL REFERENCES source_rules(id) ON DELETE CASCADE,
          size_bytes  bigint NOT NULL,
          mtime       timestamptz NOT NULL,
          sha256      text NOT NULL,
          synced_at   timestamptz NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS document_origins")
    op.execute("DELETE FROM source_rules WHERE action = 'ablage'")
    op.execute("ALTER TABLE source_rules DROP CONSTRAINT IF EXISTS source_rules_unique")
    op.execute("ALTER TABLE source_rules DROP CONSTRAINT IF EXISTS source_rules_target_check")
    op.execute("ALTER TABLE source_rules ALTER COLUMN depth SET NOT NULL")
    op.execute("ALTER TABLE source_rules ADD CONSTRAINT source_rules_source_id_kind_folder_pattern_key "
               "UNIQUE (source_id, kind, folder, pattern)")
    for column in ("responsible_id", "target_folder_id", "action"):
        op.execute(f"ALTER TABLE source_rules DROP COLUMN IF EXISTS {column}")
    op.execute("ALTER TABLE documents DROP COLUMN IF EXISTS responsible_id")
    op.execute("DELETE FROM document_versions WHERE state = 'entwurf'")
    op.execute("DROP INDEX IF EXISTS document_versions_draft_idx")
    for column in ("released_at", "released_by", "state"):
        op.execute(f"ALTER TABLE document_versions DROP COLUMN IF EXISTS {column}")
