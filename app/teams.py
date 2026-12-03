"""Mitteilungen zusätzlich in Teams-Kanäle (C-32).

Ein Kanal ist die Adresse eines Webhooks aus „Workflows“ in Teams (Vorlage „Bei Empfang einer Webhookanforderung
im Kanal posten“). Die alten Office-365-Connectors hat Microsoft abgekündigt; deren Adressen funktionieren nicht
mehr. Die Adresse ist ein Geheimnis (wer sie kennt, kann in den Kanal schreiben) und liegt verschlüsselt in der
Datenbank.

Ablauf: Ein Ereignis (Störung, Nachricht, fällige Überprüfung) legt in seiner Transaktion je passendem Kanal eine
Karte in die Warteschlange teams_outbox. Verschickt wird danach im Hintergrund: sofort angestoßen und zusätzlich in
der Mitteilungs-Schleife. Scheitert der Versand, blockiert das nichts; es gibt bis zu MAX_TRIES Versuche im
Abstand von RETRY_MINUTES, danach bleibt die Karte mit Fehler liegen und die Verwaltung zeigt ihn an.
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import notify

log = logging.getLogger("kc.teams")

TOPICS = {
    "it": "Störungen und Wartungen der IT-Infrastruktur",
    "wichtig": "Wichtige Nachrichten",
    "nachrichten": "Nachrichten an alle",
    "ueberpruefungen": "Fällige Überprüfungen",
}
MAX_TRIES = 3
RETRY_MINUTES = 10
TIMEOUT_S = 10.0


class TeamsError(ValueError):
    """Eingabe abgelehnt; der Text ist für die Seite bestimmt."""


def check_url(url: str) -> str:
    url = url.strip()
    if not url.startswith("https://") or len(url) > 2000 or any(ch.isspace() for ch in url):
        raise TeamsError("Die Adresse des Webhooks muss mit https:// beginnen (aus Teams › Workflows kopieren).")
    if ".webhook.office.com/" in url:
        raise TeamsError("Das ist die Adresse eines alten Office-365-Connectors; Microsoft hat sie abgekündigt. Bitte "
                         "in Teams unter Workflows einen Webhook zum Posten in den Kanal anlegen.")
    return url


def card(title: str, body: str, link: str, base_url: str) -> dict:
    """Nachricht mit einer Adaptive Card, wie sie der Workflow-Webhook erwartet."""
    content: dict = {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard", "version": "1.4",
        "body": [{"type": "TextBlock", "text": title, "weight": "Bolder", "size": "Medium", "wrap": True}],
    }
    if body:
        content["body"].append({"type": "TextBlock", "text": body, "wrap": True})
    if link and base_url:
        url = link if link.startswith("https://") else base_url.rstrip("/") + link
        content["actions"] = [{"type": "Action.OpenUrl", "title": "Im KnowledgeCenter öffnen", "url": url}]
    return {"type": "message", "attachments": [
        {"contentType": "application/vnd.microsoft.card.adaptive", "contentUrl": None, "content": content}]}


# --- Kanäle -------------------------------------------------------------------------------------------

async def channels(conn: AsyncConnection) -> list:
    return (await conn.execute(text(
        "SELECT c.id, c.name, c.topics, c.restricted, c.last_ok_at, c.last_error, c.last_error_at, "
        "(SELECT count(*) FROM teams_outbox o WHERE o.channel_id = c.id AND o.sent_at IS NULL AND o.tries < :max) "
        "AS waiting FROM teams_channels c ORDER BY lower(c.name)"), {"max": MAX_TRIES})).all()


def _topics(values: list[str]) -> list[str]:
    return [t for t in TOPICS if t in values]


async def add_channel(conn: AsyncConnection, box, name: str, url: str, topics: list[str], restricted: bool) -> int:
    name = " ".join(name.split())[:80]
    if not name:
        raise TeamsError("Bitte einen Namen für den Kanal angeben.")
    if not box.enabled:
        raise TeamsError(f"Die Adresse lässt sich erst speichern, wenn SETTINGS_KEY in .env steht. {box.problem}")
    return (await conn.execute(text(
        "INSERT INTO teams_channels (name, url, topics, restricted) VALUES (:n, :u, :t, :r) RETURNING id"),
        {"n": name, "u": box.encrypt(check_url(url)), "t": _topics(topics), "r": restricted})).scalar_one()


async def update_channel(conn: AsyncConnection, box, channel_id: int, name: str, url: str, topics: list[str],
                         restricted: bool) -> None:
    """url leer: Adresse bleibt."""
    name = " ".join(name.split())[:80]
    if not name:
        raise TeamsError("Bitte einen Namen für den Kanal angeben.")
    values = {"n": name, "t": _topics(topics), "r": restricted, "id": channel_id}
    extra = ""
    if url.strip():
        if not box.enabled:
            raise TeamsError(f"Die Adresse lässt sich erst speichern, wenn SETTINGS_KEY in .env steht. {box.problem}")
        values["u"] = box.encrypt(check_url(url))
        extra = ", url = :u, last_error = ''"
    done = await conn.execute(text(f"UPDATE teams_channels SET name = :n, topics = :t, restricted = :r{extra} "
                                   "WHERE id = :id"), values)
    if not done.rowcount:
        raise TeamsError("Diesen Kanal gibt es nicht mehr.")


# --- Einreihen und verschicken ------------------------------------------------------------------------

async def post(conn: AsyncConnection, topics: str | list[str], title: str, body: str = "", link: str = "", *,
               restricted: bool = False) -> int:
    """Karte für alle Kanäle einreihen, die eines der Themen gewählt haben (je Kanal höchstens einmal).
    restricted: Inhalt hat eine eingeschränkte Zielgruppe; dann nur Kanäle, die das ausdrücklich erlauben.
    Liefert die Zahl der Kanäle (0, wenn Mitteilungen abgeschaltet sind)."""
    if notify.muted():
        return 0
    topics = [topics] if isinstance(topics, str) else list(topics)
    return (await conn.execute(text(
        "INSERT INTO teams_outbox (channel_id, topic, title, body, link) SELECT id, :topic, :t, :b, :l "
        "FROM teams_channels WHERE topics && CAST(:topics AS text[]) AND (restricted OR NOT :r)"),
        {"topic": topics[0], "topics": topics, "t": title[:300], "b": body[:1500], "l": link[:500],
         "r": restricted})).rowcount


async def send(http: httpx.AsyncClient, url: str, payload: dict) -> None:
    """Wirft RuntimeError mit lesbarem Grund."""
    try:
        response = await http.post(url, json=payload, timeout=TIMEOUT_S)
    except httpx.HTTPError as exc:
        raise RuntimeError(f"nicht erreichbar ({type(exc).__name__})") from exc
    if not 200 <= response.status_code < 300:
        hint = {401: " (Adresse ungültig)", 403: " (Adresse ungültig oder Workflow aus)",
                404: " (Workflow gelöscht?)", 429: " (zu viele Nachrichten)"}.get(response.status_code, "")
        raise RuntimeError(f"Teams antwortet mit {response.status_code}{hint}")


async def deliver_pending(app) -> dict[str, int]:
    """Wartende Karten verschicken. Liefert die Zahl je Ergebnis."""
    counts = {"sent": 0, "failed": 0}
    box, base = app.state.box, app.state.settings.app_base_url
    async with app.state.engine.connect() as conn:
        pending = (await conn.execute(text(
            "SELECT o.id, o.channel_id, o.title, o.body, o.link, o.tries, c.url FROM teams_outbox o "
            "JOIN teams_channels c ON c.id = o.channel_id WHERE o.sent_at IS NULL AND o.tries < :max "
            "AND o.next_try_at <= now() ORDER BY o.id LIMIT 100"), {"max": MAX_TRIES})).all()
    for row in pending:
        error = ""
        try:
            await send(app.state.http, box.decrypt(row.url), card(row.title, row.body, row.link, base))
        except Exception as exc:
            error = str(exc)[:240] if isinstance(exc, RuntimeError) else f"Fehler beim Versand ({type(exc).__name__})"
        async with app.state.engine.begin() as conn:
            if error:
                await conn.execute(text(
                    "UPDATE teams_outbox SET tries = tries + 1, error = :e, next_try_at = :n WHERE id = :id"),
                    {"e": error, "n": datetime.now(UTC) + timedelta(minutes=RETRY_MINUTES), "id": row.id})
                await conn.execute(text("UPDATE teams_channels SET last_error = :e, last_error_at = now() WHERE id = :c"),
                                   {"e": error, "c": row.channel_id})
                log.warning("Teams-Karte nicht verschickt", extra={"channel_id": row.channel_id, "grund": error,
                                                                   "versuch": row.tries + 1})
                counts["failed"] += 1
            else:
                await conn.execute(text("UPDATE teams_outbox SET tries = tries + 1, sent_at = now(), error = '' "
                                        "WHERE id = :id"), {"id": row.id})
                await conn.execute(text("UPDATE teams_channels SET last_ok_at = now(), last_error = '' WHERE id = :c"),
                                   {"c": row.channel_id})
                counts["sent"] += 1
    if counts["sent"] or counts["failed"]:
        async with app.state.engine.begin() as conn:  # Verschicktes nach 30 Tagen weg
            await conn.execute(text("DELETE FROM teams_outbox WHERE sent_at < now() - interval '30 days' "
                                    "OR (sent_at IS NULL AND created_at < now() - interval '30 days')"))
    return counts


def kick(app) -> None:
    """Versand im Hintergrund anstoßen (nach dem Commit des Ereignisses), ohne darauf zu warten."""
    lock = getattr(app.state, "teams_lock", None)
    if lock is None:
        lock = app.state.teams_lock = asyncio.Lock()
    tasks = getattr(app.state, "teams_tasks", None)
    if tasks is None:
        tasks = app.state.teams_tasks = set()

    async def run():
        async with lock:  # nie zwei Läufe zugleich: sonst ginge eine Karte doppelt hinaus
            try:
                await deliver_pending(app)
            except Exception as exc:
                log.error("Versand an Teams fehlgeschlagen", exc_info=exc)

    task = asyncio.create_task(run())
    tasks.add(task)
    task.add_done_callback(tasks.discard)


async def test_message(app, channel_id: int) -> str:
    """Testnachricht sofort schicken (ohne Warteschlange). Wirft RuntimeError/TeamsError mit Grund."""
    async with app.state.engine.connect() as conn:
        url = (await conn.execute(text("SELECT url FROM teams_channels WHERE id = :id"),
                                  {"id": channel_id})).scalar_one_or_none()
    if url is None:
        raise TeamsError("Diesen Kanal gibt es nicht mehr.")
    await send(app.state.http, app.state.box.decrypt(url),
               card("Testnachricht aus dem KnowledgeCenter", "Wenn diese Karte im Kanal steht, ist die Anbindung "
                    "eingerichtet.", "/", app.state.settings.app_base_url))
    async with app.state.engine.begin() as conn:
        await conn.execute(text("UPDATE teams_channels SET last_ok_at = now(), last_error = '' WHERE id = :c"),
                           {"c": channel_id})
    return "Testnachricht verschickt."
