"""Anträge (C-266): eigene Kataloge als Datengrundlage der „Auswahl mit Zuständigen“

Revision ID: 0116
"""

from alembic import op

revision = "0116"
down_revision = "0115"
branch_labels = None
depends_on = None

UPGRADE = [
    # ein Katalog: Einträge mit Zuständigen, einmal gepflegt und in jedem Antragsformular wählbar
    """
    CREATE TABLE catalogs (
      id               serial PRIMARY KEY,
      name             text NOT NULL,
      description      text NOT NULL DEFAULT '',
      -- entscheidet über Einträge, an denen niemand steht
      default_owner_id bigint REFERENCES users(id) ON DELETE SET NULL,
      created_by       bigint REFERENCES users(id) ON DELETE SET NULL,
      created_at       timestamptz NOT NULL DEFAULT now(),
      updated_at       timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE catalog_entries (
      id          serial PRIMARY KEY,
      catalog_id  integer NOT NULL REFERENCES catalogs(id) ON DELETE CASCADE,
      position    integer NOT NULL DEFAULT 0,
      name        text NOT NULL,
      category    text NOT NULL DEFAULT '',
      description text NOT NULL DEFAULT '',
      owner_id    bigint REFERENCES users(id) ON DELETE SET NULL,
      -- false: bleibt im Katalog, steht aber nicht mehr zur Wahl
      active      boolean NOT NULL DEFAULT true
    )
    """,
    "CREATE INDEX catalog_entries_catalog ON catalog_entries (catalog_id, position)",
]

DOWNGRADE = [
    # Fragen mit einem Katalog bekommen dessen Einträge als eigene Liste (höchstens 200, wie dort üblich), mit dem
    # Konto am Eintrag oder dem des Katalogs; eine Frage, deren Katalog nichts hergibt, bekommt einen Platzhalter
    """
    UPDATE form_questions q SET
      options = coalesce((SELECT jsonb_agg(e.name ORDER BY e.position, e.id) FROM (
          SELECT DISTINCT ON (lower(e.name)) e.* FROM catalog_entries e
          WHERE e.catalog_id = (q.config ->> 'catalog_id')::integer AND e.active
          ORDER BY lower(e.name), e.position, e.id LIMIT 200) e), '["–"]'::jsonb),
      config = jsonb_build_object('source', 'liste', 'owners', coalesce((
          SELECT jsonb_object_agg(e.name, coalesce(e.owner_id, c.default_owner_id)) FROM (
            SELECT DISTINCT ON (lower(e.name)) e.* FROM catalog_entries e
            WHERE e.catalog_id = (q.config ->> 'catalog_id')::integer AND e.active
            ORDER BY lower(e.name), e.position, e.id LIMIT 200) e
          JOIN catalogs c ON c.id = e.catalog_id
          WHERE coalesce(e.owner_id, c.default_owner_id) IS NOT NULL), '{}'::jsonb))
    WHERE q.kind = 'eintraege' AND q.config ->> 'source' = 'katalog'
    """,
    "DROP TABLE catalog_entries",
    "DROP TABLE catalogs",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
