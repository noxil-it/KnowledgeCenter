"""Protokoll sicherheitsrelevanter Ereignisse (C-31): wer hat wann was geändert.

Jedes Ereignis landet in der Tabelle audit_log (in der Transaktion des Aufrufers, damit nur Geschehenes
protokolliert wird) und zusätzlich als JSON-Zeile im Log der App (Logger kc.audit). So kann ein Kunde es über die
Container-Logs an sein SIEM weitergeben, ohne eigene Anbindung.

Nie ins Protokoll: Kennwörter, Schlüssel, Werte von Einstellungen, Inhalte von Dokumenten.
"""

import csv
import io
import json
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app import i18n
from app.csvsafe import cell
from app.digits import is_number
from app.logsetup import client_ip_var

log = logging.getLogger("kc.audit")

EVENTS = {
    "anmeldung": "Anmeldung",
    "anmeldung.fehlgeschlagen": "Anmeldung fehlgeschlagen",
    "abmeldung": "Abmeldung",
    "kennwort.geaendert": "Eigenes Kennwort geändert",
    "benutzer.angelegt": "Benutzer angelegt",
    "benutzer.geaendert": "Benutzer geändert",
    "benutzer.geloescht": "Dienstkonto gelöscht",
    "benutzer.kennwort": "Kennwort zurückgesetzt",
    "benutzer.uebernommen": "Benutzer aus dem Verzeichnis übernommen",
    "benutzer.gesperrt": "Vom Verzeichnis gesperrt",
    "benutzer.freigegeben": "Vom Verzeichnis freigegeben",
    "benutzer.verknuepft": "Anmeldeweg mit vorhandenem Konto verknüpft",
    "benutzer.zusammengefuehrt": "Konten zusammengeführt",
    "apischluessel.angelegt": "API-Schlüssel angelegt",
    "apischluessel.geaendert": "API-Schlüssel gesperrt oder freigegeben",
    "apischluessel.geloescht": "API-Schlüssel gelöscht",
    "apischluessel.grenze": "Grenze eines API-Schlüssels geändert",
    "gruppe.angelegt": "Gruppe angelegt",
    "gruppe.geaendert": "Gruppe geändert",
    "gruppe.geloescht": "Gruppe gelöscht",
    "recht.geaendert": "Rechte geändert",
    "modul.geaendert": "Modul geändert",
    "quelle.angelegt": "Quelle aufgenommen",
    "quelle.geaendert": "Quelle geändert",
    "quelle.entfernt": "Quelle entfernt",
    "quelle.abgleich_trotzdem": "Abgleich trotz fehlender Dateien",
    "quelle.stufe": "Stufe einer Quelle geändert",
    "quelle.regel": "Regel einer Quelle angelegt",
    "quelle.regel_entfernt": "Regel einer Quelle entfernt",
    "quelle.uebernahme": "Übernahme in die Ablage eingerichtet",
    "dokument.geloescht": "Dokument gelöscht",
    "dokument.verschoben": "Dokument verschoben",
    "dokument.entwurf_freigegeben": "Entwurf einer Fassung freigegeben",
    "dokument.entwurf_verworfen": "Entwurf einer Fassung verworfen",
    "dokument.verantwortlich": "Verantwortlichen eines Dokuments gesetzt",
    "ordner.geloescht": "Ordner gelöscht",
    "ordner.eingeschraenkt": "Ordner auf Abteilungen eingeschränkt",
    "dateneigentuemer.geaendert": "Dateneigentümer geändert",
    "dateneigentuemer.geloescht": "Dateneigentümer-Eintrag gelöscht",
    "einstellung.geaendert": "Einstellungen geändert",
    "lizenz.hinterlegt": "Lizenzschlüssel eingetragen",
    "kanal.angelegt": "Teams-Kanal angelegt",
    "kanal.geaendert": "Teams-Kanal geändert",
    "kanal.geloescht": "Teams-Kanal gelöscht",
    "mailvorlage.geaendert": "E-Mail-Vorlage geändert",
    "mailvorlage.zurueckgesetzt": "E-Mail-Vorlage zurückgesetzt",
    "dateneigentuemer.bestaetigt": "Zugriffe vom Dateneigentümer bestätigt",
    "dateneigentuemer.test_an": "Testzustand der Dateneigentümer eingeschaltet",
    "dateneigentuemer.test_aus": "Testzustand der Dateneigentümer beendet",
    # Modul Berechtigungsanträge (bis 0.175.0): Es schreibt nichts mehr, alte Einträge bleiben so lesbar
    "berechtigungsantrag.gestellt": "Berechtigungsantrag gestellt",
    "berechtigungsantrag.entschieden": "Berechtigungsantrag entschieden",
    "berechtigungsantrag.umgesetzt": "Berechtigungsantrag umgesetzt",
    "berechtigungsantrag.konto": "Konto einem Berechtigungsantrag zugeordnet",
    "berechtigungsantrag.gestrichen": "Gruppe aus Berechtigungsantrag gestrichen",
    "berechtigungsantrag.zurueckgezogen": "Berechtigungsantrag zurückgezogen",
    "berechtigungsantrag.geloescht": "Abgeschlossene Berechtigungsanträge gelöscht",
    "antrag.geloescht": "Abgeschlossene Anträge gelöscht",
    "antrag.gestellt": "Antrag gestellt",
    "antrag.entschieden": "Antrag entschieden",
    "antrag.konto": "Konto einem Antrag zugeordnet",
    "antrag.umgesetzt": "Antrag umgesetzt",
    "antrag.gestrichen": "Position aus Antrag gestrichen",
    "antrag.zurueckgezogen": "Antrag zurückgezogen",
    "brett.seite": "Seite des Schwarzen Bretts gespeichert",
    "brett.seite_geloescht": "Seite des Schwarzen Bretts gelöscht",
    "brett.anzeige": "Anzeige des Schwarzen Bretts ohne Anmeldung geändert",
    "massnahme.angelegt": "Maßnahme angelegt",
    "massnahme.stand": "Stand einer Maßnahme geändert",
    "massnahme.geloescht": "Maßnahme gelöscht",
    "organigramm.genehmigung": "Genehmigungsrecht im Organigramm geändert",
    "kenntnisnahme.verlangt": "Kenntnisnahme verlangt",
    "kenntnisnahme.geschlossen": "Kenntnisnahme abgeschlossen",
    "kenntnisnahme.geloescht": "Kenntnisnahme gelöscht",
    "zweifaktor.eingerichtet": "Zwei-Faktor-Anmeldung eingerichtet",
    "zweifaktor.abgeschaltet": "Zwei-Faktor-Anmeldung abgeschaltet",
    "zweifaktor.ersatzcodes": "Ersatzcodes neu erzeugt",
    "zweifaktor.zurueckgesetzt": "Zwei-Faktor-Anmeldung zurückgesetzt",
    "zweifaktor.mailcode": "Code für die Anmeldung per E-Mail gesendet",
    "zweifaktor.schluessel": "Passkey oder Sicherheitsschlüssel hinterlegt",
    "zweifaktor.schluessel_entfernt": "Passkey oder Sicherheitsschlüssel entfernt",
    "sicherung.erstellt": "Sicherung erstellt",
    "sicherung.wiederhergestellt": "Sicherung wiederhergestellt",
    "sicherung.geloescht": "Sicherung gelöscht",
    "sicherung.heruntergeladen": "Sicherung heruntergeladen",
    "sicherung.uebertragen": "Sicherung ans externe Ziel übertragen",
}
PAGE_SIZE = 200
CSV_MAX = 100_000


def _actor(user) -> tuple[int | None, str | None]:
    """(ID, Name) des Handelnden; Name None: aus der Tabelle users lesen."""
    if user is None:
        return None, "System"
    if isinstance(user, int):
        return user, None
    return user.id, user.display_name or user.username


async def record(conn: AsyncConnection, event: str, user=None, target: str = "", **detail) -> None:
    """Ereignis festhalten. user: der Handelnde (User oder seine ID), None für das System (Abgleiche, Zeitpläne)
    oder, bei fehlgeschlagener Anmeldung, für Unbekannte (dann actor_name angeben)."""
    if event not in EVENTS:
        raise ValueError(f"unbekanntes Ereignis {event}")
    user_id, actor = _actor(user)
    if user is None and "actor_name" in detail:
        actor = str(detail.pop("actor_name"))[:200]
    detail = {k: v for k, v in detail.items() if v not in (None, "", [], {})}
    ip = client_ip_var.get()
    actor = (await conn.execute(text(
        "INSERT INTO audit_log (user_id, actor, event, target, detail, ip) VALUES ((SELECT id FROM users WHERE id = :u), "
        "COALESCE(CAST(:a AS text), "
        "(SELECT COALESCE(NULLIF(display_name, ''), username) FROM users WHERE id = :u), ''), :e, :t, "
        "CAST(:d AS jsonb), :ip) RETURNING actor"),
        {"u": user_id, "a": actor, "e": event, "t": target[:300], "d": json.dumps(detail, default=str),
         "ip": ip})).scalar_one()
    log.info(EVENTS[event], extra={"event": event, "actor_id": user_id, "actor": actor, "target": target[:300],
                                   "detail": detail, "ip": ip})


async def record_now(engine: AsyncEngine, event: str, user=None, target: str = "", **detail) -> None:
    """Wie record, in einer eigenen Transaktion (wenn der Aufrufer keine offen hat)."""
    async with engine.begin() as conn:
        await record(conn, event, user, target, **detail)


# --- Lesen ----------------------------------------------------------------------------------------

@dataclass
class Filter:
    start: date | None = None
    end: date | None = None
    user_id: int | None = None
    system: bool = False  # nur Einträge ohne Person (Abgleiche, Zeitpläne)
    event: str = ""  # Schlüssel oder Gruppe davor („benutzer“ trifft alle benutzer.*)

    @classmethod
    def parse(cls, start: str = "", end: str = "", person: str = "", event: str = "") -> "Filter":
        def day(value: str) -> date | None:
            try:
                return date.fromisoformat(value) if value else None
            except ValueError:
                return None

        groups = {key.split(".")[0] for key in EVENTS}
        return cls(day(start), day(end), int(person) if is_number(person) else None, person == "system",
                   event if event in EVENTS or event in groups else "")

    def where(self) -> tuple[str, dict]:
        parts, values = [], {}
        if self.start:
            parts.append("l.at >= :start")
            values["start"] = datetime.combine(self.start, datetime.min.time()).astimezone()
        if self.end:
            parts.append("l.at < :end")
            values["end"] = datetime.combine(self.end + timedelta(days=1), datetime.min.time()).astimezone()
        if self.user_id is not None:
            parts.append("l.user_id = :uid")
            values["uid"] = self.user_id
        elif self.system:
            parts.append("l.user_id IS NULL AND l.actor = 'System'")
        if self.event in EVENTS:
            parts.append("l.event = :ev")
            values["ev"] = self.event
        elif self.event:
            parts.append("l.event LIKE :ev")
            values["ev"] = self.event + ".%"
        return (" WHERE " + " AND ".join(parts)) if parts else "", values

    def query(self) -> dict:
        """Für Verweise (weitere Einträge, CSV) mit denselben Filtern."""
        person = "system" if self.system else (str(self.user_id) if self.user_id is not None else "")
        return {k: v for k, v in {"von": self.start.isoformat() if self.start else "",
                                  "bis": self.end.isoformat() if self.end else "",
                                  "person": person, "ereignis": self.event}.items() if v}


SELECT = "SELECT l.id, l.at, l.user_id, l.actor, l.event, l.target, l.detail, l.ip FROM audit_log l"


async def entries(conn: AsyncConnection, f: Filter, before: int | None = None, limit: int = PAGE_SIZE) -> list:
    where, values = f.where()
    if before is not None:
        where += (" AND " if where else " WHERE ") + "l.id < :before"
        values["before"] = before
    return (await conn.execute(text(f"{SELECT}{where} ORDER BY l.id DESC LIMIT :lim"),
                               {**values, "lim": limit})).all()


def describe(detail: dict, lang: str = "de") -> str:
    """Einzelheiten lesbar, für Seite und CSV. Englisch: die Namen der Angaben und feste Werte; was jemand
    eingegeben hat (Namen, Adressen), bleibt, wie es ist."""
    parts = []
    for key, value in (detail or {}).items():
        if isinstance(value, list):
            value = ", ".join(str(v) for v in value)
        elif isinstance(value, bool):
            value = i18n.t("ja" if value else "nein", lang)
        elif isinstance(value, str):
            value = i18n.t(value, lang)
        parts.append(f"{i18n.audit_key(key) if lang == 'en' else key}: {value}")
    return " · ".join(parts)


async def as_csv(conn: AsyncConnection, f: Filter, lang: str = "de") -> str:
    rows = await entries(conn, f, limit=CSV_MAX)
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    writer.writerow([i18n.t(head, lang) for head in ("Zeitpunkt", "Person", "Ereignis", "Schlüssel", "Objekt",
                                                     "Einzelheiten", "Adresse")])
    for r in rows:
        # Person und Objekt können von außen stammen (der Name eines abgewiesenen Anmeldeversuchs steht in beiden)
        writer.writerow([r.at.astimezone().isoformat(timespec="seconds"), cell(r.actor),
                         i18n.t(EVENTS.get(r.event, r.event), lang), r.event, cell(r.target),
                         cell(describe(r.detail, lang)), cell(r.ip)])
    return "﻿" + out.getvalue()  # BOM: Excel erkennt sonst die Umlaute nicht


async def prune(conn: AsyncConnection, days: int) -> int:
    """Einträge älter als days Tage löschen (Wartung). 0: nie."""
    if days <= 0:
        return 0
    return (await conn.execute(text("DELETE FROM audit_log WHERE at < now() - make_interval(days => :d)"),
                               {"d": days})).rowcount
