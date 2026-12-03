"""Mitteilungen zu Störungen führen zur Ansicht der Störung statt zur Übersicht, die ein eigenes Recht verlangt

Die Mitteilung nennt die Störung nur im Titel („Art: System – Titel“). Wo sich daraus die Störung nicht mehr
ergibt (gelöscht, umbenannt), entfällt der Link und damit der Knopf „Öffnen“.

Revision ID: 0061
"""

from alembic import op

revision = "0061"
down_revision = "0060"
branch_labels = None
depends_on = None


UPGRADE = """
        UPDATE notifications n SET link = (
            SELECT '/it-infrastruktur/stoerung/' || max(i.id) || '/ansehen'
            FROM it_incidents i JOIN it_systems s ON s.id = i.system_id
            WHERE n.title IN (
                left('Behoben: ' || s.name || ' – ' || i.title, 300),
                left(CASE i.kind WHEN 'ausfall' THEN 'Ausfall' WHEN 'beeintraechtigung' THEN 'Beeinträchtigung'
                     ELSE 'Wartung' END || ': ' || s.name || ' – ' || i.title, 300)))
        WHERE n.kind = 'it_incident' AND n.link = '/it-infrastruktur'"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute("UPDATE notifications SET link = '/it-infrastruktur' WHERE kind = 'it_incident'")
