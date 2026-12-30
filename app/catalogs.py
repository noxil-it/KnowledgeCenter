"""Kataloge: die eigene Datengrundlage der „Auswahl mit Zuständigen“ in Antragsformularen (C-266).

Ein Katalog ist eine Liste von Einträgen (Geräte, Programme, Schlüssel, Artikel eines internen Shops), jeder mit
Bezeichnung, Rubrik, Beschreibung und dem Konto, das über ihn entscheidet. Er wird einmal gepflegt und lässt sich
in jedem Antragsformular als Quelle einer Frage „Auswahl mit Zuständigen“ wählen (Quelle `katalog`, `catalog_id` in
der config der Frage; im Baukasten `katalog:<Nummer>`).

- Die Frage zeigt immer den Katalog von jetzt: Wer einen Eintrag ergänzt oder herausnimmt, ändert damit jedes
  Formular, das den Katalog verwendet – auch ein gesendetes. Ein gestellter Antrag behält, was beim Absenden galt
  (Bezeichnung, Rubrik, Zuständige stehen an der Position, `form_items`).
- Zuständig ist das Konto am Eintrag, sonst das des Katalogs („Zuständig, wenn am Eintrag niemand steht“), sonst
  niemand – dann handelt, wem das Antragsformular gehört (app/flows.py).
- Ein Eintrag, der nicht mehr zur Wahl stehen soll, wird ausgeschaltet statt gelöscht; löschen geht auch.
- Für einen internen Shop führt ein Katalog auf Wunsch Preise, Mengen und Bilder (C-267, C-268): Preis je Eintrag
  (in Cent gespeichert, eine Währung je Katalog), Höchstmenge je Eintrag (leer: bis QUANTITY_MAX, 1: nur einmal)
  und ein Bild je Eintrag (catalog_images, in der Datenbank). Jedes davon ist ein Feld, das man dem Katalog
  hinzufügt (C-278: catalog_fields mit kind preis, menge, bild – je höchstens eines; SHOP_KINDS). Die Werte stehen
  in eigenen Spalten des Eintrags; catalogs.with_prices / with_quantities / with_images setzt das Speichern aus
  den Feldern. Ohne das Feld sind seine Werte gelöscht. Die Position eines Antrags behält Menge, Einzelpreis und
  Währung.
- Ein Bild wird gleich beim Wählen hochgeladen und gehört erst mit dem Speichern zu seinem Eintrag; was danach an
  keinem Eintrag hängt, löscht das Speichern.
- Eigene Felder (C-272): Ein Katalog führt beliebige eigene Angaben je Eintrag (catalog_fields: Text, Zahl,
  Auswahl aus festen Werten, Ja / Nein). Die Werte stehen am Eintrag
  (catalog_entries.data, nach Nummer des Felds); die Position eines Antrags behält, was beim Absenden dort stand
  (form_items.fields). „Im Antrag zeigen“ aus: Das Feld steht nur im Katalog und für Bedingungen im Ablauf bereit
  (app/flows.py). Wird ein Feld gelöscht, sind seine Werte gelöscht.
- Kataloge gehören allen, die Kataloge pflegen dürfen (Recht `catalogs.edit`, C-281): Jeder von ihnen sieht,
  verwendet und ändert jeden Katalog. Ein Katalog, den ein Antragsformular verwendet, lässt sich nicht löschen.
"""

import json
import re
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import conditions
from app.digits import is_number

SOURCE = "katalog"
PREFIX = "katalog:"  # so steht die Quelle im Baukasten: katalog:<Nummer>
NAME, DESCRIPTION = 120, 500
ENTRY, CATEGORY, ENTRY_TEXT = 120, 80, 300  # Bezeichnung (wie eine Position des Antrags), Rubrik, Beschreibung
MAX_ENTRIES = 500
MAX_CATALOGS = 200
SEARCH_FROM = 13  # ab so vielen Einträgen hat die Auswahl im Antrag ein Suchfeld
PRICE_MAX = 100_000_000  # in Cent: eine Million
QUANTITY_MAX = 999
CURRENCY = 8
IMAGE_MAX = 1 << 20  # die Seite verkleinert ein Bild vor dem Hochladen (app.js, kcCatalog); größer kommt nichts an
IMAGE_TYPES = ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"), (b"GIF87a", "image/gif"),
               (b"GIF89a", "image/gif"))
LOOSE_IMAGES = 100  # so viele Bilder darf ein Katalog haben, die (noch) an keinem Eintrag hängen
IMAGES = PAGE = "/antraege/kataloge"
RIGHT = "catalogs.edit"  # Kataloge pflegen (C-281); lesen kann sie, wer Antragsformulare baut
FIELD_KINDS = (("text", "Text"), ("zahl", "Zahl"), ("datum", "Datum"), ("auswahl", "Auswahl"), ("janein", "Ja / Nein"),
               ("preis", "Preis"), ("menge", "Menge"), ("bild", "Bild"))
# Preis, Menge, Bild (C-278): je höchstens ein Feld im Katalog, die Werte in eigenen Spalten des Eintrags. Wonach
# sich im Ablauf fragen lässt und was am Eintrag im Antrag steht, sind nur die übrigen, die eigenen Felder (_OWN).
SHOP_KINDS = ("preis", "menge", "bild")
SHOP_NAMES = {"preis": "Preis", "menge": "Höchstmenge", "bild": "Bild"}  # so heißt das Feld, wenn es keinen Namen hat
_OWN = "kind NOT IN ('preis', 'menge', 'bild')"
FIELD_NAME, FIELD_TEXT, FIELD_OPTION = 40, 200, 60
MAX_FIELDS, MAX_OPTIONS = 15, 30

# Fragen, die einen Katalog verwenden (c: die Nummer des Katalogs)
_USES = ("q.kind = 'eintraege' AND q.config ->> 'source' = 'katalog' "
         "AND q.config ->> 'catalog_id' = CAST({c} AS text)")


class CatalogError(ValueError):
    """Ungültige Eingabe, mit einer Meldung für die Oberfläche."""


def _line(value, limit: int) -> str:
    return " ".join(str(value or "").replace("\x00", "").split())[:limit]


def _account(value) -> int | None:
    return int(value) if is_number(str(value)) and int(value) > 0 else None


def parse_price(value, *, total: bool = False) -> int | None:
    """Ein Preis, wie man ihn tippt (12 · 12,5 · 1.234,50 · 1,234.50), in Cent; None: keiner. CatalogError: nicht
    lesbar. Stehen Punkt und Komma da, trennt das letzte die Cent; ein einzelnes Zeichen vor genau drei Ziffern
    trennt Tausender. Nur die Ziffern 0–9: Ziffern anderer Schriften sind kein Preis. total: Der Betrag ist eine
    Summe (die, ab der ein Schritt gilt: app/flows.py), die Meldung nennt ihn so."""
    raw = re.sub(r"[\s\u00a0\u202f'’]", "", str(value if value is not None else ""))
    if not raw:
        return None
    shown = str(value).strip()[:20]
    unreadable = CatalogError(f"Die Summe „{shown}“ ist nicht lesbar." if total else f"Der Preis „{shown}“ ist nicht lesbar.")
    if len(raw) > 20 or not re.fullmatch(r"[0-9][0-9.,]*", raw):
        raise unreadable
    last = max(raw.rfind(","), raw.rfind("."))
    kinds = {c for c in raw if c in ".,"}
    whole, cents = raw, ""
    if last >= 0 and not (len(kinds) == 1 and (raw.count(raw[last]) > 1 or len(raw) - last - 1 == 3)):
        whole, cents = raw[:last], raw[last + 1:]
    if not re.fullmatch(r"[0-9]{1,3}([.,][0-9]{3})+|[0-9]+", whole) or not re.fullmatch(r"[0-9]{0,2}", cents):
        raise unreadable
    amount = int(re.sub(r"[.,]", "", whole)) * 100 + int(cents.ljust(2, "0") or 0)
    if amount > PRICE_MAX:
        raise CatalogError(f"Eine Summe ist höchstens {money(PRICE_MAX)}." if total
                           else f"Ein Preis ist höchstens {money(PRICE_MAX)}.")
    return amount


def parse_number(value) -> str | None:
    """Eine Zahl, wie man sie tippt (12 · 12,5 · 1.234,5 · -3), als "1234.5"; None: keine. CatalogError: nicht
    lesbar. Punkt und Komma wie bei parse_price: Ein einzelnes Zeichen vor genau drei Ziffern trennt Tausender –
    außer nach einer Null (0,125). Höchstens zwölf Stellen vor und vier nach dem Komma."""
    raw = re.sub(r"[\s\u00a0\u202f'’]", "", str(value if value is not None else ""))
    if not raw:
        return None
    unreadable = CatalogError(f"Die Zahl „{str(value).strip()[:20]}“ ist nicht lesbar.")
    sign, digits = ("-", raw[1:]) if raw.startswith("-") else ("", raw)
    if len(digits) > 20 or not re.fullmatch(r"[0-9][0-9.,]*", digits):
        raise unreadable
    last = max(digits.rfind(","), digits.rfind("."))
    kinds = {c for c in digits if c in ".,"}
    thousands = len(kinds) == 1 and (digits.count(digits[last]) > 1
                                     or (len(digits) - last - 1 == 3 and digits[:last] != "0"))
    whole, part = (digits[:last], digits[last + 1:]) if last >= 0 and not thousands else (digits, "")
    plain = re.sub(r"[.,]", "", whole)
    if (not re.fullmatch(r"[0-9]{1,3}([.,][0-9]{3})+|[0-9]+", whole) or not re.fullmatch(r"[0-9]{0,4}", part)
            or len(plain) > 12):
        raise unreadable
    number = Decimal(f"{sign}{plain}.{part or 0}")
    return format(number.normalize(), "f") if number else "0"


def number_text(value, english: bool = False) -> str:
    """Eine gespeicherte Zahl ("1234.5"), wie sie auf der Seite steht: 1234,5."""
    return str(value if value is not None else "") if english else str(value if value is not None else "").replace(".", ",")


def field_text(field: dict, english: bool = False) -> str:
    """Der Wert eines eigenen Felds an einem Eintrag oder einer Position, wie er auf der Seite steht."""
    if field["kind"] == "janein":
        return ("Yes" if field["value"] else "No") if english else ("Ja" if field["value"] else "Nein")
    if field["kind"] == "datum":
        return date_text(field["value"])
    return number_text(field["value"], english) if field["kind"] == "zahl" else str(field["value"])


def date_text(value) -> str:
    """Ein gespeichertes Datum (JJJJ-MM-TT), wie es auf der Seite steht: TT.MM.JJJJ."""
    found = conditions.day(str(value if value is not None else ""))
    return f"{found:%d.%m.%Y}" if found else str(value if value is not None else "")


def money(cents: int | None, currency: str = "", english: bool = False) -> str:
    """1.234,50 € (englische Oberfläche: 1,234.50 €); leer ohne Betrag."""
    if cents is None:
        return ""
    number = f"{cents // 100:,}.{cents % 100:02d}"
    if not english:
        number = number.translate(str.maketrans(",.", ".,"))
    return f"{number}\u00a0{currency}".strip()


def price_field(cents: int | None) -> str:
    """Der Preis, wie er im Feld der Katalog-Seite steht (1234,50)."""
    return "" if cents is None else f"{cents // 100},{cents % 100:02d}"


def image_type(data: bytes) -> str | None:
    """Bildart am Anfang der Datei (PNG, JPEG, GIF, WebP). SVG wird nicht angenommen: Es kann Skripte tragen."""
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return next((kind for magic, kind in IMAGE_TYPES if data.startswith(magic)), None)


def image_url(image_id: int | None) -> str:
    return f"{IMAGES}/bild/{image_id}" if image_id else ""


def from_builder(source) -> int | None:
    """Die Nummer des Katalogs aus der Quelle, wie der Baukasten sie nennt (katalog:7); None: keine solche."""
    rest = str(source or "")[len(PREFIX):] if str(source or "").startswith(PREFIX) else ""
    return int(rest) if is_number(rest) and int(rest) > 0 else None


async def listing(conn: AsyncConnection) -> list[dict]:
    """Alle Kataloge für die Übersicht: id, name, description, entries (zur Wahl), off (ausgeschaltet), forms
    (Antragsformulare, die ihn verwenden)."""
    return [dict(r) for r in (await conn.execute(text(
        "SELECT c.id, c.name, c.description, "
        "(SELECT count(*) FROM catalog_entries e WHERE e.catalog_id = c.id AND e.active) AS entries, "
        "(SELECT count(*) FROM catalog_entries e WHERE e.catalog_id = c.id AND NOT e.active) AS off, "
        f"(SELECT count(DISTINCT q.form_id) FROM form_questions q WHERE {_USES.format(c='c.id')}) AS forms "
        "FROM catalogs c ORDER BY lower(c.name), c.id"))).mappings()]


async def names(conn: AsyncConnection) -> list[dict]:
    """Die Kataloge zur Wahl im Baukasten: id, name, with_prices, currency, fields (eigene Felder: id, name, kind,
    options)."""
    found = [{**r, "fields": []} for r in (await conn.execute(text(
        "SELECT id, name, with_prices, currency FROM catalogs ORDER BY lower(name), id"))).mappings()]
    by_id = {c["id"]: c for c in found}
    for row in (await conn.execute(text(
            f"SELECT id, catalog_id, name, kind, options FROM catalog_fields WHERE {_OWN} ORDER BY position, id"))).mappings():
        by_id[row["catalog_id"]]["fields"].append({k: row[k] for k in ("id", "name", "kind", "options")})
    return found


def _used(questions: list[dict]) -> list[int]:
    return [q["config"]["catalog_id"] for q in questions
            if (q.get("config") or {}).get("source") == SOURCE and q["config"].get("catalog_id")]


async def field_ids(conn: AsyncConnection, questions: list[dict]) -> set[int]:
    """Die eigenen Felder der Kataloge, die diese Fragen anbieten."""
    ids = _used(questions)
    return set((await conn.execute(text(f"SELECT id FROM catalog_fields WHERE catalog_id = ANY(:i) AND {_OWN}"),
                                   {"i": ids})).scalars()) if ids else set()


async def priced(conn: AsyncConnection, questions: list[dict]) -> bool:
    """Eine dieser Fragen bietet einen Katalog mit Preisen an: Nur dann hat ein Antrag eine Summe."""
    ids = _used(questions)
    return bool(ids) and (await conn.execute(text(
        "SELECT EXISTS (SELECT 1 FROM catalogs WHERE id = ANY(:i) AND with_prices)"), {"i": ids})).scalar_one()


async def known(conn: AsyncConnection, ids: list[int]) -> set[int]:
    """Welche dieser Kataloge es gibt."""
    return set((await conn.execute(text("SELECT id FROM catalogs WHERE id = ANY(:i)"),
                                   {"i": list(ids)})).scalars()) if ids else set()


async def get(conn: AsyncConnection, catalog_id: int) -> dict | None:
    """Ein Katalog zum Bearbeiten: seine Angaben, fields (alle Felder, auch Preis, Menge, Bild), entries (alle, in
    ihrer Reihenfolge, je mit data: Wert je Nummer des Felds) und forms (id, title der Antragsformulare, die ihn verwenden)."""
    row = (await conn.execute(text(
        "SELECT id, name, description, default_owner_id, with_prices, with_quantities, with_images, currency "
        "FROM catalogs WHERE id = :c"), {"c": catalog_id})).mappings().first()
    if row is None:
        return None
    entries = [dict(r) for r in (await conn.execute(text(
        "SELECT id, name, category, description, owner_id, active, price_cents, max_quantity, image_id, data "
        "FROM catalog_entries WHERE catalog_id = :c ORDER BY position, id"), {"c": catalog_id})).mappings()]
    fields = await _fields(conn, catalog_id)
    used = [dict(r) for r in (await conn.execute(text(
        "SELECT DISTINCT f.id, f.title FROM form_questions q JOIN forms f ON f.id = q.form_id "
        f"WHERE {_USES.format(c=':c')} ORDER BY f.title, f.id"), {"c": catalog_id})).mappings()]
    return {**row, "fields": fields, "entries": entries, "forms": used}


async def _fields(conn: AsyncConnection, catalog_id: int, *, own: bool = False) -> list[dict]:
    """Die Felder eines Katalogs in ihrer Reihenfolge; own: nur die eigenen, ohne Preis, Menge, Bild."""
    return [dict(r) for r in (await conn.execute(text(
        "SELECT id, name, kind, options, shown FROM catalog_fields WHERE catalog_id = :c "
        f"{'AND ' + _OWN if own else ''} ORDER BY position, id"), {"c": catalog_id})).mappings()]


async def create(conn: AsyncConnection, user_id: int) -> int:
    if (await conn.execute(text("SELECT count(*) FROM catalogs"))).scalar_one() >= MAX_CATALOGS:
        raise CatalogError(f"Es gibt höchstens {MAX_CATALOGS} Kataloge.")
    return (await conn.execute(text("INSERT INTO catalogs (name, created_by) VALUES ('Neuer Katalog', :u) RETURNING id"),
                               {"u": user_id})).scalar_one()


def clean_fields(raw: str) -> list[dict]:
    """Felder aus der Seite (JSON) prüfen: id (None: neu), key (unter dem die Seite die Werte der Einträge
    nennt), name, kind, options (nur „Auswahl“; als Liste oder mit Komma getrennt), shown. Preis, Menge und Bild
    gibt es je einmal; sie stehen immer im Antrag."""
    try:
        items = json.loads(raw or "[]")
    except ValueError:
        raise CatalogError("Die Felder sind nicht lesbar.") from None
    if not isinstance(items, list) or any(not isinstance(i, dict) for i in items):
        raise CatalogError("Die Felder sind nicht lesbar.")
    if len(items) > MAX_FIELDS:
        raise CatalogError(f"Ein Katalog hat höchstens {MAX_FIELDS} Felder.")
    found, seen, kinds = [], set(), set()
    for item in items:
        name = _line(item.get("name"), FIELD_NAME)
        if not name:
            raise CatalogError("Jedes Feld braucht einen Namen.")
        if name.casefold() in seen:
            raise CatalogError(f"Das Feld „{name}“ gibt es zweimal.")
        seen.add(name.casefold())
        kind = item.get("kind") if item.get("kind") in dict(FIELD_KINDS) else "text"
        if kind in SHOP_KINDS and kind in kinds:
            raise CatalogError(f"Ein Katalog hat nur ein Feld der Art „{dict(FIELD_KINDS)[kind]}“.")
        kinds.add(kind)
        options = item.get("options")
        if not isinstance(options, list):
            options = re.split(r"[,;\n]", str(options or ""))
        options = list(dict.fromkeys(o for o in (_line(o, FIELD_OPTION) for o in options) if o))[:MAX_OPTIONS]
        if kind == "auswahl" and not options:
            raise CatalogError(f"Das Feld „{name}“ braucht Werte zur Auswahl.")
        found.append({"id": _account(item.get("id")), "key": str(item.get("key") or ""), "name": name, "kind": kind,
                      "options": options if kind == "auswahl" else [],
                      "shown": kind in SHOP_KINDS or bool(item.get("shown", True))})
    return found


def _value(field: dict, value):
    """Der Wert eines Eintrags in einem eigenen Feld; None: keiner. CatalogError: Zahl nicht lesbar."""
    if field["kind"] == "janein":
        return bool(value)
    if field["kind"] == "zahl":
        return parse_number(value)
    if field["kind"] == "datum":
        typed = _line(value, 20)
        if typed and conditions.day(typed) is None:
            raise CatalogError(f"„{field['name']}“: „{typed}“ ist kein Datum.")
        return conditions.day(typed).isoformat() if typed else None
    if field["kind"] == "auswahl":
        return next((o for o in field["options"] if o.casefold() == _line(value, FIELD_OPTION).casefold()), None)
    return _line(value, FIELD_TEXT) or None


def clean_entries(raw: str, fields: list[dict] | tuple = ()) -> list[dict]:
    """Einträge aus der Seite (JSON) prüfen: id (None: neu), name, category, description, owner_id, active,
    price_cents (aus price, wie getippt), max_quantity (aus max; None: ohne eigene Grenze), image_id (aus image),
    values (aus values: Wert je key eines eigenen Felds)."""
    try:
        items = json.loads(raw or "[]")
    except ValueError:
        raise CatalogError("Die Einträge sind nicht lesbar.") from None
    if not isinstance(items, list) or any(not isinstance(i, dict) for i in items):
        raise CatalogError("Die Einträge sind nicht lesbar.")
    if len(items) > MAX_ENTRIES:
        raise CatalogError(f"Ein Katalog hat höchstens {MAX_ENTRIES} Einträge.")
    found, seen = [], set()
    for item in items:
        name = _line(item.get("name"), ENTRY)
        if not name:
            raise CatalogError("Jeder Eintrag braucht eine Bezeichnung.")
        category = _line(item.get("category"), CATEGORY)
        if (name.lower(), category.lower()) in seen:
            raise CatalogError(f"Der Eintrag „{name}“ steht zweimal im Katalog.")
        seen.add((name.lower(), category.lower()))
        try:
            price = parse_price(item.get("price"))
        except CatalogError as exc:
            raise CatalogError(f"„{name}“: {exc}") from None
        most = str(item.get("max") if item.get("max") is not None else "").strip()
        if most and not (is_number(most) and 1 <= int(most) <= QUANTITY_MAX):
            raise CatalogError(f"„{name}“: Die Höchstmenge ist eine Zahl von 1 bis {QUANTITY_MAX}.")
        typed = item.get("values") if isinstance(item.get("values"), dict) else {}
        values = {}
        for field in fields:
            if field["kind"] in SHOP_KINDS:
                continue  # Preis, Höchstmenge und Bild stehen in eigenen Angaben des Eintrags
            try:
                value = _value(field, typed.get(field["key"]))
            except CatalogError as exc:
                raise CatalogError(f"„{name}“: {exc}") from None
            if value is not None:
                values[field["key"]] = value
        found.append({"id": _account(item.get("id")), "name": name, "category": category, "values": values,
                      "description": _line(item.get("description"), ENTRY_TEXT),
                      "owner_id": _account(item.get("owner")), "active": bool(item.get("active", True)),
                      "price_cents": price, "max_quantity": int(most) if most else None,
                      "image_id": _account(item.get("image"))})
    return found


async def save(conn: AsyncConnection, catalog_id: int, name: str, description: str, default_owner, raw_entries: str,
               *, currency: str = "€", raw_fields: str = "[]") -> None:
    """Angaben, Felder und Einträge eines Katalogs ersetzen. Einträge und Felder behalten ihre Nummer; was fehlt,
    ist gelöscht. Preise, Mengen und Bilder führt der Katalog, wenn er das Feld dafür hat (C-278); ohne das Feld
    sind die Werte gelöscht. Bilder, die danach an keinem Eintrag hängen, sind gelöscht.
    CatalogError: Eingabe ungültig."""
    title = _line(name, NAME)
    if not title:
        raise CatalogError("Bitte einen Namen angeben.")
    if (await conn.execute(text("SELECT 1 FROM catalogs WHERE lower(name) = lower(:n) AND id <> :c"),
                           {"n": title, "c": catalog_id})).first():
        raise CatalogError(f"Einen Katalog „{title}“ gibt es schon.")
    fields = clean_fields(raw_fields)
    entries = clean_entries(raw_entries, fields)
    prices, quantities, images = (any(f["kind"] == kind for f in fields) for kind in SHOP_KINDS)
    wanted = {e["owner_id"] for e in entries} | {_account(default_owner)}
    accounts = set((await conn.execute(text("SELECT id FROM users WHERE id = ANY(:u)"),
                                       {"u": sorted(u for u in wanted if u)})).scalars())
    owner = _account(default_owner)
    await conn.execute(text(
        "UPDATE catalogs SET name = :n, description = :d, default_owner_id = :o, with_prices = :wp, "
        "with_quantities = :wq, with_images = :wi, currency = :cur, updated_at = now() WHERE id = :c"),
        {"n": title, "d": str(description or "").replace("\x00", "").strip()[:DESCRIPTION],
         "o": owner if owner in accounts else None, "c": catalog_id, "wp": prices, "wq": quantities,
         "wi": images, "cur": _line(currency, CURRENCY) or "€"})
    known_fields = set((await conn.execute(text("SELECT id FROM catalog_fields WHERE catalog_id = :c"),
                                           {"c": catalog_id})).scalars())
    await conn.execute(text("DELETE FROM catalog_fields WHERE catalog_id = :c AND NOT (id = ANY(:k))"),
                       {"c": catalog_id, "k": sorted(f["id"] for f in fields if f["id"] in known_fields)})
    numbers: dict[str, str] = {}  # key der Seite -> Nummer des Felds
    for position, field in enumerate(fields, start=1):
        values = {"c": catalog_id, "p": position, "n": field["name"], "k": field["kind"],
                  "o": json.dumps(field["options"]), "s": field["shown"]}
        if field["id"] in known_fields:
            await conn.execute(text(
                "UPDATE catalog_fields SET position = :p, name = :n, kind = :k, options = CAST(:o AS jsonb), "
                "shown = :s WHERE id = :i AND catalog_id = :c"), {**values, "i": field["id"]})
            numbers[field["key"]] = str(field["id"])
        else:
            numbers[field["key"]] = str((await conn.execute(text(
                "INSERT INTO catalog_fields (catalog_id, position, name, kind, options, shown) "
                "VALUES (:c, :p, :n, :k, CAST(:o AS jsonb), :s) RETURNING id"), values)).scalar_one())
    pictures = set((await conn.execute(text("SELECT id FROM catalog_images WHERE catalog_id = :c"),
                                       {"c": catalog_id})).scalars())
    mine = set((await conn.execute(text("SELECT id FROM catalog_entries WHERE catalog_id = :c"),
                                   {"c": catalog_id})).scalars())
    kept = {e["id"] for e in entries if e["id"] in mine}
    await conn.execute(text("DELETE FROM catalog_entries WHERE catalog_id = :c AND NOT (id = ANY(:k))"),
                       {"c": catalog_id, "k": sorted(kept)})
    for position, entry in enumerate(entries, start=1):
        values = {"c": catalog_id, "p": position, "n": entry["name"], "g": entry["category"], "d": entry["description"],
                  "o": entry["owner_id"] if entry["owner_id"] in accounts else None, "a": entry["active"],
                  "pr": entry["price_cents"] if prices else None, "mq": entry["max_quantity"] if quantities else None,
                  "img": entry["image_id"] if images and entry["image_id"] in pictures else None,
                  "data": json.dumps({numbers[k]: v for k, v in entry["values"].items()})}
        if entry["id"] in kept:
            await conn.execute(text(
                "UPDATE catalog_entries SET position = :p, name = :n, category = :g, description = :d, owner_id = :o, "
                "active = :a, price_cents = :pr, max_quantity = :mq, image_id = :img, data = CAST(:data AS jsonb) "
                "WHERE id = :i AND catalog_id = :c"), {**values, "i": entry["id"]})
        else:
            await conn.execute(text(
                "INSERT INTO catalog_entries (catalog_id, position, name, category, description, owner_id, active, "
                "price_cents, max_quantity, image_id, data) VALUES (:c, :p, :n, :g, :d, :o, :a, :pr, :mq, :img, "
                "CAST(:data AS jsonb))"), values)
    await conn.execute(text(
        "DELETE FROM catalog_images i WHERE i.catalog_id = :c AND NOT EXISTS ("
        "SELECT 1 FROM catalog_entries e WHERE e.image_id = i.id)"), {"c": catalog_id})


async def add_image(conn: AsyncConnection, catalog_id: int, data: bytes) -> int:
    """Ein Bild zum Katalog legen; zu einem Eintrag gehört es erst mit dem Speichern. CatalogError: kein Bild, zu
    groß oder zu viele Bilder ohne Eintrag."""
    media_type = image_type(data)
    if media_type is None or len(data) > IMAGE_MAX:
        raise CatalogError(f"Bilder müssen PNG, JPEG, GIF oder WebP sein und höchstens {IMAGE_MAX >> 20} MB groß.")
    loose = "i.catalog_id = :c AND NOT EXISTS (SELECT 1 FROM catalog_entries e WHERE e.image_id = i.id)"
    # was vor einem Tag hochgeladen und nie gespeichert wurde, braucht niemand mehr
    await conn.execute(text(f"DELETE FROM catalog_images i WHERE {loose} AND i.created_at < now() - interval '1 day'"),
                       {"c": catalog_id})
    if (await conn.execute(text(f"SELECT count(*) FROM catalog_images i WHERE {loose}"),
                           {"c": catalog_id})).scalar_one() >= LOOSE_IMAGES:
        raise CatalogError("Bitte erst speichern: Es liegen zu viele Bilder ohne Eintrag bereit.")
    return (await conn.execute(text(
        "INSERT INTO catalog_images (catalog_id, media_type, data) VALUES (:c, :m, :d) RETURNING id"),
        {"c": catalog_id, "m": media_type, "d": data})).scalar_one()


async def image(conn: AsyncConnection, image_id: int) -> tuple[str, bytes] | None:
    row = (await conn.execute(text("SELECT media_type, data FROM catalog_images WHERE id = :i"),
                              {"i": image_id})).one_or_none()
    return (row.media_type, bytes(row.data)) if row else None


async def delete(conn: AsyncConnection, catalog_id: int) -> None:
    """CatalogError: Ein Antragsformular verwendet den Katalog."""
    used = (await conn.execute(text(
        f"SELECT count(DISTINCT q.form_id) FROM form_questions q WHERE {_USES.format(c=':c')}"),
        {"c": catalog_id})).scalar_one()
    if used:
        raise CatalogError("Der Katalog wird in einem Antragsformular verwendet." if used == 1 else
                           f"Der Katalog wird in {used} Antragsformularen verwendet.")
    await conn.execute(text("DELETE FROM catalogs WHERE id = :c"), {"c": catalog_id})


async def offered(conn: AsyncConnection, catalog_id) -> dict | None:
    """Was ein Katalog im Antrag zur Wahl stellt; None: Es gibt ihn nicht (mehr). name, entries (die eingeschalteten
    in ihrer Reihenfolge: id, name, category, description, owner_id, owner_name – das Konto am Eintrag, sonst das
    des Katalogs, nur wenn es aktiv ist; price_cents, max (Höchstmenge, 1: ohne Feld), image – je nur, wenn der
    Katalog das führt; fields: seine Werte in den eigenen Feldern, [{id, name, kind, value, shown}]) und sections
    ([(Rubrik, Einträge)], Rubriken in der Reihenfolge ihres ersten Eintrags).
    currency, prices, quantities, images: ob irgendein Eintrag einen Preis, eine Menge, ein Bild hat."""
    if not is_number(str(catalog_id)):
        return None
    head = (await conn.execute(text(
        "SELECT id, name, with_prices, with_quantities, with_images, currency FROM catalogs WHERE id = :c"),
        {"c": int(catalog_id)})).mappings().first()
    if head is None:
        return None
    entries = [dict(r) for r in (await conn.execute(text(
        "SELECT e.id, e.name, e.category, e.description, e.data, u.id AS owner_id, "
        "coalesce(u.display_name, '') AS owner_name, "
        "CASE WHEN c.with_prices THEN e.price_cents END AS price_cents, "
        "CASE WHEN c.with_quantities THEN coalesce(e.max_quantity, :most) ELSE 1 END AS max, "
        "CASE WHEN c.with_images THEN e.image_id END AS image_id "
        "FROM catalog_entries e JOIN catalogs c ON c.id = e.catalog_id "
        "LEFT JOIN users u ON u.id = coalesce(e.owner_id, c.default_owner_id) AND u.active "
        "WHERE e.catalog_id = :c AND e.active ORDER BY e.position, e.id"),
        {"c": head["id"], "most": QUANTITY_MAX})).mappings()]
    fields = await _fields(conn, head["id"], own=True)
    for entry in entries:
        entry["image"] = image_url(entry["image_id"])
        data = entry.pop("data") or {}
        entry["fields"] = [{"id": f["id"], "name": f["name"], "kind": f["kind"], "value": data[str(f["id"])],
                            "shown": f["shown"]} for f in fields if data.get(str(f["id"])) is not None]
    # „Geräte“ und „geräte“ sind eine Rubrik; sie heißt, wie ihr erster Eintrag sie schreibt
    sections: dict[str, tuple[str, list[dict]]] = {}
    for entry in entries:
        sections.setdefault(entry["category"].casefold(), (entry["category"], []))[1].append(entry)
    return {"id": head["id"], "name": head["name"], "entries": entries, "sections": list(sections.values()),
            "search": len(entries) >= SEARCH_FROM, "currency": head["currency"],
            "prices": any(e["price_cents"] is not None for e in entries),
            "quantities": any(e["max"] > 1 for e in entries), "images": any(e["image_id"] for e in entries)}
