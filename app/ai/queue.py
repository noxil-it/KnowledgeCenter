import asyncio
from collections.abc import AsyncIterator


class LlmQueue:
    """Begrenzt gleichzeitige Anfragen an die Antwort-KI (LLM_PARALLEL).

    Anders als eine Semaphore kennt die Warteschlange die Position jedes Wartenden,
    damit die Oberfläche sie anzeigen kann. Vergabe in Reihenfolge des Eintreffens.
    """

    _GRANTED = 0

    def __init__(self, slots: int):
        self._free = slots
        self._waiters: list[asyncio.Queue[int]] = []

    @property
    def waiting(self) -> int:
        return len(self._waiters)

    async def acquire(self) -> AsyncIterator[int]:
        """Liefert beim Warten die Position (1 = als Nächstes dran), bei jeder Änderung neu.
        Ist der Generator zu Ende, hält der Aufrufer einen Slot und muss release() aufrufen."""
        if self._free > 0 and not self._waiters:
            self._free -= 1
            return
        updates: asyncio.Queue[int] = asyncio.Queue()
        self._waiters.append(updates)
        updates.put_nowait(len(self._waiters))
        try:
            while True:
                position = await updates.get()
                if position == self._GRANTED:
                    return
                yield position
        except BaseException:
            # Abbruch beim Warten (Client weg). Wurde der Slot gerade schon zugeteilt, zurückgeben.
            if updates in self._waiters:
                self._waiters.remove(updates)
                self._announce_positions()
            else:
                self.release()
            raise

    def release(self) -> None:
        if self._waiters:
            self._waiters.pop(0).put_nowait(self._GRANTED)  # Slot geht direkt an den Nächsten
            self._announce_positions()
        else:
            self._free += 1

    def _announce_positions(self) -> None:
        for position, updates in enumerate(self._waiters, start=1):
            updates.put_nowait(position)
