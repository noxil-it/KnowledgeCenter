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


TABS: tuple[Tab, ...] = (
    Tab("quellen", "Quellen", ("m365dateien",), ("freigaben", "freigabe-neu")),
    Tab("anmeldung", "Anmeldung", ("allgemein", "oidc", "ldap", "kerberos"), ("m365einrichten",)),
    Tab("organigramm", "Organigramm", ("organigramm",)),
    Tab("telefonliste", "Telefonliste", href="/verwaltung/telefonliste"),
    Tab("dateneigentuemer", "Dateneigentümer", ("dateneigentuemer",)),
    Tab("mitteilungen", "Mitteilungen", ("mitteilungen", "email"), ("teams",)),
    Tab("ki", "KI", ("ki",)),
    Tab("sicherheit", "Sicherheit", ("virenschutz", "zweifaktor")),
)
TABS_BY_KEY = {tab.key: tab for tab in TABS}
# Sprungmarke -> Reiter, auf dem sie steht
ANCHOR_TABS = {anchor: tab.key for tab in TABS for anchor in (*tab.areas, *tab.anchors)}


def connection_url(anchor: str) -> str:
    """Adresse eines Abschnitts der Anbindungen (Bereich oder Sprungmarke): der Reiter, auf dem er steht."""
    return f"{CONNECTIONS}?tab={ANCHOR_TABS[anchor]}#{anchor}"
