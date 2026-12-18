"""
analysis/opponent_scout.py

A scouting prep-sheet for a recurring opponent, built from every match we've played against them — the thing
R6 Insights / stratdata surface and we didn't. Pure transform over loaded Match objects (rounds + per-round
player stats), so it runs headless on the dashboard's worker thread and is unit-tested directly.

What it answers before you play them again:
  * our record vs them, overall and per map, and our attack/defense split (which implies the side they're
    strong on);
  * which operators they lean on, attack and defense;
  * which bomb sites they attack (our defense rounds) and which they defend (our attack rounds), and how we
    fared there;
  * their fraggers to watch — the enemy players who do the damage, with the operator they do it on;
  * which operators they ban, and which we ban (from the replay: integration/bans.py). The map vote is not recorded.

Enemy players are identified by their in-game handle here (unlike the debrief, which names enemies only by
operator): scouting a recurring team is the one place a handle is actually actionable, because it's the same
roster every scrim. Each fragger is still shown WITH the operator they play.
"""
from __future__ import annotations

from typing import Any, Optional


def _rate(won: int, total: int) -> Optional[float]:
    return won / total if total else None


def _is_ours(ps: Any) -> bool:
    return bool(getattr(getattr(ps, "player", None), "is_team_member", False))


def _op_side(ps: Any) -> Optional[str]:
    return getattr(getattr(ps, "operator", None), "side", None)


def _op_name(ps: Any) -> Optional[str]:
    return getattr(getattr(ps, "operator", None), "name", None)


def _top(counter: dict, n: int, key_name: str) -> list[dict]:
    out = [{key_name: k, "rounds": v} for k, v in counter.items() if k]
    out.sort(key=lambda d: (-d["rounds"], str(d[key_name])))
    return out[:n]


def _ban_lists(matches: list, bans: Optional[dict], top: int) -> dict:
    """Which operators they ban and which we ban, in how many of these games; and how many games had bans read.
    `bans` = {match id: {round number: ban list}} (analysis.match_builder.load_bans)."""
    from integration.bans import match_bans
    theirs: dict[str, int] = {}
    ours: dict[str, int] = {}
    read = 0
    for m in matches:
        rounds = (bans or {}).get(getattr(m, "match_id", None))
        if rounds is None:
            continue
        read += 1
        for b in match_bans(rounds):
            if b["operator"] and b["by_us"] is not None:
                into = ours if b["by_us"] else theirs
                into[b["operator"]] = into.get(b["operator"], 0) + 1
    rows = lambda d: [{"operator": k, "games": v} for k, v in sorted(d.items(), key=lambda kv: (-kv[1], kv[0]))][:top]
    return {"their_bans": rows(theirs), "our_bans": rows(ours), "games_with_bans_read": read}


def scout_opponent(matches: list, top_ops: int = 6, top_fraggers: int = 5, bans: Optional[dict] = None) -> dict:
    """`matches` = every Match we've played against ONE opponent. Returns the prep sheet (see module docstring).
    `bans` adds their operator bans and ours (the replay records them; the map vote it doesn't).
    Side logic: a round's `site` is the objective location; on OUR defense rounds that's the site THEY chose to
    attack, on OUR attack rounds it's the site THEY were defending. Operators are locked to a side, so enemy
    picks split by operator.side without needing the round side."""
    played = len(matches)
    wins = sum(1 for m in matches if getattr(m, "result", None) == "win")
    losses = sum(1 for m in matches if getattr(m, "result", None) == "loss")

    rounds_won = rounds_lost = 0
    atk_w = atk_t = def_w = def_t = 0
    maps: dict[str, dict] = {}
    sites_atk: dict[str, list] = {}   # sites they attack = our DEFENSE rounds, [won, total] from our view
    sites_def: dict[str, list] = {}   # sites they defend = our ATTACK rounds
    their_atk_ops: dict[str, int] = {}
    their_def_ops: dict[str, int] = {}
    # enemy player -> aggregated impact
    fraggers: dict[str, dict] = {}

    for m in matches:
        mp = getattr(m, "map", None) or "Unknown"
        md = maps.setdefault(mp, {"map": mp, "played": 0, "wins": 0, "rw": 0, "rl": 0})
        md["played"] += 1
        md["wins"] += getattr(m, "result", None) == "win"

        for r in getattr(m, "rounds", []) or []:
            outcome = getattr(r, "outcome", None)
            side = getattr(r, "side", None)
            site = (getattr(r, "site", "") or "").strip() or "—"
            if outcome == "win":
                rounds_won += 1; md["rw"] += 1
            elif outcome == "loss":
                rounds_lost += 1; md["rl"] += 1

            if outcome in ("win", "loss"):
                if side == "attack":
                    atk_t += 1; atk_w += outcome == "win"
                    bucket = sites_def.setdefault(site, [0, 0])   # they were defending this site
                    bucket[1] += 1; bucket[0] += outcome == "win"
                elif side == "defense":
                    def_t += 1; def_w += outcome == "win"
                    bucket = sites_atk.setdefault(site, [0, 0])    # they attacked this site
                    bucket[1] += 1; bucket[0] += outcome == "win"

            for ps in getattr(r, "player_stats", None) or []:
                if _is_ours(ps):
                    continue
                opname, opside = _op_name(ps), _op_side(ps)
                if opname and opside == "attack":
                    their_atk_ops[opname] = their_atk_ops.get(opname, 0) + 1
                elif opname and opside == "defense":
                    their_def_ops[opname] = their_def_ops.get(opname, 0) + 1
                handle = getattr(getattr(ps, "player", None), "name", None)
                if handle:
                    f = fraggers.setdefault(handle, {"handle": handle, "kills": 0, "deaths": 0,
                                                     "rounds": 0, "ops": {}})
                    f["kills"] += int(getattr(ps, "kills", 0) or 0)
                    f["deaths"] += int(getattr(ps, "deaths", 0) or 0)
                    f["rounds"] += 1
                    if opname:
                        f["ops"][opname] = f["ops"].get(opname, 0) + 1

    def _site_rows(d: dict) -> list[dict]:
        rows = [{"site": s, "rounds": t, "our_round_rate": _rate(w, t)} for s, (w, t) in d.items()]
        rows.sort(key=lambda x: (-x["rounds"], x["site"]))
        return rows

    fr_rows = []
    for f in fraggers.values():
        top_op = max(f["ops"].items(), key=lambda kv: kv[1])[0] if f["ops"] else None
        fr_rows.append({"handle": f["handle"], "kills": f["kills"], "deaths": f["deaths"],
                        "rounds": f["rounds"], "kd": (f["kills"] / f["deaths"]) if f["deaths"] else float(f["kills"]),
                        "top_operator": top_op})
    fr_rows.sort(key=lambda x: (-x["kills"], -x["kd"]))

    map_rows = [{"map": d["map"], "played": d["played"], "wins": d["wins"], "losses": d["played"] - d["wins"],
                 "round_rate": _rate(d["rw"], d["rw"] + d["rl"])}
                for d in maps.values()]
    map_rows.sort(key=lambda x: (-x["played"], x["map"]))

    return {
        "opponent": next((getattr(m, "opponent_name", None) for m in matches if getattr(m, "opponent_name", None)), "—"),
        "played": played, "wins": wins, "losses": losses,
        "rounds_won": rounds_won, "rounds_lost": rounds_lost,
        "our_atk_rate": _rate(atk_w, atk_t), "our_def_rate": _rate(def_w, def_t),
        "maps": map_rows,
        "their_attack_ops": _top(their_atk_ops, top_ops, "operator"),
        "their_defense_ops": _top(their_def_ops, top_ops, "operator"),
        "sites_they_attack": _site_rows(sites_atk),
        "sites_they_defend": _site_rows(sites_def),
        "fraggers": fr_rows[:top_fraggers],
        **_ban_lists(matches, bans, top_ops),
    }
