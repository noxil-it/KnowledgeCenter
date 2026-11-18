"""Virenprüfung hochgeladener Dateien mit ClamAV (C-30).

Die App schickt jede Datei vor dem Ablegen an clamd (Dienst `clamav` in compose.yml) und wartet auf das Urteil.
Protokoll INSTREAM: Befehl, dann Blöcke mit vorangestellter Länge (4 Byte, Big Endian), Ende mit Länge 0.
Antwort „stream: OK“, „stream: <Name> FOUND“ oder „… ERROR“.

Ist die Prüfung eingeschaltet, aber clamd nicht erreichbar, wird der Upload abgelehnt, nie ungeprüft gespeichert.
Bei einem Fund bekommen alle Administratoren eine Mitteilung.
"""

import asyncio
import logging
import re
import socket
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import text

from app.config import Settings
from app.storage import UploadError

log = logging.getLogger("kc.virus")

CHUNK = 1 << 16
# Testdatei nach EICAR: harmlos, wird aber von jedem Virenscanner als Fund gemeldet. In zwei Teilen, damit ein
# Scanner nicht diese Quelldatei selbst meldet. Damit prüft „Verbindung testen“, dass ClamAV wirklich erkennt.
TEST_FILE = rb"X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD" + rb"-ANTIVIRUS-TEST-FILE!$H+H*"
SIGNATURES_OLD_DAYS = 3  # ältere Signaturen meldet die Übersicht als Hinweis


class ScanError(Exception):
    """clamd nicht erreichbar oder Antwort unbrauchbar."""


class VirusFound(Exception):
    def __init__(self, name: str):
        super().__init__(name)
        self.name = name


async def _talk(settings: Settings, command: bytes, chunks=None) -> str:
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(settings.clamav_host, settings.clamav_port), timeout=5)
    except (OSError, TimeoutError) as exc:
        reason = ("Server nicht gefunden" if isinstance(exc, socket.gaierror) else
                  "keine Antwort" if isinstance(exc, TimeoutError) else
                  "Verbindung abgelehnt" if isinstance(exc, ConnectionRefusedError) else type(exc).__name__)
        raise ScanError(f"nicht erreichbar ({reason})") from exc
    try:
        async def exchange() -> bytes:
            writer.write(b"z" + command + b"\0")
            if chunks is not None:
                async for block in chunks:
                    writer.write(len(block).to_bytes(4, "big") + block)
                    await writer.drain()
                writer.write((0).to_bytes(4, "big"))
            await writer.drain()
            return await reader.readuntil(b"\0")

        try:
            answer = await asyncio.wait_for(exchange(), timeout=settings.virus_timeout_s)
        except TimeoutError as exc:
            raise ScanError(f"keine Antwort nach {settings.virus_timeout_s:.0f} Sekunden") from exc
        except (OSError, asyncio.IncompleteReadError) as exc:
            raise ScanError(f"Verbindung abgebrochen ({type(exc).__name__})") from exc
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass
    return answer.rstrip(b"\0").decode("utf-8", "replace").strip()


def _verdict(answer: str) -> None:
    if answer.endswith("FOUND"):
        name = answer.removeprefix("stream:").removesuffix("FOUND").strip()
        raise VirusFound(name or "unbekannt")
    if answer != "stream: OK":
        if "size limit" in answer.lower():
            raise ScanError("Die Datei ist größer, als die Virenprüfung annimmt (StreamMaxLength in clamd.conf)")
        raise ScanError(f"unerwartete Antwort: {answer[:120]}")


async def scan_file(settings: Settings, path: Path) -> None:
    """Wirft VirusFound oder ScanError; ohne Fund kehrt sie zurück."""
    async def blocks():
        with path.open("rb") as handle:
            while block := handle.read(CHUNK):
                yield block

    _verdict(await _talk(settings, b"INSTREAM", blocks()))


async def scan_bytes(settings: Settings, data: bytes) -> None:
    async def blocks():
        for start in range(0, len(data), CHUNK):
            yield data[start:start + CHUNK]

    _verdict(await _talk(settings, b"INSTREAM", blocks()))


async def version(settings: Settings) -> tuple[str, datetime | None]:
    """Version von ClamAV und Stand der Signaturen, z. B. („ClamAV 1.4.1“, 17.11.2026 09:23)."""
    answer = await _talk(settings, b"VERSION")
    parts = answer.split("/")
    stamp = None
    if len(parts) >= 3:
        try:
            stamp = datetime.strptime(re.sub(r"\s+", " ", parts[2].strip()), "%a %b %d %H:%M:%S %Y").replace(tzinfo=UTC)
        except ValueError:
            stamp = None
    return parts[0].strip(), stamp


async def _tell_admins(app, filename: str, name: str, user_id: int | None) -> None:
    from app.notify import add_notification

    async with app.state.engine.begin() as conn:
        who = (await conn.execute(text("SELECT display_name FROM users WHERE id = :u"),
                                  {"u": user_id})).scalar_one_or_none() if user_id else None
        admins = (await conn.execute(text("SELECT id FROM users WHERE role = 'admin' AND active"))).scalars().all()
        for admin in admins:
            await add_notification(conn, admin, "virus", f"Schadsoftware abgewiesen: {filename}",
                                   f"Gefunden: {name}. Hochgeladen von {who or 'unbekannt'}. Die Datei wurde nicht "
                                   "gespeichert.")


async def guard(app, *, filename: str, user_id: int | None, path: Path | None = None, data: bytes | None = None) -> None:
    """Datei oder Daten prüfen, bevor sie gespeichert werden. Wirft UploadError mit einer Meldung für die Seite."""
    settings: Settings = app.state.settings
    if not settings.virus_scan:
        return
    try:
        if path is not None:
            await scan_file(settings, path)
        else:
            await scan_bytes(settings, data or b"")
    except VirusFound as found:
        log.warning("Schadsoftware beim Upload abgewiesen", extra={"datei": filename, "fund": found.name,
                                                                   "user_id": user_id})
        try:
            await _tell_admins(app, filename, found.name, user_id)
        except Exception as exc:  # die Ablehnung gilt auch, wenn die Mitteilung scheitert
            log.error("Mitteilung über Schadsoftware fehlgeschlagen", exc_info=exc)
        raise UploadError(f"„{filename}“ enthält Schadsoftware ({found.name}) und wurde nicht angenommen.") from None
    except ScanError as exc:
        log.warning("Virenprüfung nicht möglich, Upload abgelehnt", extra={"datei": filename, "grund": str(exc)})
        raise UploadError(f"„{filename}“: Die Virenprüfung ist gerade nicht möglich ({exc}); die Datei wurde nicht "
                          "angenommen. Bitte später erneut versuchen.") from None
