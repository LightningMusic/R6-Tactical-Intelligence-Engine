"""
Regenerates the server's AI debriefs (team debrief + per-player write-ups) for every match that
carries shot records, newest first -- run INSIDE the server container after
scripts/backfill_fire.py has filled the fire records, so the debriefs gain the FIRE DISCIPLINE
section (shots, damage per shot, guns, caught reloading).

  docker exec r6-server-1 python /data/<staged dir>/regen_server_debriefs.py [--limit N] [--before ID] [--no-players]

Uses CommsService._refresh_ai, the same call the server makes after folding in teammate comms,
so the output is exactly what a fresh upload would produce. Heavy: the model runs on CPU, minutes
per match. Newest first so it can be stopped at any point with the recent matches done. Never
deploy (r6ctl up) while this runs -- a redeploy restarts the container and kills it.
"""
from __future__ import annotations

import argparse
import os
import sys
import time

sys.path.insert(0, os.getcwd())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--no-players", action="store_true", help="team debrief only (about half the time)")
    ap.add_argument("--before", type=int, default=0, help="resume: only match ids below this one")
    args = ap.parse_args()

    from server.match_db import get_match_repo
    from server.services.comms_service import CommsService

    repo = get_match_repo()
    with repo.db.get_connection() as conn:
        rows = conn.execute(
            "SELECT DISTINCT match_id FROM derived_metrics WHERE metric_name LIKE 'round_%_shots' "
            "ORDER BY match_id DESC").fetchall()
    ids = [int(r[0]) for r in rows]
    if args.before:
        ids = [i for i in ids if i < args.before]
    if args.limit:
        ids = ids[:args.limit]
    print(f"{len(ids)} matches to regenerate (newest first)", flush=True)
    t0 = time.time()
    for i, mid in enumerate(ids, 1):
        t = time.time()
        try:
            CommsService._refresh_ai(mid, refresh_players=not args.no_players)
        except Exception as e:                                     # noqa: BLE001 - keep going
            print(f"  [{i}/{len(ids)}] match {mid}: FAILED {type(e).__name__}: {e}", flush=True)
            continue
        took = time.time() - t
        left = (time.time() - t0) / i * (len(ids) - i)
        print(f"  [{i}/{len(ids)}] match {mid}: {took:.0f}s (~{left / 60:.0f} min left)", flush=True)
    print(f"done in {(time.time() - t0) / 60:.0f} min", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
