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


def decode_items(data: bytes, positions: Optional[dict], t_at: Optional[Callable[[int], Optional[float]]],
                 op_of: Optional[dict] = None, ids: Optional[dict[int, tuple[str, str]]] = None) -> Optional[list[dict]]:
    """[{"t", "x", "y", "z", "t_rest", "x_rest", "y_rest", "z_rest", "who", "op", "gadget", "type_id"}], one per
    secondary gadget thrown or set down; (t, x, y, z) where it was let go, *_rest where it came to rest (for a thrown
    explosive: where it went off). Times on the movement clock. None when the round has no positions."""
    if t_at is None or not positions:
        return None
    if ids is None:
        from integration.item_ids import ITEM_IDS as ids
    players = positions.get("players") or {}
    ops = {_norm(k): (v.get("name", "") if isinstance(v, dict) else str(v or "")) for k, v in (op_of or {}).items()}
    op_by_player = {name: ops.get(_norm(name), "") for name in players}
    out = []
    for ref, it in item_entities(data).items():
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
        out.append({"t": round(t, 2), "x": round(x, 2), "y": round(y, 2), "z": round(z, 2),
                    "t_rest": round(t1, 2) if t1 is not None else None,
                    "x_rest": round(x1, 2), "y_rest": round(y1, 2), "z_rest": round(z1, 2),
                    "who": who, "op": op, "gadget": gadget, "type_id": f"{it['rid']:#x}"})
    return sorted(out, key=lambda g: g["t"])
