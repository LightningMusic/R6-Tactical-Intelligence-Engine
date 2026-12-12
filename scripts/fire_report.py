"""
The team's fire numbers exactly as the app computes them -- the dashboard leaderboard's Shots/Kill
and Dmg/Shot (competition matches only) plus each player's per-gun split from the debrief's own
aggregation -- read straight from a matches.db.

  python scripts/fire_report.py --db G:\\R6Analyzer\\data\\matches.db

Use this rather than a one-off scan to quote a fire-discipline number: it reads the stored fire
records (scripts/backfill_fire.py / the importer), so what it prints is what the app shows.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True, type=Path)
    ap.add_argument("--all-matches", action="store_true", help="include pugs, not just competition")
    args = ap.parse_args()

    from analysis.dashboard_stats import build_dashboard, competition_matches
    from analysis.team_facts import fire_discipline, norm
    from database.repositories import Repository
    from analysis.dashboard_stats import load_events_by_match, load_shots_by_match, team_name_aliases

    repo = Repository(db_path=args.db)
    matches = repo.get_all_matches_full()
    roster = [(p.player_id, p.name) for p in repo.get_team_players()]
    team_ids = {pid for pid, _ in roster}
    ids = [m.match_id for m in matches]
    events = load_events_by_match(repo, ids)
    aliases = team_name_aliases(repo)
    shots = load_shots_by_match(repo, ids)
    vm = build_dashboard(matches, team_ids, roster, events, aliases, shots,
                         competitions_only=not args.all_matches)

    board = vm.get("leaderboard") or (vm.get("players") or {}).get("leaderboard") or []
    print(f"{'player':12} {'matches':>7} {'kills':>5} {'shots':>6} {'shots/kill':>10} {'dmg/shot':>8}")
    for p in sorted(board, key=lambda p: -(p.get("dps") or 0)):
        spk = p.get("spk")
        dps = p.get("dps")
        print(f"{p['name'][:12]:12} {p['matches']:7} {p['kills']:5} {p.get('shots') or 0:6} "
              f"{'-' if spk is None else f'{spk:.1f}':>10} {'-' if dps is None else f'{dps:.2f}':>8}")

    # per-gun, through the debrief's own aggregation
    kept = matches if args.all_matches else competition_matches(matches, team_ids)
    raw_to_name = {raw: canon for canon, raws in aliases.items() for raw in raws}
    ours = set(raw_to_name) | set(aliases)
    by_round: dict = {}
    for m in kept:
        for rnd, blob in (shots.get(m.match_id) or {}).items():
            by_round[(m.match_id, rnd)] = blob
    fd = fire_discipline(by_round, ours)
    print("\nper gun (>= 50 attributed shots):")
    for key, p in sorted(fd["players"].items()):
        name = raw_to_name.get(key, key)
        died = p.get("deaths_timed") or 0
        caught = p.get("caught_reloading") or 0
        guns = sorted(((g, v) for g, v in p["guns"].items() if v["damage_shots"] >= 50),
                      key=lambda x: -x[1]["shots"])
        line = ", ".join(f"{g} {v['damage'] / v['damage_shots']:.2f} ({v['shots']})" for g, v in guns[:8])
        aimed = p.get("toward", 0) + p.get("away", 0)
        direction = (f"{p['toward'] / aimed:.0%} toward an enemy, "
                     f"{p['damage_toward_rounds'] / p['toward']:.2f} dmg per such shot"
                     if aimed >= 50 and p.get("toward") else "direction not measured")
        print(f"  {name:10} caught reloading {caught}/{died} deaths | {direction} | {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
