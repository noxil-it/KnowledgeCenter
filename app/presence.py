"""Status aus Microsoft Teams in der Telefonliste (C-177): verfügbar, abwesend, beschäftigt, nicht stören.

Abgeschaltet in der Vorgabe (`phone_presence`, Verwaltung › Telefonliste). Eingeschaltet fragt die Anwendung Microsoft
Graph nach dem Status aller Personen der Telefonliste, die ein Konto in Microsoft 365 haben
(`POST /communications/getPresencesByUserId`, bis CHUNK Kennungen je Anfrage). Dazu braucht die App-Registrierung das
Recht `Presence.Read.All`; „Schlüssel erneuern“ trägt es nach, solange der Schalter an ist (app/m365.py).

Der Status wird nie gespeichert: Er liegt TTL Sekunden im Arbeitsspeicher des Prozesses, damit viele offene Seiten
zusammen eine Anfrage an Microsoft auslösen. Benachrichtigungen bei einem Wechsel gibt Microsoft einer Anwendung ohne
angemeldete Person nicht; die offene Seite fragt deshalb in Abständen nach (kcPhones in app.js).

Der Status ist Beiwerk: Scheitert das Lesen, zeigt die Liste keinen; den Grund nennt die Verwaltung.
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field

import httpx
from sqlalchemy import text

from app.config import Settings
from app.m365 import GRAPH, PRESENCE_ROLE, M365Error, app_token, tenant_of

log = logging.getLogger("kc.presence")

TTL = 45.0  # Sekunden, die ein gelesener Stand gilt
RETRY = 60.0  # nach einem Fehler frühestens dann wieder
RETRY_DENIED = 300.0  # fehlt das Recht, ändert sich das erst mit „Schlüssel erneuern“ (neuer Schlüssel, neuer Stand)
CHUNK = 650  # so viele Kennungen nimmt Microsoft je Anfrage
TIMEOUT_S = 10.0
DENIED = ("Microsoft verweigert das Lesen des Status: unter Anbindungen › Microsoft 365 „Schlüssel erneuern“ wählen, "
          "das trägt das Recht nach.")
FAILED = "Der Status aus Teams ließ sich nicht lesen."

# Anzeige: (Art des Punkts, Text). Arten: frei (grün), abwesend (gelb), beschaeftigt (rot), nicht_stoeren (rot mit
# Balken: nicht stören, im Telefonat, in einer Besprechung), offline (grau)
FREE = ("frei", "Verfügbar")
AWAY = ("abwesend", "Abwesend")
BACK_SOON = ("abwesend", "Bin gleich zurück")
BUSY = ("beschaeftigt", "Beschäftigt")
CALL = ("nicht_stoeren", "Im Telefonat")
MEETING = ("nicht_stoeren", "In einer Besprechung")
PRESENTING = ("nicht_stoeren", "Präsentiert")
QUIET = ("nicht_stoeren", "Nicht stören")
OFFLINE = ("offline", "Offline")
OUT = ("offline", "Nicht im Büro")
LABELS = tuple(dict.fromkeys(label for _kind, label in (FREE, AWAY, BACK_SOON, BUSY, CALL, MEETING, PRESENTING, QUIET,
                                                        OFFLINE, OUT)))


def shown(availability: str | None, activity: str | None) -> tuple[str, str] | None:
    """Was die Liste zu einem Stand aus Microsoft Graph zeigt; None: nichts (unbekannt).

    Graph nennt die Verfügbarkeit (`availability`) und, genauer, die Tätigkeit (`activity`): „Busy“ mit „InACall“
    ist ein Telefonat. Je nach Fassung der Schnittstelle steht die genauere Angabe auch in `availability`; deshalb
    zählen beide."""
    base, detail = (availability or "").lower(), (activity or "").lower()
    both = {base, detail}
    if both & {"inacall", "inaconferencecall"}:
        return CALL
    if "inameeting" in both:
        return MEETING
    if "presenting" in both:
        return PRESENTING
    if both & {"donotdisturb", "urgentinterruptionsonly", "focusing"}:
        return QUIET
    if base in ("busy", "busyidle"):
        return BUSY
    if base in ("available", "availableidle"):
        return FREE
    if base == "berightback":
        return BACK_SOON
    if base == "away":
        return AWAY
    if base == "offline":
        return OUT if detail == "outofoffice" else OFFLINE
    return None


def ready(settings: Settings) -> bool:
    """Status zeigen: eingeschaltet und Microsoft 365 angebunden."""
    return bool(settings.phone_presence and tenant_of(settings) and settings.oidc_client_id
                and settings.oidc_client_secret)


@dataclass(frozen=True)
class Snapshot:
    """Gelesener Stand: Kennung in Microsoft 365 (klein geschrieben) -> (Art, Text). `error`: warum es keinen gibt."""
    key: tuple = ()
    until: float = 0.0
    by_account: dict[str, tuple[str, str]] = field(default_factory=dict)
    error: str = ""


EMPTY = Snapshot()


async def _read(app, ids: list[str]) -> dict[str, tuple[str, str]]:
    headers = {"Authorization": f"Bearer {await app_token(app)}"}
    found: dict[str, tuple[str, str]] = {}
    for start in range(0, len(ids), CHUNK):
        answer = await app.state.http.post(f"{GRAPH}/communications/getPresencesByUserId", headers=headers,
                                           json={"ids": ids[start:start + CHUNK]}, timeout=TIMEOUT_S)
        if answer.status_code == 403:
            raise PermissionError(DENIED)
        answer.raise_for_status()
        for item in answer.json().get("value", []):
            status = shown(item.get("availability"), item.get("activity"))
            if status and item.get("id"):
                found[str(item["id"]).lower()] = status
    return found


async def current(app) -> Snapshot:
    """Der Stand aller Personen der Telefonliste, höchstens TTL Sekunden alt. Wirft nicht."""
    settings: Settings = app.state.settings
    if not ready(settings):
        return EMPTY
    key = (tenant_of(settings), settings.oidc_client_id, settings.oidc_client_secret)
    state = app.state
    snapshot = getattr(state, "presence", None)
    if snapshot is not None and snapshot.key == key and snapshot.until > time.monotonic():
        return snapshot
    if getattr(state, "presence_lock", None) is None:
        state.presence_lock = asyncio.Lock()
    async with state.presence_lock:  # mehrere Seiten zugleich: eine fragt, die anderen nehmen deren Antwort
        snapshot = getattr(state, "presence", None)
        if snapshot is not None and snapshot.key == key and snapshot.until > time.monotonic():
            return snapshot
        try:
            async with state.engine.connect() as conn:
                ids = (await conn.execute(text(
                    "SELECT DISTINCT m365_id FROM phone_entries WHERE m365_id <> '' ORDER BY 1"))).scalars().all()
            found = await _read(app, list(ids)) if ids else {}
            snapshot = Snapshot(key, time.monotonic() + TTL, found)
        except PermissionError as exc:
            log.warning("Status aus Teams: Recht fehlt", extra={"recht": PRESENCE_ROLE})
            snapshot = Snapshot(key, time.monotonic() + RETRY_DENIED, error=str(exc))
        except M365Error as exc:
            log.warning("Status aus Teams nicht gelesen", extra={"grund": str(exc)[:200]})
            snapshot = Snapshot(key, time.monotonic() + RETRY, error=str(exc))
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("Status aus Teams nicht gelesen", extra={"grund": str(exc)[:200]})
            snapshot = Snapshot(key, time.monotonic() + RETRY, error=FAILED)
        except Exception as exc:  # der Status hält die Telefonliste nie auf
            log.error("Status aus Teams: unerwarteter Fehler", exc_info=exc)
            snapshot = Snapshot(key, time.monotonic() + RETRY, error=FAILED)
        state.presence = snapshot
        return snapshot


async def of_entries(app) -> dict[str, dict[str, str]]:
    """Für die Seite: Nummer des Eintrags -> {"s": Art, "t": Text}; nur Einträge mit bekanntem Status."""
    snapshot = await current(app)
    if not snapshot.by_account:
        return {}
    async with app.state.engine.connect() as conn:
        rows = (await conn.execute(text("SELECT id, m365_id FROM phone_entries WHERE m365_id <> ''"))).all()
    return {str(r.id): {"s": status[0], "t": status[1]} for r in rows
            if (status := snapshot.by_account.get(r.m365_id))}
