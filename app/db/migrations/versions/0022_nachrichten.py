"""Nachrichten: wichtig, gesehen, Vorlagen, Bilder, Benachrichtigung

Revision ID: 0022
"""

from alembic import op
from sqlalchemy import text

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

# Vorgaben; sie lassen sich in der Anwendung ändern, löschen und ergänzen
TEMPLATES = (
    ("Neueintritt: [Name]", False,
     "Wir begrüßen **[Name]** im Team.\n\n- **Position:** [Position]\n- **Abteilung:** [Abteilung]\n"
     "- **Standort:** [Standort]\n- **Start:** [Datum]\n\n# Kurz vorgestellt\n[Zwei, drei Sätze zur Person]\n\n"
     "# Erreichbar\nDurchwahl `[Durchwahl]`"),
    ("Wartung: [System] am [Datum]", False,
     "Am **[Datum]** von [Uhrzeit] bis [Uhrzeit] ist **[System]** nicht erreichbar.\n\n# Was Sie tun können\n"
     "- Offene Vorgänge vorher speichern\n- Bei Fragen: IT-Support, Durchwahl `[Durchwahl]`"),
    ("Veranstaltung: [Titel]", False,
     "- **Wann:** [Datum], [Uhrzeit]\n- **Wo:** [Ort]\n- **Anmeldung bis:** [Datum]\n\n[Worum es geht]"),
    ("Neue Richtlinie: [Titel]", True,
     "Ab **[Datum]** gilt die Richtlinie „[Titel]“.\n\n# Was sich ändert\n- [Punkt]\n- [Punkt]\n\n"
     "Bitte lesen und bestätigen."),
)


def upgrade() -> None:
    for column in ("important boolean NOT NULL DEFAULT false", "is_template boolean NOT NULL DEFAULT false",
                   "notified_at timestamptz"):
        op.execute(f"ALTER TABLE news ADD COLUMN {column}")
    op.execute("""
        CREATE TABLE news_seen (
            news_id integer NOT NULL REFERENCES news(id) ON DELETE CASCADE,
            user_id integer NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            seen_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (news_id, user_id)
        )""")
    op.execute("""
        CREATE TABLE news_images (
            id serial PRIMARY KEY,
            news_id integer NOT NULL REFERENCES news(id) ON DELETE CASCADE,
            media_type text NOT NULL,
            data bytea NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )""")
    op.execute("CREATE INDEX news_images_news_idx ON news_images (news_id, id)")
    # was schon da ist, gilt als gesehen: Sonst wäre nach dem Update alles „neu“
    op.execute("INSERT INTO news_seen (news_id, user_id) SELECT n.id, u.id FROM news n, users u")
    for title, confirm, body in TEMPLATES:
        op.get_bind().execute(text("INSERT INTO news (title, body, must_confirm, is_template) VALUES (:t, :b, :c, true)"),
                              {"t": title, "b": body, "c": confirm})


def downgrade() -> None:
    op.execute("DELETE FROM news WHERE is_template")
    op.execute("DROP TABLE news_images")
    op.execute("DROP TABLE news_seen")
    for column in ("important", "is_template", "notified_at"):
        op.execute(f"ALTER TABLE news DROP COLUMN {column}")
