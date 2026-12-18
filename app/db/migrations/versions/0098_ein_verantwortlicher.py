"""Überprüfungen: eine verantwortliche Person je Dokument

Bisher gab es zwei: documents.responsible_id (gibt Entwürfe frei) und reviews.responsible_id (Termin, Prüfende,
Abschluss). Jetzt gilt documents.responsible_id für beides. Wo beide gesetzt und verschieden waren, bleibt die des
Dokuments; wer bisher für die Überprüfung verantwortlich war, bekommt dazu einmal eine Mitteilung (außer
Mitteilungen sind abgeschaltet).

Revision ID: 0098
"""

from alembic import op

revision = "0098"
down_revision = "0097"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "INSERT INTO notifications (user_id, kind, title, body, link) "
        "SELECT r.responsible_id, 'review_assigned', 'Verantwortlich für „' || d.filename || '“ ist jetzt ' || o.display_name, "
        "'Für ein Dokument und seine Überprüfung gibt es nur noch eine verantwortliche Person. Die Überprüfung lag "
        "bisher bei Ihnen.', '/ueberpruefungen' "
        "FROM reviews r JOIN documents d ON d.id = r.document_id JOIN users o ON o.id = d.responsible_id "
        "JOIN users u ON u.id = r.responsible_id AND u.active "
        "WHERE r.responsible_id <> d.responsible_id "
        "AND NOT EXISTS (SELECT 1 FROM settings s WHERE s.key = 'notify_mode' AND s.value = 'aus')")
    op.execute("UPDATE documents d SET responsible_id = r.responsible_id FROM reviews r "
               "WHERE r.document_id = d.id AND d.responsible_id IS NULL AND r.responsible_id IS NOT NULL")
    op.execute("ALTER TABLE reviews DROP COLUMN responsible_id")


def downgrade() -> None:
    op.execute("ALTER TABLE reviews ADD COLUMN responsible_id bigint REFERENCES users(id) ON DELETE SET NULL")
    op.execute("UPDATE reviews r SET responsible_id = d.responsible_id FROM documents d WHERE d.id = r.document_id")
