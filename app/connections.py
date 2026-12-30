"""Verwaltung › Anbindungen: die Reiter der Seite und die Adressen ihrer Abschnitte.

Eigenes Modul ohne Abhängigkeiten, damit jede Stelle auf einen Abschnitt verweisen kann (Übersicht, Mitteilungen,
Organigramm), ohne die Einstellungen zu laden. Die Bereiche (Area) selbst stehen in app.admin_settings."""

from dataclasses import dataclass

CONNECTIONS = "/verwaltung/anbindungen"


@dataclass(frozen=True)
class Tab:
    """Reiter der Seite Anbindungen: zeigt Bereiche (Area) und weitere Abschnitte mit eigener Sprungmarke."""

    key: str
    title: str
    areas: tuple[str, ...] = ()
    anchors: tuple[str, ...] = ()
    href: str = ""  # eigene Seite statt eines Reiters von Anbindungen

    @property
    def url(self) -> str:
        return self.href or f"{CONNECTIONS}?tab={self.key}"


# Der erste Reiter öffnet sich ohne Angabe. „Allgemein“ trägt, was mehrere Funktionen brauchen (Adresse in Verweisen,
# E-Mail für Mitteilungen und Anmeldecodes, Virenprüfung aller Uploads).
TABS: tuple[Tab, ...] = (
    Tab("allgemein", "Allgemein", ("allgemein", "email", "virenschutz")),
    Tab("quellen", "Quellen", ("m365dateien",), ("freigaben", "freigabe-neu")),
    Tab("anmeldung", "Anmeldung", ("oidc", "ldap", "kerberos", "konten", "zweifaktor"), ("m365einrichten",)),
    Tab("organigramm", "Organigramm", ("organigramm",)),
    Tab("telefonliste", "Telefonliste", href="/verwaltung/telefonliste"),
    Tab("intranet", "Intranet", ("intranet",)),
    Tab("dateneigentuemer", "Dateneigentümer", ("dateneigentuemer",)),
    # Gruppen der Verzeichnisse für Anträge (C-302); darunter, was nur das Modul Berechtigungsanträge braucht
    Tab("berechtigungsgruppen", "Berechtigungsgruppen", ("berechtigungsgruppen", "berechtigungsantraege")),
    Tab("itinfrastruktur", "IT-Infrastruktur", ("itinfrastruktur",)),
    Tab("mitteilungen", "Mitteilungen", ("mitteilungen",), ("vorlagen", "teams")),
    Tab("ki", "KI", ("ki",)),
)
TABS_BY_KEY = {tab.key: tab for tab in TABS}
TABS_BY_KEY["berechtigungsantraege"] = TABS_BY_KEY["berechtigungsgruppen"]  # Name des Reiters bis 0.172.1
# Sprungmarke -> Reiter, auf dem sie steht
ANCHOR_TABS = {anchor: tab.key for tab in TABS for anchor in (*tab.areas, *tab.anchors)}


def connection_url(anchor: str) -> str:
    """Adresse eines Abschnitts der Anbindungen (Bereich oder Sprungmarke): der Reiter, auf dem er steht."""
    return f"{CONNECTIONS}?tab={ANCHOR_TABS[anchor]}#{anchor}"
