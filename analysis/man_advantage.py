"""
analysis/man_advantage.py

Win rate by numerical situation (5v4, 4v3, 3v2, 2v1, and the down-states) — the tactical read R6 Insights /
stratdata surface and we didn't. For each round it walks the kill feed in time order, tracking how many
players are alive on each side, and records which man-count matchups the round passed through and whether we
won it. Then: do we close out a man-advantage, and do we claw back a deficit?

Sides, starting numbers and which rounds are readable come from analysis/round_sides.py. Until 2026-12-15
this counted "our" players by who is linked in Settings and only trusted import stamps, which left it 38 of
the server's 461 rounds.

`clutches` uses the same walk: our last player alive against at least one enemy.
"""
from __future__ import annotations

from typing import Any, Optional

from analysis.round_sides import readable_rounds


def _rate(won: int, total: int) -> Optional[float]:
    return won / total if total else None


def man_advantage(match: Any, events: dict, ours: Optional[set] = None,
                  positions: Optional[dict] = None) -> dict:
    """{analyzed_rounds, matchups:[{our,their,rounds,wins,win_rate}], man_up, man_down, even_reset}."""
    matchups: dict[tuple[int, int], list[int]] = {}   # (our_alive, their_alive) -> [rounds, wins]
    up = [0, 0]      # [rounds that went a man up, wins]
    down = [0, 0]
    reset = [0, 0]   # returned to even after being uneven
    analyzed = 0

    for rd in readable_rounds(match, events, ours, positions):
        our_alive, their_alive = rd.ours, rd.theirs
        states: set[tuple[int, int]] = set()
        went_up = went_down = came_back = False
        for our_death in rd.deaths:
            if our_death:
                our_alive -= 1
            else:
                their_alive -= 1
            if our_alive <= 0 or their_alive <= 0:
                break
            states.add((our_alive, their_alive))
            if our_alive > their_alive:
                went_up = True
            elif our_alive < their_alive:
                went_down = True
            elif (went_up or went_down):
                came_back = True

        analyzed += 1
        won = rd.round.outcome == "win"
        for st in states:
            m = matchups.setdefault(st, [0, 0])
            m[0] += 1
            m[1] += won
        for happened, pair in ((went_up, up), (went_down, down), (came_back, reset)):
            if happened:
                pair[0] += 1
                pair[1] += won

    rows = [{"our": o, "their": t, "rounds": n, "wins": w, "win_rate": _rate(w, n)}
            for (o, t), (n, w) in matchups.items()]
    # most-telling clean matchups first: biggest sample, then nearest the start of a round
    rows.sort(key=lambda x: (-x["rounds"], -(x["our"] + x["their"])))

    def pack(pair):
        return {"rounds": pair[0], "wins": pair[1], "win_rate": _rate(pair[1], pair[0])}

    return {"analyzed_rounds": analyzed, "matchups": rows,
            "man_up": pack(up), "man_down": pack(down), "even_reset": pack(reset)}


def clutches(match: Any, events: dict, ours: Optional[set] = None,
             positions: Optional[dict] = None) -> dict:
    """{analyzed_rounds, attempts, wins, win_rate, by_enemies:{n: [attempts, wins]}}. An attempt is a round
    where one of ours was left alone against at least one enemy; it counts against the most enemies they
    faced, and it is won when the round is."""
    analyzed = attempts = wins = 0
    by: dict[int, list[int]] = {}
    for rd in readable_rounds(match, events, ours, positions):
        analyzed += 1
        our_alive, their_alive = rd.ours, rd.theirs
        for our_death in rd.deaths:
            if our_death:
                our_alive -= 1
            else:
                their_alive -= 1
            if our_alive == 1 and their_alive >= 1:
                won = rd.round.outcome == "win"
                attempts += 1
                wins += won
                row = by.setdefault(their_alive, [0, 0])
                row[0] += 1
                row[1] += won
                break
    return {"analyzed_rounds": analyzed, "attempts": attempts, "wins": wins,
            "win_rate": _rate(wins, attempts), "by_enemies": by}

def man_advantage_lines(ma: dict, min_rounds: int = 3) -> list[str]:
    """Readable debrief bullets, team-level. Empty when there isn't enough attributed data."""
    if not ma or ma.get("analyzed_rounds", 0) < min_rounds:
        return []
    lines: list[str] = []
    up, down = ma.get("man_up") or {}, ma.get("man_down") or {}
    if up.get("rounds"):
        lines.append(f"- Man-advantage conversion: {up['wins']}/{up['rounds']} rounds won "
                     f"({_pct(up['win_rate'])}) when we got a numbers lead.")
    if down.get("rounds"):
        lines.append(f"- Man-down recovery: {down['wins']}/{down['rounds']} rounds won "
                     f"({_pct(down['win_rate'])}) after going a player down.")
    # a couple of the most-seen specific matchups
    for mu in [m for m in (ma.get("matchups") or []) if m["rounds"] >= min_rounds][:4]:
        lines.append(f"- {mu['our']}v{mu['their']}: {mu['wins']}/{mu['rounds']} won ({_pct(mu['win_rate'])}).")
    return lines


def _pct(v: Optional[float]) -> str:
    return "—" if v is None else f"{v:.0%}"
