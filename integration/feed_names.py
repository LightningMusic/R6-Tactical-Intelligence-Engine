"""
One player, two names: the kill feed can name somebody the line-up doesn't.

The line-up comes from the round's header and the feed from the game's own on-screen text, and for some players
(guests, console accounts, people who joined mid-match) the two differ. Their kills and deaths then belonged to nobody,
and the line-up showed them with 0 and 0: 33 of about 1,270 stored rounds, in 15 matches, when this was found on
2026-12-17 (checking the stats.cc overlay's files, which use the line-up name).

The replay gives no shared id, so it is worked out by elimination over the whole match: the unknown name is on one side,
and of that side's players only one is never named by any feed. When more than one fits, or none does, nothing is changed.
"""
from __future__ import annotations

import collections


def _kills(feed: list[dict]) -> list[dict]:
    return [m for m in feed if ((m.get("type") or {}) or {}).get("name") == "Kill" and m.get("target")]


def find_renames(rounds: list[tuple[dict, list[dict]]]) -> dict[str, str]:
    """{name in the feed: name in the line-up} for one match. `rounds`: [(r6-dissect's round, its kill feed)]."""
    teams = [{str(p["username"]): p.get("teamIndex") for p in raw.get("players") or [] if p.get("username")}
             for raw, _feed in rounds]
    named = {str(n) for (_raw, feed) in rounds for m in _kills(feed) for n in (m.get("username"), m.get("target")) if n}
    fits: dict[str, set[str]] = {}
    for team, (_raw, feed) in zip(teams, rounds):
        sides: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
        for m in _kills(feed):
            killer, victim = str(m.get("username") or ""), str(m["target"])
            for who, other in ((killer, victim), (victim, killer)):
                if who and who not in team and team.get(other) in (0, 1):
                    sides[who][1 - team[other]] += 1            # against the other side, barring a team kill
        for who, votes in sides.items():
            ranked = votes.most_common(2)
            if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
                continue                                        # one kill each way: can't tell the side
            here = {n for n, side in team.items() if side == ranked[0][0] and n not in named}
            fits[who] = fits[who] & here if who in fits else here
    wanted = collections.Counter(n for names in fits.values() for n in names)
    return {who: next(iter(names)) for who, names in fits.items()
            if len(names) == 1 and wanted[next(iter(names))] == 1}


def repair(rounds: list[tuple[dict, list[dict]]]) -> dict[str, str]:
    """Gives those players their line-up name in every feed, and the kills and deaths their stats row missed.
    Changes the rounds in place and returns what it renamed."""
    renames = find_renames(rounds)
    for raw, feed in rounds:
        team = {str(p["username"]): p.get("teamIndex") for p in raw.get("players") or [] if p.get("username")}
        touched = set()
        for m in feed:
            for key in ("username", "target"):
                old = str(m.get(key) or "")
                new = renames.get(old)
                if new in team:
                    m[key] = new
                    touched.add(new)
                    next(p for p in raw["players"] if p.get("username") == new)["feedName"] = old
        for row in raw.get("stats") or []:
            who = str(row.get("username") or "")
            if who in touched:
                theirs = [m for m in _kills(feed) if m.get("username") == who
                          and m["target"] != who and team.get(str(m["target"])) != team[who]]
                row["kills"] = len(theirs)
                row["headshots"] = sum(1 for m in theirs if m.get("headshot"))
                row["died"] = any(m["target"] == who for m in _kills(feed))
    return renames
