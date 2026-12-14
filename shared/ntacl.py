"""Windows-Rechte (NTFS) einer Datei auswerten: Wer darf sie lesen?

Gelesen wird der Sicherheitsbeschreiber, wie ihn der Server über SMB liefert ([MS-DTYP] 2.4.6, selbstbezogen).
Ausgewertet wird nur die Zugriffsliste (DACL). Im Zweifel gilt „darf nicht“:

- Ein Verbot zum Lesen gilt für die genannte Kennung immer, auch wenn Windows es wegen der Reihenfolge der
  Einträge im Einzelfall nicht anwenden würde.
- Einträge mit Bedingung (Callback) erlauben nichts, verbieten aber.
- Eine Datei ohne lesbare Zugriffsliste sieht niemand.

Kennungen (SID) stehen in der Schreibweise „S-1-5-21-…“.
"""

import struct
from collections.abc import Iterable
from dataclasses import dataclass

EVERYONE = "S-1-1-0"
AUTHENTICATED_USERS = "S-1-5-11"
BUILTIN_USERS = "S-1-5-32-545"  # lokale Gruppe „Benutzer“ des Servers; enthält in einer Domäne die Domänen-Benutzer
DOMAIN_PREFIX = "S-1-5-21-"
DOMAIN_USERS_RID = "513"

# FILE_READ_DATA, GENERIC_READ, GENERIC_ALL
READ_MASK = 0x00000001 | 0x80000000 | 0x10000000
ALLOWED, DENIED, ALLOWED_CALLBACK, DENIED_CALLBACK = 0x00, 0x01, 0x09, 0x0A
INHERIT_ONLY = 0x08
DACL_PRESENT = 0x0004


class AclError(ValueError):
    """Der Sicherheitsbeschreiber ist nicht lesbar."""


@dataclass(frozen=True)
class Readers:
    allow: frozenset[str]
    deny: frozenset[str]

    def principals(self) -> list[str]:
        """Zeilen für document_access: s:<SID> darf lesen, x:<SID> darf nicht."""
        return sorted([f"s:{sid}" for sid in self.allow] + [f"x:{sid}" for sid in self.deny])


def sid_text(value) -> str | None:
    """SID aus Bytes ([MS-DTYP] 2.4.2.2) oder Text; None, wenn es keine ist."""
    if isinstance(value, str):
        value = value.strip().upper()
        return value if value.startswith("S-1-") else None
    if not isinstance(value, bytes | bytearray) or len(value) < 8:
        return None
    revision, count = value[0], value[1]
    if revision != 1 or len(value) < 8 + 4 * count:
        return None
    authority = int.from_bytes(value[2:8], "big")
    subs = struct.unpack(f"<{count}I", value[8:8 + 4 * count])
    return "-".join(["S", "1", str(authority), *(str(s) for s in subs)])


def readers(descriptor: bytes) -> Readers:
    """Wer die Datei lesen darf und wem es verboten ist. Ohne Zugriffsliste (NULL-DACL) dürfen alle."""
    if len(descriptor) < 20:
        raise AclError("Sicherheitsbeschreiber zu kurz")
    control, = struct.unpack_from("<H", descriptor, 2)
    offset, = struct.unpack_from("<I", descriptor, 16)
    if not control & DACL_PRESENT or offset == 0:
        return Readers(frozenset({EVERYONE}), frozenset())
    if offset + 8 > len(descriptor):
        raise AclError("Zugriffsliste außerhalb des Beschreibers")
    size, count = struct.unpack_from("<HH", descriptor, offset + 2)
    end = min(len(descriptor), offset + size)
    position = offset + 8
    allow: set[str] = set()
    deny: set[str] = set()
    for _ in range(count):
        if position + 8 > end:
            raise AclError("Eintrag der Zugriffsliste abgeschnitten")
        kind, flags, length = struct.unpack_from("<BBH", descriptor, position)
        if length < 8 or position + length > end:
            raise AclError("Eintrag der Zugriffsliste hat eine ungültige Länge")
        if kind in (ALLOWED, DENIED, ALLOWED_CALLBACK, DENIED_CALLBACK) and not flags & INHERIT_ONLY:
            mask, = struct.unpack_from("<I", descriptor, position + 4)
            sid = sid_text(bytes(descriptor[position + 8:position + length]))
            if sid is None:
                raise AclError("Kennung in der Zugriffsliste nicht lesbar")
            if mask & READ_MASK:
                if kind == ALLOWED:
                    allow.add(sid)
                elif kind in (DENIED, DENIED_CALLBACK):
                    deny.add(sid)
        position += length
    return Readers(frozenset(allow), frozenset(deny))


def account_sids(own: str | None, groups: Iterable[str] = ()) -> tuple[str, ...]:
    """Alle Kennungen, unter denen ein Konto auf einem Windows-Server gilt: es selbst, seine Gruppen (auch über
    mehrere Stufen, die muss der Aufrufer liefern), die Domänen-Benutzer seiner Domäne und die festen Gruppen
    „Jeder“, „Authentifizierte Benutzer“ und „Benutzer“. Ohne eigene Kennung: keine."""
    own = sid_text(own) if own else None
    if not own:
        return ()
    found = {own, EVERYONE, AUTHENTICATED_USERS, BUILTIN_USERS}
    found |= {sid for sid in (sid_text(g) for g in groups) if sid}
    if own.startswith(DOMAIN_PREFIX) and own.count("-") >= 7:
        found.add(own.rsplit("-", 1)[0] + "-" + DOMAIN_USERS_RID)
    return tuple(sorted(found))


# Konten (Alias u), deren Windows-Kennungen aus dem Active Directory stammen: von dort oder damit verknüpft (C-144).
# Bei ihnen ersetzt Microsoft 365 die Kennungen nicht, es kennt nur die dorthin abgeglichenen Gruppen (B-43)
AD_SIDS_SQL = ("(u.auth_provider = 'ldap' OR EXISTS (SELECT 1 FROM user_links k WHERE k.user_id = u.id "
               "AND k.provider = 'ldap'))")
