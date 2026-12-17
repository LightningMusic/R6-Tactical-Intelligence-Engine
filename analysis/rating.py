"""
analysis/rating.py

The player rating. It replaces TPS, which was nearly a copy of K/D (correlation 0.965).

The idea: every round starts near 50/50, and each kill, death and plant moves your team's chance of winning it.
A player's rating is how much THEY moved it. WIN_CHANCE holds the chances, counted from 718 real rounds in
the December 12 2026 client backup. So the kill that turns a 2v2 into a 2v1 counts for a lot, the fifth kill of a 5v1
counts for almost nothing, and dying last in a 1v5 costs almost nothing.

What counts, per round:
  entry      the first kill or first death of the round
  trades     kills that avenge a teammate, and half of your own death back when a teammate avenges you
  clutch     everything after you are the last one alive, including running out the clock
  fights     every other kill and death, plus a part share for assists
  objective  a finished plant or defuse
  utility    how much of your operator and secondary gadgets you used, against what is usual for that side

1.00 is the average player on that side (attack and defense are averaged separately), and a typical match lands
between 0.70 and 1.30.

What it does NOT know, so don't read a low number as "played badly":
  * drone and camera work, callouts, holding an angle, opening walls, what a gadget actually achieved. A support
    player who does that job well and gets few kills will be rated lower than they deserve.
  * nobody loses points for failing to trade a teammate. The replay can't show whether they could have.

Rounds whose kills can't be followed in order are left out, never guessed (analysis/round_sides.py).
Checked 2026-12-16; `tests/test_rating.py` recounts the table and the averages from the backup.
"""
from __future__ import annotations

import re
from typing import Any, Iterator, NamedTuple, Optional

from analysis.round_sides import FULL_SIDE, UNNAMED, match_sides, norm, readable_rounds
from analysis.trades import find_trades

PARTS = ("entry", "trades", "clutch", "fights", "objective", "utility")
PART_LABEL = {"entry": "Entry", "trades": "Trades", "clutch": "Clutch", "fights": "Other fights",
              "objective": "Plants and defuses", "utility": "Utility"}

# Chance that the ATTACKERS win, by attackers alive (row, 5 down to 1) and defenders alive (5 down to 1).
WIN_CHANCE = {
    5: (.46, .64, .82, .91, .99),
    4: (.28, .45, .66, .83, .95),
    3: (.12, .23, .37, .66, .87),
    2: (.05, .14, .22, .42, .73),
    1: (.02, .02, .05, .15, .46),
}
AVERAGE_KILL = 0.165        # what one kill moves the win chance by, on average
ASSIST = 0.25 * AVERAGE_KILL        # our choice: a quarter of a kill
AVENGED_DEATH = 0.5         # our choice: how much of a death is given back when a teammate avenges it
OBJECTIVE = 0.10            # a plant won 10 points more rounds than the players alive predicted (123 plants)
UTILITY = 0.04              # using everything against using nothing. The rounds say up to 0.07, but players who
                            # live longer get to use more, so only about half of that is counted.
UTILITY_USUAL = {"attack": 0.31, "defense": 0.64}       # share of their gadgets a player normally uses

# The average player's points a round, which is what 1.00 means, and how many rating points one whole round of
# win chance is worth.
AVERAGE = {"attack": 0.015, "defense": 0.009}
SCALE = 2.7
MIN_ROUNDS = 3              # a match rating off one or two rounds is noise


def win_chance(attackers: int, defenders: int) -> float:
    """The attackers' chance of winning with this many alive on each side."""
    if attackers <= 0:
        return 0.0
    if defenders <= 0:
        return 1.0
    return WIN_CHANCE[min(attackers, FULL_SIDE)][FULL_SIDE - min(defenders, FULL_SIDE)]


class Rating(NamedTuple):
    rounds: int                     # rounds that could be rated
    points: float                   # win chance added over those rounds, against the average player
    parts: dict[str, float]         # the same points, split by PARTS

    @property
    def score(self) -> Optional[float]:
        return score(self.points, self.rounds)

    def part_scores(self) -> dict[str, float]:
        """What each part added to or took off 1.00. They add up to score - 1 (unless it hit the floor of 0)."""
        return {k: SCALE * v / self.rounds for k, v in self.parts.items()} if self.rounds else {}


def score(points: float, rounds: int, min_rounds: int = 1) -> Optional[float]:
    if rounds < max(1, min_rounds):
        return None
    return max(0.0, 1.0 + SCALE * points / rounds)


def match_score(r: Optional[Rating]) -> Optional[float]:
    """One match's rating, or None when too few of its rounds could be rated."""
    return score(r.points, r.rounds, MIN_ROUNDS) if r else None


def _blank() -> dict[str, float]:
    return dict.fromkeys(PARTS, 0.0)


def round_points(rd: Any, sides: dict[str, bool]) -> dict[str, dict[str, float]]:
    """{player: {part: win chance added}} from one round's kills, names as the replay spells them."""
    we_attack = rd.round.side == "attack"
    out: dict[str, dict[str, float]] = {}

    def add(name: str, part: str, value: float) -> None:
        if name and name != UNNAMED:
            out.setdefault(name, _blank())[part] += value

    alive = {True: rd.ours, False: rd.theirs}

    def chance(mine: bool) -> float:
        a, d = (alive[True], alive[False]) if we_attack else (alive[False], alive[True])
        c = win_chance(a, d)
        return c if mine == we_attack else 1.0 - c

    trades = find_trades([(k.t, k.killer, k.victim) for k in rd.kills])
    dead: set[str] = set()
    for i, k in enumerate(rd.kills):
        team = k.victim_ours
        last = alive[team] == 1
        before = chance(team)
        alive[team] -= 1
        swing = before - chance(team)
        killer_team = sides.get(k.killer)
        part = "entry" if i == 0 else "clutch" if last else "fights"
        add(k.victim, part, -swing)
        if i in trades.avenged:
            add(k.victim, "trades", swing * AVENGED_DEATH)
        dead.add(k.victim)
        if not k.killer or k.killer == k.victim or killer_team is None:
            continue
        if killer_team == team:
            add(k.killer, "fights", -swing)             # a team kill costs the killer what it cost the team
            continue
        part = ("entry" if i == 0 else "clutch" if alive[killer_team] == 1 and k.killer not in dead
                else "trades" if i in trades.revenge else "fights")
        add(k.killer, part, swing)

    # Won alone with enemies still up: the clock or the objective finished it, and that was the last one standing.
    winners = rd.round.outcome == "win"
    if alive[winners] == 1 and alive[not winners] > 0:
        standing = [n for n, mine in sides.items() if mine == winners and n not in dead and n in rd.names]
        if len(standing) == 1:
            add(standing[0], "clutch", 1.0 - chance(winners))
    return out


def _gadget_share(stats: Any, derived: dict) -> Optional[float]:
    """Share of their own gadgets a player used this round; None when they had nothing countable."""
    shares = []
    if getattr(stats, "ability_start", 0):
        shares.append(min(1.0, stats.ability_used / stats.ability_start))
    start, used = derived.get("secondary_start"), derived.get("secondary_used")
    if not start:
        start, used = getattr(stats, "secondary_start", 0), getattr(stats, "secondary_used", 0)
    if start:
        shares.append(min(1.0, (used or 0) / start))
    return sum(shares) / len(shares) if shares else None


def rate_rounds(match: Any, events: Optional[dict], ours: Optional[set] = None, positions: Optional[dict] = None,
                aliases: Optional[dict] = None) -> Iterator[tuple[int, int, dict[str, float]]]:
    """(round number, player id, {part: points against the average player}) for every player in every round that
    can be rated, both teams. `aliases` {shown name: {replay names}}."""
    sides = match_sides(match, events, ours, positions)
    for rd in readable_rounds(match, events, ours, positions):
        points = round_points(rd, sides)
        ev = (events or {}).get(rd.round.round_number) or {}
        derived = {norm(n): v for n, v in (ev.get("player_derived") or {}).items()}
        finished = {norm(a.get("username")) for a in ev.get("objective_attempts") or [] if a.get("completed")}
        tracked = ev.get("utility_tracked") and ev.get("secondary_tracked")
        for s in rd.round.player_stats or []:
            shown = norm(s.player.name)
            names = {shown} | {norm(a) for a in (aliases or {}).get(shown) or ()}
            mine = next((sides[n] for n in names if n in sides), None)
            if mine is None:
                continue
            side = rd.round.side if mine else ("defense" if rd.round.side == "attack" else "attack")
            got = _blank()
            for n in names & points.keys():
                for part, v in points[n].items():
                    got[part] += v
            got["fights"] += ASSIST * (s.assists or 0) - AVERAGE[side]
            if names & finished or s.plant_successful:
                got["objective"] += OBJECTIVE
            if tracked:
                share = _gadget_share(s, next((derived[n] for n in names if n in derived), {}))
                if share is not None:
                    got["utility"] += UTILITY * (share - UTILITY_USUAL[side])
            yield rd.round.round_number, s.player_id, got


def rate_match(match: Any, events: Optional[dict], ours: Optional[set] = None, positions: Optional[dict] = None,
               aliases: Optional[dict] = None) -> dict[int, Rating]:
    """{player id: Rating} for everyone in the match, both teams. A player with no round that can be rated is
    left out."""
    totals: dict[int, tuple[int, dict[str, float]]] = {}
    for _n, pid, got in rate_rounds(match, events, ours, positions, aliases):
        rounds, parts = totals.get(pid, (0, _blank()))
        totals[pid] = (rounds + 1, {p: parts[p] + got[p] for p in PARTS})
    return {pid: Rating(n, sum(parts.values()), parts) for pid, (n, parts) in totals.items()}


def label_old_score(text: Optional[str]) -> Optional[str]:
    """Debriefs saved before 2026-12-16 can quote a TPS. Say it is the old formula wherever one is shown."""
    return re.sub(r"\bTPS\b(?! \(old formula\))", "TPS (old formula)", text) if text else text


def describe(r: Rating) -> str:
    """"1.14 (best: clutch +0.31; cost most: entry -0.12)", for debriefs and tooltips."""
    if r.score is None:
        return "not rated"
    ranked = sorted(r.part_scores().items(), key=lambda kv: kv[1])
    bits = []
    if ranked[-1][1] >= 0.05:
        bits.append(f"helped most by {PART_LABEL[ranked[-1][0]].lower()} {ranked[-1][1]:+.2f}")
    if ranked[0][1] <= -0.05:
        bits.append(f"cost most by {PART_LABEL[ranked[0][0]].lower()} {ranked[0][1]:+.2f}")
    return f"{r.score:.2f}" + (f" ({', '.join(bits)})" if bits else "")
