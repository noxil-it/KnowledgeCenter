"""Code per E-Mail als Ersatz beim zweiten Schritt der Anmeldung (C-67).

Fehlen Telefon und Schlüssel, schickt die Anmeldung auf Wunsch einen Code an die E-Mail-Adresse des Kontos. Er
ersetzt den zweiten Faktor für diese eine Anmeldung: Das Kennwort war schon richtig. Der Schutz des Kontos ist
damit so gut wie der des Postfachs; deshalb lässt sich der Weg abschalten (`totp_mail_fallback`).

Ein Code gilt wenige Minuten, genau einmal und nur für die Anmeldung, die ihn angefordert hat. Gemerkt wird er im
Arbeitsspeicher des App-Prozesses, als Prüfsumme. Fehlversuche zählt die Sperre der Anmeldung mit.
"""

import hashlib
import hmac
import secrets
import time
from collections.abc import Callable

from app.digits import is_number
from app.notify import RESERVED_DOMAINS

CODE_SECONDS = 600
DIGITS = 6
MAX_MAILS = 3  # so viele Codes je Konto …
WINDOW_SECONDS = 900  # … in dieser Zeit


def _hash(code: str) -> str:
    return hashlib.sha256("".join(ch for ch in code if is_number(ch)).encode()).hexdigest()


def usable(email: str | None) -> bool:
    """An diese Adresse kann ein Code gehen (für Tests reservierte Endungen bekommen nie eine E-Mail)."""
    return bool(email) and "@" in email and not email.lower().endswith(RESERVED_DOMAINS)


def masked(email: str) -> str:
    """Die Adresse für die Seite, ohne sie ganz zu verraten: a…@firma.de."""
    name, _, domain = email.partition("@")
    return f"{name[:1]}…@{domain}"


def mail_text(code: str) -> tuple[str, str]:
    minutes = CODE_SECONDS // 60
    return "Ihr Code für die Anmeldung", "\n".join((
        f"Ihr Code für die Anmeldung: {code}", "",
        f"Er gilt {minutes} Minuten und nur einmal.", "",
        "Wenn Sie sich nicht gerade anmelden, kennt jemand Ihr Kennwort: Bitte ändern Sie es und geben Sie den "
        "Code nicht weiter."))  # den Schluss hängt der Versand an (C-174)


class MailCodes:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self._codes: dict[str, tuple[str, float]] = {}  # Anmeldung → (Prüfsumme, gültig bis)
        self._sent: dict[int, list[float]] = {}  # Konto → Zeitpunkte der letzten Codes

    def may_send(self, user_id: int) -> bool:
        now = self.clock()
        recent = [t for t in self._sent.get(user_id, []) if now - t < WINDOW_SECONDS]
        self._sent[user_id] = recent
        return len(recent) < MAX_MAILS

    def issue(self, login: str, user_id: int) -> str:
        """Neuer Code für diese Anmeldung; ein früherer gilt nicht mehr."""
        now = self.clock()
        for key in [k for k, (_, until) in self._codes.items() if until < now]:
            del self._codes[key]
        if len(self._codes) > 5000:
            self._codes.clear()
        code = "".join(secrets.choice("0123456789") for _ in range(DIGITS))
        self._codes[login] = (_hash(code), now + CODE_SECONDS)
        self._sent.setdefault(user_id, []).append(now)
        return code

    def drop(self, login: str) -> None:
        self._codes.pop(login, None)

    def check(self, login: str, code: str) -> bool:
        """Passt der Code zu dieser Anmeldung, ist er damit verbraucht."""
        stored, until = self._codes.get(login, ("", 0.0))
        if not stored or until < self.clock() or not hmac.compare_digest(stored, _hash(code)):
            return False
        del self._codes[login]
        return True
