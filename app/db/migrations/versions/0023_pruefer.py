"""Überprüfungen: Prüfer je Dokument, mit Vermerk ihrer Prüfung

Revision ID: 0023
"""

from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # checked_at und note gelten für den laufenden Turnus; „Als überprüft eintragen“ setzt sie zurück
    op.execute("""
        CREATE TABLE review_reviewers (
            document_id bigint NOT NULL REFERENCES reviews(document_id) ON DELETE CASCADE,
            user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            checked_at timestamptz,
            note text NOT NULL DEFAULT '',
            PRIMARY KEY (document_id, user_id)
        )""")


def downgrade() -> None:
    op.execute("DROP TABLE review_reviewers")
