"""Rechte aus Microsoft 365 neu lesen: Gäste ohne org, OneDrive-Links nicht mehr für alle

Ab 0.10.2 bekommen Gäste keine Freigaben für die ganze Organisation mehr, und ein Link „für alle in der
Organisation“ macht eine OneDrive-Datei nicht mehr für alle auffindbar. Was schon im Index steht, wurde nach den
alten Regeln übernommen: Beim nächsten Abgleich werden deshalb alle Rechte neu gelesen, und die Kennungen der
Benutzer werden aufgefrischt. Bis dahin schließt die Anwendung OneDrive-Dateien vorsichtshalber ab: Die
Organisations-Kennung wird dort entfernt; der Besitzer und ausdrückliche Freigaben bleiben.

Revision ID: 0008
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE m365_drives SET full_sync_at = NULL")
    op.execute("UPDATE users SET m365_principals_at = NULL WHERE m365_oid IS NOT NULL")
    op.execute("DELETE FROM document_access a USING documents d, sources s WHERE a.document_id = d.id "
               "AND d.source_id = s.id AND s.kind = 'm365' AND s.root = 'onedrive' AND a.principal = 'org'")


def downgrade() -> None:
    pass  # nichts zurückzunehmen; der nächste Abgleich liest die Rechte ohnehin neu
