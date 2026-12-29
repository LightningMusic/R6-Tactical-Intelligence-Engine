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

Who a health entity belongs to: each player keeps the SAME health entity for the whole match, so a
player the kill feed names once is known in every round (`name_slots`). Reading each round alone left
every survivor unnamed, which let their own teammates be credited with shooting them.

Attribution rule, in order:
  1. The drop that takes a victim to 0 as the kill feed reports the death belongs to the feed's killer.
     When the replay never writes that last drop (about 1 death in 4), the health the victim had left
     is credited the same way.
  2. Any other drop goes to the enemy whose shot sits closest to it in the stream, out of those who fired within
     a second of it. The stream keeps shots and health in the order they happened, which is far finer than the clock.
  3. Nobody fired: unattributed, and reported as such.
A killer who fired nothing around the kill used an explosive, a gadget or a knife. That is kept apart as
`other_damage`, so damage per shot stays a measure of shooting.

Checked 2026-12-17 against what the stats.cc overlay saved for 11 real matches (67 rounds): damage credited to the
wrong player is 7% in a round and 5% over a match. Rule 2 used to take whoever fired MOST in that second, which was
10% and 6%; on deaths, where the feed gives the answer, closest names the killer 92% of the time and most 87%.
The window was chosen on 8 OTHER matches. The overlay counts 20 more per kill than this does, because it includes the
20 health a player has while downed.

Known limits:
  * Winner-take-all: a drop caused by two shooters at once goes wholly to one of them. Match totals are
    far steadier than a single round's split.
  * Damage from a gadget that did not kill (a Frost mat, a Claymore that only hurt) has no shot behind it,
    so it is unattributed, or goes to an enemy who happened to be firing.
  * The health write can land about a second after the feed's timestamp, hence WINDOW_AFTER.
"""
from __future__ import annotations

import bisect
import collections
import struct
from typing import Callable, Iterable, Optional

from integration import health as _health
from integration import positions as _positions
from integration import shots as _shots

WINDOW_BEFORE = 1.0        # seconds before a drop in which the shot that caused it should sit
KILLER_WINDOW = 3.0        # the feed names the killer: how far back to look for the gun they used
# Step 10 (2026-12-21): checked against the stats.cc overlay's labelled hits, neither rule was right often enough to
# show. A shot up to 3 s early, from an enemy facing the victim: 4 right, 5 wrong (still off). A teammate facing the
# victim and firing, or the victim's own side's gadget: about half right. See docs/RESEARCH_FINDINGS.md.
LATE_WINDOW = 0.0          # seconds an enemy shot may sit before an otherwise unexplained drop (0 = off)
# 2026-12-24: the facing was read about 1.3 s after the shot (the late stream is written behind the movement clock,
# gadget_damage.LATE_LAG). Read at the shot's own moment, the teammate rule below credits 9 drops on the 18 stats.cc
# matches, 9 right (4 on Dec 15-17, 5 on Dec 21); friendly fire credited right 22 -> 31 of 80, gun and gadget credit
# unchanged (D:/R6_Archive/reports/replay_re/step10_friendly_fire_2026-12-21/g14_score.txt). ON. 2026-12-26, positions on the
# replay's frame clock and the lag re-measured (0.6 s): 18 credits, 18 right (10 and 8 by night); friendly fire credited right
# 40 of 80 (g15_score.txt).
FRIENDLY = True            # credit friendly fire (teammates' shots) as friendly_damage, never damage dealt
# The teammate rule: a drop no enemy explains goes to the one teammate who fired within the window and faced the victim
# within FRIENDLY_FACING degrees (gadget_damage.facing, read LATE_LAG earlier on the movement clock). Not for drops the
# size of a gadget tick (5 = barbed wire or a drone laser, 15 = gas, under 8 = fire / decay).
FRIENDLY_FACING = 45.0
FRIENDLY_TICKS = (5, 15)
FRIENDLY_MIN = 8
FRIENDLY_GADGET = False    # the victim's own side's gadget at the drop: 6 of 11 right (step 10), off
# Team kills (2026-12-22): the kill feed names a teammate killer, so a killing drop is theirs for certain, and so are
# the drops no enemy explains in the TEAM_KILL_LEAD seconds before, while that teammate was firing.
TEAM_KILLS = True
TEAM_KILL_LEAD = 10.0
WINDOW_AFTER = 1.0         # the health write lags the kill feed by about a second
# The dying player's last shots (2026-12-23, step 13): in a trade that ends in a kill, the loser's last shots are often
# missing from the ammo stream, so the hit they landed on their killer has no shot behind it. A drop no enemy shot
# explains, on a player who killed an enemy from DYING_BEFORE seconds after it to DYING_AFTER before it, goes to the
# player they killed. DYING_FIRST: try it before the gadget rule. Scored against stats.cc's labelled hits on 18 matches
# (D:/R6_Archive/reports/replay_re/step10_friendly_fire_2026-12-21/g13_dying.txt): 22 credits, 19 right (all bullets),
# the 3 wrong were gadget hits; bullet hits credited to nobody 31 -> 12, health credited to nobody 4.4% -> 3.5%.
DYING_SHOT = True
DYING_FIRST = False
DYING_BEFORE, DYING_AFTER = 1.0, 1.0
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
    return [(t, who, n) for t, who, n, _eid, _off in _bursts(data, usernames, clock)]


def _bursts(data: bytes, usernames: Iterable[str],
            clock: Optional[Callable[[int], int]] = None) -> list[tuple[int, str, int, int, int]]:
    """shot_times plus the weapon entity that fired, so damage can be split per gun, and where in the stream it was."""
    from integration import shot_owners
    if clock is None:
        clock, _n = late_clock(data)
    fire = _shots.weapon_fire(data)
    owners = shot_owners.chain_owners(data, list(usernames), set(fire))
    events = _shots.ammo_events(data)
    caps = _shots.capacities(data, events)
    series: dict[int, list[tuple[int, int]]] = collections.defaultdict(list)
    for off, eid, fields in events:
        if _shots.H_CURRENT_MAG in fields:
            v = fields[_shots.H_CURRENT_MAG]
            cap = caps.get(eid)
            if cap and cap >= 2 and v > cap:
                continue                  # reserve-pool reading mid-reload: see shots.without_reserve
            series[eid].append((off, v))
    out: list[tuple[int, str, int, int, int]] = []
    for eid, seq in series.items():
        who = owners.get(eid)
        if not who:
            continue
        for (off, a), (_off2, b) in zip(seq, seq[1:]):
            if 0 < a - b <= _shots.RESET_DROP:
                out.append((clock(off), who, a - b, eid, off))
    out.sort()
    return out


def _feed(dissect: dict) -> list[tuple[int, str, str]]:
    """[(elapsed second, killer, victim)] from the kill feed."""
    return [(m["elapsedSeconds"], str(m.get("username")), str(m["target"]))
            for m in (dissect.get("matchFeedback") or [])
            if ((m.get("type") or {}) or {}).get("name") == "Kill"
            and m.get("target") is not None and m.get("elapsedSeconds") is not None]


def round_evidence(data: bytes, dissect: dict, positions: Optional[dict] = None) -> dict:
    """What attribution needs from one round, small enough to keep until the whole match is read.

    `positions` (the round's decoded positions, with step 8's "gadgets") lets gadget damage be credited
    (integration/gadget_damage.py); without it only gadget uses are kept and traps can't be placed."""
    clock, ticks = late_clock(data)
    players = dissect.get("players") or []
    users = [p["username"] for p in players if p.get("username")]
    ev = {"users": users,
          "team": {p["username"]: p["teamIndex"] for p in players
                   if p.get("username") and p.get("teamIndex") is not None},
          "feed": _feed(dissect),
          "bursts": _bursts(data, users, clock),
          "health": {ref: [(clock(o), v, o) for o, v in s["points"]]
                     for ref, s in _health.round_health(data).items()},
          "clock_ticks": ticks}
    try:
        from integration.gadget_damage import evidence as _gadget_evidence
        ev.update(_gadget_evidence(data, dissect, clock, positions))
    except Exception:                                                  # noqa: BLE001 - gadget credit is optional
        pass
    return ev


def name_slots(evidence: Iterable[dict]) -> dict[int, str]:
    """{health entity: username} for a whole match (or one round).

    Each kill votes for the entities that reached 0 as it happened, split when several did; the strongest
    pairs win, one entity to one player. Matched by TIME, never by death order: the downed state writes a
    0 too, so a round can hold more zeros than kills.
    """
    votes: collections.Counter = collections.Counter()
    for ev in evidence:
        for when, _killer, victim in ev["feed"]:
            near = {ref: min(abs(t - when) for t, v, _o in pts if v == 0)
                    for ref, pts in ev["health"].items() if any(v == 0 for _t, v, _o in pts)}
            near = {ref: gap for ref, gap in near.items() if gap <= KILL_MATCH_TOLERANCE}
            for ref, gap in near.items():
                # the closest zero is worth a little more, so a lone round still resolves a near tie
                votes[(ref, victim)] += (1 + 0.1 * (KILL_MATCH_TOLERANCE - gap)) / len(near)
    out: dict[int, str] = {}
    used: set[str] = set()
    for (ref, victim), _n in votes.most_common():
        if ref not in out and victim not in used:
            out[ref] = victim
            used.add(victim)
    return out


def _drops(points: list[tuple[int, int, int]], died: Optional[int]) -> list[tuple[int, int, int, Optional[int]]]:
    """[(second, health lost, health left, place in the stream)], plus the last hit when the replay never wrote it
    (that one has no place)."""
    out = [(t, a - b, b, o) for (_t, a, _o), (t, b, o) in zip(points, points[1:]) if a - b >= _health.MIN_DAMAGE]
    if died is not None and points and points[-1][1] > 0 and points[-1][0] <= died + KILL_MATCH_TOLERANCE \
            and not any(v == 0 and abs(t - died) <= KILL_MATCH_TOLERANCE for t, v, _o in points):
        out.append((died, points[-1][1], 0, None))
    return out


def attribute_evidence(ev: dict, slots: Optional[dict[int, str]] = None, trace: Optional[list] = None) -> dict:
    """attribute() on a round_evidence record. `slots`: the match's name_slots; without it, this round's own.
    `trace`, when given, gets one {"victim", "t", "drop", "left", "who", "how"} per health drop (how: shot, killer,
    gadget, late, friendly, friendly gadget, none)."""
    if slots is None:
        slots = name_slots([ev])
    team, full = ev["team"], ev["bursts"]
    times = [b[0] for b in full]
    death = {victim: (when, killer) for when, killer, victim in ev["feed"]}

    from integration.gadget_damage import (credit as _gadget_credit, facing as _facing, item_kill as _item_kill,
                                           item_over_shot as _item_over_shot, own_item as _own_item)

    def _blank() -> dict:
        return {"damage": 0, "other_damage": 0, "shots": 0, "hits": 0, "weapons": {},
                "gadget_damage": 0, "gadget_hits": 0, "by_gadget": {}, "gadget_kills": {}, "friendly_damage": 0,
                "self_damage": 0}

    def _own(by: str, victim: str, drop: int) -> None:
        """Damage from the victim's own side's item: their own (self_damage) or a teammate's (friendly_damage)."""
        per.setdefault(by, _blank())["self_damage" if by == victim else "friendly_damage"] += drop

    def _gadget(row: dict, gadget: str, drop: int) -> None:
        row["gadget_damage"] += drop
        row["gadget_hits"] += 1
        row["by_gadget"][gadget] = row["by_gadget"].get(gadget, 0) + drop

    per: dict[str, dict] = {u: _blank() for u in ev["users"]}
    for _t, who, n, eid, _off in full:
        row = per.setdefault(who, _blank())
        row["shots"] += n
        w = row["weapons"].setdefault(eid, {"damage": 0, "shots": 0, "hits": 0})
        w["shots"] += n

    def _enemy(who: str, victim: Optional[str]) -> bool:
        return who != victim and (team.get(victim) is None or team.get(who) != team.get(victim))

    def _mate(who, victim) -> bool:
        return bool(who) and who != victim and team.get(who) is not None and team.get(who) == team.get(victim)

    def _dying(victim, t) -> Optional[str]:
        """The enemy the victim killed just after this drop (or just before it, the health write lagging), nearest
        first: the drop was that player's last hit, landed as they died."""
        near = [(abs(when - t), y) for when, k, y in ev["feed"]
                if k == victim and _enemy(y, victim) and when - DYING_BEFORE <= t <= when + DYING_AFTER]
        if not near:
            return None
        y = min(near)[1]
        fired = [eid for tt, w, _n, eid, _o in full if w == y and tt <= t]
        return y, (fired[-1] if fired else None)                # the gun they fired last

    def _uncredited(victim, t, drop, place, lo, hi, fatal=False, died=None, killer=None):
        """(how, by) for a drop no enemy shot in the window explains, in order: a team kill the feed names, and the
        killer's hits leading up to it; an enemy's gadget; an enemy shot a little earlier (the health write can lag
        it, step 10); a teammate's shot; a gadget of the victim's own side (theirs included). ("none", None) when
        nothing does."""
        if not victim:
            return "none", None
        if TEAM_KILLS and _mate(killer, victim):
            if fatal:
                return "team kill", killer
            if died is not None and 0 <= died - t <= TEAM_KILL_LEAD and any(w == killer for _tt, w, *_r in full[lo:hi]):
                return "team kill lead-up", killer
        dying = _dying(victim, t) if DYING_SHOT else None
        if dying and DYING_FIRST:
            return "dying shot", dying
        if _gadget_credit(victim, t, drop, ev) is not None:
            return "gadget", None
        own = _own_item(victim, t, drop, ev)
        if own is not None:                      # their own Nitro or grenade, or a teammate's
            return "friendly item", own[0]
        if dying:
            return "dying shot", dying
        # a shot only counts here when its shooter faced the victim (step 10: without that, these credits were wrong
        # about as often as right against the stats.cc overlay)
        if LATE_WINDOW:
            early = [(t - tt, abs(off - place) if place is not None else 0, -n, w, eid)
                     for tt, w, n, eid, off in full[bisect.bisect_left(times, t - LATE_WINDOW):lo]
                     if _enemy(w, victim) and _facing(ev, w, victim, tt)]
            if early:
                pick = min(early)
                return "late", (pick[3], pick[4])
        if not FRIENDLY:
            return "none", None
        if drop not in FRIENDLY_TICKS and drop >= FRIENDLY_MIN:
            mates = {w for _tt, w, n, _e, off in full[lo:hi]
                     if w != victim and team.get(w) is not None and team.get(w) == team.get(victim)
                     and _facing(ev, w, victim, t, FRIENDLY_FACING)}
            if len(mates) == 1:
                return "friendly", next(iter(mates))
        if FRIENDLY_GADGET:
            own = _gadget_credit(victim, t, drop, ev, side="own")
            if own is not None:
                return "friendly gadget", own[0]
        return "none", None

    total = attributed = checked = correct = gadget_total = late_total = friendly_total = dying_total = 0
    for ref, pts in ev["health"].items():
        victim = slots.get(ref)
        died, killer = death.get(victim, (None, None)) if victim else (None, None)
        for t, drop, left, place in _drops(pts, died):
            total += drop
            lo = bisect.bisect_left(times, t - WINDOW_BEFORE)
            hi = bisect.bisect_right(times, t + WINDOW_AFTER)
            guns: collections.Counter = collections.Counter()
            closest: list[tuple[int, int, str]] = []
            for _tt, who, n, eid, off in full[lo:hi]:
                if _enemy(who, victim):
                    guns[(who, eid)] += n
                    if place is not None:
                        closest.append((abs(off - place), -n, who))
            voted = min(closest)[2] if closest else None
            fatal = died is not None and left == 0 and abs(t - died) <= KILL_MATCH_TOLERANCE
            if fatal and voted is not None:
                checked += 1
                correct += voted == killer
            if fatal:
                who = killer if _enemy(killer, victim) else None     # a team kill or a fall is nobody's
                if who is not None and victim:
                    # the killer's nearest shot in stream bytes; a hit the replay never wrote has no place, so any
                    # shot of theirs in the window ties it
                    mine = [abs(off - place) if place is not None else 0
                            for _tt, w, _n, _e, off in full[lo:hi] if w == who]
                    kit = _item_kill(victim, t, drop, ev, who, min(mine) if mine else None, place)
                    if kit is not None:                  # the killer's own Nitro, grenade, claymore or wire did it
                        if trace is not None:
                            trace.append({"victim": victim, "t": t, "drop": drop, "left": left, "who": who,
                                          "how": "gadget item kill", "place": place, "gun": False})
                        row = per.setdefault(who, _blank())
                        _gadget(row, kit, drop)
                        row["gadget_kills"][kit] = row["gadget_kills"].get(kit, 0) + 1
                        attributed += drop
                        gadget_total += drop
                        continue
            else:
                who = voted
                gap = min(closest)[0] if closest else None
                over = _item_over_shot(victim, t, drop, ev, gap, place) if who is not None and victim else None
                if over is not None:                     # an enemy's wire or grenade right there (gadget_damage)
                    if trace is not None:
                        trace.append({"victim": victim, "t": t, "drop": drop, "left": left, "who": over[0],
                                      "how": "gadget item", "place": place, "gun": False})
                    _gadget(per.setdefault(over[0], _blank()), over[1], drop)
                    attributed += drop
                    gadget_total += drop
                    continue
                own = _own_item(victim, t, drop, ev, gap) if who is not None and victim else None
                if own is not None:                      # their own side's Nitro or grenade, not the shot beside it
                    if trace is not None:
                        trace.append({"victim": victim, "t": t, "drop": drop, "left": left, "who": own[0],
                                      "how": "friendly item", "place": place, "gun": False})
                    _own(own[0], victim, drop)
                    friendly_total += drop
                    continue
            if who is None:
                how, by = _uncredited(victim, t, drop, place, lo, hi, fatal, died, killer)
                if trace is not None:
                    trace.append({"victim": victim, "t": t, "drop": drop, "left": left,
                                  "who": by[0] if how in ("late", "dying shot") else by, "how": how,
                                  "place": place, "gun": how in ("late", "dying shot")})
                if how == "gadget":
                    g = _gadget_credit(victim, t, drop, ev)
                    _gadget(per.setdefault(g[0], _blank()), g[1], drop)
                    attributed += drop
                    gadget_total += drop
                elif how in ("late", "dying shot"):
                    who_l, eid = by
                    row = per.setdefault(who_l, _blank())
                    row["damage"] += drop
                    row["hits"] += 1
                    if eid is not None:
                        w = row["weapons"].setdefault(eid, {"damage": 0, "shots": 0, "hits": 0})
                        w["damage"] += drop
                        w["hits"] += 1
                    attributed += drop
                    if how == "late":
                        late_total += drop
                    else:
                        dying_total += drop
                elif how == "friendly item":
                    _own(by, victim, drop)
                    friendly_total += drop
                elif how in ("friendly", "friendly gadget", "team kill", "team kill lead-up"):
                    per.setdefault(by, _blank())["friendly_damage"] += drop
                    friendly_total += drop
                continue
            rec = {"victim": victim, "t": t, "drop": drop, "left": left, "who": who,
                   "how": "shot" if any(k[0] == who for k in guns) else "killer", "place": place, "gun": False}
            if trace is not None:
                trace.append(rec)
            row = per.setdefault(who, _blank())
            attributed += drop
            own = [k for k in guns if k[0] == who]
            if fatal and not own:
                for _tt, shooter, n, eid, _off in full[bisect.bisect_left(times, t - KILLER_WINDOW):lo]:
                    if shooter == who:
                        guns[(who, eid)] += n
                own = [k for k in guns if k[0] == who]
            if not own:
                # the feed's killer, with no shot of theirs behind it: their gadget if the replay says so
                g = _gadget_credit(victim, t, drop, ev) if victim else None
                if g is not None and g[0] == who:
                    _gadget(row, g[1], drop)
                    if fatal:
                        row["gadget_kills"][g[1]] = row["gadget_kills"].get(g[1], 0) + 1
                    gadget_total += drop
                else:
                    row["other_damage"] += drop
                continue
            rec["gun"] = True                       # counted as a bullet hit (step 13's fights are built from these)
            row["damage"] += drop
            row["hits"] += 1
            # the shooter's gun that fired most in the window takes the hit
            w = row["weapons"][max(own, key=lambda k: guns[k])[1]]
            w["damage"] += drop
            w["hits"] += 1

    for row in per.values():
        row["damage_per_shot"] = round(row["damage"] / row["shots"], 2) if row["shots"] else None
    return {"players": per, "damage_total": total, "damage_attributed": attributed, "damage_gadget": gadget_total,
            "damage_late": late_total, "damage_friendly": friendly_total, "damage_dying": dying_total,
            "shots_total": sum(r["shots"] for r in per.values()),
            "clock_ticks": ev["clock_ticks"],
            "victims_identified": sum(1 for _w, _k, v in ev["feed"] if v in set(slots.values())),
            "checked": checked, "correct": correct}


def attribute(data: bytes, dissect: dict, slots: Optional[dict[int, str]] = None) -> dict:
    """Per-player damage dealt and damage per shot, plus how much could not be attributed.

    {"players": {username: {"damage", "other_damage", "shots", "damage_per_shot", "hits",
                            "weapons": {weapon eid: {"damage", "shots", "hits"}}}},
     "damage_total", "damage_attributed", "shots_total",
     "checked", "correct"}   -- the last two grade rule 2 against the kill feed's killers.
    """
    return attribute_evidence(round_evidence(data, dissect), slots)
