"""IT-Infrastruktur: Systeme automatisch prüfen und Meldungen der Benutzer („Störung melden“) (C-63).

Automatische Prüfung für Umgebungen ohne eigenes Monitoring: Je System eine Adresse (HTTP) oder server:port
(TCP). Die Hintergrundschleife fragt sie ab; nach FAILURES_TO_OPEN Fehlschlägen in Folge legt sie einen Ausfall
an, und sobald das System wieder antwortet, schließt sie ihn. Ein vorhandenes Monitoring meldet stattdessen über
die Schnittstelle (docs/API.md, /api/v1/it/incidents).

HTTP gilt als erreichbar, wenn der Server antwortet und nicht mit 5xx; das Zertifikat wird dabei nicht geprüft
(interne Systeme haben oft eigene). Geprüft wird die Erreichbarkeit vom Server der Anwendung aus.
"""

import asyncio
import ipaddress
import logging
import re
import socket
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.access import HUMAN, RIGHTS_SQL, module_states
from app.auth.service import User
from app.notify import add_notification

log = logging.getLogger("kc.it")
KINDS = (("", "keine"), ("http", "Adresse abrufen (HTTP)"), ("tcp", "Port prüfen (TCP)"))
FAILURES_TO_OPEN = 2
TIMEOUT_S = 10
PARALLEL = 8
AUTO_TITLE = "Nicht erreichbar (automatische Prüfung)"
HOST_PORT = re.compile(r"([A-Za-z0-9.\-]{1,253}|\[[0-9A-Fa-f:]+\]):(\d{1,5})")
LABEL = re.compile(r"[A-Za-z0-9]([A-Za-z0-9\-]{0,61}[A-Za-z0-9])?")  # ein Teil eines Servernamens
PAGE = "/it-infrastruktur"
# Die Prüfung ist für die Systeme des Unternehmens da, nicht für die Anwendung selbst: nicht die eigene Maschine,
# nicht die Nachbar-Container (Dienste aus den Compose-Dateien) und keine Adressen, die nur am Gerät selbst gelten
# (169.254.x.x: dort liegen in Cloud-Umgebungen Zugangsdaten). Sonst taugte sie zum Abtasten von innen (C-179).
# Die Namen der Dienste sind nur die halbe Sperre: Docker löst auch die Namen der Container auf, und der Rechner,
# auf dem Docker läuft, steht in jedem der Netze. Deshalb gilt zusätzlich jede Adresse aus einem Netz, an dem der
# Container der Anwendung selbst hängt (own_networks), als eigene (B-57).
OWN_SERVICES = frozenset({"localhost", "db", "app", "indexer", "clamav", "embed", "rerank", "llm", "proxy", "testdb",
                          "tests", "host.docker.internal"})
NOT_ALLOWED = "Prüfung: Dieses Ziel gehört zur Anwendung selbst und wird nicht geprüft."


class CheckError(ValueError):
    """Eingabe nicht brauchbar; der Text darf auf die Seite."""


def own_networks(route_file: str = "/proc/net/route", v6_file: str = "/proc/net/if_inet6") -> list:
    """Die Netze, an denen dieser Container (oder Rechner) unmittelbar hängt, wie der Kern sie führt: bei Docker
    die Netze der Compose-Dateien. Jedes Mal gelesen: Sie ändern sich, wenn ein Netz dazukommt."""
    found = []
    try:
        with open(route_file, encoding="ascii") as file:
            for line in file.read().splitlines()[1:]:
                parts = line.split()
                if len(parts) < 8 or parts[2] != "00000000" or parts[7] == "00000000" or not int(parts[3], 16) & 1:
                    continue  # über ein Gateway, die Vorgabe-Route oder nicht aktiv
                address, mask = (bytes.fromhex(parts[i])[::-1] for i in (1, 7))
                found.append(ipaddress.ip_network((address, bin(int.from_bytes(mask, "big")).count("1"))))
    except (OSError, ValueError, IndexError):
        pass
    try:
        with open(v6_file, encoding="ascii") as file:
            for line in file.read().splitlines():
                parts = line.split()
                if len(parts) >= 3:
                    found.append(ipaddress.ip_interface((bytes.fromhex(parts[0]), int(parts[2], 16))).network)
    except (OSError, ValueError, IndexError):
        pass
    return found


def _own_address(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    address = getattr(address, "ipv4_mapped", None) or address
    if address.is_loopback or address.is_link_local or address.is_unspecified or address.is_multicast:
        return True
    return any(address.version == network.version and address in network for network in own_networks())


def own_host(host: str) -> bool:
    """Name oder Adresse der Anwendung selbst (siehe OWN_SERVICES)."""
    host = host.strip("[]").rstrip(".").lower()
    return host in OWN_SERVICES or host.endswith(".localhost") or _own_address(host)


def shown(kind: str, target: str) -> str:
    """Das Ziel, wie es in Meldungen steht: bei einer Adresse nur Server und Port. Pfad und Abfrage tragen mitunter
    einen Schlüssel und gehen nicht an alle, die Störungen sehen."""
    if kind != "http":
        return target
    parts = urlsplit(target)
    try:
        port = parts.port
    except ValueError:  # ein früher gespeichertes Ziel mit unmöglichem Port
        port = None
    return f"{parts.scheme}://{parts.hostname}" + (f":{port}" if port else "")


async def _resolves_to_own(host: str) -> bool:
    """Löst der Name auf eine Adresse der eigenen Maschine auf (auch Schreibweisen wie 127.1 oder 2130706433)?"""
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host.strip("[]"), None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return False  # nicht auflösbar oder kein gültiger Name: Das meldet die Prüfung selbst
    return any(_own_address(entry[4][0].split("%")[0]) for entry in found)


def valid_host(host: str) -> bool:
    """Adresse oder Name aus Teilen mit 1 bis 63 Zeichen. Ein Name wie „a..b“ ließe die Namensauflösung mit einem
    Fehler abbrechen, den die Prüfung nicht erwartet (B-57)."""
    host = host.strip("[]")
    try:
        ipaddress.ip_address(host.split("%")[0])
        return True
    except ValueError:
        pass
    return len(host) <= 253 and all(LABEL.fullmatch(label) for label in host.rstrip(".").split("."))


def clean_target(kind: str, target: str) -> tuple[str, str]:
    """Art und Ziel der Prüfung aus dem Formular, geprüft."""
    target = target.strip()[:500]
    if kind not in dict(KINDS):
        raise CheckError("Unbekannte Art der Prüfung.")
    if not kind:
        return "", ""
    if kind == "http":
        parts = urlsplit(target)
        if parts.scheme not in ("http", "https") or not parts.hostname or any(c.isspace() for c in target):
            raise CheckError("Prüfung: Bitte eine Adresse angeben, die mit http:// oder https:// beginnt.")
        if parts.username or parts.password:
            raise CheckError("Prüfung: Bitte die Adresse ohne Benutzername und Kennwort angeben.")
        try:
            parts.port  # noqa: B018 - wirft bei einem Port außerhalb von 0–65535
        except ValueError:
            raise CheckError("Prüfung: Der Port in der Adresse ist ungültig.") from None
        host = parts.hostname
    else:
        found = HOST_PORT.fullmatch(target)
        if not found or not 1 <= int(found.group(2)) <= 65535:
            raise CheckError("Prüfung: Bitte Server und Port als server:port angeben.")
        host = found.group(1)
    if not valid_host(host):
        raise CheckError("Prüfung: Der Name des Servers ist ungültig.")
    if own_host(host):
        raise CheckError(NOT_ALLOWED)
    return kind, target


async def probe(kind: str, target: str, http: httpx.AsyncClient | None = None) -> str:
    """Einmal prüfen. Liefert leer, wenn das System antwortet, sonst den Grund."""
    found = None if kind == "http" else HOST_PORT.fullmatch(target)
    host = (urlsplit(target).hostname or "") if kind == "http" else (found.group(1) if found else "")
    if not host or not valid_host(host):
        return "nicht prüfbar (ungültiges Ziel)"  # früher gespeichert; neue Ziele weist clean_target ab
    if own_host(host) or (http is None and await _resolves_to_own(host)):
        return "wird nicht geprüft (Ziel gehört zur Anwendung selbst)"
    try:
        if kind == "http":
            if http is not None:
                response = await http.get(target, timeout=TIMEOUT_S, follow_redirects=False)
            else:
                async with httpx.AsyncClient(verify=False) as client:  # noqa: S501 - Erreichbarkeit, nicht Zertifikat
                    response = await client.get(target, timeout=TIMEOUT_S, follow_redirects=False)
            return f"antwortet mit Fehler {response.status_code}" if response.status_code >= 500 else ""
        host, port = found.group(1).strip("[]"), int(found.group(2))
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), TIMEOUT_S)
        writer.close()
        return ""
    except (TimeoutError, httpx.TimeoutException):
        return "antwortet nicht (Zeitüberschreitung)"
    except (OSError, httpx.HTTPError, httpx.InvalidURL, UnicodeError, ValueError) as exc:
        return f"nicht erreichbar ({type(exc).__name__})"


async def users_with_right(conn: AsyncConnection, right: str) -> list[int]:
    """Aktive Benutzer (keine Dienstkonten), die das Recht haben; Administratoren haben jedes."""
    return list((await conn.execute(text(
        f"SELECT u.id FROM users u WHERE u.active AND u.{HUMAN} AND (u.role = 'admin' OR :r = ANY(CAST({RIGHTS_SQL} AS text[]))) "
        "ORDER BY u.id"), {"r": right})).scalars())


async def run_checks(engine: AsyncEngine, probe_one=probe, now: datetime | None = None) -> dict[str, int]:
    """Alle Systeme mit Prüfung abfragen und Ausfälle anlegen oder schließen. Für die Hintergrundschleife."""
    now = now or datetime.now(UTC)
    async with engine.connect() as conn:
        if (await module_states(conn))["it"] == "aus":
            return {"geprueft": 0, "ausfall": 0, "behoben": 0}
        systems = (await conn.execute(text(
            "SELECT id, name, check_kind, check_target, check_failures, check_incident_id FROM it_systems "
            "WHERE active AND check_kind <> '' ORDER BY id"))).all()
    gate = asyncio.Semaphore(PARALLEL)

    async def one(system) -> str:
        async with gate:
            try:
                return await probe_one(system.check_kind, system.check_target)
            except Exception as exc:  # ein Ziel, das die Prüfung nicht verträgt, hält die anderen nicht auf (B-57)
                log.warning("Prüfung eines Systems abgebrochen", extra={"system_id": system.id,
                                                                       "error_type": type(exc).__name__})
                return f"nicht prüfbar ({type(exc).__name__})"

    results = await asyncio.gather(*(one(s) for s in systems))
    counts = {"geprueft": len(systems), "ausfall": 0, "behoben": 0}
    async with engine.begin() as conn:
        for system, error in zip(systems, results, strict=True):
            failures = system.check_failures + 1 if error else 0
            await conn.execute(text("UPDATE it_systems SET check_at = :now, check_error = :e, check_failures = :f "
                                    "WHERE id = :s"), {"now": now, "e": error[:300], "f": failures, "s": system.id})
            open_incident = system.check_incident_id and (await conn.execute(text(
                "SELECT 1 FROM it_incidents WHERE id = :i AND ended_at IS NULL"), {"i": system.check_incident_id})).first()
            if error and failures >= FAILURES_TO_OPEN and not open_incident:
                incident = (await conn.execute(text(
                    "INSERT INTO it_incidents (system_id, kind, title, description, started_at) VALUES (:s, 'ausfall', "
                    ":t, :d, :now) RETURNING id"),
                    {"s": system.id, "t": AUTO_TITLE, "d": f"{shown(system.check_kind, system.check_target)}: {error}",
                     "now": now})).scalar_one()
                await conn.execute(text("UPDATE it_systems SET check_incident_id = :i WHERE id = :s"),
                                   {"i": incident, "s": system.id})
                for user_id in await users_with_right(conn, "it.manage"):
                    await add_notification(conn, user_id, "it_pruefung", f"System nicht erreichbar: {system.name}",
                                           f"{shown(system.check_kind, system.check_target)}: {error}",
                                           f"{PAGE}/stoerung/{incident}")
                counts["ausfall"] += 1
            elif not error and open_incident:
                await conn.execute(text("UPDATE it_incidents SET ended_at = greatest(:now, started_at) WHERE id = :i"),
                                   {"now": now, "i": system.check_incident_id})
                await conn.execute(text("UPDATE it_systems SET check_incident_id = NULL WHERE id = :s"), {"s": system.id})
                for user_id in await users_with_right(conn, "it.manage"):
                    await add_notification(conn, user_id, "it_pruefung", f"System wieder erreichbar: {system.name}", "",
                                           PAGE)
                counts["behoben"] += 1
    return counts


# --- Meldungen der Benutzer ---------------------------------------------------------------------------

REPORT_STATES = {"neu": "neu", "uebernommen": "als Störung übernommen", "erledigt": "erledigt"}


async def report(conn: AsyncConnection, user: User, system_id: int | None, title: str, description: str) -> int:
    title = " ".join(title.split())[:200]
    if not title:
        raise CheckError("Bitte kurz beschreiben, was nicht geht.")
    if system_id and (await conn.execute(text("SELECT 1 FROM it_systems WHERE id = :s AND active"),
                                         {"s": system_id})).first() is None:
        system_id = None
    report_id = (await conn.execute(text(
        "INSERT INTO it_reports (system_id, title, description, reporter_id) VALUES (:s, :t, :d, :u) RETURNING id"),
        {"s": system_id or None, "t": title, "d": description.strip()[:2000], "u": user.id})).scalar_one()
    for user_id in await users_with_right(conn, "it.manage"):
        if user_id != user.id:
            await add_notification(conn, user_id, "it_meldung", f"Störung gemeldet: {title}",
                                   f"Von {user.display_name}.", f"{PAGE}#meldungen")
    return report_id


async def open_reports(conn: AsyncConnection) -> list:
    return (await conn.execute(text(
        "SELECT r.id, r.title, r.description, r.created_at, r.system_id, s.name AS system, u.display_name AS reporter "
        "FROM it_reports r LEFT JOIN it_systems s ON s.id = r.system_id LEFT JOIN users u ON u.id = r.reporter_id "
        "WHERE r.status = 'neu' ORDER BY r.id"))).mappings().all()


async def close_report(conn: AsyncConnection, report_id: int, user: User, incident_id: int | None = None) -> bool:
    """Meldung schließen: als Störung übernommen (incident_id) oder ohne Störung erledigt. Wer gemeldet hat,
    erfährt es."""
    row = (await conn.execute(text(
        "UPDATE it_reports SET status = :st, incident_id = :i, closed_at = now() WHERE id = :r AND status = 'neu' "
        "RETURNING title, reporter_id"),
        {"st": "uebernommen" if incident_id else "erledigt", "i": incident_id, "r": report_id})).one_or_none()
    if row is None:
        return False
    if row.reporter_id and row.reporter_id != user.id:
        await add_notification(conn, row.reporter_id, "it_meldung",
                               ("Ihre Meldung ist als Störung aufgenommen: " if incident_id else "Ihre Meldung ist erledigt: ")
                               + row.title, f"Von {user.display_name}.", "/")
    return True
