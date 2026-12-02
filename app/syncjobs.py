"""Abgleiche mit den Verzeichnissen (Telefonliste, Organigramm, Konten, Dateneigentümer): im Hintergrund nach Plan,
auf Knopfdruck sofort.

Jeder Abgleich ist ein Job mit einer Sperre: Es läuft nie mehr als einer zugleich. Wer einen Abgleich anstößt,
während schon einer läuft, wartet auf dessen Ende (Knopf „Jetzt abgleichen“), lässt es bleiben (Plan) oder merkt
einen weiteren Lauf für danach vor (Anstoß nach einer Änderung von Hand). Die Anwendung läuft in einem Prozess; dort genügt eine Sperre im Speicher.

Der Stand liegt in der Tabelle meta, mit dem Schlüssel des Jobs als Präfix:
<key>_synced_at      letzter erfolgreicher Abgleich (schreibt der Abgleich selbst, in seiner Transaktion)
<key>_sync_tried_at  letzter Versuch, ob gelungen oder nicht
<key>_sync_error     Meldung des letzten Versuchs, leer nach einem Erfolg
<key>_sync_result    Zahlen des letzten erfolgreichen Abgleichs (JSON)

Die Schleife läuft ab dem Start der Anwendung und liest den Stand aus der Datenbank: Nach einem Neustart geht es
von selbst weiter. Schlägt ein Abgleich fehl, bleiben die Daten, wie sie waren (jeder Abgleich schreibt in einer
Transaktion); der nächste Termin versucht es wieder.
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import licensing
from app.config import Settings

log = logging.getLogger("kc.sync")
TICK_SECONDS = 30  # so oft sieht die Schleife nach, ob ein Abgleich fällig ist


@dataclass
class State:
    synced_at: datetime | None = None
    tried_at: datetime | None = None
    error: str = ""
    counts: dict = field(default_factory=dict)

    @property
    def failed(self) -> bool:
        return bool(self.error)


@dataclass(frozen=True)
class Job:
    key: str  # Präfix in meta: phone, org, owners
    label: str
    run: Callable[[object], Awaitable[dict]]  # gleicht ab und liefert Zahlen; wirft, wenn es nicht geht
    # wann der nächste Abgleich nach Plan fällig ist; None: kein Abgleich nach Plan (aus oder keine Quelle)
    next_due: Callable[[Settings, State, datetime], datetime | None]
    known_errors: tuple[type[Exception], ...] = ()  # deren Text darf auf die Seite


@dataclass
class Outcome:
    status: str  # ok, failed, busy (läuft schon; nicht gewartet)
    counts: dict = field(default_factory=dict)
    error: str = ""
    joined: bool = False  # hat auf einen laufenden Abgleich gewartet statt selbst abzugleichen


async def state(conn: AsyncConnection, job: Job) -> State:
    keys = [f"{job.key}_synced_at", f"{job.key}_sync_tried_at", f"{job.key}_sync_error", f"{job.key}_sync_result"]
    meta = dict((await conn.execute(text("SELECT key, value FROM meta WHERE key = ANY(:k)"), {"k": keys})).all())
    synced, tried = meta.get(keys[0]), meta.get(keys[1])
    return State(datetime.fromisoformat(synced) if synced else None, datetime.fromisoformat(tried) if tried else None,
                 meta.get(keys[2]) or "", json.loads(meta.get(keys[3]) or "{}"))


async def _note(app, job: Job, error: str, counts: dict | None) -> None:
    values = {f"{job.key}_sync_tried_at": datetime.now(UTC).isoformat(), f"{job.key}_sync_error": error}
    if counts is not None:
        values[f"{job.key}_sync_result"] = json.dumps(counts)
    async with app.state.engine.begin() as conn:
        for key, value in values.items():
            await conn.execute(text("INSERT INTO meta (key, value) VALUES (:k, :v) "
                                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"), {"k": key, "v": value})


def _kept(app, name: str, factory):
    """Wert an der Anwendung (app.state), beim ersten Zugriff angelegt."""
    value = getattr(app.state, name, None)
    if value is None:
        value = factory()
        setattr(app.state, name, value)
    return value


def _lock(app, job: Job) -> asyncio.Lock:
    return _kept(app, "sync_locks", dict).setdefault(job.key, asyncio.Lock())


def running(app, job: Job) -> bool:
    return _lock(app, job).locked()


async def run(app, job: Job, *, wait: bool = True) -> Outcome:
    """Jetzt abgleichen. Läuft schon ein Abgleich: mit wait dessen Ende abwarten und sein Ergebnis melden, sonst
    nichts tun. Fehler werden festgehalten und gemeldet, nicht geworfen."""
    lock = _lock(app, job)
    joined = lock.locked()
    if joined and not wait:
        return Outcome("busy")
    async with lock:
        if joined:
            async with app.state.engine.connect() as conn:
                last = await state(conn, job)
            return Outcome("failed" if last.failed else "ok", last.counts, last.error, joined=True)
        try:
            counts = await job.run(app)
        except Exception as exc:
            error = str(exc)[:240] if isinstance(exc, job.known_errors) else \
                f"Der Abgleich ist fehlgeschlagen ({type(exc).__name__}); es wurde nichts geändert."
            log.warning(f"{job.label} nicht abgeglichen", extra={"grund": str(exc)[:200]})
            await _note(app, job, error, None)
            outcome = Outcome("failed", error=error)
        else:
            await _note(app, job, "", counts)
            outcome = Outcome("ok", counts)
    if job.key in _kept(app, "sync_again", set):  # währenddessen angestoßen: noch einmal, mit dem neuen Stand
        app.state.sync_again.discard(job.key)
        kick(app, job)
    return outcome


def kick(app, job: Job) -> None:
    """Abgleich im Hintergrund anstoßen, ohne darauf zu warten. Läuft schon einer, folgt nach dessen Ende genau ein
    weiterer: Der laufende hat den Stand vor dem Anstoß gelesen."""
    if running(app, job):
        _kept(app, "sync_again", set).add(job.key)
        return
    tasks = _kept(app, "sync_tasks", set)
    task = asyncio.create_task(run(app, job, wait=False))
    tasks.add(task)  # festhalten, sonst kann die Aufgabe mitten im Lauf eingesammelt werden
    task.add_done_callback(tasks.discard)


def daily_due(clock: str, last: State, now: datetime, retry_minutes: int = 60) -> datetime:
    """Nächster Termin eines Abgleichs, der einmal täglich um `clock` (HH:MM, Ortszeit des Servers) läuft: fällig,
    wenn seit dem letzten Termin keiner gelungen ist; nach einem Fehlschlag folgt der nächste Versuch nach
    retry_minutes."""
    hour, minute = (int(x) for x in clock.split(":"))
    local = now.astimezone()
    slot = datetime.combine(local.date(), time(hour, minute)).astimezone()
    if slot > local:
        slot -= timedelta(days=1)
    if last.synced_at and last.synced_at >= slot:
        return slot + timedelta(days=1)
    if last.tried_at and last.tried_at >= slot:
        return last.tried_at + timedelta(minutes=retry_minutes)
    return slot


async def run_due(app, jobs: tuple[Job, ...]) -> None:
    """Ein Durchgang der Schleife: jeden Abgleich starten, der nach Plan fällig ist."""
    now = datetime.now(UTC)
    for job in jobs:
        try:
            async with app.state.engine.connect() as conn:
                last = await state(conn, job)
            due = job.next_due(app.state.settings, last, now)
            if due is not None and due <= now:
                await run(app, job, wait=False)
        except Exception as exc:  # die Schleife darf nicht enden
            log.error(f"{job.label}: Fehler beim Prüfen des Abgleichs", exc_info=exc)


async def loop(app, jobs: tuple[Job, ...]) -> None:
    await asyncio.sleep(TICK_SECONDS)
    while True:
        if (await licensing.current(app)).valid:  # ohne Lizenz kein Abgleich
            await run_due(app, jobs)
        await asyncio.sleep(TICK_SECONDS)
