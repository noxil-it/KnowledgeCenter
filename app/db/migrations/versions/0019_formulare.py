"""Formulare: Fragen, Empfänger, Antworten

Revision ID: 0019
"""

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE forms (
            id serial PRIMARY KEY,
            title text NOT NULL,
            description text NOT NULL DEFAULT '',
            status text NOT NULL DEFAULT 'entwurf' CHECK (status IN ('entwurf', 'laeuft', 'beendet')),
            is_template boolean NOT NULL DEFAULT false,
            anonymous boolean NOT NULL DEFAULT false,
            deadline date,
            remind_days integer NOT NULL DEFAULT 0,
            reminded boolean NOT NULL DEFAULT false,
            as_news boolean NOT NULL DEFAULT false,
            owner_id integer REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            sent_at timestamptz
        )""")
    op.execute("""
        CREATE TABLE form_questions (
            id serial PRIMARY KEY,
            form_id integer NOT NULL REFERENCES forms(id) ON DELETE CASCADE,
            position integer NOT NULL,
            kind text NOT NULL CHECK (kind IN ('auswahl', 'mehrfach', 'text', 'bewertung', 'janein', 'datum', 'abschnitt')),
            label text NOT NULL,
            required boolean NOT NULL DEFAULT false,
            other boolean NOT NULL DEFAULT false,
            options jsonb NOT NULL DEFAULT '[]'
        )""")
    op.execute("CREATE INDEX form_questions_form_idx ON form_questions (form_id, position)")
    op.execute("""
        CREATE TABLE form_recipients (
            form_id integer NOT NULL REFERENCES forms(id) ON DELETE CASCADE,
            kind text NOT NULL CHECK (kind IN ('alle', 'abteilung', 'standort', 'gruppe', 'benutzer')),
            value text NOT NULL DEFAULT '',
            PRIMARY KEY (form_id, kind, value)
        )""")
    # Antworten: bei anonymen Formularen ohne Benutzer; wer geantwortet hat, steht getrennt in form_done
    op.execute("""
        CREATE TABLE form_responses (
            id serial PRIMARY KEY,
            form_id integer NOT NULL REFERENCES forms(id) ON DELETE CASCADE,
            user_id integer REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )""")
    op.execute("CREATE INDEX form_responses_form_idx ON form_responses (form_id)")
    op.execute("""
        CREATE TABLE form_answers (
            response_id integer NOT NULL REFERENCES form_responses(id) ON DELETE CASCADE,
            question_id integer NOT NULL REFERENCES form_questions(id) ON DELETE CASCADE,
            value jsonb NOT NULL,
            PRIMARY KEY (response_id, question_id)
        )""")
    op.execute("""
        CREATE TABLE form_done (
            form_id integer NOT NULL REFERENCES forms(id) ON DELETE CASCADE,
            user_id integer NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            PRIMARY KEY (form_id, user_id)
        )""")


def downgrade() -> None:
    for table in ("form_done", "form_answers", "form_responses", "form_recipients", "form_questions", "forms"):
        op.execute(f"DROP TABLE {table}")
