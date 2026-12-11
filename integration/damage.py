"""
Who dealt the damage — damage attributed to a shooter, and damage per shot per player.

`integration/health.py` says how much health a victim lost and when; it cannot say who caused it,
because the health write names only the victim. This module closes that by TIME, which works
because of one fact that took a while to establish:

**Shots and health updates ride in the SAME late stream.** The ammo events sit at the same byte
offsets as the health writes and the round clock (~42.2M–42.75M in a 42.8M-byte round), while the
movement/position stream occupies everything before it. Timing a shot with
`positions.decode_round_timed`'s clock — which is built for the MOVEMENT stream — therefore
saturates and returns the round-end time for every shot. One clock, built from the late stream's
own clock readings, times both.

The clock: `positions.CLOCK` readings run `44…0` (the 45-second prep), then `179…0` (the
180-second action phase), then `44…0` again if the defuser goes down. Rather than decode phases,
the Nth reading is simply second N — `elapsed = reading index - 1`, which reproduces the kill
feed's `elapsedSeconds` exactly on the rounds checked.

Attribution rule: a health drop on a victim is credited to whichever ENEMY fired the most shots in
the window just before it. Measured against the kill feed's named killer over 15 kills: **13
correct, 1 wrong, 1 with no candidate (93%)**, and the single wrong one was a true tie — two
enemies had each fired 5 shots in the window.

Known limits, which the output reports rather than hides:
  * A victim is identified only through the kill feed, so a player who never dies cannot be named
    and their team cannot be used to exclude their own teammates from the candidates.
  * Winner-take-all: a drop caused by two shooters at once goes wholly to one of them. Over many
    rounds that averages out, but a single round's split is not reliable.
  * The health write lands about one second after the feed's timestamp, hence the asymmetric
    window.
"""
from __future__ import annotations

import bisect
import collections
import struct
from typing import Callable, Iterable, Optional

from integration import health as _health
from integration import positions as _positions
from integration import shots as _shots

WINDOW_BEFORE = 3.0        # seconds before a drop in which the shot that caused it should sit
WINDOW_AFTER = 1.0         # the health write lags the kill feed by about a second
KILL_MATCH_TOLERANCE = 2   # seconds, matching a health zero to a kill-feed entry


def late_clock(data: bytes) -> tuple[Callable[[int], int], int]:
    """(offset -> elapsed seconds, number of clock readings) for the LATE event stream.

    The Nth clock reading is second N. Do not use positions.decode_round_timed's clock for
    anything in this stream -- it is built from movement samples that all sit at lower offsets, so
    it clamps every late-stream offset to the round-end time (measured: all 256 shots in a round
    came back as 132.5 s).
    """
    offs: list[int] = []
    i = data.find(_positions.CLOCK)
    while i != -1:
        if i + 9 <= len(data) and data[i + 4] == 0x04:
            offs.append(i)
        i = data.find(_positions.CLOCK, i + 1)
    offs.sort()

    def at(off: int) -> int:
        return bisect.bisect_right(offs, off) - 1

    return at, len(offs)


def shot_times(data: bytes, usernames: Iterable[str],
               clock: Optional[Callable[[int], int]] = None) -> list[tuple[int, str, int]]:
    """[(elapsed second, username, shots fired)] for every burst we can tie to a player.

    One entry per step down in a weapon's magazine, so a three-round burst inside one update is
    one entry of three shots.
    """
    from integration import shot_owners
    if clock is None:
        clock, _n = late_clock(data)
    fire = _shots.weapon_fire(data)
    owners = shot_owners.chain_owners(data, list(usernames), set(fire))
    series: dict[int, list[tuple[int, int]]] = collections.defaultdict(list)
    for off, eid, fields in _shots.ammo_events(data):
        if _shots.H_CURRENT_MAG in fields:
            series[eid].append((off, fields[_shots.H_CURRENT_MAG]))
    out: list[tuple[int, str, int]] = []
    for eid, seq in series.items():
        who = owners.get(eid)
        if not who:
            continue
        for (off, a), (_off2, b) in zip(seq, seq[1:]):
            if 0 < a - b <= _shots.RESET_DROP:
                out.append((clock(off), who, a - b))
    out.sort()
    return out


def _victim_entities(data: bytes, dissect: dict, clock) -> dict[int, str]:
    """{health entity: victim username}, matched to the kill feed BY TIME rather than by rank.

    Matching by rank fails: Siege's downed state writes a 0 too, so a round can hold more zeros
    than kills and the two lists shift out of step.
    """
    feed = [(m.get("target"), m.get("elapsedSeconds"))
            for m in (dissect.get("matchFeedback") or [])
            if ((m.get("type") or {}) or {}).get("name") == "Kill"]
    health = _health.round_health(data)
    zeros = [(clock(o), ref) for ref, s in health.items() for o, v in s["points"] if v == 0]
    out: dict[int, str] = {}
    for victim, when in feed:
        if victim is None or when is None:
            continue
        near = sorted((abs(t - when), t, ref) for t, ref in zeros
                      if ref not in out and abs(t - when) <= KILL_MATCH_TOLERANCE)
        if near:
            out[near[0][2]] = str(victim)
    return out


def attribute(data: bytes, dissect: dict) -> dict:
    """Per-player damage dealt and damage per shot, plus how much could not be attributed.

    {"players": {username: {"damage", "shots", "damage_per_shot", "hits"}},
     "damage_total", "damage_attributed", "shots_total",
     "checked", "correct"}   -- the last two are the self-check against the kill feed's killers.
    """
    clock, ticks = late_clock(data)
    users = [p.get("username") for p in (dissect.get("players") or []) if p.get("username")]
    team = {p["username"]: p.get("teamIndex") for p in (dissect.get("players") or [])
            if p.get("username") and p.get("teamIndex") is not None}
    bursts = shot_times(data, users, clock)
    times = [t for t, _w, _n in bursts]
    health = _health.round_health(data)
    victims = _victim_entities(data, dissect, clock)

    per: dict[str, dict] = {u: {"damage": 0, "shots": 0, "hits": 0} for u in users}
    for _t, who, n in bursts:
        per.setdefault(who, {"damage": 0, "shots": 0, "hits": 0})["shots"] += n

    damage_total = damage_attributed = 0
    for ref, s in health.items():
        victim = victims.get(ref)
        vteam = team.get(victim) if victim else None
        pts = s["points"]
        for (_oa, a), (ob, b) in zip(pts, pts[1:]):
            if b >= a or a - b < _health.MIN_DAMAGE:
                continue
            drop = a - b
            damage_total += drop
            t = clock(ob)
            lo = bisect.bisect_left(times, t - WINDOW_BEFORE)
            hi = bisect.bisect_right(times, t + WINDOW_AFTER)
            cand: collections.Counter = collections.Counter()
            for _tt, who, n in bursts[lo:hi]:
                if vteam is not None and team.get(who) == vteam:
                    continue                       # a victim's own side did not shoot them
                if who == victim:
                    continue
                cand[who] += n
            if not cand:
                continue
            who = cand.most_common(1)[0][0]
            per[who]["damage"] += drop
            per[who]["hits"] += 1
            damage_attributed += drop

    # self-check: does the rule pick the killer the feed names?
    checked = correct = 0
    feed = {str(m.get("target")): str(m.get("username"))
            for m in (dissect.get("matchFeedback") or [])
            if ((m.get("type") or {}) or {}).get("name") == "Kill"}
    for ref, victim in victims.items():
        s = health.get(ref)
        if not s or s["died_at"] is None or victim not in feed:
            continue
        t = clock(s["died_at"])
        lo = bisect.bisect_left(times, t - WINDOW_BEFORE)
        hi = bisect.bisect_right(times, t + WINDOW_AFTER)
        vteam = team.get(victim)
        cand: collections.Counter = collections.Counter()
        for _tt, who, n in bursts[lo:hi]:
            if vteam is not None and team.get(who) == vteam:
                continue
            cand[who] += n
        if cand:
            checked += 1
            if cand.most_common(1)[0][0] == feed[victim]:
                correct += 1

    for row in per.values():
        row["damage_per_shot"] = round(row["damage"] / row["shots"], 2) if row["shots"] else None
    return {"players": per, "damage_total": damage_total,
            "damage_attributed": damage_attributed,
            "shots_total": sum(r["shots"] for r in per.values()),
            "clock_ticks": ticks, "victims_identified": len(victims),
            "checked": checked, "correct": correct}
