"""
Who carried the defuser: the round's first carrier, and who had it each time it was dropped.

The defuser is a world object of resource type DEFUSER_TYPE (introduced by a `61 73 85 FE` packet like every object,
integration/gadgets.py). While someone carries it, it sends nothing; each time it is dropped (the carrier dies, or drops
it) it sends a burst of position packets from where it fell, starting at the dropper's feet. So:

  * every burst after the action starts names who had it just before: the attacker standing at its first packet;
  * the round's first carrier is the first burst's dropper; with no burst (nobody dropped it), the planter if there was
    a plant (replay_utility.objective_attempts); otherwise unknown -- it stayed with someone who neither died with it
    nor planted.

Checked 2026-12-24 against the stats.cc overlay's saved defuser events on its 18 games (docs/RESEARCH_FINDINGS.md,
"Who carries the defuser"): the type turns up at 44 of 48 labelled drops (and at 47 of 327 attacker deaths with no
drop); 44 of 48 drops get the right dropper; the first carrier is right in 40 of 42 labelled rounds it answers (5 left
unknown). On Elijah's recording, at two moments it names him, his screen shows the defuser and its DROP prompt.
"""
from __future__ import annotations

import collections
import math
import struct
from typing import Callable, Iterable, Optional

from integration import gadgets as _gadgets
from integration import positions as _positions

DEFUSER_TYPE = 0x489933C177
ACTION_START = 47.0        # seconds since prep began; earlier packets are the spawn and hand-out, not drops
BURST_GAP = 1.0            # seconds without a packet that end a burst
MIN_BURST = 3              # packets; a lone packet is not a drop
DROPPER_M = 2.0            # the dropper stands this close to where it fell (real drops: 0.0-1.2 m)
DEAD_GRACE = 2.0           # a carrier who died this long before the burst still counts: the drop is their death


def bursts(data: bytes, t_at: Callable[[int], float]) -> list[tuple[float, float, float, float]]:
    """[(t, x, y, z)] at the first packet of each drop burst of the round's defuser (movement clock)."""
    want = {r for r, k in _gadgets.object_types(data).items() if k == DEFUSER_TYPE}
    if not want:
        return []
    pk: dict[int, list] = collections.defaultdict(list)
    i = data.find(_positions.FC)
    while i != -1:
        if i + 20 <= len(data):
            f = struct.unpack_from("<H", data, i + 4)[0]
            if f & _positions.HAS_POS:
                r = _positions._ref_at(data, i)
                if r in want:
                    x, y, z = struct.unpack_from("<3f", data, i + 6)
                    if all(math.isfinite(v) and abs(v) < 500 for v in (x, y, z)):
                        pk[r].append((t_at(i), x, y, z))
        i = data.find(_positions.FC, i + 1)
    if not pk:
        return []
    main = sorted(max(pk.values(), key=len))          # the real defuser; the others send one packet at the hand-out
    runs: list[list] = []
    for p in main:
        if p[0] < ACTION_START:
            continue
        if runs and p[0] - runs[-1][-1][0] <= BURST_GAP:
            runs[-1].append(p)
        else:
            runs.append([p])
    return [r[0] for r in runs if len(r) >= MIN_BURST]


def dropper(burst: tuple[float, float, float, float], players: dict, attackers: Iterable[str],
            died: Optional[dict] = None) -> Optional[str]:
    """The attacker standing where the burst starts (within DROPPER_M), or None."""
    t, x, y, z = burst
    died = died or {}
    best = None
    for who in attackers:
        # the attacker's last sample before the burst (+0.3 s). Tried on the frame clock (2026-12-26, d10_windows.txt): the
        # closest sample within a window around the burst found no more drops and gave one more wrong first carrier.
        pts = [p for p in (players.get(who) or {}).get("pts") or [] if p[0] <= t + 0.3]
        if not pts or (who in died and died[who] < t - DEAD_GRACE) or t - pts[-1][0] > 3:
            continue
        d = math.dist((x, y, z), pts[-1][1:4])
        if best is None or d < best[0]:
            best = (d, who)
    return best[1] if best and best[0] <= DROPPER_M else None


def carriers(burst_list: list, positions: Optional[dict], attackers: Iterable[str],
             planter: Optional[str] = None) -> dict:
    """{"first": username or None, "how": "first drop" | "planter" | None, "drops": [(t, username or None)]}."""
    players = (positions or {}).get("players") or {}
    died = (positions or {}).get("died") or {}
    att = list(attackers)
    drops = [(round(b[0], 1), dropper(b, players, att, died)) for b in burst_list]
    first = next((w for _t, w in drops if w), None)
    if first:
        return {"first": first, "how": "first drop", "drops": drops}
    if planter:
        return {"first": planter, "how": "planter", "drops": drops}
    return {"first": None, "how": None, "drops": drops}


def _roles(raw: dict) -> dict[str, str]:
    teams = raw.get("teams") or []
    out = {}
    for p in raw.get("players") or []:
        i = p.get("teamIndex")
        if p.get("username") and i is not None and i < len(teams):
            out[p["username"]] = "attack" if teams[i].get("role") == "Attack" else "defense"
    return out


def round_carriers(data: bytes, raw: dict, positions: Optional[dict] = None,
                   t_at: Optional[Callable[[int], float]] = None) -> Optional[dict]:
    """carriers() for one round straight from the replay: the attackers from the header, the planter from the first
    plant attempt (only the carrier can start one; replay_utility.objective_attempts). None when movement doesn't
    decode or the attacking side isn't known."""
    if t_at is None or positions is None:
        decoded, t_at = _positions.decode_round_timed(data, raw, hz=4.0)
        positions = positions or decoded
    roles = _roles(raw)
    attackers = [u for u, r in roles.items() if r == "attack"]
    if not positions or not t_at or not attackers:
        return None
    planter = None
    try:
        from integration.replay_utility import objective_attempts
        planter = next((a.username for a in objective_attempts(data, roles) if a.kind == "plant" and a.username), None)
    except Exception:                                    # noqa: BLE001 - the drops still answer most rounds
        planter = None
    return carriers(bursts(data, t_at), positions, attackers, planter)
