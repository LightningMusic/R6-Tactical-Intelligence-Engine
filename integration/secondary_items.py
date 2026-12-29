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
    """{entity ref: {"cls", "rid", "world": [(offset, x, y, z)], "last", "tail"}} for every entity first seen parked at
    (0, 0, -100). "last" is the offset of its last packet and "tail" the flags of its last three (round-start state dumps,
    flags with any of the top four bits set, left out), so how its packets end can be read (picked_up)."""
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
    last: dict[int, int] = {}
    tail: dict[int, collections.deque] = {}
    i = data.find(FC)
    while i != -1:
        if i + 18 <= len(data):
            ref = _ref_at(data, i)
            if ref is not None:
                f = struct.unpack_from("<H", data, i + 4)[0]
                if not f & 0xF000:
                    last[ref] = i
                    tail.setdefault(ref, collections.deque(maxlen=3)).append(f)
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
            out[ref] = {"cls": cls, "rid": rid, "world": world.get(ref, []), "last": last.get(ref),
                        "tail": tuple(tail.get(ref) or ())}
    return out


# A placed ability its owner picks up again (Thorn's Razorbloom, Ela's Grzmot, Kaid's claw, Prisma, Valkyrie's camera,
# Fenrir's mine...): its packets stop on its resting flag, no last world packet or destroyed bit (a bloom ends 0x05C0 then
# 0x0820/0x0560), with the owner beside it, and the owner's charge counter (0x4FBDD114) goes back up by one at that moment
# (abilities a32-a34, 2026-12-29, 18 stats.cc matches: Razorbloom 16 of 20 such ends, against 1 of 81 other ends; Grzmot
# 7 of 8, Electroclaw 7 of 7, Prisma 3 of 3). Re-thrown, the same charge is a new object, so a picked-up one is not a use.
# Only these: each showed the whole pattern (resting end, owner beside it, counter back up) more than once (a34), and the
# app's own run (a35) also marked 2 S.E.L.M.A.s, 1 Kiba, 1 Cluster Charge and 1 Gu, which can't be taken back (Lesion's
# counter refills by itself, so a rise can fall there by chance). Prisma's ids are only probable, so it isn't read yet.
PICKUP_ABILITIES = frozenset({"Razorbloom Shell", "Grzmot Mine", "Electroclaw", "Prisma", "Black Eye Cameras",
                              "F-NATT Dread Mine"})
PICKUP_M = 3.0          # owner this close to where it rested at its last packet
PICKUP_S = 1.5          # and a rise of their counter this close in time
PICKUP_END_S = 0.5      # packets that stop this close to the round's end stopped with the round


def picked_up(it: dict[str, Any], t_last: Optional[float], rest: tuple[float, float, float], owner_pts: list,
              rises: list[float], end: Optional[float]) -> bool:
    """True when the item entity `it` (item_entities) was picked up by its owner (PICKUP_M, PICKUP_S): its last three
    packets carry one flag without the world bit, the owner stood within PICKUP_M of `rest` at its last packet `t_last`,
    and a rise of their counter (`rises`, counter_rises) sits within PICKUP_S of it."""
    tail = it.get("tail") or ()
    if t_last is None or len(tail) < 3 or len(set(tail)) != 1 or tail[0] & 0x0100:
        return False
    if end is not None and t_last >= end - PICKUP_END_S:
        return False
    if not any(abs(r - t_last) <= PICKUP_S for r in rises or ()):
        return False
    q = at(owner_pts or [], t_last)
    return q is not None and abs(q[0] - t_last) <= PICKUP_S and math.dist(q[1:4], rest) <= PICKUP_M


DESTROYED_BIT = 0x0800   # a placed item's packet with this flag bit: it was destroyed (2026-12-27, d2-d5)
# Kinds where the bit was checked: a wire, shield or alarm with an enemy blast on it gets it 0.1-0.3 s after the blast
# (6 of 6), and none of stats.cc's 39 wire hits came from a wire after it. Claymores never get it (0 of 58: their trigger
# is another record), and for thrown abilities the item entity is only the projectile, so it means something else there.
# Bulletproof Cameras were in this list until d25 (denial_2026-12-27): 17 of 29 cameras with the bit got it again 1-66 s
# later, so for a camera it does not mean destroyed (its own EMP pulse? open).
DESTROYABLE = frozenset({"Barbed Wire", "Deployable Shield", "Proximity Alarm"})
# Gadgets an EMP switches off: the bit comes once when it goes off and again when it comes back, 9 s later for an Impact
# EMP Grenade and 15 s for Thatcher's (d25: Bandit's batteries, 6 + 6 pairs; Ubisoft: 9 s / 15 s). A last one with no
# partner, with the round running on long enough for it to have come back, is it going off for good: destroyed, or its
# wall blown open (match 151 r5: a battery off at 109.7 s next to the charge that opened the wall at 112.9 s).
EMP_OFF = frozenset({"Shock Wire"})
EMP_GAP = (8.0, 16.5)


def off_packets(data: bytes, refs: set[int]) -> dict[int, list[int]]:
    """{entity ref: stream offsets of its packets with the destroyed bit} for the given item entities. Flags with any
    of the top four bits set are round-start state dumps, not events, and are skipped."""
    out: dict[int, list[int]] = collections.defaultdict(list)
    i = data.find(FC)
    while i != -1:
        if i + 6 <= len(data):
            ref = _ref_at(data, i)
            if ref in refs:
                f = struct.unpack_from("<H", data, i + 4)[0]
                if f & DESTROYED_BIT and not f & 0xF000:
                    out[ref].append(i)
        i = data.find(FC, i + 1)
    return out


def destroyed_at(data: bytes, refs: set[int]) -> dict[int, int]:
    """{entity ref: stream offset of its first destroyed packet} for the given item entities."""
    return {ref: offs[0] for ref, offs in off_packets(data, refs).items() if offs}


def emp_spans(times: list[float], end: Optional[float]) -> tuple[list[list[float]], Optional[float]]:
    """([[off, on], ...], off for good) from an EMP-able gadget's destroyed-bit times: two in a row EMP_GAP apart are
    one switch-off; a time left over is it going off for good, when the round (ending at `end`) ran EMP_GAP[1] past it.
    The packet often comes twice within a second (and not always in stream order): those are one."""
    one: list[float] = []
    for t in sorted(times):
        if not one or t - one[-1] > 1.0:
            one.append(t)
    times = one
    spans, dead, k = [], None, 0
    while k < len(times):
        if k + 1 < len(times) and EMP_GAP[0] <= times[k + 1] - times[k] <= EMP_GAP[1]:
            spans.append([times[k], times[k + 1]])
            k += 2
            continue
        if dead is None and end is not None and end - times[k] >= EMP_GAP[1]:
            dead = times[k]
        k += 1
    return spans, dead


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


def ability_ids() -> dict[int, tuple[str, str]]:
    """{resource id: (ability, operator)} for the abilities whose item ids are confirmed (integration/ability_ids.py:
    Bandit's batteries, Kaid's claws, Mute's jammers, Thermite's charges, ...). Probable ids and second parts of one
    placement are left out."""
    from integration.ability_ids import ABILITY_IDS
    return {rid: (a, op) for rid, (a, op, tier) in ABILITY_IDS.items() if tier == "CONFIRMED"}


# Abilities that leave no item of their own (or whose items don't count uses: Trax lays many stingers, a Black Mirror is
# two entities), counted instead from the operator's gadget-charge counter, which drops once per use
# (replay_utility.OWNER_ITEM_HASH / gadget_damage.gadget_uses). Where both exist the two agree exactly in 90-98% of
# player-rounds for 24 operators (stick, 6,936 player-rounds; abilities_2026-12-28/a7_counter_check.txt), and on Blitz,
# Finka and Lion each drop starts the ability's recharge meter (0xB5F44CC8, 0 to 1) at the same second (t2_timeline.txt).
# Left out: switched-on abilities whose counter never moves (Vigil, Caveira, Nokk, Warden, Glaz, IQ, Pulse, Solis,
# Montagne...), Striker/Sentry (their counter is a secondary), and operators whose counter isn't found (Capitao, Iana,
# Amaru, Zero). Flores left 2026-12-28 (fire record 17): his drone's own id is confirmed (ability_ids, a19: the objects
# equal his counter 12/12), so his drones are read as objects, with a place.
COUNTER_ABILITIES = {"Blitz": "G52 Tactical Shield flash", "Finka": "Adrenal Surge", "Lion": "EE-ONE-D scan",
                     "Jackal": "Eyenox scan", "Dokkaebi": "Logic Bomb", "Deimos": "Deathmark Tracker",
                     "Oryx": "Remah Dash", "Osa": "Talon-8 Clear Shield", "Ying": "Candela", "Sens": "R.O.U. Projector",
                     "Gridlock": "Trax Stingers", "Alibi": "Prisma", "Mira": "Black Mirror", "Tubarão": "Zoto Canister"}


def counter_uses(data: bytes, usernames: list[str], clock: Callable[[int], int]) -> dict[str, list[float]]:
    """{username: [seconds on the movement clock]} for each charge of their operator's ability they used: the counter's
    drops (late-stream seconds, + half a second, - positions.LATE_STREAM_LAG)."""
    from integration.gadget_damage import gadget_uses
    from integration.positions import LATE_STREAM_LAG
    out: dict[str, list[float]] = {}
    for s, user, slot in gadget_uses(data, usernames, clock):
        if slot == "ability":
            out.setdefault(user, []).append(round(max(0.0, s + 0.5 - LATE_STREAM_LAG), 1))
    return out


def counter_rises(data: bytes, usernames: list[str], clock: Callable[[int], int]) -> dict[str, list[float]]:
    """{username: [seconds on the movement clock]} for each time their operator's ability counter went UP: the start of
    the round (the count being set), and a charge they picked up again (picked_up). Timed as counter_uses."""
    from integration import replay_utility as RU
    from integration.positions import LATE_STREAM_LAG
    items = RU.operator_gadget_items(data, RU.loadout_owners(data, list(usernames)), RU.OWNER_ITEM_HASH)
    ref_user = {ref: u for u, refs in items.items() for ref in refs}
    out: dict[str, list[float]] = {}
    if not ref_user:
        return out
    series: dict[int, list[tuple[int, int]]] = collections.defaultdict(list)
    i = data.find(RU.PRIMARY_GADGET_COUNT)
    while i != -1:
        if data[i + 4:i + 5] == b"\x04" and i + 9 <= len(data):
            ref = RU._record_ref(data, i)
            if ref in ref_user:
                series[ref].append((i, RU._u32(data, i + 5)))
        i = data.find(RU.PRIMARY_GADGET_COUNT, i + 4)
    for ref, s in series.items():
        for (_o0, a), (o, b) in zip(s, s[1:]):
            if a < b <= RU.MAX_COUNT:
                out.setdefault(ref_user[ref], []).append(round(max(0.0, clock(o) + 0.5 - LATE_STREAM_LAG), 1))
    return out


# Abilities switched on rather than spent drain a meter on the operator's ability item: property 0x9B814FCB, a float,
# 1 = full, falling while the ability is on and refilling after (abilities_2026-12-28/t1_toggle.txt, t2_timeline.txt).
# Checked against Ubisoft's numbers on Vigil: the ERC-7 went from 12 to 15 s in Y11S1.3 (May 2026); a full drain took 15 s
# in October 2026 and ran at 1/12 per second in February 2026. One drain = one use (t3_meter_spans.txt: Vigil's uses
# 4-15 s, Iana's Gemini 10 s, Caveira's up to 15 s). Seen on these operators only; Warden's item carries the meter but no
# drain showed in 3 rounds, so he is left out (open).
METER = struct.pack("<I", 0x9B814FCB)
METER_ABILITIES = {"Vigil": "ERC-7 cloak", "Caveira": "Silent Step", "Nøkk": "HEL Presence Reduction",
                   "Iana": "Gemini Replicator", "Solis": "SPEC-IO Electro-Sensor", "Solid Snake": "Soliton Radar",
                   "Clash": "CCE Shield"}
METER_DROP = 0.02          # a run of falling values must lose this much to be a use (one stray value is not)
METER_GAP = 1              # late-stream seconds: falling runs this close together are one use


def meter_spans(data: bytes, owners: dict[str, list[int]], clock: Callable[[int], int]) -> dict[str, list[list[float]]]:
    """{username: [[on, off], ...]} on the movement clock: each run of their ability item's meter falling (METER).
    `owners` = {username: [ability item refs]} (replay_utility.operator_gadget_items)."""
    from integration import replay_utility as RU
    from integration.positions import LATE_STREAM_LAG
    ref_user = {ref: u for u, refs in owners.items() for ref in refs}
    series: dict[str, list[tuple[int, float]]] = {}
    i = data.find(METER)
    while i != -1:
        if i + 9 <= len(data) and data[i + 4] == 4:
            ref = RU._record_ref(data, i)
            if ref in ref_user:
                v = struct.unpack_from("<f", data, i + 5)[0]
                if math.isfinite(v) and -0.01 <= v <= 1.01:
                    series.setdefault(ref_user[ref], []).append((clock(i), v))
        i = data.find(METER, i + 4)
    out: dict[str, list[list[float]]] = {}
    for user, s in series.items():
        runs: list[list[float]] = []            # [start s, end s, top, bottom]
        for (t0, a), (t1, b) in zip(s, s[1:]):
            if b < a - 1e-4:
                if runs and t0 - runs[-1][1] <= METER_GAP and b <= runs[-1][3] + 1e-4:
                    runs[-1][1], runs[-1][3] = t1, b
                else:                           # the meter is only written when it changes: a full value long
                    runs.append([t0 if t1 - t0 <= METER_GAP else t1, t1, a, b])   # before is not the start
        lag = 0.5 - LATE_STREAM_LAG
        uses: list[list[float]] = []
        for r0, r1, top, bottom in runs:
            if top - bottom < METER_DROP:
                continue
            if uses and r0 - uses[-1][1] <= METER_GAP:          # back to back with a flicker between: one use
                uses[-1][1] = r1
            else:
                uses.append([r0, r1])
        out[user] = [[round(max(0.0, a + lag), 1), round(b + lag, 1)] for a, b in uses]
    return {u: v for u, v in out.items() if v}


# One ability object is sometimes written as two item entities: same id, same owner, coming to rest at the same spot
# (within 5 cm) within 2 s of each other (Kaid's claw 115 times in 1,064 on the stick, Razorblooms 24 in 1,995). Merged,
# the objects equal the gadget-charge counter's uses for Kaid in 90% of rounds instead of 41% (18 stats.cc matches;
# abilities_2026-12-28/a8_probable_counter.txt). Re-placed gadgets (a battery or panel back on the same spot) come to
# rest seconds apart and stay separate. The earlier copy is kept (neither is nearer the counter's drop: 2.3 s vs 2.7 s).
TWIN_M, TWIN_S = 0.05, 2.0


def merge_twins(records: list[dict]) -> list[dict]:
    """The records with each second copy of one object (TWIN_M, TWIN_S) left out, in time order."""
    keep: list[dict] = []

    def rest(r: dict) -> tuple:
        return (r.get("x_rest", r.get("x")), r.get("y_rest", r.get("y")), r.get("z_rest", r.get("z")))

    for r in sorted(records, key=lambda g: g["t"]):
        t1 = r.get("t_rest") if r.get("t_rest") is not None else r["t"]
        if any(k.get("type_id") == r.get("type_id") and k.get("who") == r.get("who")
               and None not in rest(k) + rest(r) and math.dist(rest(k), rest(r)) <= TWIN_M
               and abs((k.get("t_rest") if k.get("t_rest") is not None else k["t"]) - t1) <= TWIN_S for k in keep):
            continue
        keep.append(r)
    return keep


def decode_items(data: bytes, positions: Optional[dict], t_at: Optional[Callable[[int], Optional[float]]],
                 op_of: Optional[dict] = None, ids: Optional[dict[int, tuple[str, str]]] = None,
                 broke: Optional[dict[int, list[tuple[int, int]]]] = None,
                 ents: Optional[dict[int, dict[str, Any]]] = None,
                 rises: Optional[dict[str, list[float]]] = None) -> Optional[list[dict]]:
    """[{"t", "x", "y", "z", "t_rest", "x_rest", "y_rest", "z_rest", "who", "op", "gadget", "type_id"}], one per
    secondary gadget thrown or set down; (t, x, y, z) where it was let go, *_rest where it came to rest (for a thrown
    explosive: where it went off). Plus "opened" (how many walls, floors or barricades it broke) and "t_opened" (when the
    first broke) for one that broke any, and "t_destroyed" for a wire, shield or alarm that was destroyed before the
    round ended (DESTROYABLE); a battery (EMP_OFF) gets "emp_off" = [[off, on], ...] for each time an EMP switched it
    off, and "t_off" when it went off for good (destroyed, or its wall opened: the replay doesn't say which). Times on
    the movement clock. None when the round has no positions.
    With ids=ability_ids() the same records come out for operators' abilities ("gadget" is then the ability's name).
    `ents` is item_entities(data), when the caller already has it. With `rises` (counter_rises), a record its owner
    picked up again gets "picked_up" = when (picked_up: not a use; a re-throw is a new record)."""
    if t_at is None or not positions:
        return None
    if ids is None:
        from integration.item_ids import ITEM_IDS as ids
    if broke is None:
        broke = broken_by(data)
    players = positions.get("players") or {}
    ops = {_norm(k): (v.get("name", "") if isinstance(v, dict) else str(v or "")) for k, v in (op_of or {}).items()}
    op_by_player = {name: ops.get(_norm(name), "") for name in players}
    if ents is None:
        ents = item_entities(data)
    offs = off_packets(data, {r for r, it in ents.items() if it["world"] and it["rid"] is not None
                              and (ids.get(it["rid"]) or ("",))[0] in DESTROYABLE | EMP_OFF})
    end = t_at(len(data))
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
        after = [o for o in offs.get(ref) or [] if o > o1]
        if after and gadget in EMP_OFF:
            ts = [t for t in (t_at(o) for o in after) if t is not None]
            spans, dead = emp_spans(ts, end)
            if spans:
                rec["emp_off"] = [[round(a, 2), round(b, 2)] for a, b in spans]
            if dead is not None:
                rec["t_off"] = round(dead, 2)
        elif after:
            t_d = t_at(after[0])
            if t_d is not None:
                rec["t_destroyed"] = round(t_d, 2)
        t_last = t_at(it["last"]) if it.get("last") is not None else None
        if t_last is not None and (end is None or t_last < end - PICKUP_END_S):
            # how its packets ended, kept for later reading without the replay: when, and the last three flags (a bloom
            # 0440-05c0-0820, picked up 0440-0440-0440, 0440-0440-04e0 not yet known: abilities a24/a25/a32)
            rec["t_end"] = round(t_last, 2)
            rec["end_flags"] = "-".join(f"{f:04x}" for f in it.get("tail") or ())
        if rises is not None and who is not None and gadget in PICKUP_ABILITIES:
            if picked_up(it, t_last, (x1, y1, z1), (players.get(who) or {}).get("pts") or [], rises.get(who) or [], end):
                rec["picked_up"] = round(t_last, 2)
        out.append(rec)
    return sorted(out, key=lambda g: g["t"])
