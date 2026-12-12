"""
Re-decodes every archived replay round into the full fire record -- shots, the gun behind each
weapon, damage dealt -- and writes it onto the stored match, replacing the round's shots metric.

scripts/backfill_shots.py filled matches.db from a saved scan, so stored rounds carry shots and
reloads only. Gun names and damage need the replay itself (integration/fire_enrich.py), so this
reads the .rec files again. The record is built by `fire_enrich.round_fire` -- the same function the
importer calls -- so a backfilled round and a freshly imported one are identical.

  python scripts/backfill_fire.py --db G:\\R6Analyzer\\data\\matches.db D:\\R6_Archive\\replays [...]

A replay is matched to a stored match by analysis/match_identity.py (roster + a coarse time window;
matches.datetime alone is unreliable). Only rounds that already exist in the database are written,
and round numbers are shifted +1 (dissect counts from zero, the importer from one). Re-running is
safe: each round's metric is replaced. Runs below normal priority -- this is also the gaming PC.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from scripts.scan_attribution import DISSECT, NO_WINDOW, be_polite, match_folders  # noqa: E402


def dissect(rec: Path) -> dict:
    p = subprocess.run([str(DISSECT), str(rec), "--format", "json"], capture_output=True,
                       text=True, encoding="utf-8", timeout=300, creationflags=NO_WINDOW)
    return json.loads(p.stdout)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True, type=Path)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("sources", nargs="+", type=Path)
    args = ap.parse_args()

    from analysis.match_builder import save_round_shots
    from analysis.match_identity import Index
    from integration.fire_enrich import round_fire
    from integration.replay_utility import read_rec

    be_polite()
    if not args.dry_run:
        backup = args.db.with_name(args.db.name + ".bak-fire")
        shutil.copy2(args.db, backup)
        print(f"backup: {backup}")
    path = str(args.db)
    db = SimpleNamespace(get_connection=lambda: sqlite3.connect(path))
    conn = sqlite3.connect(path)
    index = Index(conn)

    folders = list(match_folders(args.sources))
    print(f"{len(folders)} match folders")
    t0 = time.time()
    joined = unjoined = written = no_round = failed = rounds_seen = 0
    for fi, folder in enumerate(folders, 1):
        recs = sorted(folder.glob("*.rec"))
        raws: list[tuple[Path, dict]] = []
        for rec in recs:
            try:
                raws.append((rec, dissect(rec)))
            except Exception as e:                                     # noqa: BLE001
                failed += 1
                print(f"  {rec.name}: dissect failed: {type(e).__name__}: {e}")
        stamps = [r.get("timestamp") for _p, r in raws if r.get("timestamp")]
        if not stamps:
            continue
        start = datetime.fromisoformat(min(stamps).rstrip("Z"))
        users = {p.get("username") for _p, r in raws for p in (r.get("players") or [])
                 if p.get("username")}
        match_id = index.find(start, users)
        if match_id is None:
            unjoined += 1
            continue
        joined += 1
        here = 0
        for rec, raw in raws:
            rounds_seen += 1
            rn = raw.get("roundNumber")
            if not isinstance(rn, int):
                continue
            stored = max(1, rn + 1)
            if not conn.execute("SELECT 1 FROM rounds WHERE match_id = ? AND round_number = ?",
                                (match_id, stored)).fetchone():
                no_round += 1
                continue
            try:
                shots = round_fire(read_rec(rec), raw)
            except Exception as e:                                     # noqa: BLE001
                failed += 1
                print(f"  {rec.name}: decode failed: {type(e).__name__}: {e}")
                continue
            if not shots.get("total_shots"):
                continue
            if not args.dry_run:
                save_round_shots(db, match_id, stored, shots)
            written += 1
            here += 1
        rate = (time.time() - t0) / fi
        print(f"  [{fi}/{len(folders)}] match {match_id}: {here} rounds "
              f"(~{(len(folders) - fi) * rate / 60:.0f} min left)")
    conn.close()
    print(f"\nmatches joined {joined}, folders with no stored match {unjoined}, rounds seen "
          f"{rounds_seen}, written {written}, not in the database {no_round}, failed {failed}, "
          f"{time.time() - t0:.0f}s" + ("  (dry run -- nothing written)" if args.dry_run else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
