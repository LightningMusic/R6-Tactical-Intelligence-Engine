"""
Imports replay folders into matches.db through the SAME pipeline the app and the server use, so
nothing arrives in a second format.

Everything the project holds belongs in one database: the recovered 2025-10..2026-04 history
(D:\\R6_Archive\\replays) was decoded into a .jsonl for analysis but was never in the database at
all, which meant the dashboard, the trends and every per-player total silently covered only part of
his history.

  python scripts/import_replays.py --db G:\\R6Analyzer\\data\\matches.db SOURCE [SOURCE ...]

SOURCE: a match folder holding .rec files, a folder of such folders, or a .r6session package.

Deduplication uses analysis/match_identity.py (roster + a coarse time window), NOT the stored
datetime, because that column holds the import time for a run of 2026-09 matches -- trusting it
would re-import matches that are already there. Nothing is written for a replay whose match is
already stored.

Each match records its matchType (schema v6), so a ranked pug and a competition custom lobby stay
distinguishable: 63 of the recovered matches have only one roster player in them and must never
count towards team win-rate.
"""
from __future__ import annotations

import argparse
import shutil
import sqlite3
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

DISSECT = REPO / "integration" / "bin" / "r6-dissect.exe"


def match_folders(sources: list[Path], tmp: Path):
    """Yields folders that directly hold .rec files, unpacking .r6session packages on the way."""
    for src in sources:
        if src.is_file() and src.suffix == ".r6session":
            out = tmp / src.stem[:24]
            out.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(src) as zf:
                for n in zf.namelist():
                    if n.endswith(".rec"):
                        (out / Path(n).name).write_bytes(zf.read(n))
            if any(out.glob("*.rec")):
                yield out
        elif src.is_dir():
            if any(src.glob("*.rec")):
                yield src
            else:
                for child in sorted(p for p in src.iterdir()
                                    if p.is_dir() or p.suffix == ".r6session"):
                    yield from match_folders([child], tmp)


def users_of(result) -> set[str]:
    """Every username in the parsed rounds -- what the identity rule compares against."""
    out: set[str] = set()
    for rnd in result.rounds:
        for p in getattr(rnd, "raw_player_stats", None) or ():
            if p.get("username"):
                out.add(str(p["username"]))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True, type=Path)
    ap.add_argument("--schema", type=Path, default=REPO / "database" / "schema.sql")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("sources", nargs="+", type=Path)
    args = ap.parse_args()

    from analysis.match_builder import build_matches_from_import_results
    from analysis.match_identity import Index
    from analysis.match_type import label
    from database.migrations import run_migrations
    from database.repositories import Repository
    from integration.rec_importer import RecImporter
    from integration.sensitivity import stamp_matches

    if not args.dry_run:
        backup = args.db.with_name(args.db.name + ".bak-import")
        shutil.copy2(args.db, backup)
        print(f"backup: {backup}")

    repo = Repository(db_path=args.db, schema_path=args.schema)
    run_migrations(repo.db)

    quiet = []                                   # the importer is chatty; kept for failures only
    importer = RecImporter(dissect_path=DISSECT, log_callback=quiet.append)

    imported = skipped = failed = empty = 0
    kinds: dict[str, int] = {}
    with tempfile.TemporaryDirectory() as tmp:
        folders = list(match_folders(args.sources, Path(tmp)))
        print(f"{len(folders)} match folders")
        for i, folder in enumerate(sorted(folders), 1):
            if args.limit and i > args.limit:
                break
            quiet.clear()
            try:
                result = importer.import_match_folder(folder)
            except Exception as e:                                    # noqa: BLE001
                failed += 1
                print(f"  [{i}/{len(folders)}] {folder.name}: {type(e).__name__}: {e}")
                continue
            if not result.rounds:
                empty += 1
                print(f"  [{i}/{len(folders)}] {folder.name}: no rounds parsed")
                continue

            # Re-read per import: each one adds a match, and the next folder must see it.
            with sqlite3.connect(str(args.db)) as conn:
                index = Index(conn)
            when = datetime.fromisoformat(str(result.played_at).rstrip("Z")) if result.played_at else None
            existing = index.find(when, users_of(result)) if when else None
            if existing is not None:
                skipped += 1
                print(f"  [{i}/{len(folders)}] {folder.name}: already stored as match {existing}")
                continue

            kind = label(result.match_type)
            kinds[kind] = kinds.get(kind, 0) + 1
            if args.dry_run:
                imported += 1
                print(f"  [{i}/{len(folders)}] {folder.name}: WOULD import "
                      f"{len(result.rounds)} rounds, {result.map_name}, {kind}")
                continue
            try:
                build_matches_from_import_results(repo, [result], log=quiet.append)
                stamp_matches(repo.db, [result], quiet.append)
            except Exception as e:                                    # noqa: BLE001
                failed += 1
                print(f"  [{i}/{len(folders)}] {folder.name}: build failed: {type(e).__name__}: {e}")
                continue
            imported += 1
            print(f"  [{i}/{len(folders)}] {folder.name}: match {result.match_id}, "
                  f"{len(result.rounds)} rounds, {result.map_name}, {kind}")

    print(f"\nimported: {imported}, already stored: {skipped}, "
          f"no rounds: {empty}, failed: {failed}")
    print("match types: " + ", ".join(f"{k}={v}" for k, v in sorted(kinds.items())))
    if args.dry_run:
        print("dry run -- nothing written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
