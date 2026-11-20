"""Begrenzung der Anfragen an der Schnittstelle /api/v1 (C-65).

Begrenzt wird je API-Schlüssel, nicht je Adresse: Mehrere Programme hinter derselben Adresse stören sich nicht, und
ein Schlüssel, der aus dem Ruder läuft, bremst nur sich selbst. Jeder Schlüssel hat zwei Töpfe, einen für die Suche
(jede Anfrage belegt Embedding und Reranker) und einen für alles andere. Ein Topf füllt sich gleichmäßig mit der
Grenze je Minute; kurzzeitig darf ein Schlüssel mehr auf einmal schicken (`burst`).

Fehlgeschlagene Anmeldungen (unbekannter, gesperrter oder abgelaufener Schlüssel) zählen je Adresse. Nach zu vielen in
einer Minute antwortet die Schnittstelle dieser Adresse eine Weile mit 429, ohne in der Datenbank nachzusehen.
Schlüssel, die von irgendwo gerade erst gültig waren, bleiben davon ausgenommen: Ein falsch eingerichtetes Programm
sperrt das richtig eingerichtete hinter derselben Adresse nicht aus.

Die Zähler liegen im Arbeitsspeicher des App-Prozesses (wie die Sperre der Anmeldung); nach einem Neustart beginnen
sie neu.
"""

import math
import time
from collections.abc import Callable

KNOWN_SECONDS = 3600  # so lange gilt ein Schlüssel nach einer gültigen Anfrage als bekannt
MAX_ENTRIES = 20_000  # begrenzt den Speicher bei massenhaft erfundenen Schlüsseln oder Adressen


class TooManyRequests(Exception):
    """Grenze überschritten; `retry_after` Sekunden bis zur nächsten Anfrage."""

    def __init__(self, retry_after: float, message: str):
        super().__init__(message)
        self.retry_after = max(1, math.ceil(retry_after))
        self.message = message


def burst(per_minute: int) -> int:
    """So viele Anfragen gehen auf einmal: ein Zehntel der Grenze je Minute, mindestens 10, nie mehr als die Grenze."""
    return max(1, min(per_minute, max(10, per_minute // 10)))


class ApiLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self._buckets: dict[tuple[int, str], tuple[float, float]] = {}  # (Schlüssel, Topf) → (Rest, Zeitpunkt)
        self._failures: dict[str, tuple[int, float]] = {}  # Adresse → (Fehlversuche, Beginn der Minute)
        self._locked: dict[str, float] = {}  # Adresse → gesperrt bis
        self._known: dict[str, float] = {}  # Hash eines gültigen Schlüssels → zuletzt gültig

    # --- Anfragen je Schlüssel --------------------------------------------------------------------------

    def take(self, key_id: int, pot: str, per_minute: int) -> None:
        """Eine Anfrage aus dem Topf nehmen; `per_minute` 0 oder weniger: unbegrenzt."""
        if per_minute <= 0:
            return
        now, capacity = self.clock(), float(burst(per_minute))
        rate = per_minute / 60
        left, since = self._buckets.get((key_id, pot), (capacity, now))
        left = min(capacity, left + (now - since) * rate)
        if left < 1:
            self._buckets[(key_id, pot)] = (left, now)
            what = "Suchanfragen" if pot == "suche" else "Anfragen"
            raise TooManyRequests((1 - left) / rate, f"Zu viele {what}: höchstens {per_minute} je Minute.")
        self._buckets[(key_id, pot)] = (left - 1, now)
        if len(self._buckets) > MAX_ENTRIES:
            self._buckets.clear()

    def forget(self, key_id: int) -> None:
        """Töpfe eines Schlüssels leeren, etwa nachdem seine Grenze geändert wurde."""
        for pot in ("alles", "suche"):
            self._buckets.pop((key_id, pot), None)

    # --- Fehlgeschlagene Anmeldungen je Adresse -----------------------------------------------------------

    def check_address(self, address: str, token_hash: str) -> None:
        """Vor dem Nachsehen in der Datenbank: Ist die Adresse gesperrt, kommt nur ein bekannter Schlüssel durch."""
        until = self._locked.get(address)
        if until is None:
            return
        now = self.clock()
        if now >= until:
            del self._locked[address]
            return
        if now - self._known.get(token_hash, -math.inf) < KNOWN_SECONDS:
            return
        raise TooManyRequests(until - now, "Zu viele Anfragen mit ungültigem Schlüssel von dieser Adresse.")

    def failed(self, address: str, max_failures: int, lock_minutes: int) -> None:
        """Ungültiger Schlüssel von dieser Adresse; `max_failures` 0: nicht zählen."""
        if max_failures <= 0:
            return
        now = self.clock()
        count, since = self._failures.get(address, (0, now))
        if now - since >= 60:
            count, since = 0, now
        count += 1
        if count >= max_failures:
            self._failures.pop(address, None)
            self._locked[address] = now + max(1, lock_minutes) * 60
        else:
            self._failures[address] = (count, since)
        if len(self._failures) > MAX_ENTRIES:
            self._failures.clear()
        if len(self._locked) > MAX_ENTRIES:
            self._locked.clear()

    def succeeded(self, token_hash: str) -> None:
        self._known[token_hash] = self.clock()
        if len(self._known) > MAX_ENTRIES:
            self._known.clear()
