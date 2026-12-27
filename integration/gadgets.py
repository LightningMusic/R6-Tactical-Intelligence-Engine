"""
Placed gadgets from a round's .rec: what each one is, who it belongs to, where and when it appeared.

What it is comes from the object itself. Every object in a round (gadget, drone, camera, a gun dropped at a death)
is introduced once by a `61 73 85 FE` packet, and that packet carries resource ids that name its kind. The kinds we
can name are in `integration/gadget_types.py`, worked out over 400 archived rounds (step 8 of docs/ROADMAP.md;
evidence in docs/RESEARCH_FINDINGS.md, Gadgets): a kind only gets an ability's name when the operator who carries
that ability is in every round it shows up in, and the players standing at it when it appears are that operator.

Who it belongs to: for a named kind, the player on that operator (it is their ability, so only they can have set it
down). For a kind we can't name yet, the player who stood next to it when it appeared (within OWNER_M on the same
floor), and the type stays "unidentified": it is never guessed from that player's operator, which is how a gun
dropped at Doc's death once became a "Doc gadget". Objects that appear where a player dies are left out.

A None owner means "couldn't tell", never "nobody's".
"""
from __future__ import annotations

import math
import re
import struct
import unicodedata
from typing import Any, Callable, Optional

from integration.gadget_types import DEATH_DROPS, TYPES
from integration.item_ids import ITEM_IDS
from integration.positions import FC, _ref_at, at

INTRO = bytes([0x61, 0x73, 0x85, 0xFE])
OWNER_M = 2.5          # an unnamed object starts this close to whoever set it
FLOOR_M = 2.5          # ...and on the same floor
MIN_SAMPLES = 3        # fewer packets than this is noise, not a settled placement
MAX_SAMPLES = 400
SPREAD_M = 2.0         # it has to stay put (a placement, not a roaming entity)
MAX_INTRO = 2000       # introduction packets are a few hundred bytes; anything longer isn't one
UNIDENTIFIED = "unidentified"


def _norm(s: Any) -> str:
    """Name key for matching usernames and operators: accents folded, letters and digits only."""
    s = unicodedata.normalize("NFKD", str(s or "")).replace("ø", "o").replace("Ø", "o")
    return re.sub(r"[^a-z0-9]", "", "".join(ch for ch in s if not unicodedata.combining(ch)).lower())


def _resource_id(pkt: bytes) -> Optional[int]:
    """The first resource id in an introduction packet: an 8-byte little-endian value whose top three bytes are zero
    and whose fifth and lowest bytes aren't, and which isn't an entity reference (those start 0xF0)."""
    for k in range(0, len(pkt) - 7):
        v = struct.unpack_from("<Q", pkt, k)[0]
        if v >> 40 == 0 and (v >> 32) & 0xFF and (v & 0xFF) and (v >> 32) != 0xF0:
            return v
    return None


def object_types(data: bytes) -> dict[int, int]:
    """{entity ref: resource id} for every object the round introduces."""
    out: dict[int, int] = {}
    i = data.find(INTRO)
    while i != -1:
        if i >= 4 and i + 8 <= len(data):
            ref = struct.unpack_from("<I", data, i + 4)[0]
            ln = struct.unpack_from("<I", data, i - 4)[0]
            if 0 < ln <= MAX_INTRO:
                rid = _resource_id(data[i:i + ln])
                if rid is not None:
                    out[ref] = rid
        i = data.find(INTRO, i + 1)
    return out


def placed_entities(data: bytes, t_at: Callable[[int], float]) -> list[tuple[int, Optional[float], float, float, float]]:
    """(entity ref, spawn time, x, y, z) for every entity that appears at a fixed spot and stays."""
    first: dict[int, tuple[int, float, float, float]] = {}
    pts: dict[int, list[tuple[float, float, float]]] = {}
    i = data.find(FC)
    while i != -1:
        if i + 20 <= len(data):
            f = struct.unpack_from("<H", data, i + 4)[0]
            if f & 0x0100:
                ref = _ref_at(data, i)
                if ref is not None:
                    x, y, z = struct.unpack_from("<3f", data, i + 6)
                    if all(math.isfinite(v) and abs(v) < 500 for v in (x, y, z)) and z > -50:
                        pts.setdefault(ref, []).append((x, y, z))
                        if ref not in first:
                            first[ref] = (i, x, y, z)
        i = data.find(FC, i + 1)
    out = []
    for ref, ps in pts.items():
        if not (MIN_SAMPLES <= len(ps) <= MAX_SAMPLES):
            continue
        xs = [p[0] for p in ps]
        ys = [p[1] for p in ps]
        if (max(xs) - min(xs)) >= SPREAD_M or (max(ys) - min(ys)) >= SPREAD_M:
            continue
        off, x, y, z = first[ref]
        out.append((ref, t_at(off), x, y, z))
    return out


def _operator(value: Any) -> str:
    if isinstance(value, dict):                       # newer replays nest operator as {"name": ...}
        value = value.get("name") or ""
    return str(value or "")


def decode_gadgets(data: bytes, positions: Optional[dict], t_at: Optional[Callable[[int], float]],
                   op_of: Optional[dict] = None) -> Optional[list[dict[str, Any]]]:
    """[{"t","x","y","z","who","op","type","type_id","owner_by"}] one per placed gadget.

    op_of maps a username (any case or punctuation) to that player's operator (the roster's, from roleName).
    "type" is the gadget's name, or "unidentified"; "type_id" the resource id as hex; "owner_by" says how the owner was
    found: "operator" (the one player who carries that gadget) or "nearest" (stood next to it when it appeared)."""
    if t_at is None or not positions:
        return None
    players = positions.get("players") or {}
    ops = {_norm(k): _operator(v) for k, v in (op_of or {}).items()}
    op_by_player = {name: ops.get(_norm(name), "") for name in players}
    kinds = object_types(data)
    out = []
    for ref, t, x, y, z in placed_entities(data, t_at):
        if t is None or t < 1:
            continue
        rid = kinds.get(ref)
        if rid in DEATH_DROPS:
            continue
        # An operator's own version of a secondary (integration/item_ids.py) comes first: step 8's table, which named
        # types by which operator was in the round, took several of them for that operator's ability (Thorn's wire as
        # Razorbloom, Castle's alarm as Armor Panel, Kaid's Nitro as the claw; RESEARCH_FINDINGS, Gadgets, 2026-12-26).
        known = (ITEM_IDS.get(rid) or TYPES.get(rid)) if rid is not None else None

        def nearest(names, limit=None):
            best = None
            for name in names:
                q = at((players.get(name) or {}).get("pts") or [], t)
                if q is None:
                    continue
                if limit is not None and abs(q[3] - z) > FLOOR_M:
                    continue
                d = math.hypot(q[1] - x, q[2] - y)
                if best is None or d < best[0]:
                    best = (d, name)
            return best if best and (limit is None or best[0] <= limit) else None

        if known:
            gadget, carrier = known
            carriers = [n for n, op in op_by_player.items() if _norm(op) == _norm(carrier)]
            best = nearest(carriers) if carriers else None
            who = best[1] if best else (carriers[0] if len(carriers) == 1 else None)
            out.append({"t": round(t, 1), "x": round(x, 1), "y": round(y, 1), "z": round(z, 1),
                        "who": who, "op": carrier, "type": gadget, "type_id": f"{rid:#x}", "owner_by": "operator"})
            continue
        best = nearest(players, OWNER_M)
        if not best:
            continue
        who = best[1]
        out.append({"t": round(t, 1), "x": round(x, 1), "y": round(y, 1), "z": round(z, 1),
                    "who": who, "op": op_by_player.get(who) or "", "type": UNIDENTIFIED,
                    "type_id": f"{rid:#x}" if rid is not None else None, "owner_by": "nearest"})
    return sorted(out, key=lambda g: g["t"])
