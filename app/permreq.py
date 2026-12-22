"""Berechtigungsanträge (C-149 bis C-151): Angemeldete beantragen für eine Person die Mitgliedschaft in Gruppen des
Active Directory oder von Microsoft 365. Über jede Gruppe entscheidet eine Person: die aus dem Verzeichnis
(„Verwaltet von“ bzw. der Besitzer) oder der Dateneigentümer am Ort der Gruppe (app/permgroups.py). Sie entscheidet
angemeldet in ihrem Konto (dieselbe E-Mail-Adresse), auch über einen Antrag, den sie selbst gestellt hat. Wo niemand
zuständig ist (kein Eintrag, keine E-Mail-Adresse, kein Konto), entscheidet, wer Anträge verwalten darf.

Die Anwendung schreibt nicht ins Verzeichnis: Genehmigtes trägt die IT dort ein und meldet es als umgesetzt.

Gibt es die Person noch nicht (C-163, „Neuer Benutzer“), nennt der Antrag ihren Namen statt eines Kontos. Die IT
erfährt es gleich, legt das Konto an und ordnet es dem Antrag zu; erst dann gibt es die Befehle. Was außer Vorname
und Nachname abgefragt wird, legt die Einstellung permreq_new_fields fest (C-167).
"""

import json
import logging
from collections import Counter
from datetime import date, datetime, timedelta
from statistics import median

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app import audit, permgroups
from app.access import module_states
from app.auth.service import User
from app.config import Settings
from app.itcheck import users_with_right
from app.notify import add_notification, muted

log = logging.getLogger("kc.permreq")

PAGE = "/berechtigungsantraege"
KIND = "berechtigungsantrag"  # Art der Mitteilungen
KINDS = (("einzeln", "Einzelne Rechte"), ("wie", "Wie eine andere Person"))
ITEM_STATES = (("ausstehend", "ausstehend"), ("genehmigt", "genehmigt"), ("abgelehnt", "abgelehnt"),
               ("umgesetzt", "umgesetzt"), ("gestrichen", "gestrichen"), ("zurueckgezogen", "zurückgezogen"))
REQUEST_STATES = (("offen", "offen"), ("abgeschlossen", "abgeschlossen"), ("zurueckgezogen", "zurückgezogen"))
OPEN_ITEMS = ("ausstehend", "genehmigt")  # solange eine Gruppe so steht, ist der Antrag offen
MAX_GROUPS = 200
NAME_LENGTH = 100
# Angaben zu einem neuen Benutzer (C-167)
FIELD_KINDS = (("text", "Text"), ("janein", "Ja oder Nein"), ("datum", "Datum"))
MAX_NEW_FIELDS = 20
FIELD_LABEL = 60
FIELD_VALUE = 200
RESERVED = ("vorname", "nachname")  # stehen immer da


def account_is(address: str) -> str:
    """SQL: Das Konto `o` gehört zu dieser Adresse (klein). Es zählt seine E-Mail-Adresse, außer einer selbst
    eingetragenen (B-59); bei Konten aus Microsoft 365 auch der Anmeldename, denn ohne Postfach liefert Microsoft
    keine E-Mail-Adresse."""
    return (f"((o.email IS NOT NULL AND NOT o.email_self AND lower(o.email) = {address}) "
            f"OR (o.auth_provider = 'oidc' AND lower(o.username) = {address}))")


# niemand zuständig: kein Eintrag, keine Adresse oder kein Konto zu dieser Adresse
ORPHAN = ("(i.owner_email = '' OR NOT EXISTS (SELECT 1 FROM users o WHERE o.active AND "
          f"{account_is('lower(i.owner_email)')}))")


class PermReqError(Exception):
    """Meldung für die Seite."""


async def tell(conn: AsyncConnection, user_id: int, event: str, request: dict, title: str, body: str = "") -> None:
    """Mitteilung zu einem Antrag. event: Ereignis für die E-Mail-Vorlage (app.mailtemplates), leer: „zu
    entscheiden“."""
    await add_notification(conn, user_id, KIND, title[:300], body[:1500], f"{PAGE}/{request['id']}",
                           template=event and f"{KIND}_{event}",
                           data={"person": request["recipient_name"], "antragsteller": request["requester_name"]})


async def email_of(conn: AsyncConnection, user_id: int) -> str:
    return ((await conn.execute(text("SELECT coalesce(email, '') FROM users WHERE id = :u"),
                                {"u": user_id})).scalar_one_or_none() or "").strip().lower()


async def addresses_of(conn: AsyncConnection, user_id: int) -> set[str]:
    """Adressen (klein), unter denen dieses Konto als Eigentümer oder Empfänger eingetragen sein kann. Eine selbst
    eingetragene Adresse zählt nicht, bis die Verwaltung sie bestätigt hat (B-68): `is_listed` prüft nur im Moment
    des Eintragens – wer sich die Adresse eines künftigen Eigentümers vorab eintrug, entschied später über dessen
    Gruppen."""
    row = (await conn.execute(text("SELECT CASE WHEN email_self THEN '' ELSE coalesce(email, '') END AS email, username, "
                                   "auth_provider FROM users WHERE id = :u"), {"u": user_id})).one_or_none()
    if row is None:
        return set()
    found = {row.email.strip().lower(), row.username.strip().lower() if row.auth_provider == "oidc" else ""}
    return found - {""}


async def is_listed(conn: AsyncConnection, email: str, user_id: int) -> bool:
    """Steht diese Adresse als Eigentümer einer Gruppe oder als Person im Verzeichnis der Anträge, ohne schon die
    des Kontos zu sein? Dann darf sich niemand sie selbst eintragen (Konto › E-Mail-Adresse): Mit ihr käme die
    Entscheidung über fremde Gruppen. Gilt auch bei ausgeschaltetem Modul, damit keine Adresse auf Vorrat liegt."""
    return bool((await conn.execute(text(
        "SELECT 1 FROM users u WHERE u.id = :u AND lower(coalesce(u.email, '')) <> :e AND ("
        "EXISTS (SELECT 1 FROM permission_groups g WHERE lower(g.owner_email) = :e) OR "
        "EXISTS (SELECT 1 FROM permission_people p WHERE lower(p.email) = :e OR lower(p.login) = :e) OR "
        "EXISTS (SELECT 1 FROM data_owners d WHERE lower(d.email) = :e) OR "
        "EXISTS (SELECT 1 FROM permission_request_items i WHERE lower(i.owner_email) = :e "
        "        AND i.state = 'ausstehend'))"), {"u": user_id, "e": email.strip().lower()})).scalar_one_or_none())


def plural(n: int) -> str:
    return f"{n} {'Gruppe' if n == 1 else 'Gruppen'}"


# --- Antrag stellen -------------------------------------------------------------------------------------

def parse_new_fields(raw: str) -> list[dict]:
    """Die Einstellung permreq_new_fields als Felder: key (Name im Formular), label, kind, required. Zeilen
    „Bezeichnung | Art | pflicht“; ValueError mit der Meldung für die Verwaltung."""
    kinds, found, seen = dict(FIELD_KINDS), [], set()
    for line in raw.splitlines():
        parts = [" ".join(part.split()) for part in line.split("|")]
        if not parts[0]:
            if any(parts):
                raise ValueError("Einem Feld fehlt die Bezeichnung.")
            continue
        label, kind = parts[0], (parts[1].lower() if len(parts) > 1 and parts[1] else "text")
        if len(label) > FIELD_LABEL:
            raise ValueError(f"Die Bezeichnung „{label[:30]}…“ ist länger als {FIELD_LABEL} Zeichen.")
        if kind not in kinds:
            raise ValueError(f"„{label}“: unbekannte Art.")
        if label.casefold() in seen or label.casefold() in RESERVED:
            raise ValueError(f"„{label}“ gibt es schon.")
        seen.add(label.casefold())
        found.append({"key": f"feld_{len(found)}", "label": label, "kind": kind,
                      "required": kind != "janein" and len(parts) > 2 and parts[2].lower() == "pflicht"})
    if len(found) > MAX_NEW_FIELDS:
        raise ValueError(f"Höchstens {MAX_NEW_FIELDS} Felder.")
    return found


def new_fields(settings: Settings) -> list[dict]:
    """Was der Antrag zu einem neuen Benutzer außer Vorname und Nachname abfragt."""
    try:
        return parse_new_fields(settings.permreq_new_fields)
    except ValueError:  # von Hand in die Umgebung geschrieben: lieber keine Felder als kein Antrag
        log.warning("permreq_new_fields ist nicht lesbar")
        return []


def new_person(first: str, last: str, fields: list[dict] | tuple = (), values=None) -> dict:
    """Eine Person, die noch kein Konto hat, in der Form der Personen aus dem Verzeichnis (permgroups.people).
    fields: new_fields(); values: die Eingaben unter ihrem key. fields am Ergebnis: [{"label", "value"}]."""
    first, last = " ".join(first.split()), " ".join(last.split())
    if not first or not last:
        raise PermReqError("Bitte Vorname und Nachname der neuen Person angeben.")
    if max(len(first), len(last)) > NAME_LENGTH:
        raise PermReqError(f"Vorname und Nachname fassen je höchstens {NAME_LENGTH} Zeichen.")
    given = []
    for field in fields:
        value = " ".join(str((values or {}).get(field["key"], "")).split())
        if field["kind"] == "janein":
            value = "ja" if value == "1" else "nein"
        elif not value:
            if field["required"]:
                raise PermReqError(f"Bitte „{field['label']}“ angeben.")
            continue
        elif field["kind"] == "datum":
            try:
                value = date.fromisoformat(value).strftime("%d.%m.%Y")
            except ValueError:
                raise PermReqError(f"„{field['label']}“: Bitte ein Datum angeben.") from None
        elif len(value) > FIELD_VALUE:
            raise PermReqError(f"„{field['label']}“ fasst höchstens {FIELD_VALUE} Zeichen.")
        given.append({"label": field["label"], "value": value})
    return {"id": 0, "new": True, "external_key": "", "name": f"{first} {last}", "email": "", "login": "", "dn": "",
            "title": "", "department": "", "fields": given}


def needs_account(request: dict) -> bool:
    """Antrag für eine neue Person, der noch kein Konto zugeordnet ist."""
    return bool(request.get("new_user")) and not request["recipient_key"]


async def offer(conn: AsyncConnection, settings: Settings, area: str, held: set[str],
                theirs: set[str] | None = None) -> dict:
    """Was sich für eine Person beantragen lässt. held: ihre Gruppen (auch verschachtelt); theirs: die Gruppen der
    Person, deren Rechte sie bekommen soll („Wie eine andere Person“), sonst None.

    groups: die Auswahl; open: alles, was die Person noch nicht hat und beantragbar ist (für Begleitgruppen)."""
    groups = await permgroups.catalog(conn, settings, area)
    free = [g for g in groups if g["member_key"] not in held and not g["barred"]]
    if theirs is None:
        choice = [g for g in free if not g["hidden"] and not g["companion"]]
    else:
        choice = [g for g in free if g["member_key"] in theirs]
    return {"groups": choice, "open": free, "held": sum(g["member_key"] in held for g in groups)}


async def create(conn: AsyncConnection, settings: Settings, user: User, area: str, recipient: dict, kind: str,
                 template: dict | None, chosen_ids: list[int], reason: str, held: set[str],
                 theirs: set[str] | None) -> int:
    """Antrag anlegen und die Entscheidenden benachrichtigen; liefert seine Nummer."""
    new = bool(recipient.get("new"))
    offered = await offer(conn, settings, area, set() if new else held, theirs if kind == "wie" else None)
    by_id = {g["id"]: g for g in offered["groups"]}
    chosen = [by_id[i] for i in dict.fromkeys(chosen_ids) if i in by_id]
    if not chosen:
        raise PermReqError("Bitte mindestens eine Gruppe wählen, die die Person noch nicht hat.")
    if len(chosen) > MAX_GROUPS:
        raise PermReqError(f"Ein Antrag fasst höchstens {MAX_GROUPS} Gruppen.")
    rule = permgroups.rules(settings)
    extra = permgroups.companions(chosen, offered["open"], rule)
    request_id = (await conn.execute(text(
        "INSERT INTO permission_requests (area, created_by, requester_name, requester_email, recipient_key, "
        "recipient_name, recipient_email, recipient_login, recipient_dn, recipient_title, recipient_department, kind, "
        "template_name, reason, new_user, new_fields) "
        "VALUES (:area, :u, :un, :ue, :k, :n, :e, :l, :dn, :t, :d, :kind, :tpl, :r, :new, CAST(:nf AS jsonb)) "
        "RETURNING id"),
        {"area": area, "u": user.id, "un": user.display_name or user.username, "ue": await email_of(conn, user.id),
         "k": recipient["external_key"], "n": recipient["name"], "e": recipient["email"], "l": recipient["login"],
         "dn": recipient["dn"], "t": recipient["title"], "d": recipient["department"], "kind": kind,
         "tpl": template["name"] if template and kind == "wie" else "", "r": reason.strip()[:2000],
         "new": new, "nf": json.dumps(recipient.get("fields", []) if new else [])})).scalar_one()

    async def add(group: dict, owner: dict, follows: list[int]) -> int:
        return (await conn.execute(text(
            "INSERT INTO permission_request_items (request_id, group_key, group_name, group_raw, group_dn, group_path, "
            "follows, owner_name, owner_email) VALUES (:r, :k, :n, :raw, :dn, :p, :f, :on, :oe) RETURNING id"),
            {"r": request_id, "k": group["external_key"], "n": group["display"], "raw": group["name"],
             "dn": group["dn"], "p": group["section"], "f": follows, "on": owner["owner_name"],
             "oe": owner["owner_email"].strip()})).scalar_one()

    ids = {group["id"]: await add(group, group, []) for group in chosen}
    for group in extra:  # Begleitgruppe: folgt der Entscheidung über die Gruppen, zu denen sie gehört
        mains = [c for c in chosen if permgroups.companions([c], [group], rule)]
        await add(group, mains[0], [ids[c["id"]] for c in mains])
    await audit.record(conn, "berechtigungsantrag.gestellt", user, recipient["name"],
                       bereich=permgroups.AREA_LABELS[area], gruppen=[g["name"] for g in chosen + extra],
                       **({"neuer_benutzer": True} if new else {}))
    await _ask_deciders(conn, request_id, skip=user.id)
    if new:  # die IT legt das Konto an, während die Entscheidungen laufen
        request = {"id": request_id, "recipient_name": recipient["name"],
                   "requester_name": user.display_name or user.username}
        body = "\n".join([*(f"{f['label']}: {f['value']}" for f in recipient["fields"]),
                          f"Von {request['requester_name']}."])
        for user_id in await users_with_right(conn, "permreq.manage"):
            if user_id != user.id:
                await tell(conn, user_id, "neuer_benutzer", request, f"Neuen Benutzer anlegen: {recipient['name']}", body)
    return request_id


async def deciders(conn: AsyncConnection, emails: list[str]) -> dict[int, int]:
    """Wer über Gruppen mit diesen Eigentümern (E-Mail-Adressen, je Gruppe eine, leer: niemand) entscheidet:
    {Konto: Zahl der Gruppen}. Wo niemand zuständig ist, sind es alle, die Anträge verwalten dürfen."""
    low = [e.strip().lower() for e in emails]
    accounts: dict[str, list[int]] = {}
    wanted = {e for e in low if e}
    for row in (await conn.execute(text(
            "SELECT o.id, CASE WHEN o.email_self THEN '' ELSE lower(coalesce(o.email, '')) END AS email, "
            "CASE WHEN o.auth_provider = 'oidc' THEN lower(o.username) "
            f"ELSE '' END AS login FROM users o WHERE o.active AND {account_is('ANY(:e)')}"), {"e": sorted(wanted)})):
        for address in {row.email, row.login} & wanted:
            accounts.setdefault(address, []).append(row.id)
    todo: dict[int, int] = {}
    orphaned = 0
    for email in low:
        for user_id in accounts.get(email, ()):
            todo[user_id] = todo.get(user_id, 0) + 1
        orphaned += email not in accounts
    if orphaned:
        for user_id in await users_with_right(conn, "permreq.manage"):
            todo[user_id] = todo.get(user_id, 0) + orphaned
    return todo


async def _ask_deciders(conn: AsyncConnection, request_id: int, skip: int | None) -> int:
    """Je Antrag eine Mitteilung an jede Person, die über ausstehende Gruppen entscheidet. skip: wer den Antrag eben
    gestellt hat, steht schon davor."""
    request = (await conn.execute(text("SELECT id, recipient_name, requester_name FROM permission_requests "
                                       "WHERE id = :r"), {"r": request_id})).mappings().one()
    emails = list((await conn.execute(text(
        "SELECT owner_email FROM permission_request_items WHERE request_id = :r AND state = 'ausstehend' "
        "AND follows = '{}'"), {"r": request_id})).scalars())
    sent = 0
    for user_id, n in (await deciders(conn, emails)).items():
        if user_id != skip:
            await tell(conn, user_id, "", request, f"Berechtigungsantrag für {request['recipient_name']}: "
                       f"{plural(n)} zu entscheiden", f"Von {request['requester_name']}.")
            sent += 1
    return sent


# --- Lesen ----------------------------------------------------------------------------------------------

async def get(conn: AsyncConnection, request_id: int) -> dict | None:
    """Antrag mit seinen Gruppen; Begleitgruppen stehen hinter der Gruppe, der sie folgen."""
    row = (await conn.execute(text("SELECT * FROM permission_requests WHERE id = :r"),
                              {"r": request_id})).mappings().one_or_none()
    if row is None:
        return None
    request = dict(row)
    items = [dict(i) for i in (await conn.execute(text(
        f"SELECT i.*, {ORPHAN} AS orphan FROM permission_request_items i WHERE i.request_id = :r "
        "ORDER BY coalesce(i.follows[1], i.id), i.follows <> '{}', lower(i.group_name), i.id"),
        {"r": request_id})).mappings()]
    request["items"] = items
    return request


def may_decide(item: dict, user: User, mine: set[str]) -> bool:
    """Darf diese Person (mine: ihre Adressen) über die Gruppe entscheiden? Der eigene Antrag ist kein Hindernis."""
    if item["follows"]:
        return False
    if item["owner_email"].strip().lower() in mine:
        return True
    return bool(item["orphan"]) and user.can("permreq.manage")


def access(request: dict, user: User, addresses: set[str]) -> dict:
    """Was die Person an diesem Antrag darf: sehen (Antragsteller, Empfänger, Entscheidende, Verwaltung) und über
    welche Gruppen sie entscheidet."""
    mine = {i["id"] for i in request["items"] if may_decide(i, user, addresses)}
    own = request["created_by"] == user.id
    recipient = bool({request["recipient_email"].strip().lower(), request["recipient_login"].strip().lower()} & addresses)
    return {"view": own or recipient or bool(mine) or user.can("permreq.manage"), "own": own,
            "decide": {i for i in mine if request["state"] == "offen"
                       and next(x for x in request["items"] if x["id"] == i)["state"] == "ausstehend"}}


async def listing(conn: AsyncConnection, user: User, view: str) -> list[dict]:
    """Anträge für die Übersicht. view: meine (gestellt oder für mich), entscheiden (wartet auf mich)."""
    params: dict = {"u": user.id, "e": sorted(await addresses_of(conn, user.id)), "m": user.can("permreq.manage")}
    if view == "entscheiden":
        where = ("r.state = 'offen' AND EXISTS (SELECT 1 FROM permission_request_items i WHERE i.request_id = r.id "
                 "AND i.state = 'ausstehend' AND i.follows = '{}' AND (lower(i.owner_email) = ANY(:e) "
                 f"OR (:m AND {ORPHAN})))")
    else:
        where = "(r.created_by = :u OR lower(r.recipient_email) = ANY(:e) OR lower(r.recipient_login) = ANY(:e))"
    return await _rows(conn, where, params)


async def _rows(conn: AsyncConnection, where: str, params: dict, limit: int = 500) -> list[dict]:
    rows = (await conn.execute(text(
        "SELECT r.id, r.area, r.recipient_name, r.recipient_department, r.requester_name, r.state, r.created_at, "
        "       r.updated_at, r.kind, r.new_user AND r.recipient_key = '' AS needs_account, "
        "       (SELECT jsonb_object_agg(s.state, s.n) FROM (SELECT state, count(*) AS n FROM permission_request_items "
        "        WHERE request_id = r.id GROUP BY state) s) AS counts "
        f"FROM permission_requests r WHERE {where} ORDER BY r.state <> 'offen', r.created_at DESC, r.id DESC LIMIT :limit"),
        {**params, "limit": limit})).mappings()
    return [{**r, "counts": r["counts"] or {}, "total": sum((r["counts"] or {}).values())} for r in rows]


# --- Entscheiden ----------------------------------------------------------------------------------------

async def _locked(conn: AsyncConnection, request_id: int) -> dict | None:
    """Antrag für eine Änderung lesen; ein zweiter Klick wartet, bis der erste fertig ist."""
    locked = (await conn.execute(text("SELECT id FROM permission_requests WHERE id = :r FOR UPDATE"),
                                 {"r": request_id})).scalar_one_or_none()
    return await get(conn, request_id) if locked else None


async def decide(conn: AsyncConnection, request_id: int, user: User, choices: dict[int, tuple[bool, str]]) -> dict | None:
    """Über Gruppen entscheiden: {Zeile: (genehmigt, Bemerkung)}. Es zählt nur, worüber die Person entscheiden darf
    und was noch aussteht. Liefert die Zahlen; None, wenn es den Antrag für sie nicht gibt."""
    request = await _locked(conn, request_id)
    if request is None or not (rights := access(request, user, await addresses_of(conn, user.id)))["view"]:
        return None
    if request["state"] != "offen":
        raise PermReqError("Dieser Antrag ist schon abgeschlossen.")
    done = {True: [], False: []}
    name = user.display_name or user.username
    for item in request["items"]:
        if item["id"] in rights["decide"] and item["id"] in choices:
            approved, note = choices[item["id"]]
            await conn.execute(text(
                "UPDATE permission_request_items SET state = :s, note = :n, decided_by_name = :by, decided_at = now(), "
                "reminded_on = NULL WHERE id = :i"),
                {"s": "genehmigt" if approved else "abgelehnt", "n": note.strip()[:500], "by": name,
                                   "i": item["id"]})
            done[approved].append(item["group_raw"])
    if not done[True] and not done[False]:
        raise PermReqError("Es gab nichts zu entscheiden.")
    await audit.record(conn, "berechtigungsantrag.entschieden", user, request["recipient_name"],
                       genehmigt=done[True], abgelehnt=done[False])
    closed = await settle(conn, request_id)
    if closed:
        await _tell_rejected(conn, request_id, skip=user.id)
    if done[True]:  # die IT erfährt, dass etwas umzusetzen ist
        for user_id in await users_with_right(conn, "permreq.manage"):
            if user_id != user.id:
                await tell(conn, user_id, "umsetzen", request, f"Berechtigungsantrag umzusetzen: "
                           f"{request['recipient_name']}", f"{plural(len(done[True]))} genehmigt von {name}.")
    return {"genehmigt": len(done[True]), "abgelehnt": len(done[False])}


async def settle(conn: AsyncConnection, request_id: int) -> bool:
    """Nach jeder Änderung: Begleitgruppen folgen ihren Gruppen, und der Antrag ist abgeschlossen, sobald nichts mehr
    aussteht und nichts Genehmigtes auf die Umsetzung wartet. Liefert, ob er eben abgeschlossen wurde."""
    items = {i["id"]: dict(i) for i in (await conn.execute(text(
        "SELECT id, state, follows, note, decided_by_name FROM permission_request_items WHERE request_id = :r"),
        {"r": request_id})).mappings()}
    for item in items.values():
        mains = [items[m] for m in item["follows"] if m in items]
        if item["state"] not in OPEN_ITEMS or not mains:
            continue
        lead = next((m for m in mains if m["state"] in ("genehmigt", "umgesetzt")), None)
        if lead is not None:
            state = "genehmigt"
        elif any(m["state"] == "ausstehend" for m in mains):
            state = "ausstehend"
        else:
            lead = next((m for m in mains if m["state"] == "abgelehnt"), mains[0])
            state = lead["state"]
        if state != item["state"]:
            await conn.execute(text(
                "UPDATE permission_request_items SET state = :s, decided_by_name = :by, decided_at = now(), "
                "reminded_on = NULL WHERE id = :i"),
                {"s": state, "by": lead["decided_by_name"] if lead else "", "i": item["id"]})
            item["state"] = state
    still_open = any(i["state"] in OPEN_ITEMS for i in items.values())
    was = (await conn.execute(text("SELECT state FROM permission_requests WHERE id = :r"), {"r": request_id})).scalar_one()
    closes = was == "offen" and not still_open
    await conn.execute(text("UPDATE permission_requests SET updated_at = now(), state = :s WHERE id = :r"),
                       {"s": "abgeschlossen" if closes else was, "r": request_id})
    return closes


async def _tell_rejected(conn: AsyncConnection, request_id: int, skip: int | None) -> None:
    """Der Antrag endet, ohne dass etwas umzusetzen war: Der Antragsteller erfährt, was abgelehnt wurde."""
    request = await get(conn, request_id)
    if request is None or request["created_by"] in (None, skip):
        return
    if any(i["state"] == "umgesetzt" for i in request["items"]):
        return
    lines = [f"{i['group_name']}: {dict(ITEM_STATES)[i['state']]}" + (f" – {i['note'] or i['it_note']}"
                                                                         if i["note"] or i["it_note"] else "")
             for i in request["items"] if not i["follows"]]
    await tell(conn, request["created_by"], "abgelehnt", request,
               f"Berechtigungsantrag für {request['recipient_name']} abgelehnt", "\n".join(lines))


# --- Umsetzung durch die IT (C-150) ---------------------------------------------------------------------

VIEWS_ALL = (("offen", "Offen"), ("umsetzen", "Umzusetzen"), ("abgeschlossen", "Abgeschlossen"),
             ("zurueckgezogen", "Zurückgezogen"), ("", "Alle"))
PS_QUOTES = "'\u2018\u2019\u201a\u201b"  # alles, was PowerShell als einfaches Anführungszeichen liest


def ps_quote(value: str) -> str:
    """Wert als Zeichenkette für PowerShell in einfachen Anführungszeichen: Dort wird nichts ausgewertet; ein
    Anführungszeichen im Wert steht doppelt. Steuerzeichen (Zeilenumbruch) werden zu Leerzeichen."""
    clean = "".join(" " if ord(char) < 32 or ord(char) == 127 else char for char in value)
    return "'" + "".join(char * 2 if char in PS_QUOTES else char for char in clean) + "'"


def commands(request: dict) -> list[str]:
    """Befehle zum Kopieren für die genehmigten, noch nicht umgesetzten Gruppen: eine Zeile je Gruppe. Ohne Konto
    (neue Person, noch nicht zugeordnet) gibt es keine."""
    lines = []
    if needs_account(request):
        return lines
    for item in request["items"]:
        if item["state"] != "genehmigt":
            continue
        if request["area"] == "ad":
            lines.append(f"Add-ADGroupMember -Identity {ps_quote(item['group_dn'])} "
                         f"-Members {ps_quote(request['recipient_dn'])}")
        else:
            lines.append(f"New-MgGroupMember -GroupId {ps_quote(item['group_key'])} "
                         f"-DirectoryObjectId {ps_quote(request['recipient_key'])}")
    return lines


async def everything(conn: AsyncConnection, view: str, query: str = "") -> list[dict]:
    """Alle Anträge für die IT. view: offen, umsetzen (Genehmigtes wartet), abgeschlossen, zurueckgezogen, leer: alle."""
    where, params = ["true"], {}
    if view == "umsetzen":
        where.append("r.state = 'offen' AND EXISTS (SELECT 1 FROM permission_request_items i "
                     "WHERE i.request_id = r.id AND i.state = 'genehmigt')")
    elif view:
        where.append("r.state = :s")
        params["s"] = view
    if query.strip():
        where.append("(r.recipient_name ILIKE :q OR r.requester_name ILIKE :q OR EXISTS (SELECT 1 FROM "
                     "permission_request_items i WHERE i.request_id = r.id AND (i.group_name ILIKE :q "
                     "OR i.group_raw ILIKE :q OR i.owner_name ILIKE :q)))")
        params["q"] = "%" + query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    return await _rows(conn, " AND ".join(where), params)


async def _people(conn: AsyncConnection, request: dict, skip: int) -> list[int]:
    """Antragsteller und Empfänger (das Konto zu seiner Adresse), ohne die handelnde Person."""
    found = {request["created_by"]} if request["created_by"] else set()
    if address := (request["recipient_email"].strip() or request["recipient_login"].strip()).lower():
        found.update((await conn.execute(text(
            f"SELECT o.id FROM users o WHERE o.active AND {account_is(':e')}"), {"e": address})).scalars())
    return sorted(found - {skip})


async def assign(conn: AsyncConnection, settings: Settings, request_id: int, user: User, person_id: int) -> str | None:
    """Dem Antrag für eine neue Person das Konto zuordnen, das die IT angelegt hat (aus dem Verzeichnis des
    Bereichs). Solange der Antrag offen ist, lässt sich die Zuordnung ändern. Liefert den Namen des Kontos; None:
    Antrag unbekannt."""
    request = await _locked(conn, request_id)
    if request is None:
        return None
    if not request["new_user"] or request["state"] != "offen":
        raise PermReqError("Diesem Antrag lässt sich kein Konto zuordnen.")
    person = await permgroups.person(conn, settings, request["area"], person_id) if person_id else None
    if person is None:
        raise PermReqError("Bitte das Konto aus der Liste wählen. Fehlt es dort, das Verzeichnis neu lesen.")
    await conn.execute(text(
        "UPDATE permission_requests SET recipient_key = :k, recipient_email = :e, recipient_login = :l, "
        "recipient_dn = :dn, account_by_name = :by, account_at = now(), updated_at = now() WHERE id = :r"),
        {"k": person["external_key"], "e": person["email"], "l": person["login"], "dn": person["dn"],
         "by": user.display_name or user.username, "r": request_id})
    await audit.record(conn, "berechtigungsantrag.konto", user, request["recipient_name"],
                       konto=person["login"] or person["email"] or person["name"])
    return person["name"]


async def mark_done(conn: AsyncConnection, request_id: int, user: User) -> int | None:
    """Die genehmigten Gruppen sind im Verzeichnis eingetragen. Liefert ihre Zahl; None: Antrag unbekannt."""
    request = await _locked(conn, request_id)
    if request is None:
        return None
    if needs_account(request):
        raise PermReqError("Bitte erst das angelegte Konto zuordnen.")
    approved = [i for i in request["items"] if i["state"] == "genehmigt"]
    if not approved:
        raise PermReqError("An diesem Antrag ist nichts Genehmigtes offen.")
    await conn.execute(text(
        "UPDATE permission_request_items SET state = 'umgesetzt', done_by_name = :by, done_at = now() "
        "WHERE request_id = :r AND state = 'genehmigt'"), {"r": request_id, "by": user.display_name or user.username})
    await settle(conn, request_id)
    await audit.record(conn, "berechtigungsantrag.umgesetzt", user, request["recipient_name"],
                       gruppen=[i["group_raw"] for i in approved])
    rejected = [i["group_name"] for i in request["items"] if i["state"] in ("abgelehnt", "gestrichen")]
    body = "Umgesetzt: " + ", ".join(i["group_name"] for i in approved) + "."
    if rejected:
        body += "\nNicht umgesetzt: " + ", ".join(rejected) + "."
    for user_id in await _people(conn, request, user.id):
        await tell(conn, user_id, "umgesetzt", request, f"Berechtigungen für {request['recipient_name']} umgesetzt", body)
    return len(approved)


async def strike(conn: AsyncConnection, request_id: int, item_id: int, user: User, note: str) -> str | None:
    """Eine Gruppe aus dem Antrag streichen (ausstehend oder genehmigt): Sie wird nicht umgesetzt. Liefert ihren
    Namen; None: unbekannt."""
    request = await _locked(conn, request_id)
    item = next((i for i in request["items"] if i["id"] == item_id), None) if request else None
    if item is None:
        return None
    if request["state"] != "offen" or item["state"] not in OPEN_ITEMS:
        raise PermReqError("Diese Gruppe lässt sich nicht mehr streichen.")
    await conn.execute(text("UPDATE permission_request_items SET state = 'gestrichen', it_note = :n, done_by_name = :by, "
                            "done_at = now() WHERE id = :i"),
                       {"n": note.strip()[:500], "by": user.display_name or user.username, "i": item_id})
    await audit.record(conn, "berechtigungsantrag.gestrichen", user, request["recipient_name"],
                       gruppe=item["group_raw"], bemerkung=note.strip()[:500])
    if await settle(conn, request_id):
        await _tell_rejected(conn, request_id, skip=user.id)
    return item["group_name"]


async def withdraw(conn: AsyncConnection, request_id: int, user: User) -> bool | None:
    """Antrag zurückziehen: der Antragsteller oder die IT. Was aussteht oder genehmigt ist, wird zurückgezogen;
    Umgesetztes und Abgelehntes bleibt stehen. None: Antrag unbekannt oder nicht der eigene."""
    request = await _locked(conn, request_id)
    manager = user.can("permreq.manage")
    if request is None or not (manager or request["created_by"] == user.id):
        return None
    if request["state"] != "offen":
        raise PermReqError("Dieser Antrag ist schon abgeschlossen.")
    waiting = any(i["state"] == "genehmigt" for i in request["items"])
    await conn.execute(text(
        "UPDATE permission_request_items SET state = 'zurueckgezogen' WHERE request_id = :r AND state = ANY(:s)"),
        {"r": request_id, "s": list(OPEN_ITEMS)})
    await conn.execute(text("UPDATE permission_requests SET state = 'zurueckgezogen', updated_at = now() WHERE id = :r"),
                       {"r": request_id})
    await audit.record(conn, "berechtigungsantrag.zurueckgezogen", user, request["recipient_name"])
    who = set()
    if request["created_by"] and request["created_by"] != user.id:
        who.add(request["created_by"])
    if waiting:  # die IT hatte schon etwas umzusetzen
        who.update(u for u in await users_with_right(conn, "permreq.manage") if u != user.id)
    for user_id in sorted(who):
        await tell(conn, user_id, "zurueckgezogen", request,
                   f"Berechtigungsantrag für {request['recipient_name']} zurückgezogen",
                   f"Von {user.display_name or user.username}.")
    return True


CSV_HEAD = ("Antrag", "Bereich", "Gestellt", "Antragsteller", "Für", "Abteilung", "Stand des Antrags", "Gruppe",
            "Eintrag", "Pfad oder Ort", "Entscheidet", "Stand", "Entschieden von", "Entschieden am", "Bemerkung",
            "Umgesetzt oder gestrichen von", "am", "Vermerk der IT", "Neuer Benutzer", "Angaben zum neuen Benutzer")


async def export_rows(conn: AsyncConnection) -> list[tuple]:
    """Alle Anträge, eine Zeile je Gruppe, für den Export."""
    labels, request_labels = dict(ITEM_STATES), dict(REQUEST_STATES)
    rows = (await conn.execute(text(
        "SELECT r.id, r.area, r.created_at, r.requester_name, r.recipient_name, r.recipient_department, "
        "       r.state AS request_state, i.group_name, i.group_raw, i.group_dn, i.group_key, i.group_path, "
        "       i.owner_name, i.state, i.decided_by_name, i.decided_at, i.note, i.done_by_name, i.done_at, i.it_note, "
        "       r.new_user, r.new_fields "
        "FROM permission_requests r JOIN permission_request_items i ON i.request_id = r.id "
        "ORDER BY r.created_at DESC, r.id DESC, i.id"))).all()

    def when(value) -> str:
        return value.astimezone().strftime("%d.%m.%Y %H:%M") if value else ""

    return [(r.id, permgroups.AREA_LABELS[r.area], when(r.created_at), r.requester_name, r.recipient_name,
             r.recipient_department, request_labels[r.request_state], r.group_raw, r.group_dn or r.group_key,
             r.group_path, r.owner_name, labels[r.state], r.decided_by_name, when(r.decided_at), r.note,
             r.done_by_name, when(r.done_at), r.it_note, "ja" if r.new_user else "",
             "; ".join(f"{f['label']}: {f['value']}" for f in r.new_fields)) for r in rows]


# --- Auswertung und Jahresbericht (C-252) --------------------------------------------------------------

MONTHS = ("Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez")
OUTCOMES = (("umgesetzt", "Umgesetzt"), ("genehmigt", "Genehmigt, noch umzusetzen"),
            ("ausstehend", "Wartet auf die Entscheidung"), ("abgelehnt", "Abgelehnt"), ("gestrichen", "Gestrichen"),
            ("zurueckgezogen", "Zurückgezogen"))
REPORT_YEARS = 6  # so viele Jahre stehen höchstens zur Wahl
REPORT_TOP = 8


def span(hours: float | None) -> tuple[str, str]:
    """Dauer als (Zahl, Einheit) für die Anzeige: Stunden bis zwei Tage, darüber Tage mit einer Stelle."""
    if hours is None:
        return "–", ""
    if hours < 1:
        return "< 1", "Std."
    if hours < 48:
        return str(round(hours)), "Std."
    days = f"{hours / 24:.1f}".replace(".", ",").removesuffix(",0")
    return days, "Tag" if days == "1" else "Tage"


def _share(part: int, whole: int) -> int:
    return round(100 * part / whole) if whole else 0


async def report_years(conn: AsyncConnection, today: date) -> list[int]:
    """Jahre mit Anträgen, das laufende zuerst und immer dabei."""
    first = (await conn.execute(text("SELECT min(created_at) FROM permission_requests"))).scalar()
    start = first.astimezone().year if first else today.year
    return list(range(today.year, max(min(start, today.year), today.year - REPORT_YEARS + 1) - 1, -1))


async def report(conn: AsyncConnection, year: int) -> dict:
    """Die Anträge eines Kalenderjahres (nach dem Tag, an dem sie gestellt wurden) in Zahlen, so wie sie jetzt
    stehen. Gezählt werden die gewählten Gruppen; Begleitgruppen, die nur mitlaufen, bleiben außen vor. Dauern sind
    Mediane: vom Antrag bis zur Entscheidung über eine Gruppe und vom Antrag bis zu ihrer Umsetzung."""
    start, end = datetime(year, 1, 1).astimezone(), datetime(year + 1, 1, 1).astimezone()
    rows = (await conn.execute(text(
        "SELECT r.id, r.area, r.created_at, r.new_user, r.recipient_department, i.id AS item, i.group_name, "
        "       i.state, i.decided_at, i.done_at "
        "FROM permission_requests r LEFT JOIN permission_request_items i ON i.request_id = r.id AND i.follows = '{}' "
        "WHERE r.created_at >= :a AND r.created_at < :b ORDER BY r.id, i.id"), {"a": start, "b": end})).all()
    months = [{"label": label, "requests": 0, "groups": 0, **{key: 0 for key, _ in OUTCOMES}} for label in MONTHS]
    states = {key: 0 for key, _ in OUTCOMES}
    areas, departments, groups = Counter(), Counter(), {}
    seen, new_users, approved, rejected = set(), 0, 0, 0
    to_decision, to_done = [], []
    for r in rows:
        month = months[r.created_at.astimezone().month - 1]
        if r.id not in seen:
            seen.add(r.id)
            month["requests"] += 1
            new_users += r.new_user
            areas[r.area] += 1
            departments[r.recipient_department.strip()] += 1
        if r.item is None:
            continue
        month["groups"] += 1
        month[r.state] += 1
        states[r.state] += 1
        entry = groups.setdefault(r.group_name, {"label": r.group_name, "count": 0, "granted": 0})
        entry["count"] += 1
        entry["granted"] += r.state == "umgesetzt"
        if r.decided_at:
            approved += r.state != "abgelehnt"
            rejected += r.state == "abgelehnt"
            to_decision.append((r.decided_at - r.created_at).total_seconds() / 3600)
        if r.state == "umgesetzt" and r.done_at:
            to_done.append((r.done_at - r.created_at).total_seconds() / 3600)
    total, count = sum(states.values()), len(seen)
    peak = max((m["requests"] for m in months), default=0)
    for m in months:
        m["height"] = round(100 * m["requests"] / peak, 1) if peak else 0
        m["other"] = m["gestrichen"] + m["zurueckgezogen"]
        m["open"] = m["ausstehend"] + m["genehmigt"]

    def ranked(entries: list[dict]) -> list[dict]:
        entries = sorted(entries, key=lambda e: (-e["count"], e["label"].lower()))[:REPORT_TOP]
        top = entries[0]["count"] if entries else 0
        return [{**e, "width": round(100 * e["count"] / top, 1)} for e in entries]

    return {
        "year": year, "requests": count, "groups": total, "new_users": new_users,
        "per_request": f"{total / count:.1f}".replace(".", ",") if count else "–",
        "areas": [(permgroups.AREA_LABELS[key], n) for key, n in sorted(areas.items())],
        "months": months,
        "outcomes": [{"key": key, "label": label, "count": states[key], "share": _share(states[key], total),
                      "width": round(100 * states[key] / max(states.values()), 1) if total else 0}
                     for key, label in OUTCOMES if states[key]],
        "decided": approved + rejected, "approved": approved, "rejected": rejected,
        "approved_share": _share(approved, approved + rejected),
        "to_decision": span(median(to_decision) if to_decision else None),
        "to_done": span(median(to_done) if to_done else None),
        "top_groups": ranked(list(groups.values())),
        "departments": ranked([{"label": name, "count": n} for name, n in departments.items()]),
    }


# --- Erinnerungen und Aufbewahrung (C-151) --------------------------------------------------------------

async def send_due_reminders(conn: AsyncConnection, settings: Settings, today: date) -> int:
    """Für die Hintergrundschleife. Nach permreq_remind_days Tagen ohne Bewegung: Wer entscheiden muss, wird
    erinnert, die IT an Genehmigtes, das auf die Umsetzung wartet; danach im selben Abstand wieder. Der
    Antragsteller bekommt einmal den Stand seines Antrags. Liefert die Zahl der Mitteilungen."""
    days = settings.permreq_remind_days
    # abgeschaltete Mitteilungen: nichts prüfen und nichts als erinnert vermerken, Fälliges kommt nach dem Einschalten
    if days <= 0 or muted() or (await module_states(conn))["berechtigungsantraege"] == "aus":
        return 0
    before = today - timedelta(days=days)
    rows = (await conn.execute(text(
        "SELECT i.id, i.request_id, i.state, i.owner_email, i.group_name, i.follows <> '{}' AS follower, "
        "       coalesce(i.reminded_on, (CASE WHEN i.state = 'genehmigt' THEN coalesce(i.decided_at, r.created_at) "
        "                                ELSE r.created_at END)::date) <= :b AS due "
        "FROM permission_request_items i JOIN permission_requests r ON r.id = i.request_id "
        "WHERE r.state = 'offen' AND i.state = ANY(:s) ORDER BY i.request_id, i.id"),
        {"b": before, "s": list(OPEN_ITEMS)})).mappings().all()
    sent = 0
    for request_id in dict.fromkeys(row["request_id"] for row in rows):
        mine = [row for row in rows if row["request_id"] == request_id]
        due = [row for row in mine if row["due"]]
        if not due:
            continue
        request = (await conn.execute(text(
            "SELECT id, created_by, recipient_name, requester_name, requester_reminded, created_at "
            "FROM permission_requests WHERE id = :r"), {"r": request_id})).mappings().one()
        reminded: set[int] = set()
        pending = [row for row in due if row["state"] == "ausstehend" and not row["follower"]]
        for user_id, n in (await deciders(conn, [row["owner_email"] for row in pending])).items():
            await tell(conn, user_id, "erinnerung", request,
                       f"Erinnerung: Berechtigungsantrag für {request['recipient_name']} wartet auf Ihre Entscheidung",
                       f"{plural(n)}, gestellt am {request['created_at'].astimezone().strftime('%d.%m.%Y')} "
                       f"von {request['requester_name']}.")
            reminded.add(user_id)
        approved = [row for row in due if row["state"] == "genehmigt"]
        if approved:
            for user_id in await users_with_right(conn, "permreq.manage"):
                await tell(conn, user_id, "erinnerung", request,
                           f"Erinnerung: Berechtigungsantrag für {request['recipient_name']} wartet auf die Umsetzung",
                           f"{plural(len(approved))} genehmigt.")
                reminded.add(user_id)
        sent += len(reminded)
        await conn.execute(text("UPDATE permission_request_items SET reminded_on = :t WHERE id = ANY(:i)"),
                           {"t": today, "i": [row["id"] for row in due]})
        if request["requester_reminded"] is None and request["created_by"]:
            if request["created_by"] not in reminded:  # wer selbst gerade erinnert wurde, kennt den Stand
                labels = dict(ITEM_STATES)
                await tell(conn, request["created_by"], "erinnerung", request,
                           f"Ihr Berechtigungsantrag für {request['recipient_name']} ist noch offen",
                           "\n".join(f"{row['group_name']}: {labels[row['state']]}" for row in mine
                                     if not row["follower"]))
                sent += 1
            await conn.execute(text("UPDATE permission_requests SET requester_reminded = :t WHERE id = :r"),
                               {"t": today, "r": request_id})
    return sent


async def purge(conn: AsyncConnection, months: int) -> int:
    """Abgeschlossene und zurückgezogene Anträge löschen, deren letzte Änderung länger als months Monate zurückliegt
    (0: nie). Liefert ihre Zahl; das Protokoll hält sie fest."""
    if months <= 0:
        return 0
    removed = (await conn.execute(text(
        "DELETE FROM permission_requests WHERE state <> 'offen' AND updated_at < now() - make_interval(months => :m)"),
        {"m": months})).rowcount
    if removed:
        await audit.record(conn, "berechtigungsantrag.geloescht", None, "", anzahl=removed, monate=months)
    return removed
