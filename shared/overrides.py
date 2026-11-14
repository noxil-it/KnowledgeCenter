"""Einstellungen aus der Datenbank (Tabelle settings) über die Werte aus .env legen.

.env liefert die Startwerte. Was ein Administrator in der Verwaltung speichert, steht in der Datenbank und gilt
dann statt des Werts aus .env. Kennwörter und Schlüssel liegen dort verschlüsselt (siehe secretbox).
"""

import logging

from pydantic import BaseModel, TypeAdapter, ValidationError

from shared.secretbox import SecretBox, SecretError

log = logging.getLogger("kc.settings")


def decode_rows(rows, box: SecretBox, keys: set[str] | None = None) -> dict[str, str]:
    """Zeilen (key, value, secret) in Klartext. Nicht lesbare Geheimnisse werden ausgelassen: Dann gilt .env."""
    values: dict[str, str] = {}
    for key, value, secret in rows:
        if keys is not None and key not in keys:
            continue
        if secret and value:
            try:
                value = box.decrypt(value)
            except SecretError as exc:
                log.error("Gespeicherte Einstellung nicht lesbar, es gilt der Wert aus .env",
                          extra={"key": key, "grund": str(exc)})
                continue
        values[key] = value
    return values


def coerce(model: type[BaseModel], key: str, raw: str):
    """Text aus Formular oder Datenbank in den Typ des Felds umwandeln. ValueError mit Meldung, wenn das nicht geht."""
    field = model.model_fields.get(key)
    if field is None:
        raise ValueError(f"Unbekannte Einstellung {key}")
    try:
        return TypeAdapter(field.annotation).validate_python(raw.strip() if isinstance(raw, str) else raw)
    except ValidationError:
        raise ValueError(f"Ungültiger Wert für {key}") from None


def apply[M: BaseModel](settings: M, values: dict[str, str]) -> M:
    """Eine Kopie der Einstellungen mit den Werten aus der Datenbank. Ungültige Werte werden ausgelassen."""
    update = {}
    for key, raw in values.items():
        try:
            update[key] = coerce(type(settings), key, raw)
        except ValueError as exc:
            log.error("Gespeicherte Einstellung ungültig, es gilt der Wert aus .env", extra={"key": key, "grund": str(exc)})
    return settings.model_copy(update=update)
