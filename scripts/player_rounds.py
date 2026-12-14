"""
One row per player per round, for all ten players of every decoded match: scoreboard, opening duels,
trades, KOST, shooting, movement, spacing, site distance, droning, reinforcements, gadgets.

  python scripts/player_rounds.py D:\\R6_Archive\\decoded_2026-12-12 --player LightningMusic6 --out rows.pkl

Input is scripts/decode_archive.py's pickles. Every field is None when the replay did not yield it
-- "not measured" is never 0 -- so every later average has to say what it was measured over.
"""
from __future__ import annotations

import argparse
import bisect
import collections
import math
import pickle
import statistics
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

PREP = 45.0
TRADE_SEC = 10.0
STEP_GAP = 0.6          # a gap between samples longer than this is standing still, not moving


def canon(op_role, op) -> str | None:
    from integration.weapons import operator_of
    return operator_of({"roleName": op_role, "operator": {"name": op}})


def map_key(name) -> str:
    """"ClubHouseY10", "Clubhouse" and "ClubHouse" are one map: drop the rework suffix, spaces and case."""
    import re
    return re.sub(r"(y\d+|[^a-z])", "", str(name or "unknown").lower())


def at(pts, ts, t):
    k = bisect.bisect_right(ts, t) - 1
    return pts[k] if k >= 0 else (pts[0] if pts else None)


def movement(pos, user, site_xyz, end):
    """Path, moving share, spacing and site distance in the action phase, while alive."""
    me = (pos.get("players") or {}).get(user)
    if not me or not me["pts"]:
        return {}
    died = (pos.get("died") or {}).get(user)
    stop = min(died or end, end)
    if stop - PREP < 10:
        return {}
    pts = me["pts"]
    act = [p for p in pts if PREP <= p[0] <= stop]
    path = moving = 0.0
    for a, b in zip(act, act[1:]):
        d = math.dist(a[1:4], b[1:4])
        if b[0] - a[0] <= STEP_GAP and d < 4:
            path += d
            if d > 0.05:
                moving += b[0] - a[0]
    out = {"alive_s": stop - PREP, "path_m": path, "moving_s": moving}
    mine_ts = [p[0] for p in pts]
    tracks = {u: (v["pts"], [p[0] for p in v["pts"]]) for u, v in pos["players"].items()
              if u != user and v.get("team") == me.get("team") and v["pts"]}
    near, sited = [], []
    t = PREP + 5
    while t <= stop:
        p = at(pts, mine_ts, t)
        ds = [math.dist(p[1:4], at(tp, tt, t)[1:4]) for u, (tp, tt) in tracks.items()
              if (pos.get("died") or {}).get(u, 1e9) > t]
        if ds:
            near.append(min(ds))
        if site_xyz:
            sited.append((t, math.hypot(p[1] - site_xyz[0], p[2] - site_xyz[1]), abs(p[3] - site_xyz[2])))
        t += 5
    if near:
        out["mate_m"] = statistics.median(near)
        out["alone_at_end"] = near[-1]
    if sited:
        out["site_m"] = statistics.median(s[1] for s in sited)
        out["on_site_share"] = sum(1 for s in sited if s[1] <= 10 and s[2] < 2.5) / len(sited)
        out["site_first_t"] = next((s[0] - PREP for s in sited if s[1] <= 12 and s[2] < 2.5), None)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("src", type=Path)
    ap.add_argument("--player", default="LightningMusic6")
    ap.add_argument("--db", required=True, help="matches.db, for its map id -> name table")
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    from analysis import places
    me = args.player

    packs = [pickle.loads(p.read_bytes()) for p in sorted(args.src.glob("*.pkl"))]
    packs = [p for p in packs if p["result"].rounds]
    # name a map by its game id: the parser only knows maps older than itself ("Map(436375283234)")
    import sqlite3
    by_id = dict(sqlite3.connect(f"file:{args.db}?mode=ro", uri=True).execute(
        "SELECT g.game_id, m.name FROM map_game_ids g JOIN maps m ON m.map_id = g.map_id"))
    for p in packs:
        gid = (p["header"].get("map") or {}).get("id")
        p["result"].map_name = by_id.get(gid) or p["result"].map_name
    # site positions come from where defenders set up, pooled over every match on a map
    by_map = collections.defaultdict(list)
    for p in packs:
        for r in p["result"].rounds:
            if r.positions:
                by_map[map_key(p["result"].map_name)].append({"positions": r.positions, "site": r.site})
    models = {}
    for mp, rs in by_map.items():
        try:
            models[mp] = places.site_model(rs, places.floors(rs))
        except Exception as e:                                         # noqa: BLE001
            print("no site model for", mp, type(e).__name__, e)

    rows = []
    for p in packs:
        res, head = p["result"], p["header"]
        for r in res.rounds:
            stats = {s["username"]: s for s in r.raw_player_stats if s.get("username")}
            if me not in stats:
                continue
            ev = r.round_events.to_dict() if r.round_events else {}
            kills = sorted(ev.get("kills") or [], key=lambda k: k.get("t") or 0)
            pos, shots = r.positions or {}, (r.shots or {}).get("players") or {}
            deaths = {k["victim"]: k for k in reversed(kills)}
            end = max([k.get("t") or 0 for k in kills] + list((pos.get("died") or {}).values())
                      + [v["pts"][-1][0] for v in (pos.get("players") or {}).values() if v["pts"]] + [0])
            m = (models.get(map_key(res.map_name)) or {}).get(r.site) or {}
            centre = (m["x"], m["y"], m["z"]) if {"x", "y", "z"} <= set(m) else None
            tracked = {u: (v["pts"], [q[0] for q in v["pts"]]) for u, v in (pos.get("players") or {}).items()}
            drones = pos.get("drones") if pos else None
            walls = (pos.get("walls") or {}).get("reinforcements") if pos else None
            for u, s in stats.items():
                mine = [k for k in kills if k.get("killer") == u]
                dk = deaths.get(u)
                traded = bool(dk and any(k.get("victim") == dk.get("killer")
                                         and 0 <= (k.get("t") or 0) - (dk.get("t") or 0) <= TRADE_SEC
                                         for k in kills))
                row = {"match": p["folder"], "ts": head.get("timestamp"), "type": (head.get("matchType") or {}).get("name"),
                       "playlist": head.get("playlistCategory"), "map": map_key(res.map_name), "n": r.round_number,
                       "site": r.site, "win": (r.outcome == "win") == (s["teamIndex"] == stats[me]["teamIndex"]),
                       "outcome": r.outcome, "user": u, "ally": s["teamIndex"] == stats[me]["teamIndex"],
                       "side": str(s.get("side") or "").lower()[:3], "op": canon(s.get("role_name"), s.get("operator")),
                       "k": s.get("kills") or 0, "d": s.get("deaths") or 0, "a": s.get("assists") or 0,
                       "hs": s.get("headshots") or 0, "spawn": (p["spawns"].get(r.round_number) or {}).get(u),
                       "feed_k": len(mine), "kill_t": [k.get("t") for k in mine],
                       "open_k": bool(kills and kills[0].get("killer") == u),
                       "open_d": bool(kills and kills[0].get("victim") == u),
                       "death_t": dk.get("t") if dk else None, "killer": dk.get("killer") if dk else None,
                       "killer_op": canon(stats[dk["killer"]].get("role_name"), stats[dk["killer"]].get("operator"))
                       if dk and dk.get("killer") in stats else None,
                       "killed_hs": dk.get("headshot") if dk else None, "traded": traded,
                       "victims_op": [canon(stats[k["victim"]].get("role_name"), stats[k["victim"]].get("operator"))
                                      for k in mine if k.get("victim") in stats],
                       "plant": ev.get("planter") == u, "defuse": ev.get("defuser") == u,
                       "clutch": ev.get("clutch_player") == u, "round_end": end or None,
                       "gad_start": s.get("gadget_start"), "gad_used": s.get("gadget_used"),
                       "fire": shots.get(u)}
                sec = (ev.get("player_derived") or {}).get(u) or {}
                row["sec_start"], row["sec_used"] = sec.get("secondary_start"), sec.get("secondary_used")
                row["kost"] = bool(row["k"] or not row["d"] or traded or row["plant"])
                for key, ks, role in (("kill_m", mine, "victim"), ("death_m", [dk] if dk else [], "killer")):
                    ds = []
                    for k in ks:
                        o = k.get(role)
                        if u in tracked and o in tracked and k.get("t") is not None:
                            a, b = at(*tracked[u], k["t"]), at(*tracked[o], k["t"])
                            if a and b:
                                ds.append(math.dist(a[1:4], b[1:4]))
                    row[key] = ds
                if tracked:
                    row.update(movement(pos, u, centre, end))
                if drones is not None and row["side"] == "att":
                    row["drones_named"] = all(d.get("who") for d in drones if d.get("prep"))
                    row["drones"] = [{"t": d["t"], "prep": d["prep"], "m": d["path_m"]}
                                     for d in drones if d.get("who") == u]
                if walls is not None and row["side"] == "def":
                    row["walls"] = sum(1 for w in walls if w.get("who") == u)
                    row["walls_t"] = [w["t"] for w in walls if w.get("who") == u]
                rows.append(row)
    args.out.write_bytes(pickle.dumps(rows, protocol=4))
    mine = [r for r in rows if r["user"] == me]
    print(len(packs), "matches;", len(mine), "rounds of", me, ";", len(rows), "rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
