"""
Secondary gadgets from the round's own item entities: what was thrown or set down, by whom, when and where it landed.

Every item a player carries (each gadget charge, the guns, the defuser) is created when the round starts and parked
at (0, 0, -100). One that is thrown or set down gets world position packets from then on: its flight and the spot
where it comes to rest (a Nitro Cell's last packet is within 0.3 m of where stats.cc says it went off). Items still in
a player's hands only get small offsets from the hand and are skipped here.

What it is: the resource id in the item's introduction packet is that operator's own version of the item (Sledge's
Frag Grenade has a different id from Deimos's), so one id names both the gadget and the operator carrying it. The ids
are listed in `integration/item_ids.py`, generated from the archive against the replay's own loadouts
(`integration/loadouts.py`) and checked on the stats.cc matches. Whose it is: the player on that operator; when two
players are on it (unranked lobbies), the one standing nearest the spot where it was let go.

Evidence and scripts: docs/RESEARCH_FINDINGS.md, "Gadgets" (2026-12-26, item entities).
"""
from __future__ import annotations

import collections
import math
import struct
from typing import Any, Callable, Optional

from integration.gadgets import INTRO, MAX_INTRO, _norm
from integration.positions import FC, _ref_at, at

PARK_Z = -100.0          # where items wait until used
OWNER_M = 2.5            # a released item starts this close to whoever let it go


def _intro_ids(pkt: bytes) -> tuple[Optional[int], Optional[int]]:
    """(class hash, resource id): the resource id as integration/gadgets reads it, the class the u32 right before it
    (0x16F69084 thrown grenades and cells, 0x9A86604C wire and claymores, ...)."""
    for k in range(4, len(pkt) - 7):
        v = struct.unpack_from("<Q", pkt, k)[0]
        if v >> 40 == 0 and (v >> 32) & 0xFF and (v & 0xFF) and (v >> 32) != 0xF0:
            return struct.unpack_from("<I", pkt, k - 4)[0], v
    return None, None


def _world(f: int, x: float, y: float, z: float) -> bool:
    """A packet that places the item in the map (not parked, not an offset from a hand)."""
    return bool(f & 0x0100) and abs(z - PARK_Z) > 1 and math.hypot(x, y) > 3 and max(abs(x), abs(y), abs(z)) < 500


def item_entities(data: bytes) -> dict[int, dict[str, Any]]:
    """{entity ref: {"cls", "rid", "world": [(offset, x, y, z)]}} for every entity first seen parked at (0, 0, -100)."""
    intro: dict[int, bytes] = {}
    i = data.find(INTRO)
    while i != -1:
        if i >= 4 and i + 8 <= len(data):
            ref = struct.unpack_from("<I", data, i + 4)[0]
            ln = struct.unpack_from("<I", data, i - 4)[0]
            if 0 < ln <= MAX_INTRO:
                intro[ref] = data[i:i + ln]
        i = data.find(INTRO, i + 1)
    first: dict[int, tuple[float, float, float]] = {}
    world: dict[int, list[tuple[int, float, float, float]]] = collections.defaultdict(list)
    i = data.find(FC)
    while i != -1:
        if i + 18 <= len(data):
            ref = _ref_at(data, i)
            if ref is not None:
                f = struct.unpack_from("<H", data, i + 4)[0]
                x, y, z = struct.unpack_from("<3f", data, i + 6)
                if all(math.isfinite(v) for v in (x, y, z)):
                    if ref not in first:
                        first[ref] = (x, y, z)
                    elif _world(f, x, y, z):
                        world[ref].append((i, x, y, z))
        i = data.find(FC, i + 1)
    out = {}
    for ref, (x, y, z) in first.items():
        if abs(x) < 0.01 and abs(y) < 0.01 and abs(z - PARK_Z) < 0.01:
            cls, rid = _intro_ids(intro[ref]) if ref in intro else (None, None)
            out[ref] = {"cls": cls, "rid": rid, "world": world.get(ref, [])}
    return out


DESTROYED_BIT = 0x0800   # a placed item's packet with this flag bit: it was destroyed (2026-12-27, d2-d5)
# Kinds where the bit was checked: a wire, shield or alarm with an enemy blast on it gets it 0.1-0.3 s after the blast
# (6 of 6), and none of stats.cc's 39 wire hits came from a wire after it. Claymores never get it (0 of 58: their trigger
# is another record), and for thrown abilities the item entity is only the projectile, so it means something else there.
DESTROYABLE = frozenset({"Barbed Wire", "Deployable Shield", "Proximity Alarm", "Bulletproof Camera"})


def destroyed_at(data: bytes, refs: set[int]) -> dict[int, int]:
    """{entity ref: stream offset of its first destroyed packet} for the given item entities. Flags with any of the
    top four bits set are round-start state dumps, not events, and are skipped."""
    out: dict[int, int] = {}
    i = data.find(FC)
    while i != -1:
        if i + 6 <= len(data):
            ref = _ref_at(data, i)
            if ref in refs and ref not in out:
                f = struct.unpack_from("<H", data, i + 4)[0]
                if f & DESTROYED_BIT and not f & 0xF000:
                    out[ref] = i
        i = data.find(FC, i + 1)
    return out


def broken_by(data: bytes) -> dict[int, list[tuple[int, int]]]:
    """{entity ref: [(stream offset, level object id)]} for every destructible surface (wall, floor, barricade) an
    entity broke: the destruction stream's object updates name the entity that caused them (integration/walls.py), and
    for a thrown or placed gadget that is the item's own entity (2026-12-27, u43: 35 of 47 Impact Grenades, 15 of 26
    Frags, 10 of 34 Nitro Cells, every Breach Charge)."""
    from integration import walls as W
    out: dict[int, list[tuple[int, int]]] = collections.defaultdict(list)
    for off, oid, cause, _res, _n in W.object_updates(data, W.map_objects(data)):
        out[cause].append((off, oid))
    return out


def decode_items(data: bytes, positions: Optional[dict], t_at: Optional[Callable[[int], Optional[float]]],
                 op_of: Optional[dict] = None, ids: Optional[dict[int, tuple[str, str]]] = None,
                 broke: Optional[dict[int, list[tuple[int, int]]]] = None) -> Optional[list[dict]]:
    """[{"t", "x", "y", "z", "t_rest", "x_rest", "y_rest", "z_rest", "who", "op", "gadget", "type_id"}], one per
    secondary gadget thrown or set down; (t, x, y, z) where it was let go, *_rest where it came to rest (for a thrown
    explosive: where it went off). Plus "opened" (how many walls, floors or barricades it broke) and "t_opened" (when the
    first broke) for one that broke any, and "t_destroyed" for a wire, shield, alarm or camera that was destroyed
    before the round ended (DESTROYABLE). Times on the movement clock. None when the round has no positions."""
    if t_at is None or not positions:
        return None
    if ids is None:
        from integration.item_ids import ITEM_IDS as ids
    if broke is None:
        broke = broken_by(data)
    players = positions.get("players") or {}
    ops = {_norm(k): (v.get("name", "") if isinstance(v, dict) else str(v or "")) for k, v in (op_of or {}).items()}
    op_by_player = {name: ops.get(_norm(name), "") for name in players}
    ents = item_entities(data)
    gone = destroyed_at(data, {r for r, it in ents.items() if it["world"] and it["rid"] is not None
                               and (ids.get(it["rid"]) or ("",))[0] in DESTROYABLE})
    out = []
    for ref, it in ents.items():
        known = ids.get(it["rid"]) if it["rid"] is not None else None
        if not known or not it["world"]:
            continue
        gadget, op = known
        o0, x, y, z = it["world"][0]
        o1, x1, y1, z1 = it["world"][-1]
        t, t1 = t_at(o0), t_at(o1)
        if t is None:
            continue
        carriers = [n for n, o in op_by_player.items() if _norm(o) == _norm(op)]
        who = None
        if len(carriers) == 1:
            who = carriers[0]
        elif carriers:
            near = []
            for n in carriers:
                q = at((players.get(n) or {}).get("pts") or [], t)
                if q is not None:
                    near.append((math.dist(q[1:4], (x, y, z)), n))
            if near and min(near)[0] <= OWNER_M:
                who = min(near)[1]
        rec = {"t": round(t, 2), "x": round(x, 2), "y": round(y, 2), "z": round(z, 2),
               "t_rest": round(t1, 2) if t1 is not None else None,
               "x_rest": round(x1, 2), "y_rest": round(y1, 2), "z_rest": round(z1, 2),
               "who": who, "op": op, "gadget": gadget, "type_id": f"{it['rid']:#x}"}
        hits = broke.get(ref) or []
        if hits:
            rec["opened"] = len({oid for _o, oid in hits})
            t_o = t_at(min(o for o, _oid in hits))
            rec["t_opened"] = round(t_o, 2) if t_o is not None else None
        if ref in gone and gone[ref] > o1:
            t_d = t_at(gone[ref])
            if t_d is not None:
                rec["t_destroyed"] = round(t_d, 2)
        out.append(rec)
    return sorted(out, key=lambda g: g["t"])
