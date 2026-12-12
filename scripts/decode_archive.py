"""
Decodes every archived replay with the CURRENT importer and pickles one file per match, so a report
or a probe can be re-run in seconds without touching a replay again.

  python scripts/decode_archive.py --out D:\\R6_Archive\\decoded_2026-12-12 --workers 4 D:\\R6_Archive\\replays

Why not read matches.db: it holds rounds imported by many versions of the decoders (kills taken from
the incomplete kill feed, drone owners from before they were decoded, operators from before the prep
swap). This is one decoder version over everything. Each pickle is {"folder", "header", "result"}:
`header` is the first round's dissect match fields, `result` the RecImporter result. Resumable.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import pickle
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from scripts.backfill_fire import NO_WINDOW, be_polite, match_folders  # noqa: E402

HEADER = ("gameVersion", "codeVersion", "timestamp", "matchType", "map", "gamemode", "gmSettings",
          "playlistCategory", "matchID", "recordingProfileID")


def decode(job: tuple[str, str]) -> str:
    folder, out = Path(job[0]), Path(job[1])
    target = out / f"{folder.name}.pkl"
    if target.exists():
        return f"skip {folder.name}"
    try:
        from app.config import R6_DISSECT_PATH
        from integration.rec_importer import RecImporter
        spawns, header = {}, {}
        for rec in sorted(folder.glob("*.rec")):
            p = subprocess.run([str(R6_DISSECT_PATH), str(rec), "--format", "json"], capture_output=True,
                               text=True, encoding="utf-8", timeout=300, creationflags=NO_WINDOW)
            try:
                raw = json.loads(p.stdout)
            except ValueError:
                continue
            header = header or {k: raw.get(k) for k in HEADER}
            # what the importer drops: where each player spawned, and the round's own team names
            spawns[int(raw.get("roundNumber") or 0) + 1] = {
                q.get("username"): q.get("spawn") for q in raw.get("players") or []}
        res = RecImporter(log_callback=lambda *_: None).import_match_folder(folder)
        tmp = target.with_suffix(".tmp")
        tmp.write_bytes(pickle.dumps({"folder": folder.name, "header": header, "spawns": spawns,
                                      "result": res}, protocol=4))
        tmp.replace(target)
        return f"ok {folder.name}: {len(res.rounds)} rounds"
    except Exception as e:                                             # noqa: BLE001 - report, carry on
        return f"FAIL {folder.name}: {type(e).__name__}: {e}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("sources", nargs="+", type=Path)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    seen, jobs = set(), []
    for f in match_folders(args.sources):
        if f.name not in seen:                       # the same match can sit in two source folders
            seen.add(f.name)
            jobs.append((str(f), str(args.out)))
    print(f"{len(jobs)} distinct matches", flush=True)
    t0 = time.time()
    with mp.Pool(args.workers, initializer=be_polite) as pool:
        for i, msg in enumerate(pool.imap_unordered(decode, jobs), 1):
            if i % 20 == 0 or msg.startswith("FAIL") or i == len(jobs):
                print(f"[{i}/{len(jobs)}] {time.time() - t0:.0f}s  {msg}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
