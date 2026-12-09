"""
analysis/man_advantage.py

Win rate by numerical situation (5v4, 4v3, 3v2, 2v1, and the down-states) — the tactical read R6 Insights /
stratdata surface and we didn't. For each round it walks the kill feed in time order, tracking how many
players are alive on each side, and records which man-count matchups the round passed through and whether we
won it. Then: do we close out a man-advantage, and do we claw back a deficit?

Needs the kill feed with our/their attribution (`victim_ours`/`killer_ours`, stamped at import since
2026-12-09). A round whose kills aren't attributed (older imports) is skipped rather than guessed, and a
round that isn't a real 5v5-ish match (e.g. a solo game where teammates aren't linked) is skipped too — so
the numbers only come from rounds we can actually read.
"""
from __future__ import annotations

from typing import Any, Optional


def _rate(won: int, total: int) -> Optional[float]:
    return won / total if total else None


def _norm(s: Any) -> str:
    return str(s or "").strip().lower()


def _victim_ours(kill: dict, ours: Optional[set]) -> Optional[bool]:
    v = kill.get("victim_ours")
    if v is not None:
        return bool(v)
    if ours is not None:            # best-effort for older imports that lack the stamp
        n = _norm(kill.get("victim"))
        if n in ours:
            return True
    return None


def man_advantage(match: Any, events: dict, ours: Optional[set] = None) -> dict:
    """{analyzed_rounds, matchups:[{our,their,rounds,wins,win_rate}], man_up, man_down, even_reset}."""
    events = events or {}
    matchups: dict[tuple[int, int], list[int]] = {}   # (our_alive, their_alive) -> [rounds, wins]
    up = [0, 0]      # [rounds that went a man up, wins]
    down = [0, 0]
    reset = [0, 0]   # returned to even after being uneven
    analyzed = 0

    for r in getattr(match, "rounds", []) or []:
        outcome = getattr(r, "outcome", None)
        if outcome not in ("win", "loss"):
            continue
        stats = getattr(r, "player_stats", None) or []
        our0 = sum(1 for ps in stats if getattr(getattr(ps, "player", None), "is_team_member", False))
        their0 = len(stats) - our0
        # only real, full-ish matches where both sides are known (not a solo/unlinked game)
        if not (3 <= our0 <= 5 and 3 <= their0 <= 5 and 8 <= our0 + their0 <= 10):
            continue

        kills = sorted((events.get(getattr(r, "round_number", 0), {}) or {}).get("kills") or [],
                       key=lambda k: (k.get("t") if k.get("t") is not None else 1e9))
        # need the deaths attributed; if too many are unknown we can't simulate this round
        attributed = [k for k in kills if _victim_ours(k, ours) is not None]
        if kills and len(attributed) < len(kills) - 1:
            continue

        our_alive, their_alive = our0, their0
        states: set[tuple[int, int]] = set()
        went_up = went_down = came_back = False
        for k in kills:
            vo = _victim_ours(k, ours)
            if vo is True and our_alive > 0:
                our_alive -= 1
            elif vo is False and their_alive > 0:
                their_alive -= 1
            else:
                continue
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
        won = outcome == "win"
        for st in states:
            m = matchups.setdefault(st, [0, 0])
            m[0] += 1
            m[1] += won
        if went_up:
            up[0] += 1; up[1] += won
        if went_down:
            down[0] += 1; down[1] += won
        if came_back:
            reset[0] += 1; reset[1] += won

    rows = [{"our": o, "their": t, "rounds": n, "wins": w, "win_rate": _rate(w, n)}
            for (o, t), (n, w) in matchups.items()]
    # most-telling clean matchups first: biggest sample, then nearest the start of a round
    rows.sort(key=lambda x: (-x["rounds"], -(x["our"] + x["their"])))

    def pack(pair):
        return {"rounds": pair[0], "wins": pair[1], "win_rate": _rate(pair[1], pair[0])}

    return {"analyzed_rounds": analyzed, "matchups": rows,
            "man_up": pack(up), "man_down": pack(down), "even_reset": pack(reset)}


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
