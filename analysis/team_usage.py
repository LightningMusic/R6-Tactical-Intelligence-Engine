"""
analysis/team_usage.py

How much of our drones and reinforcements we used, from what the replay decodes (the positions record).

Reinforcements: the defending team's pool starts at 10 and drops by one for each wall put up, so on our
defense rounds start minus end is exactly how many we used.

Drones: each attacker has two. The first is the prep drone; the second counts as used when its owner sends
one out after prep. Some operators' gadgets move like a drone in the replay (measured 2026-12-15 over about
6,000 attacker-rounds: Ram, Ying, Twitch and Ace "send out" 1.2 to 1.6 a round, most operators 0.2 to 0.4),
so for those only the prep drone is counted, in both what was used and what was available.

None always means "not measured", never "none used".
"""
from __future__ import annotations

from typing import Any, NamedTuple, Optional

from analysis.round_sides import norm, position_sides

GADGET_LOOKS_LIKE_DRONE = {"ace", "brava", "flores", "gridlock", "grim", "nomad", "ram", "rauora", "sens",
                           "twitch", "ying", "zero"}


class Usage(NamedTuple):
    used: int
    available: int


def reinforcements_used(side: Optional[str], pos: Optional[dict]) -> Optional[Usage]:
    """Reinforcements we put up in one round; None on attack or when the wall data wasn't decoded."""
    walls = (pos or {}).get("walls")
    if side != "defense" or not walls or walls.get("start") is None or walls.get("end") is None:
        return None
    start = int(walls["start"])
    return Usage(max(0, min(start, start - int(walls["end"]))), start)


def drones_used(r: Any, pos: Optional[dict], aliases: Optional[dict] = None) -> Optional[Usage]:
    """Our drones sent out in one attack round; None on defense or when drones weren't decoded.
    `aliases` {shown name: {replay names}} finds a linked player's operator under their replay name."""
    drones = (pos or {}).get("drones")
    if getattr(r, "side", None) != "attack" or drones is None:
        return None
    ours = {n for n, mine in position_sides(r, pos).items() if mine}
    if not ours:
        return None
    operator: dict[str, str] = {}
    for s in getattr(r, "player_stats", None) or []:
        shown = norm(s.player.name)
        op = norm(getattr(getattr(s, "operator", None), "name", ""))
        for n in {shown} | {norm(a) for a in (aliases or {}).get(shown) or ()}:
            operator[n] = op
    countable = {n for n in ours if operator.get(n) and operator[n] not in GADGET_LOOKS_LIKE_DRONE}
    prep = min(len(ours), sum(1 for d in drones if d.get("prep")))     # only attackers have prep drones
    second = {norm(d.get("who")) for d in drones if not d.get("prep")} & countable
    return Usage(prep + len(second), len(ours) + len(countable))


def total(rows: list[Optional[Usage]]) -> Optional[float]:
    """Share used over every measured round; None when none were measured."""
    rows = [u for u in rows if u is not None]
    available = sum(u.available for u in rows)
    return sum(u.used for u in rows) / available if available else None
