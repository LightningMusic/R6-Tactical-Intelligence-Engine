"""
Wall state from a round's .rec replay: which walls the defenders reinforced (who, when, where) and what the
attackers' breaching gadgets opened.

Three things in the replay (decompressed with replay_utility.read_rec):

  * The reinforcement pool. The defending team's entity carries property 0xF820DE67: 10 at the start of the
    round, one less each time a reinforcement is started, one more when one is cancelled. It sits in the event
    stream, which the round clock (one tick a second, the first 45 are prep) times.
  * Who: putting up a reinforcement takes about 5 s with the weapon away, so it is the defender whose "weapon
    ready" flag (the one plants are read from) drops just after the pool does and stays down 4 to 7.5 s.
    Where: that defender's position from the movement stream plus REACH_M along their facing.
  * The destruction stream. `62 73 85 FE` packets introduce fixed level objects (8-byte level id, position,
    rotation, type); each later change to one is a `60 73 85 FE` packet keyed by that id, carrying the entity that
    caused it and a resource id for the weapon or gadget. Resource ids are the same in every replay, so they
    name the gadget (GADGETS). A charge leaves these records only when it goes off.
  * Charges placed: a hard breacher's gadget counter (replay_utility) drops when a charge is placed; one with no
    breach after it never went off (destroyed by Bandit, Kaid, Mute... or the breacher died first).

Checked on 37 rounds over four maps (2026-10-07/08): the pool started at 10 in every round; 88% of
reinforcements had a clear owner; the same walls came out round after round (within ~0.5 m); 8 of 11 Thermite
charges hit a wall decoded as reinforced in that round. Notes: R6PosDecode-experiment/FINDINGS.md.
"""
from __future__ import annotations

import bisect
import collections
import math
import struct
from typing import Any, Callable, Optional

from integration import replay_utility as RU
from integration.positions import CLOCK, FC, PREP_SEC

POOL = struct.pack("<I", 0xF820DE67) + b"\x04"
POOL_START = 10
OBJECT = bytes([0x62, 0x73, 0x85, 0xFE])
SURFACE = 0x351CA56E                 # object type of destructible walls, floors and barricades
EXPLOSIVE = 0xFFFFFFFF               # an update's count field for explosions
REACH_M = 0.8                        # the wall is this far in front of whoever reinforced it
DOWN_S = (4.0, 7.5)                  # how long the weapon stays away while reinforcing
AFTER_BYTES = (-300, 1500)           # where the weapon goes down, relative to the pool's drop
OWNER_SEARCH = 512
FORMAT_VERSION = 1

# resource id -> (operator, kind). Matched over 35 rounds: each appears only in rounds where that operator played.
GADGETS: dict[int, tuple[str, str]] = {
    0x094688197C: ("Thermite", "hard"),
    0x38FD1CF6EE: ("Ace", "hard"),
    0x4186FA2EF1: ("Ace", "hard"),
    0x5C9F2F26CD: ("Ram", "soft"),
    0x07F1A5C260: ("Ash", "soft"),
    0x07F1A5C286: ("Sledge", "soft"),
    0x07F1A5C267: ("Fuze", "soft"),
    0x08D34EBCBE: ("Fuze", "soft"),
    0x108F84DCB1: ("Zofia", "soft"),
}


def ticks(data: bytes) -> list[int]:
    """Offsets of the round clock's ticks, from the first non-zero one (prep start)."""
    out: list[int] = []
    started = False
    i = data.find(CLOCK)
    while i != -1:
        if i + 9 <= len(data) and (started or struct.unpack_from("<I", data, i + 5)[0]):
            started = True
            out.append(i)
        i = data.find(CLOCK, i + 1)
    return out


def event_seconds(tk: list[int], off: int) -> float:
    """Seconds since prep start of an event-stream offset (between ticks: by bytes)."""
    k = bisect.bisect_right(tk, off) - 1
    if k < 0:
        return 0.0
    if k + 1 < len(tk) and tk[k + 1] > tk[k]:
        return k + (off - tk[k]) / (tk[k + 1] - tk[k])
    return float(k)


def _owner(data: bytes, i: int) -> Optional[int]:
    """The entity whose record holds the property at i: [marker][entity][0 0 0 0] before it (the snapshot
    writes the team with a creation marker, the event stream with 0x23)."""
    for j in range(i - 1, max(0, i - OWNER_SEARCH), -1):
        if (data[j] in RU.RECORD_MARKERS and j + 9 <= len(data) and data[j + 4] >= 0xF0
                and data[j + 5:j + 9] == b"\0\0\0\0"):
            return struct.unpack_from("<I", data, j + 1)[0]
    return None


def pool_series(data: bytes) -> list[tuple[int, int]]:
    """[(offset, value)] of the defending team's reinforcement pool, in stream order."""
    by_owner: dict[Optional[int], list[tuple[int, int]]] = collections.defaultdict(list)
    i = data.find(POOL)
    while i != -1:
        if i + 9 <= len(data):
            v = struct.unpack_from("<I", data, i + 5)[0]
            if v <= POOL_START:
                by_owner[_owner(data, i)].append((i, v))
        i = data.find(POOL, i + 1)
    full = [s for s in by_owner.values() if s and s[0][1] == POOL_START]
    return max(full, key=len) if full else []


def _defenders(dissect: dict) -> set[str]:
    teams = dissect.get("teams") or []
    out = set()
    for p in dissect.get("players") or []:
        ti = p.get("teamIndex")
        if isinstance(ti, int) and 0 <= ti < len(teams) and teams[ti].get("role") == "Defense" and p.get("username"):
            out.add(p["username"])
    return out


def reinforcers(data: bytes, dissect: dict, tk: list[int], series: list[tuple[int, int]]) -> list[dict[str, Any]]:
    """[{"t", "who" or None}] for every drop of the pool."""
    defs = _defenders(dissect)
    names = [p.get("username") for p in dissect.get("players") or [] if p.get("username")]
    ctrl = {c: u for c, u in RU.find_controllers(data, names).items() if u in defs}
    downs = []
    for user, states in RU.ready_states(data, ctrl).items():
        for k, (off, ready) in enumerate(states):
            if ready:
                continue
            up = next((o for o, r in states[k + 1:] if r), None)
            if up is not None:
                downs.append((off, user, event_seconds(tk, up) - event_seconds(tk, off)))
    out = []
    for (_, before), (off, after) in zip(series, series[1:]):
        if after != before - 1:
            continue
        cands = sorted(((d - off, u) for d, u, dur in downs
                        if AFTER_BYTES[0] <= d - off <= AFTER_BYTES[1] and DOWN_S[0] <= dur <= DOWN_S[1]),
                       key=lambda c: abs(c[0]))
        who = None
        if cands and (len(cands) == 1 or cands[1][1] == cands[0][1] or abs(cands[1][0]) > 2 * abs(cands[0][0])):
            who = cands[0][1]
        out.append({"t": round(event_seconds(tk, off), 1), "who": who})
    return out


def wall_spot(pts: list, t: float) -> Optional[tuple[float, float, float]]:
    """Where the wall was: the reinforcer's last known position by t + 2 s (they stand still while doing it)
    plus REACH_M along their facing."""
    if not pts:
        return None
    k = bisect.bisect_right([p[0] for p in pts], t + 2.0)
    if k == 0:
        return None
    p = pts[k - 1]
    yaw = next((q[4] for q in reversed(pts[:k]) if q[4] is not None), None)
    if yaw is None:
        return None
    a = math.radians(yaw)
    return (round(p[1] + REACH_M * math.cos(a), 2), round(p[2] + REACH_M * math.sin(a), 2), round(p[3], 2))


# The other two fixed level-object types in the introduction stream, beside breakable SURFACEs, on all 30 map versions
# checked (docs/RESEARCH_FINDINGS.md, "Map state and map data"):
#   cam   the security cameras, plus one more object per map that isn't one: MAP_MARKERS
#   bomb  the bomb spots, two to a site and so 8 a map (6 on the old Plane). Not hatches: the defuser goes down next to
#         them, and rounds of a mode without bombs don't have them
FEATURE_TYPES = {0x725A7F58: "cam", 0x2959F6D0: "bomb"}
# The one object per map version that has a camera's type but not the effect every real camera starts, and sits at round
# coordinates without a rotation. On House, Skyscraper, Tower and the older versions the effects couldn't be read, so
# there it is picked by its place alone.
MAP_MARKERS = frozenset({
    0x60572F71C2, 0x5EFDED56BF, 0x62033D9A44, 0x5EE463488D, 0x5ECEA254C5, 0x6599FE6650, 0x615A40A43A, 0x5CE0464834,
    0x605B9032A4, 0x614C3A52F7, 0x66DEB00C4E, 0x66DED5DD27, 0x69B44DA3A8, 0x69C89345DA, 0x6B16832C4E, 0x6159D6C12D,
    0x65370FC852, 0x644D051A37, 0x5F4DB9960B, 0x5F06490340, 0x9EA2DF6E1, 0x37625C561E, 0x4F1EDCEE, 0x35F290328F,
    0x546CF2EC97, 0x4F1EDCCE, 0x4053837549, 0x62AA806693, 0x107A112561, 0x18E07B4AE7,
})


def map_features(data: bytes) -> list[tuple[str, float, float, float, Optional[float]]]:
    """The security cameras and bomb spots: (kind, x, y, z, yaw) per object, deduped by level id. Same packet as
    map_objects (position at +16, rotation at +28, type at +57)."""
    from integration.positions import yaw_deg
    seen: set = set()
    out: list[tuple[str, float, float, float, Optional[float]]] = []
    i = data.find(OBJECT)
    while i != -1:
        if i + 61 <= len(data):
            t = struct.unpack_from("<I", data, i + 57)[0]
            if t in FEATURE_TYPES:
                x, y, z = struct.unpack_from("<3f", data, i + 16)
                oid = struct.unpack_from("<Q", data, i + 4)[0]
                if oid not in seen and oid not in MAP_MARKERS and all(math.isfinite(v) and abs(v) < 2000 for v in (x, y, z)):
                    seen.add(oid)
                    q = struct.unpack_from("<4f", data, i + 28)
                    yaw = yaw_deg(q) if all(math.isfinite(c) for c in q) and 0.9 < sum(c * c for c in q) < 1.1 else None
                    out.append((FEATURE_TYPES[t], x, y, z, yaw))
        i = data.find(OBJECT, i + 1)
    return out


def map_objects(data: bytes) -> dict[int, tuple[float, float, float, Optional[float]]]:
    """level id -> (x, y, z, yaw) of every destructible surface the replay introduces. The introduction
    packet carries the object's rotation quaternion right after its position (at +28); yaw_deg turns that
    into the wall's line direction on the map plane (degrees, atan2(dy,dx) frame), validated by drawing it
    over the aligned floor plans. yaw is None when the quaternion isn't a unit rotation."""
    from integration.positions import yaw_deg
    out: dict[int, tuple[float, float, float, Optional[float]]] = {}
    i = data.find(OBJECT)
    while i != -1:
        if i + 61 <= len(data) and struct.unpack_from("<I", data, i + 57)[0] == SURFACE:
            x, y, z = struct.unpack_from("<3f", data, i + 16)
            if all(math.isfinite(v) and abs(v) < 1000 for v in (x, y, z)):
                q = struct.unpack_from("<4f", data, i + 28)
                yaw = yaw_deg(q) if all(math.isfinite(c) for c in q) and 0.9 < sum(c * c for c in q) < 1.1 else None
                out.setdefault(struct.unpack_from("<Q", data, i + 4)[0], (x, y, z, yaw))
        i = data.find(OBJECT, i + 1)
    return out


def object_updates(data: bytes, objects: dict[int, tuple]) -> list[tuple[int, int, int, int, int]]:
    """[(offset, level id, cause entity, resource id, count)] for every change to a known surface."""
    out = []
    i = data.find(FC)
    while i != -1:
        if 12 <= i and i + 170 <= len(data):
            oid = struct.unpack_from("<Q", data, i - 12)[0]
            if oid in objects:
                for j in range(i + 6, i + 140):
                    if data[j + 3] == 0xF0 and data[j + 4:j + 16] == b"\0" * 12:
                        cause = struct.unpack_from("<I", data, j)[0]
                        res = struct.unpack_from("<Q", data, j + 16)[0]
                        n = struct.unpack_from("<I", data, j + 24)[0]
                        out.append((i, oid, cause, res, n))
                        break
        i = data.find(FC, i + 1)
    return out


def breaches(data: bytes, t_at: Callable[[int], float]) -> tuple[list[dict], list[list]]:
    """(known gadgets: [{"t", "op", "kind", "x", "y", "z", "objects"}] one per charge/use,
    other explosions: [[resource hex, t, x, y, z, objects]] kept so new gadgets can be named later)."""
    objects = map_objects(data)
    groups: dict[tuple[int, int], list[tuple[int, int]]] = collections.defaultdict(list)
    for off, oid, cause, res, n in object_updates(data, objects):
        if res in GADGETS or n == EXPLOSIVE:
            groups[(res, cause)].append((off, oid))
    known, other = [], []
    for (res, _cause), hits in groups.items():
        oids = {oid for _, oid in hits}
        pts = [objects[o] for o in oids]
        t = round(t_at(min(off for off, _ in hits)), 1)
        x = round(sum(p[0] for p in pts) / len(pts), 2)
        y = round(sum(p[1] for p in pts) / len(pts), 2)
        z = round(min(p[2] for p in pts), 2)
        if res in GADGETS:
            op, kind = GADGETS[res]
            known.append({"t": t, "op": op, "kind": kind, "x": x, "y": y, "z": z, "objects": len(oids)})
        else:
            other.append([f"{res:X}", t, x, y, z, len(oids)])
    known.sort(key=lambda b: b["t"])
    other.sort(key=lambda b: b[1])
    return known, other


# A placed charge that goes off does so within this many seconds (Thermite is set off by hand; a S.E.L.M.A.
# blasts by itself), and whether each charge accounts for exactly one entry in breaches (Thermite) or for
# up to three blasts (Ace).
FUSE_S = {"Thermite": (60.0, True), "Ace": (15.0, False)}
SKEW_S = 3.0                         # the event stream's and the movement stream's clocks agree within this


def _operator(p: dict) -> Optional[str]:
    """Who they were playing, after any swap in prep (weapons.operator_of)."""
    op = p.get("operator")
    if op is not None and not isinstance(op, dict) and not p.get("roleName"):
        return op
    from integration.weapons import operator_of
    return operator_of(p)


def placed_charges(data: bytes, dissect: dict, tk: list[int]) -> list[dict[str, Any]]:
    """[{"t", "op", "who"}] for every hard-breach charge placed in the action phase: a drop in that player's
    gadget counter (replay_utility's reader), timed by the round clock."""
    players = dissect.get("players") or []
    hard = {p["username"]: _operator(p) for p in players if p.get("username") and _operator(p) in FUSE_S}
    if not hard:
        return []
    items = RU.operator_gadget_items(data, RU.loadout_owners(data, [p["username"] for p in players if p.get("username")]))
    owner_of = {r: u for u in hard for r in items.get(u, [])}
    series: dict[int, list[tuple[int, int]]] = collections.defaultdict(list)
    i = data.find(RU.PRIMARY_GADGET_COUNT)
    while i != -1:
        if data[i + 4:i + 5] == b"\x04" and i + 9 <= len(data):
            ref = RU._record_ref(data, i)
            if ref in owner_of:
                series[ref].append((i, struct.unpack_from("<I", data, i + 5)[0]))
        i = data.find(RU.PRIMARY_GADGET_COUNT, i + 4)
    out = []
    for user in hard:
        refs = [r for r in items.get(user, []) if r in series]
        if not refs:
            continue
        s = max((series[r] for r in refs), key=len)
        for (_, a), (off, b) in zip(s, s[1:]):
            t = event_seconds(tk, off)
            if b < a <= RU.MAX_COUNT and t > PREP_SEC:
                out += [{"t": round(t, 1), "op": hard[user], "who": user}] * (a - b)
    return sorted(out, key=lambda c: c["t"])


def match_charges(charges: list[dict], known: list[dict]) -> None:
    """Marks each placed charge went_off when a breach by that gadget follows it in time (in place)."""
    used: set[int] = set()
    for c in charges:
        fuse, one_each = FUSE_S[c["op"]]
        hits = [k for k, b in enumerate(known) if b["op"] == c["op"] and k not in used
                and c["t"] - SKEW_S <= b["t"] <= c["t"] + fuse]
        c["went_off"] = bool(hits)
        if hits and one_each:
            used.add(hits[0])


def decode_walls(data: bytes, dissect: dict, positions: Optional[dict],
                 t_at: Optional[Callable[[int], float]]) -> Optional[dict[str, Any]]:
    """{"v", "start", "end", "reinforcements": [{"t", "who", "x", "y", "z"}], "breaches": [...], "other": [...],
    "charges": [{"t", "op", "who", "went_off", "x", "y", "z"}]} with t in seconds since prep began (prep is the
    first 45). None when the replay has no pool to read."""
    tk = ticks(data)
    series = pool_series(data)
    if not tk or not series:
        return None
    players = (positions or {}).get("players") or {}
    reinf = []
    for r in reinforcers(data, dissect, tk, series):
        spot = wall_spot(players.get(r["who"], {}).get("pts") or [], r["t"]) if r["who"] else None
        reinf.append({"t": r["t"], "who": r["who"], "x": spot[0] if spot else None,
                      "y": spot[1] if spot else None, "z": spot[2] if spot else None})
    known, other = breaches(data, t_at) if t_at is not None else ([], [])
    charges = placed_charges(data, dissect, tk)
    match_charges(charges, known)
    for c in charges:
        spot = wall_spot(players.get(c["who"], {}).get("pts") or [], c["t"])
        c.update({"x": spot[0] if spot else None, "y": spot[1] if spot else None, "z": spot[2] if spot else None})
    return {"v": FORMAT_VERSION, "start": series[0][1], "end": series[-1][1], "reinforcements": reinf,
            "breaches": known, "other": other, "charges": charges}


def clock_left(t: float) -> str:
    """The on-screen clock at t seconds since prep began: m:ss left in the action phase."""
    if t < PREP_SEC:
        return f"{int(t)} s into prep"
    left = max(0, int(round(180 - (t - PREP_SEC))))
    return f"{left // 60}:{left % 60:02d} left"
