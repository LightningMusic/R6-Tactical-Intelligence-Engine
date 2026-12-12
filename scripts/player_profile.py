"""
Everything the database knows about one player, across every stored match, as one JSON file --
the raw material for a full player report.

  python scripts/player_profile.py --db G:\\R6Analyzer\\data\\matches.db --player LightningMusic6 --out profile.json

Per match and round: side, operator, outcome, kills/deaths/assists, headshots, opening duels,
trades, clutches, plants; from the fire record (integration/fire_enrich.py): shots, damage, guns,
shot direction, reloads, caught reloading; from positions: how far away each of his kills and
deaths happened and when in the round. Teammates' figures over the SAME competition matches are
included for comparison. Read-only.
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import sqlite3
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

TEAM = {"lightningmusic6": "Elijah", "lammtozzz": "Zander", "teddy_dance": "James",
        "k3nyooo": "Hector", "benten_910": "Carter", "bli1z08": "Will",
        "demanajking": "Austin", "kleckner79": "Dillion"}


def kind_of(match_type, roster_players: int) -> str:
    mt = str(match_type or "")
    if mt == "Ranked":
        return "ranked"
    if mt == "QuickMatch":
        return "quick"
    if mt in ("CustomGameOnline",) or mt.startswith("MatchType("):
        return "custom" if roster_players >= 3 else "custom-pug"
    return "team (untyped)" if roster_players >= 3 else "pug (untyped)"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--player", default="LightningMusic6")
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    from integration.positions import decode_blob

    c = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    me = args.player.lower()
    names = {pid: n for pid, n in c.execute("SELECT player_id, name FROM players")}
    alias = {}
    for pid, a in c.execute("SELECT player_id, alias FROM player_aliases"):
        alias[str(a).lower()] = names.get(pid, a)
    ops = {oid: (n, side) for oid, n, side in c.execute("SELECT operator_id, name, side FROM operators")}

    metrics: dict[int, dict[str, str]] = collections.defaultdict(dict)
    for mid, name, text in c.execute("SELECT match_id, metric_name, metric_text FROM derived_metrics "
                                     "WHERE metric_name LIKE 'round_%' AND metric_text IS NOT NULL"):
        metrics[mid][name] = text

    def raw_name(pid):
        n = str(names.get(pid, "")).lower()
        # stat rows carry the display name for a linked player; map it back to the in-game name
        for raw, disp in TEAM.items():
            if n == disp.lower():
                return raw
        return n

    out = {"player": args.player, "matches": []}
    for mid, when, opp, mp, res, mt in c.execute(
            "SELECT match_id, datetime, opponent_name, map, result, match_type FROM matches ORDER BY datetime"):
        rounds = c.execute("SELECT round_id, round_number, side, site, outcome FROM rounds "
                           "WHERE match_id = ? ORDER BY round_number", (mid,)).fetchall()
        stats = collections.defaultdict(dict)
        for rid, rn, side, site, outcome in rounds:
            for pid, oid, k, d, a, pa, ps in c.execute(
                    "SELECT player_id, operator_id, kills, deaths, assists, plant_attempted, plant_successful "
                    "FROM player_round_stats WHERE round_id = ?", (rid,)):
                stats[rn][raw_name(pid)] = {"op": (ops.get(oid) or (None, None))[0], "k": k, "d": d, "a": a,
                                            "plant": bool(ps), "plant_try": bool(pa)}
        present = {u for rn in stats for u in stats[rn]}
        if me not in present:
            continue
        roster = sorted(TEAM[u] for u in present if u in TEAM and u != me)
        m = {"id": mid, "when": when, "map": mp, "opponent": opp, "result": res, "type": mt,
             "kind": kind_of(mt, len(roster) + 1), "teammates": roster, "rounds": []}
        for rid, rn, side, site, outcome in rounds:
            st = stats.get(rn, {})
            mine = st.get(me)
            if not mine:
                continue
            r = {"n": rn, "side": side, "site": site, "outcome": outcome, **mine}
            ev = json.loads(metrics[mid].get(f"round_{rn}_events") or "null") or {}
            kills = ev.get("kills") or []
            r["hs"] = sum(1 for k in kills if str(k.get("killer", "")).lower() == me and k.get("headshot"))
            r["feed_kills"] = sum(1 for k in kills if str(k.get("killer", "")).lower() == me)
            r["opening_kill"] = str(ev.get("first_blood_killer") or "").lower() == me
            r["opening_death"] = str(ev.get("first_blood_victim") or "").lower() == me
            pd = {str(k).lower(): v for k, v in (ev.get("player_derived") or {}).items()}.get(me) or {}
            r["trades"], r["traded"] = pd.get("trades", 0), pd.get("traded", 0)
            r["clutch"] = str(ev.get("clutch_player") or "").lower() == me
            r["clutch_kills"] = ev.get("clutch_kills", 0) if r["clutch"] else 0
            r["kill_times"] = [k.get("t") for k in kills if str(k.get("killer", "")).lower() == me]
            r["death_time"] = next((k.get("t") for k in kills if str(k.get("victim", "")).lower() == me), None)
            r["killed_by_op"] = None
            vk = next((k for k in kills if str(k.get("victim", "")).lower() == me), None)
            if vk:
                killer = str(vk.get("killer", "")).lower()
                r["killed_by_op"] = (st.get(killer) or {}).get("op")
            # fire record
            sh = decode_blob(metrics[mid].get(f"round_{rn}_shots") or "") or {}
            fp = {str(k).lower(): v for k, v in (sh.get("players") or {}).items()}.get(me)
            if fp:
                r["fire"] = {k: fp.get(k) for k in ("shots", "reloads", "damage", "damage_shots", "hits",
                                                     "shots_toward_enemy", "shots_away", "caught_reloading",
                                                     "died_at", "reload_after", "operator")}
                r["fire"]["guns"] = [{k: w.get(k) for k in ("name", "slot", "shots", "damage", "damage_shots",
                                                            "shots_toward_enemy", "shots_away", "magazine",
                                                            "reload_after")}
                                     for w in fp.get("weapons") or [] if w.get("shots")]
            # engagement distance, from positions
            pos = decode_blob(metrics[mid].get(f"round_{rn}_positions") or "") or {}
            pl = {str(k).lower(): v for k, v in (pos.get("players") or {}).items()}
            if pl.get(me):
                from integration.positions import at as pos_at
                dists = []
                for k in kills:
                    a_, b_ = str(k.get("killer", "")).lower(), str(k.get("victim", "")).lower()
                    if me not in (a_, b_) or a_ not in pl or b_ not in pl or k.get("t") is None:
                        continue
                    p1, p2 = pos_at(pl[a_]["pts"], k["t"] - 0.25), pos_at(pl[b_]["pts"], k["t"] - 0.25)
                    if p1 and p2:
                        dists.append({"as": "killer" if a_ == me else "victim",
                                      "m": round(math.dist(p1[1:4], p2[1:4]), 1)})
                r["engagements"] = dists
            m["rounds"].append(r)
        out["matches"].append(m)

    args.out.write_text(json.dumps(out, indent=1), encoding="utf-8")
    n = len(out["matches"])
    print(f"{n} matches, {sum(len(m['rounds']) for m in out['matches'])} rounds -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
