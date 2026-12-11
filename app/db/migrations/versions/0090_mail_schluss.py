"""E-Mail-Vorlagen: Der Schluss gilt für alle E-Mails und steht nicht mehr in der Vorlage (C-174)

Revision ID: 0090
"""

import re

import sqlalchemy as sa
from alembic import op

revision = "0090"
down_revision = "0089"
branch_labels = None
depends_on = None

FOOTER = "Diese Nachricht kommt vom NOXIL KnowledgeCenter."


def _without_footer(body: str) -> str:
    """Absätze (getrennt durch Leerzeilen), die nur aus dem bisherigen Schluss bestehen, entfallen."""
    paragraphs = [p for p in re.split(r"\n[ \t]*\n", body) if p.strip()]
    return "\n\n".join(p for p in paragraphs if p.strip() != FOOTER)


def upgrade() -> None:
    # Bisher stand der feste Schluss als letzter Absatz im Text jeder Vorlage; jetzt hängt ihn der Versand an
    # (Einstellung mail_footer). Ohne diesen Schritt stünde er doppelt in den E-Mails.
    conn = op.get_bind()
    for key, body in conn.execute(sa.text("SELECT key, body FROM mail_templates")).all():
        changed = _without_footer(body)
        if changed != body:
            conn.execute(sa.text("UPDATE mail_templates SET body = :b WHERE key = :k"), {"b": changed, "k": key})


def downgrade() -> None:
    op.execute(sa.text("UPDATE mail_templates SET body = body || :f").bindparams(f="\n\n" + FOOTER))
