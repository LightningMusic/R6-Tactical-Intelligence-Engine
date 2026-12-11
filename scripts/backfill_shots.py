"""
Writes the archive-wide shot scan into matches.db, so stored matches carry the fire-discipline
metric they were imported too early to have.

Every match imported before 2026-12-10 has NO shot data at all, which is why the dashboard's
Shots/Kill column and the debrief's FIRE DISCIPLINE section are blank for the whole history. The
decode itself already happened once, over every archived replay, into the .jsonl that
scripts/scan_shots.py writes -- this reads that file and does not touch a replay.

  python scripts/backfill_shots.py --db G:\\R6Analyzer\\data\\matches.db SCAN.jsonl

A replay is matched to a stored match by analysis/match_identity.py -- roster plus a coarse time
window, NOT matches.datetime alone, which holds the import time for a run of 2026-09 matches and
finds only 5 of the 22 we can actually fill. Round numbers are shifted +1, because dissect counts
rounds from zero and the importer stores them from one.

The round's side is attached here from the scan's own team/role fields: a stored round with no side
cannot be told from a defence round downstream, and the debrief would file attack fire under a
defence heading. Re-running is safe -- each round's metric is replaced, not appended.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))


def load_rounds(paths: list[Path]) -> dict[str, list[dict]]:
    """{match folder: [round rows]}, newest row winning per (match, file).

    scan_shots.py appends, so the same round can appear more than once across scans; the later
    line is the one written by the newer resolver.
    """
    rows: dict[tuple[str, str], dict] = {}
    for path in paths:
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("match") and r.get("file"):
                    rows[(r["match"], r["file"])] = r
    out: dict[str, list[dict]] = {}
    for (match, _), r in rows.items():
        out.setdefault(match, []).append(r)
    return out


def sides_of(row: dict) -> dict[str, str]:
    """{username: "Attack"|"Defence"} from a scan row's `teams` (user -> team index) and `roles`
    (team index -> role). Unknown sides are left out rather than guessed."""
    from integration.shot_owners import norm_role
    roles = {str(k): norm_role(v) for k, v in (row.get("roles") or {}).items()}
    out: dict[str, str] = {}
    for user, idx in (row.get("teams") or {}).items():
        side = roles.get(str(idx))
        if user and side:
            out[str(user)] = side
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True, type=Path)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("scans", nargs="+", type=Path)
    args = ap.parse_args()

    from analysis.match_builder import save_round_shots

    by_match = load_rounds(args.scans)
    print(f"{sum(len(v) for v in by_match.values())} scanned rounds across {len(by_match)} matches")

    if not args.dry_run:
        backup = args.db.with_name(args.db.name + ".bak-shots")
        shutil.copy2(args.db, backup)
        print(f"backup: {backup}")

    path = str(args.db)
    db = SimpleNamespace(get_connection=lambda: sqlite3.connect(path))
    conn = sqlite3.connect(path)

    from analysis.match_identity import Index
    index = Index(conn)

    matched = unmatched = written = skipped_empty = no_round = mismatched_rounds = 0
    unmatched_names: list[str] = []
    for match, rounds in sorted(by_match.items()):
        stamps = [r["timestamp"] for r in rounds if r.get("timestamp")]
        if not stamps:
            continue
        start = datetime.fromisoformat(min(stamps).rstrip("Z"))
        users = {u for r in rounds for u in (r.get("teams") or {})}
        match_id = index.find(start, users)
        if match_id is None:
            unmatched += 1
            unmatched_names.append(match)
            continue
        map_name = conn.execute("SELECT map FROM matches WHERE match_id = ?",
                                (match_id,)).fetchone()[0]
        matched += 1
        # Independent confirmation, reported rather than enforced: the roster rule stands on its
        # own, but a round-count disagreement is worth seeing in the log.
        agree = index.same_rounds(match_id, len(rounds))
        if not agree:
            mismatched_rounds += 1
        here = 0
        for r in rounds:
            rn = r.get("round_number")
            shots = r.get("shots") or {}
            if not isinstance(rn, int) or not shots.get("total_shots"):
                skipped_empty += 1
                continue
            stored = max(1, rn + 1)                     # dissect counts from 0, the importer from 1
            exists = conn.execute(
                "SELECT 1 FROM rounds WHERE match_id = ? AND round_number = ?",
                (match_id, stored)).fetchone()
            if not exists:
                # The scan has a round this match never stored. Writing it would put shots on a
                # round nothing else knows about, so it is left out and counted.
                no_round += 1
                continue
            sides = sides_of(r)
            if sides:
                shots = dict(shots, sides={u: s for u, s in sides.items()
                                           if u in (shots.get("players") or {})})
            if not args.dry_run:
                save_round_shots(db, match_id, stored, shots)
            written += 1
            here += 1
        flag = "" if agree else f"  [replay has {len(rounds)} rounds, database has {index.rounds.get(match_id)}]"
        print(f"  match {match_id:>4} ({map_name}, {start.date()}): {here} rounds{flag}")

    conn.close()
    if args.dry_run:
        print("dry run -- nothing written")
    print(f"\nmatches joined: {matched}, scans with no stored match: {unmatched}, "
          f"rounds written: {written}, rounds with no shots: {skipped_empty}, "
          f"rounds not in the database: {no_round}, "
          f"joined matches whose round count disagrees: {mismatched_rounds}")
    if unmatched_names:
        print("no stored match for: " + ", ".join(sorted(unmatched_names)[:8])
              + (" ..." if len(unmatched_names) > 8 else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
