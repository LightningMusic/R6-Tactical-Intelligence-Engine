"""
Which secondary gadget each player took, read from the replay.

Each player's secondary-gadget item (the loadout holder's SECONDARY_ITEM_HASH link, replay_utility) has records that
carry a value naming the gadget. Found 2026-12-26 against the stats.cc overlay's saved loadouts on its 18 games
(docs/RESEARCH_FINDINGS.md, "Gadgets"): each value below sits on every player who took that gadget and on nobody else
(Bulletproof Camera 38 of 39). Stun, Smoke, Impact EMP and Breach Charge have no value of their own found yet; for those
`by_elimination` uses the operator's options: the one option without a known value is the answer.
"""
from __future__ import annotations

import struct
from typing import Iterable, Optional

from integration import replay_utility as _ru

SECONDARY_IDS: dict[int, str] = {
    0x2687A2D708: "Barbed Wire", 0xBA2D59818: "Bulletproof Camera", 0x58ABEFC39: "Claymore",
    0x2DC3BC7045: "Deployable Shield", 0x463A6A169: "Frag Grenade", 0x4E3BA4741: "Frag Grenade",
    0x3D3EE16B0D: "Hard Breach Charge", 0x58ABEFC5D: "Impact Grenade", 0x2687A30C08: "Nitro Cell",
    0x539E275C77: "Observation Blocker", 0xBA2D597C2: "Proximity Alarm",
    0x2687A30808: "Stun Grenade",          # on all 68 stun carriers but also on 15 others: trusted only when no other
}                                          # option's value is on the item (secondaries(..., options=...))
WEAK = frozenset({"Stun Grenade"})
NO_ID_YET = frozenset({"Smoke Grenade", "Impact EMP Grenade", "Breach Charge"})
_RECORD_SPAN = 1200


def _item_map(data: bytes, owners: dict[str, int], hash_bytes: bytes) -> dict[str, int]:
    """username -> item entity, via the loadout holder's slot property."""
    holder_user = {e: u for u, e in owners.items()}
    out: dict[str, int] = {}
    i = data.find(hash_bytes)
    while i != -1:
        if i >= 9 and data[i - 9] in _ru.RECORD_MARKERS and data[i - 4:i] == b"\0\0\0\0" and i + 8 <= len(data):
            h = struct.unpack_from("<I", data, i - 8)[0]
            v = struct.unpack_from("<I", data, i + 4)[0]
            if h in holder_user and v >> 24 == 0xF0:
                out.setdefault(holder_user[h], v)
        i = data.find(hash_bytes, i + 1)
    return out


def _ids_in_records(data: bytes, ent: int) -> set[int]:
    needle = struct.pack("<I", ent) + b"\0\0\0\0"
    found: set[int] = set()
    i = data.find(needle)
    while i != -1:
        if i >= 1 and data[i - 1] in _ru.RECORD_MARKERS:
            seg = data[i + 8:i + 8 + _RECORD_SPAN]
            for k in range(len(seg) - 7):
                v = struct.unpack_from("<Q", seg, k)[0]
                if v in SECONDARY_IDS:
                    found.add(v)
        i = data.find(needle, i + 1)
    return found


def secondaries(data: bytes, usernames: Iterable[str],
                options: Optional[dict[str, Iterable[str]]] = None) -> dict[str, tuple[Optional[str], str]]:
    """username -> (secondary gadget, how): "item" when its item carries the gadget's value, "elimination" when the
    operator's options leave one gadget without a known value, else (None, "unknown"). `options`: username -> that
    player's operator's secondary options (the database's operator_gadget_options); without them only the item's
    own value names it, and a weak value (Stun) only when it is the only one."""
    users = list(usernames)
    owners = _ru.loadout_owners(data, users)
    items = _item_map(data, owners, _ru.SECONDARY_ITEM_HASH)
    out: dict[str, tuple[Optional[str], str]] = {}
    for u in users:
        e = items.get(u)
        found = {SECONDARY_IDS[v] for v in _ids_in_records(data, e)} if e else set()
        opts = set(options.get(u) or []) if options else None
        names = found & opts if opts is not None else set(found)
        # tried 2026-12-26: trusting a gadget's own value when the options list lacks it named 12 more right but 15 more wrong
        strong = names - WEAK
        if len(strong) == 1:
            out[u] = (strong.pop(), "item")
        elif not strong and len(names) == 1:
            out[u] = (names.pop(), "item")
        elif opts is not None and not names:
            out[u] = by_elimination(None, opts)
        else:
            out[u] = (None, "unknown")
    return out


def by_elimination(found: Optional[str], options: Iterable[str]) -> tuple[Optional[str], str]:
    """(secondary, how) from the item's value, else from the operator's options: the one option without a known value.
    how: "item" | "elimination" | "unknown"."""
    if found:
        return found, "item"
    rest = [o for o in options if o in NO_ID_YET]
    return (rest[0], "elimination") if len(rest) == 1 else (None, "unknown")
