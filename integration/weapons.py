"""
Which gun is it -- every weapon, identified from the replay's own data.

Each weapon entity is declared in an init record that carries its STARTING ammunition:

    5F 85 CC 85                         init marker
    <type prefix> <weapon eid> 00000000  (Type A: 1A 1E D1 7F D6; Type B adds 22 B6 69 CB 6A 01 01)
    AF 99 E1 0B 23 <weapon eid> 00000000
    77 CA 96 DE                         the ammo event marker (integration/shots.py)
    04 <loaded u32> 22 <0x3E6D5B6D>     magazine capacity + the chambered round
    04 <reserve u32> 22 <0xAA4BBC34>    the starting reserve

`(loaded, reserve)` is a fingerprint, and together with the operator -- who carries only two or
three primaries and two or three secondaries, which almost always differ -- it names the gun.
Reverse-engineered 2026-12-11.

Read from the INIT record specifically. `shots.weapon_fire`'s `mag_size` is the running maximum of
`loaded` over every ammo event of the round, which is the same number most of the time but can be
polluted; the init record holds the canonical starting values.

This retires an assumption that was wrong. `shots.MAG_TRUST` treated `loaded` readings of
35/41/70/80 as "things that are not magazines" and excluded them. They are real guns: 41 is Ela's
Scorpion EVO 3 A1 (40 + 1 -- this module's sibling shot_owners.py already said so in its own
docstring), 35 is Frost's 9mm C1 (34 + 1), and the larger values are drum and box LMGs. Every
weapon is readable; none needs to be thrown away for its capacity.

No separate model-id property exists. Property 0x54E5D055 on the slot item looked like one (94
distinct values, "99% purity") but was a per-record float, and purity scored it highly only
because a value unique to one record is trivially carried by one operator. A real key must REPEAT.
"""
from __future__ import annotations

import struct
from typing import Iterable, Optional

from integration import shot_owners as _so
from integration import shots as _shots

INIT_SEARCH = 96          # the ammo marker sits this far, at most, past the init marker

# Letters NFKD does not decompose, so accent-folding alone would leave them in place.
_FOLD = str.maketrans({"Ø": "O", "ø": "o", "Æ": "AE", "æ": "ae", "Œ": "OE", "œ": "oe", "ß": "ss"})


def operator_of(player: dict) -> Optional[str]:
    """The operator a player actually LOCKED IN, as a stable display name ("Fuze", "Solid Snake").

    Prefers `roleName` over dissect's `operator` field. The operator field is the pick BEFORE an
    attacker's prep-phase operator swap (r6-dissect player.go: "Op before atk role swaps"), so it is
    wrong whenever a player swapped -- measured 2026-12-11 on 30 rounds: operator disagreed with
    roleName for 9.7% of players, and beyond spelling variants the disagreements were real (Flores
    recorded for a FUZE, Osa for a FINKA, Buck for an IANA). Using it filed guns under the wrong
    operator in the weapon catalogue. database/game_catalog.resolve_operator already trusts
    roleName for exactly this reason; this matches it.

    roleName arrives upper-case and sometimes mojibake ("TUBARÃƒO" for TUBARÃO), so it is repaired,
    accent-folded and title-cased; the dissect field is the fallback when roleName is empty.
    """
    import re
    import unicodedata

    role = str(player.get("roleName") or "").strip()
    if role:
        # Undo double-encoding when it is there ("TUBARÃƒO" -> "TUBARÃO"). cp1252 first: the
        # stray "ƒ" in that example is outside Latin-1. A correctly encoded name fails to decode
        # and is left alone, so this is safe on clean input too.
        for codec in ("cp1252", "latin-1"):
            try:
                role = role.encode(codec).decode("utf-8")
                break
            except (UnicodeEncodeError, UnicodeDecodeError):
                continue
        role = unicodedata.normalize("NFKD", role.translate(_FOLD))
        role = "".join(c for c in role if not unicodedata.combining(c))
        return " ".join(w.capitalize() for w in role.split()) or None
    name = str(((player.get("operator") or {}) if isinstance(player.get("operator"), dict)
                else {}).get("name") or "").strip()
    if not name:
        return None
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)            # "SolidSnake" -> "Solid Snake"


def _u32(data: bytes, o: int) -> int:
    return struct.unpack_from("<I", data, o)[0] if 0 <= o and o + 4 <= len(data) else -1


def init_fingerprints(data: bytes) -> dict[int, dict]:
    """{weapon entity: {"loaded", "reserve", "type"}} from every weapon-init record.

    The FIRST init record of an entity wins; a weapon re-declared later keeps its first reading.
    A record whose ammo block does not parse is skipped rather than guessed at.
    """
    out: dict[int, dict] = {}
    i = data.find(_so.INIT_MARK)
    while i != -1:
        for prefix, eid_off, _items in _so.INIT_TYPES:
            if data[i + 4:i + 4 + len(prefix)] != prefix:
                continue
            eid = _u32(data, i + eid_off)
            if eid >> 24 < 0xF0 or eid in out:
                break
            m = data.find(_shots.AMMO_MARK, i, i + INIT_SEARCH)
            if m == -1:
                break
            fields: dict[int, int] = {}
            pos = m + 4
            for _ in range(_shots.MAX_TLV_RECORDS):
                if pos + 10 > len(data) or data[pos] != 0x04 or data[pos + 5] not in (0x22, 0x23):
                    break
                fields[_u32(data, pos + 6)] = _u32(data, pos + 1)
                pos += 10
            loaded = fields.get(_shots.H_LOADED)
            if loaded is not None:
                out[eid] = {"loaded": loaded, "reserve": fields.get(_shots.H_RESERVE),
                            "type": "A" if prefix == _so.TYPE_A else "B"}
            break
        i = data.find(_so.INIT_MARK, i + 4)
    return out


def round_weapons(data: bytes, dissect: dict,
                  owners: Optional[dict[int, str]] = None) -> dict[int, dict]:
    """{weapon entity: {"user", "operator", "slot", "loaded", "reserve", "magazine", "name"}}.

    Ownership comes from `shot_owners.chain_owners` -- the resolver validated at 96-98% of a
    round's shots -- and the gun from the init record's fingerprint. The SLOT is then a property of
    the GUN, looked up in the catalogue, not read from the stream.

    Reading the slot from the stream does not work. Each init record exposes two candidate
    item-ref positions: the one BEFORE the record is the weapon's own item, the one AFTER usually
    belongs to the NEXT weapon declared (measured: using "after" alone filed 94 rifle-sized guns as
    secondaries; "before" filed 15). Even "before" left primaries and secondaries lopsided (33 vs
    72 operator combos), because when both refs belong to the same player nothing flags the wrong
    one. Since `(operator, loaded, reserve)` already names the gun, the slot is not needed to
    identify it at all.

    `magazine` is `loaded - 1`, the number printed on the gun. A fingerprint the catalogue does not
    know still gets a stable descriptive name -- it is a distinct, identified gun, never dropped.
    """
    from integration.weapon_catalog import lookup
    ops = {p.get("username"): operator_of(p)
           for p in (dissect.get("players") or []) if p.get("username")}
    if owners is None:
        users = [p.get("username") for p in (dissect.get("players") or []) if p.get("username")]
        owners = _so.chain_owners(data, users, set(_shots.weapon_fire(data)))
    prints = init_fingerprints(data)
    out: dict[int, dict] = {}
    for eid, user in owners.items():
        fp = prints.get(eid)
        if not fp:
            continue
        op = ops.get(user)
        name, slot = lookup(op, fp["loaded"], fp["reserve"])
        out[eid] = {"user": user, "operator": op, "slot": slot,
                    "loaded": fp["loaded"], "reserve": fp["reserve"],
                    "magazine": fp["loaded"] - 1 if fp["loaded"] else None,
                    "name": name}
    return out
