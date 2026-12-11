"""
Repairs two things in matches.db that are wrong rather than missing.

  python scripts/fix_match_metadata.py --db G:\\R6Analyzer\\data\\matches.db [SCAN.jsonl ...]

**Dates.** `matches.datetime` is not reliably the time the match was played. For a run of 2026-09
matches it is the IMPORT time (five share a datetime to within six seconds, because
match_builder._played_at fell back to _now() when the replay's stamp didn't parse), and three
2026-09-21 matches are exactly 5 h out from a since-fixed bug that converted the replay's
pseudo-UTC stamp to local a second time. Given a shot scan, each match is joined to its replay by
roster (analysis/match_identity.py) and its datetime rewritten from the replay's own first-round
timestamp. Only a match whose stored time differs by more than --tolerance is touched.

**Opponent names.** The same opponent is stored under several spellings ("UNI" and "uni", "Gators"
and "gators"), which splits one team into two rows everywhere opponents are grouped. Names that
differ only by case and surrounding space are folded onto the spelling that appears most often, so
the team's own capitalisation wins rather than an arbitrary one. "Imported" is left alone: it is the
placeholder build_matches_from_import_results writes, not a team.

Nothing is written without a backup, and --dry-run shows every change first.
"""
from __future__ import annotations

import argparse
import collections
import json
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

PLACEHOLDER = {"imported", "unknown", ""}


def scan_matches(paths: list[Path]) -> list[dict]:
    """[{"when": datetime, "users": set, "rounds": int, "label": str}] per scanned match."""
    by_match: dict[str, dict] = {}
    for p in paths:
        with p.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                m, t = row.get("match"), row.get("timestamp")
                if not m or not t:
                    continue
                e = by_match.setdefault(m, {"when": t, "users": set(), "files": set(), "label": m})
                if t < e["when"]:
                    e["when"] = t
                e["users"] |= {str(u) for u in (row.get("teams") or {})}
                e["files"].add(row.get("file"))
    out = []
    for e in by_match.values():
        out.append({"when": datetime.fromisoformat(str(e["when"]).rstrip("Z")),
                    "users": e["users"], "rounds": len(e["files"]), "label": e["label"]})
    return out


def fix_dates(conn, scans: list[Path], tolerance: int, dry: bool) -> int:
    from analysis.match_identity import Index
    index = Index(conn)
    rows = scan_matches(scans)
    print(f"\n=== dates: {len(rows)} scanned matches to join ===")

    # Index.find guarantees each REPLAY picks a unique stored match, but two different replays can
    # still each pick the SAME one -- two matches in a scrim block with the same ten players, where
    # the database holds only one of them. Writing both would leave whichever came last, i.e. a
    # coin flip between two different games' times. So claims are gathered first and only the
    # unambiguous ones applied.
    claims: dict[int, list[dict]] = collections.defaultdict(list)
    for e in sorted(rows, key=lambda r: r["when"]):
        mid = index.find(e["when"], e["users"])
        if mid is not None:
            claims[mid].append(e)

    fixed = contested = 0
    for mid, who in sorted(claims.items()):
        stored = index.times.get(mid)
        if stored is None:
            continue
        if len(who) > 1:
            contested += 1
            times = ", ".join(e["when"].isoformat() for e in who)
            print(f"  match {mid:>4}: SKIPPED -- {len(who)} replays claim it ({times})")
            continue
        e = who[0]
        off = (stored - e["when"]).total_seconds()
        if abs(off) <= tolerance:
            continue
        true = e["when"].isoformat()
        print(f"  match {mid:>4}: {stored.isoformat()}  ->  {true}   ({off:+.0f}s)")
        if not dry:
            conn.execute("UPDATE matches SET datetime = ? WHERE match_id = ?", (true, mid))
        fixed += 1
    print(f"  dates rewritten: {fixed}, left alone as contested: {contested}")
    return fixed


def fix_opponents(conn, dry: bool) -> int:
    """Fold spellings that differ only by case/space onto the most common one."""
    counts: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for (name,) in conn.execute("SELECT opponent_name FROM matches WHERE opponent_name IS NOT NULL"):
        key = str(name).strip().lower()
        if key in PLACEHOLDER:
            continue
        counts[key][str(name)] += 1
    print("\n=== opponent names ===")
    changed = 0
    for key, variants in sorted(counts.items()):
        if len(variants) < 2:
            continue
        # most frequent spelling wins; ties break towards the one with a capital letter, since the
        # team writes its own name capitalised and the lowercase copy is usually the typo
        best = max(variants.items(), key=lambda kv: (kv[1], kv[0][:1].isupper(), kv[0]))[0]
        others = {v: n for v, n in variants.items() if v != best}
        print(f"  {best!r} <- " + ", ".join(f"{v!r} x{n}" for v, n in others.items()))
        for v in others:
            if not dry:
                conn.execute("UPDATE matches SET opponent_name = ? WHERE opponent_name = ?", (best, v))
            changed += others[v]
    if not changed:
        print("  nothing to fold")
    else:
        print(f"  matches re-labelled: {changed}")
    return changed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True, type=Path)
    ap.add_argument("--tolerance", type=int, default=120,
                    help="seconds of disagreement to accept without rewriting a date")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-dates", action="store_true")
    ap.add_argument("--skip-opponents", action="store_true")
    ap.add_argument("scans", nargs="*", type=Path)
    args = ap.parse_args()

    if not args.dry_run:
        backup = args.db.with_name(args.db.name + ".bak-metadata")
        shutil.copy2(args.db, backup)
        print(f"backup: {backup}")

    conn = sqlite3.connect(args.db)
    if not args.skip_dates and args.scans:
        fix_dates(conn, args.scans, args.tolerance, args.dry_run)
    elif not args.skip_dates:
        print("\n(no scan files given, so dates are left alone)")
    if not args.skip_opponents:
        fix_opponents(conn, args.dry_run)

    if args.dry_run:
        conn.rollback()
        print("\ndry run -- nothing written")
    else:
        conn.commit()
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
