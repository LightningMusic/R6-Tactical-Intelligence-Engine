"""
analysis/round_sides.py

Who was on our side, and how many players each side started a round with: the base every "5v4", "1v2" or
"our drones" number stands on. Every team number that got this wrong was wrong in the same way (summing
all ten players, or calling everyone who isn't on the saved roster an enemy), so it lives in one place.

A player's side comes from the replay, and votes are pooled over the match because nobody changes teams:
  * positions: each player's team plus which team defended, against the side we were on that round.
    Checked 2026-12-15 on the December 12 backups: agrees with our_players 4448/4448, with the import
    stamps 3449/3449 and with the opening-duel flag 1227/1227.
  * the victim_ours / killer_ours stamps on each kill (imports since 2026-12-09)
  * `ours`, as "these ARE ours" only. It is often just the roster, so a name missing from it may be a
    random teammate in a pug and says nothing.
  * who won the opening duel
Anyone still unknown is placed opposite the people they killed or were killed by.
"""
from __future__ import annotations

import collections
from typing import Any, Iterator, NamedTuple, Optional

FULL_SIDE = 5
MIN_SIDE, MIN_PLAYERS = 3, 8        # smaller than this is a custom game, not a match
UNNAMED = "?"                       # a player whose name the replay never gave (they still die by it)


def norm(s: Any) -> str:
    return str(s or "").strip().lower()


class Kill(NamedTuple):
    t: float
    killer: str
    victim: str
    victim_ours: bool


class ReadableRound(NamedTuple):
    round: Any
    ours: int                       # players we started with
    theirs: int
    deaths: list[bool]              # in time order: True when the death was ours
    kills: list[Kill]               # the same deaths, with who did it
    names: set[str]                 # everyone in the round


def _victim(kill: dict) -> str:
    return norm(kill.get("victim")) or UNNAMED


def _round_events(events: Optional[dict], r: Any) -> dict:
    return (events or {}).get(getattr(r, "round_number", 0)) or {}


def position_sides(r: Any, pos: Optional[dict]) -> dict[str, bool]:
    """{player: ours?} for one round, straight from its position record; {} when it can't say."""
    def_team = (pos or {}).get("def_team")
    if def_team is None or getattr(r, "side", None) not in ("attack", "defense"):
        return {}
    return {norm(n): (v.get("team") == def_team) == (r.side == "defense")
            for n, v in (pos.get("players") or {}).items() if v.get("team") is not None}


def match_sides(match: Any, events: Optional[dict], ours: Optional[set] = None,
                positions: Optional[dict] = None) -> dict[str, bool]:
    """{player name as the replay spells it: True if on our side}. Unresolvable players are left out."""
    votes: collections.Counter = collections.Counter()
    for n in ours or ():
        votes[norm(n)] += 3
    pairs: list[tuple[str, str]] = []
    for r in getattr(match, "rounds", None) or []:
        for n, mine in position_sides(r, (positions or {}).get(getattr(r, "round_number", 0))).items():
            votes[n] += 3 if mine else -3
        e = _round_events(events, r)
        for k in e.get("kills") or []:
            a, b = norm(k.get("killer")), _victim(k)
            for name, stamp in ((a, k.get("killer_ours")), (b, k.get("victim_ours"))):
                if name and stamp is not None:
                    votes[name] += 3 if stamp else -3
            if a and b and a != b:
                pairs.append((a, b))
                if k.get("opening") and e.get("opening_duel_won") is not None:
                    won = 1 if e["opening_duel_won"] else -1
                    votes[a] += won
                    votes[b] -= won
    sides = {n: v > 0 for n, v in votes.items() if n and v}
    while True:
        found: collections.Counter = collections.Counter()
        for a, b in pairs:
            for x, y in ((a, b), (b, a)):
                if x not in sides and y in sides:
                    found[x] += -1 if sides[y] else 1
        new = {n: v > 0 for n, v in found.items() if v}
        if not new:
            return sides
        sides.update(new)


def _names(r: Any, e: dict, pos: Optional[dict]) -> set[str]:
    out = {norm(n) for n in (pos or {}).get("players") or {}} | {norm(n) for n in e.get("player_derived") or {}}
    for k in e.get("kills") or []:
        out |= {norm(k.get("killer")), _victim(k)}
    return out - {""}


def readable_rounds(match: Any, events: Optional[dict], ours: Optional[set] = None,
                    positions: Optional[dict] = None) -> Iterator[ReadableRound]:
    """Every decided round whose deaths can be followed in order, with the sides each death belongs to.

    Left out rather than guessed: rounds with no kills recorded, a kill feed that is shorter than
    the scoreboard's deaths (the replay was cut off) or has no timing, a death that can't be placed on a side,
    and rounds where it isn't clear how many players each side had."""
    rounds = sorted(getattr(match, "rounds", None) or [], key=lambda r: getattr(r, "round_number", 0))
    sides = match_sides(match, events, ours, positions)
    present = {id(r): _names(r, _round_events(events, r), (positions or {}).get(getattr(r, "round_number", 0)))
               for r in rounds}
    if any(UNNAMED in names for names in present.values()):
        for names in present.values():          # they were in the rounds they survived, too
            names.add(UNNAMED)
    for i, r in enumerate(rounds):
        if getattr(r, "outcome", None) not in ("win", "loss"):
            continue
        if getattr(r, "round_number", 0) not in (events or {}):
            continue
        kills = _round_events(events, r).get("kills") or []
        if not kills:
            continue                                        # a cut-off replay: nobody plays a round with no kills
        stats = getattr(r, "player_stats", None) or []
        if len({_victim(k) for k in kills}) < sum(int(getattr(s, "deaths", 0) or 0) for s in stats):
            continue
        if any(k.get("t") is None for k in kills):
            continue
        # (the event record can carry a stray extra name, so ten on the scoreboard settles it)
        if 2 * FULL_SIDE in (len(stats), len(present[id(r)])):
            size = {True: FULL_SIDE, False: FULL_SIDE}
        else:
            here = present[id(r)]
            if any(n not in sides for n in here):
                continue
            size = {mine: sum(sides[n] == mine for n in here) for mine in (True, False)}
            later = set().union(*(present[id(x)] for x in rounds[i + 1:])) if rounds[i + 1:] else set()
            # A short side is real when someone left for good. If a missing player turns up again later,
            # this round probably just failed to record them.
            if any(size[sides[n]] < FULL_SIDE for n in later - here if n in sides):
                continue
        if min(size.values()) < MIN_SIDE or max(size.values()) > FULL_SIDE or sum(size.values()) < MIN_PLAYERS:
            continue
        deaths, seen, ok = [], set(), True
        followed: list[Kill] = []
        for k in sorted(kills, key=lambda k: k["t"]):
            v = _victim(k)
            if v in seen:
                continue                                    # nobody dies twice in a round
            seen.add(v)
            mine = k.get("victim_ours")
            mine = sides.get(v) if mine is None else bool(mine)
            if mine is None:
                ok = False
                break
            deaths.append(mine)
            followed.append(Kill(k["t"], norm(k.get("killer")), v, mine))
        if ok:
            yield ReadableRound(r, size[True], size[False], deaths, followed, present[id(r)])
