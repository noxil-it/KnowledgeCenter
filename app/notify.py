"""Mitteilungen an Benutzer: in der Anwendung und, wenn ein Mailserver eingetragen ist, per E-Mail.

Eine Mitteilung entsteht immer in der Datenbank. Der E-Mail-Versand läuft danach getrennt
(deliver_pending_mails) und vermerkt sein Ergebnis an der Mitteilung; schlägt er fehl, bleibt die
Mitteilung in der Anwendung sichtbar.

Für die Einrichtung lässt sich beides für alle abschalten (NOTIFY_MODE, Verwaltung › Anbindungen › Mitteilungen):
ohne E-Mail oder ganz aus. Der Stand gilt für den Prozess und wird mit den Einstellungen gesetzt (set_mode).
"""

import asyncio
import json
import logging
import re
import smtplib
from email.message import EmailMessage

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app import mailhtml, mailtemplates
from app.config import Settings
from shared import tls

log = logging.getLogger("kc.notify")

# Schalter für alle: an | ohne_mail (Mitteilungen nur in der Anwendung) | aus (nichts entsteht, nichts geht hinaus)
ON, NO_MAIL, OFF = "an", "ohne_mail", "aus"
MODES = ((ON, "An: in der Anwendung und per E-Mail"), (NO_MAIL, "Ohne E-Mail: nur in der Anwendung"),
         (OFF, "Aus: keine Mitteilungen, E-Mails und Teams-Karten"))
_mode = ON


def set_mode(mode: str) -> None:
    """Beim Laden der Einstellungen (app.admin_settings.rebuild_services). Unbekanntes gilt als an."""
    global _mode
    _mode = mode if mode in (NO_MAIL, OFF) else ON


def muted() -> bool:
    """Ganz aus: Es entstehen keine Mitteilungen und keine Teams-Karten."""
    return _mode == OFF


def mail_off() -> bool:
    """Zu Mitteilungen geht keine E-Mail hinaus (ohne E-Mail oder ganz aus)."""
    return _mode != ON


async def add_notification(conn: AsyncConnection, user_id: int, kind: str, title: str, body: str = "",
                           link: str | None = None, *, always: bool = False, template: str = "",
                           data: dict[str, str] | None = None) -> int | None:
    """Mitteilung anlegen; liefert ihre Nummer. Sind Mitteilungen abgeschaltet, entsteht keine (None), außer mit
    always (Testmitteilung der Verwaltung). template: Ereignis für die E-Mail-Vorlage, wenn die Art mehrere deckt;
    data: Werte der eigenen Platzhalter des Ereignisses (app.mailtemplates)."""
    if muted() and not always:
        return None
    return (
        await conn.execute(
            text("INSERT INTO notifications (user_id, kind, title, body, link, template, data) "
                 "VALUES (:u, :k, :t, :b, :l, :tpl, CAST(:d AS jsonb)) RETURNING id"),
            {"u": user_id, "k": kind, "t": title, "b": body, "l": link, "tpl": template,
             "d": json.dumps(data or {}, ensure_ascii=False)},
        )
    ).scalar_one()


async def list_notifications(conn: AsyncConnection, user_id: int, limit: int = 100) -> list:
    result = await conn.execute(
        text("SELECT id, kind, title, body, link, created_at, read_at FROM notifications WHERE user_id = :u "
             "ORDER BY (read_at IS NULL) DESC, created_at DESC, id DESC LIMIT :limit"),
        {"u": user_id, "limit": limit},
    )
    return result.mappings().all()


async def mark_read(conn: AsyncConnection, user_id: int, notification_id: int | None = None) -> None:
    """Eine Mitteilung oder (ohne ID) alle Mitteilungen des Benutzers als gelesen vermerken."""
    await conn.execute(
        text("UPDATE notifications SET read_at = now() WHERE user_id = :u AND read_at IS NULL "
             "AND (CAST(:id AS bigint) IS NULL OR id = :id)"),
        {"u": user_id, "id": notification_id},
    )


class Mailer:
    """Versand über SMTP. Ohne SMTP_HOST ist der Versand aus."""

    def __init__(self, settings: Settings):
        self.settings = settings

    @property
    def enabled(self) -> bool:
        return bool(self.settings.smtp_host and self.settings.smtp_from)

    def _open(self) -> smtplib.SMTP:
        """Verbinden, verschlüsseln und anmelden, wie eingestellt."""
        s = self.settings
        context = tls.context()  # bekannte und eigene Zertifizierungsstellen
        if s.smtp_ssl:
            server = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=s.smtp_timeout_s, context=context)
        else:
            server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=s.smtp_timeout_s)
        try:
            if not s.smtp_ssl and s.smtp_starttls:
                server.starttls(context=context)
            if s.smtp_user:
                server.login(s.smtp_user, s.smtp_password)
        except Exception:
            server.close()
            raise
        return server

    def send(self, to: str, subject: str, body: str, *, highlight: str = "") -> None:
        """Als multipart/alternative: der Text und daraus das HTML im eingestellten Design (app/mailhtml.py).
        highlight: ein Wert, den das HTML groß zeigt (Code der Anmeldung)."""
        if not single_address(to):
            raise ValueError("keine einzelne E-Mail-Adresse")
        message = build_message(self.settings, to, subject, body, highlight=highlight)
        with self._open() as server:
            server.send_message(message, to_addrs=[to])  # genau ein Empfänger, gleich was im Kopf steht

    def check(self) -> None:
        """Verbinden und anmelden, ohne etwas zu verschicken (Verbindungstest in der Verwaltung)."""
        with self._open() as server:
            server.noop()


_ADDRESS = re.compile(r"[^\s@,;:<>()\[\]\\\"]+@[^\s@,;:<>()\[\]\\\"]+")


def single_address(value: str) -> bool:
    """Genau eine E-Mail-Adresse: keine Liste („a@x, b@y“), kein Anzeigename, keine Leer- oder Steuerzeichen. Mit
    einer Liste im Feld des Kontos gingen dessen Mitteilungen sonst an beliebige weitere Empfänger (C-178)."""
    return len(value) <= 254 and value.isprintable() and _ADDRESS.fullmatch(value) is not None


def build_message(settings: Settings, to: str, subject: str, body: str, *, highlight: str = "") -> EmailMessage:
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = settings.smtp_from, to, subject
    # Text-Teil ohne Auszeichnung (C-173); der Schluss für alle E-Mails aus derselben Einstellung wie im HTML (C-174)
    message.set_content(mailtemplates.with_footer(mailtemplates.plain(body), settings.mail_footer))
    message.add_alternative(mailhtml.render(body, subject, settings, highlight=highlight, with_logo=True),
                            subtype="html")
    # Logo als Inline-Anhang am HTML-Teil (multipart/related), nicht aus dem Netz und nicht als data:-Adresse
    message.get_payload()[1].add_related(mailhtml.logo(), maintype="image", subtype="png",
                                         cid=f"<{mailhtml.LOGO_CID}>", filename="logo.png", disposition="inline")
    return message


def smtp_reason(exc: Exception) -> str:
    """Grund eines fehlgeschlagenen Versands für die Verwaltung, ohne Kennwort (Antworten des Servers enthalten keins)."""
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return "Der Server lehnt Benutzer oder Kennwort ab."
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return f"Der Server nimmt den Absender nicht an ({exc.smtp_code} {_text(exc.smtp_error)}). Oft muss der " \
               "Absender dem Benutzer entsprechen."
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        reasons = "; ".join(f"{code} {_text(msg)}" for code, msg in exc.recipients.values())
        return f"Der Server nimmt die Empfängeradresse nicht an ({reasons})."
    if isinstance(exc, smtplib.SMTPResponseException):
        return f"Der Server antwortet {exc.smtp_code} {_text(exc.smtp_error)}."
    if isinstance(exc, (TimeoutError, OSError)) and not isinstance(exc, smtplib.SMTPException):
        return f"Der Server ist nicht erreichbar ({type(exc).__name__}: {str(exc)[:120]})."
    return f"{type(exc).__name__}: {str(exc)[:160]}"


def _text(value) -> str:
    return (value.decode(errors="replace") if isinstance(value, bytes) else str(value))[:200]


def mail_text(settings: Settings, title: str, body: str, link: str | None) -> str:
    """Text der E-Mail nach der eingebauten Vorgabe (ohne angepasste Vorlagen)."""
    return mailtemplates.render({}, settings.app_base_url, kind=mailtemplates.GENERAL, title=title, body=body,
                                link=link)[1]


# Für Tests und Beispiele reservierte Endungen (RFC 2606): dorthin geht nie eine E-Mail
RESERVED_DOMAINS = (".invalid", ".example", ".test", ".localhost")


async def deliver_pending_mails(engine: AsyncEngine, mailer: Mailer, settings: Settings) -> dict[str, int]:
    """Für Mitteilungen ohne Versandvermerk eine E-Mail schicken. Liefert die Zahl je Ergebnis. Ist der Versand
    abgeschaltet, bekommen sie den Vermerk „übersprungen“: Nach dem Einschalten wird nichts nachgeschickt."""
    counts = {"sent": 0, "failed": 0, "skipped": 0}
    async with engine.connect() as conn:
        pending = (
            await conn.execute(
                text("SELECT n.id, n.kind, n.template, n.data, n.title, n.body, n.link, u.email, u.active, "
                     "u.display_name FROM notifications n JOIN users u ON u.id = n.user_id "
                     "WHERE n.mail_status IS NULL ORDER BY n.id LIMIT 200")
            )
        ).all()
        templates = await mailtemplates.stored_templates(conn) if pending else {}
    for row in pending:
        if (mail_off() or not mailer.enabled or not row.email or not row.active
                or row.email.lower().endswith(RESERVED_DOMAINS)):
            status = "skipped"
        else:
            try:
                subject, content = mailtemplates.render(
                    templates, settings.app_base_url, kind=row.kind, template=row.template, title=row.title,
                    body=row.body, link=row.link, recipient=row.display_name or "", data=row.data)
                await asyncio.to_thread(mailer.send, row.email, subject, content)
                status = "sent"
            except Exception as exc:  # Empfänger und Inhalt gehören nicht ins Log
                log.warning("E-Mail nicht verschickt", extra={"notification_id": row.id, "error_type": type(exc).__name__})
                status = "failed"
        counts[status] += 1
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE notifications SET mail_status = :s, mailed_at = now() WHERE id = :id AND mail_status IS NULL"),
                {"s": status, "id": row.id},
            )
    return counts
