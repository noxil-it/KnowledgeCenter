"""Titel (Dr., Prof.) vor dem Namen einer Person.

Telefonliste und Organigramm lesen den Titel beim Abgleich aus dem Verzeichnis (siehe phones.MAPPED, Feld
`honorific`). Konten aus dem Active Directory und aus Microsoft 365 übernehmen ihn von dort über ihre E-Mail-Adresse
(apply_titles); `users.display_name` setzt die Datenbank aus Titel und Name (`plain_name`) zusammen. Sortiert und
verglichen wird nach dem Namen ohne Titel.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection


def full_name(honorific: str, name: str) -> str:
    """Name mit vorangestelltem Titel. Steht der Titel schon im Namen vorn (manche pflegen ihn im Anzeigenamen),
    nicht noch einmal."""
    honorific = honorific.strip()
    if not honorific or name.lower().startswith(honorific.lower()):
        return name
    return f"{honorific} {name}"


def bare(name: str) -> str:
    """Name ohne vorangestellten Titel (für Anfangsbuchstaben): vorn stehende Wörter mit Punkt am Ende und mehr als
    einem Buchstaben (Dr., Prof., Dipl.-Ing.); ein abgekürzter Vorname wie „R.“ bleibt."""
    parts = name.split()
    while len(parts) > 1 and parts[0].endswith(".") and sum(c.isalpha() for c in parts[0]) > 1:
        parts.pop(0)
    return " ".join(parts)


def sql(alias: str, column: str = "name") -> str:
    """SQL wie full_name für eine Zeile mit `honorific` und Namen (`alias.column`)."""
    h, n = f"{alias}.honorific", f"{alias}.{column}"
    return f"CASE WHEN {h} = '' OR left(lower({n}), length({h})) = lower({h}) THEN {n} ELSE {h} || ' ' || {n} END"


async def apply_titles(conn: AsyncConnection, user_id: int | None = None) -> int:
    """Titel der Konten aus dem Verzeichnis nachtragen: aus dem Eintrag der Telefonliste mit derselben E-Mail-Adresse,
    sonst aus dem des Organigramms (nur Einträge aus dem Verzeichnis). Lokale Konten und selbst eingetragene Adressen
    bekommen keinen. Ohne user_id alle Konten. Liefert die Zahl der geänderten Konten."""
    return (await conn.execute(text(
        "UPDATE users u SET honorific = t.h FROM (SELECT x.id, CASE WHEN x.auth_provider IN ('ldap', 'oidc') "
        "AND NOT x.email_self AND coalesce(x.email, '') <> '' THEN coalesce("
        "(SELECT e.honorific FROM phone_entries e WHERE e.source <> 'hand' AND e.honorific <> '' "
        "AND lower(e.email) = lower(x.email) ORDER BY e.id LIMIT 1), "
        "(SELECT p.honorific FROM org_people p WHERE p.source IN ('m365', 'ldap') AND p.honorific <> '' "
        "AND lower(p.email) = lower(x.email) ORDER BY p.id LIMIT 1), '') ELSE '' END AS h "
        "FROM users x WHERE CAST(:u AS bigint) IS NULL OR x.id = :u) t WHERE u.id = t.id AND u.honorific <> t.h"),
        {"u": user_id})).rowcount
