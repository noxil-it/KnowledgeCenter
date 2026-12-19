"""Schnellzugriff (C-220): beim Tippen Personen, Nachrichten, Seiten der Bereiche, Formulare, Prozesse und
Dokumente nach ihrem Namen, je Art die ersten Treffer. Es ist kein zweiter Weg an den Rechten vorbei: Alles aus dem
Index läuft über scope_sql() wie die Suche (Zielgruppen, Rechte je Datei, Module), Personen über ihr
Modul und ihre Zielgruppe. Die Reiter der Anwendung ergänzt der Browser aus der Seitenleiste (app.js)."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.auth.service import User
from app.search.fulltext import FROM_DOCUMENTS, NOT_TAKEN, PLACE, AccessScope, scope_sql

PER_GROUP = 5
WORDS = 6
# Art der Quelle → Überschrift der Gruppe, in dieser Reihenfolge; Dateien aus Ablage, Freigaben und Microsoft 365
# stehen zusammen unter „Dokumente“
GROUPS = (("kontakt", "Personen"), ("nachricht", "Nachrichten"), ("seite", "Bereiche"),
          ("formular", "Umfragen"), ("antrag", "Anträge"), ("prozess", "Prozesse"), ("organigramm", "Organigramm"),
          ("it", "IT-Infrastruktur"), ("eigentuemer", "Dateneigentümer"), ("dokument", "Dokumente"))
FILES = ("upload", "share", "m365")


def words_of(query: str) -> list[str]:
    """Wörter der Eingabe als LIKE-Muster; leer, wenn sie zu kurz ist."""
    words = [w for w in query.lower().split() if w][:WORDS]
    if sum(len(w) for w in words) < 2:
        return []
    return ["%" + w.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%" for w in words]


def _all(column: str, count: int) -> str:
    return " AND ".join(f"{column} LIKE :w{i} ESCAPE '!'" for i in range(count))


async def find(conn: AsyncConnection, user: User, query: str) -> list[dict]:
    """Gruppen mit ihren Treffern: [{"key", "label", "items": [{"title", "sub", "href"}]}]."""
    patterns = words_of(query)
    if not patterns:
        return []
    like = {f"w{i}": p for i, p in enumerate(patterns)}
    first = patterns[0][1:]  # Namen, die mit dem ersten Wort beginnen, stehen vorn
    found: dict[str, list[dict]] = {}

    if user.sees("telefonliste"):
        name = "lower(concat_ws(' ', e.honorific, e.name, e.title, e.department))"
        rows = (await conn.execute(text(
            f"SELECT e.id, e.name, e.title, e.department FROM phone_entries e WHERE {_all(name, len(patterns))} "
            "ORDER BY lower(e.name) NOT LIKE :first ESCAPE '!', lower(e.name), e.id LIMIT :n"),
            {**like, "first": first, "n": PER_GROUP})).all()
        found["kontakt"] = [{"title": r.name, "sub": " · ".join(p for p in (r.title, r.department) if p),
                             "href": f"/telefonliste?eintrag={r.id}"} for r in rows]

    # Ohne „Fragen & Suchen“ nichts aus dem Index (Dokumente, Seiten, Prozesse, Formulare): Der Schnellzugriff zeigt
    # niemandem, was ihm die Suche nicht zeigt.
    where, params = scope_sql(AccessScope.of(user))
    rows = [] if not user.sees("suche") else (await conn.execute(text(
        "SELECT * FROM (SELECT d.id, d.filename, s.name AS source, s.kind AS source_kind, hit.kind, "
        f"CASE WHEN s.kind = ANY(:files) THEN {PLACE} ELSE '' END AS place, row_number() OVER (PARTITION BY hit.kind "
        "ORDER BY lower(d.filename) NOT LIKE :first ESCAPE '!', length(d.filename), lower(d.filename), d.id) AS rank "
        f"FROM {FROM_DOCUMENTS}, LATERAL (SELECT CASE WHEN s.kind = ANY(:files) THEN 'dokument' "
        # Formulare stehen je nach Art unter „Umfragen“ oder „Anträge“
        "WHEN s.kind = 'formular' AND EXISTS (SELECT 1 FROM forms f WHERE CAST(f.id AS text) = d.path AND f.approval) "
        "THEN 'antrag' ELSE s.kind END AS kind) hit "
        f"WHERE s.kind <> 'kontakt' AND {where} AND {NOT_TAKEN} AND {_all('lower(d.filename)', len(patterns))}) ranked "
        "WHERE rank <= :n ORDER BY kind, rank"),
        {**params, **like, "first": first, "files": list(FILES), "n": PER_GROUP})).all()
    for r in rows:
        place = r.place.rpartition("/")[0] if r.source_kind == "share" else r.place  # Freigabe: Ordner ohne Dateiname
        sub = " › ".join(p for p in (r.source if r.kind == "dokument" else "", place) if p)
        found.setdefault(r.kind, []).append({"title": r.filename, "sub": sub, "href": f"/dokumente/{r.id}/oeffnen"})

    return [{"key": key, "label": label, "items": found[key]} for key, label in GROUPS if found.get(key)]
