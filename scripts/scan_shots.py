"""
Decodes shots/reloads out of every archived replay and writes one JSON line per round.

The decode itself is cheap (about a second a round) but there are hundreds of rounds and several
GB to read, so this runs ONCE and everything downstream -- per-player profiles, the database
backfill -- reads the .jsonl instead of touching the replays again.

  python scripts/scan_shots.py --out D:\\R6_Archive\\reports\\replay_re\\shots_archive.jsonl SOURCE [SOURCE ...]

SOURCE: a folder of .rec files (one match), or a folder containing such folders. Already-scanned
rounds are skipped on a re-run unless --force, so an interrupted scan can simply be restarted.

Runs below normal priority: this machine is also the one the games are played on.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

DISSECT = REPO / "integration" / "bin" / "r6-dissect.exe"
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
BELOW_NORMAL = 0x00004000


def be_polite() -> None:
    """Don't fight a game for the CPU."""
    if sys.platform == "win32":
        try:
            ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(),
                                                    BELOW_NORMAL)
        except Exception:                                            # noqa: BLE001
            pass


def match_folders(sources: list[Path]):
    """Yields folders that directly hold .rec files."""
    for src in sources:
        if not src.is_dir():
            continue
        if any(src.glob("*.rec")):
            yield src
        else:
            for child in sorted(p for p in src.iterdir() if p.is_dir()):
                yield from match_folders([child])


def dissect(rec: Path) -> dict | None:
    try:
        p = subprocess.run([str(DISSECT), str(rec), "--format", "json"],
                           capture_output=True, text=True, timeout=300, creationflags=NO_WINDOW)
        return json.loads(p.stdout)
    except (ValueError, subprocess.SubprocessError, OSError):
        return None


def round_record(rec: Path, raw: dict) -> dict:
    """One round's shot data plus the context needed to read it honestly: who recorded it, which
    side they were on, and each player's kills that round."""
    from integration.replay_utility import read_rec
    from integration import shot_owners

    data = read_rec(rec)
    players = raw.get("players") or []
    users = [p.get("username") for p in players if p.get("username")]
    teams = {p["username"]: p.get("teamIndex") for p in players
             if p.get("username") and p.get("teamIndex") is not None}
    rp = str(raw.get("recordingProfileID") or "")
    recorder = next((p.get("username") for p in players if rp and str(p.get("profileID")) == rp), None)

    roles = {}
    for i, t in enumerate(raw.get("teams") or []):
        roles[i] = t.get("role")

    shots = shot_owners.player_fire(data, users, recorder=recorder, teams=teams,
                                    sides=shot_owners.sides_from_raw(raw))
    kills = {}
    for s in raw.get("stats") or []:
        if s.get("username"):
            kills[s["username"]] = {"kills": int(s.get("kills") or 0),
                                    "deaths": int(s.get("deaths") or 0),
                                    "headshots": int(s.get("headshots") or 0)}
    operators = {p.get("username"): (p.get("operator") or {}).get("name")
                 for p in players if p.get("username")}

    return {
        "file": rec.name,
        "match": rec.parent.name,
        "timestamp": raw.get("timestamp"),
        "round_number": raw.get("roundNumber"),
        "map": (raw.get("map") or {}).get("name"),
        "site": raw.get("site"),
        "recorder": recorder,
        "teams": teams,
        "roles": {str(k): v for k, v in roles.items()},
        "recorder_role": roles.get(teams.get(recorder)) if recorder else None,
        "operators": operators,
        "kills": kills,
        "shots": shots,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--force", action="store_true", help="rescan rounds already in --out")
    ap.add_argument("--limit", type=int, default=0, help="stop after N rounds (for a trial run)")
    ap.add_argument("sources", nargs="+", type=Path)
    args = ap.parse_args()

    be_polite()
    args.out.parent.mkdir(parents=True, exist_ok=True)

    done: set[tuple[str, str]] = set()
    if args.out.exists() and not args.force:
        for line in args.out.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            done.add((r.get("match"), r.get("file")))
        print(f"{len(done)} rounds already scanned -- skipping those")

    folders = list(match_folders(args.sources))
    recs = [r for f in folders for r in sorted(f.glob("*.rec"))]
    todo = [r for r in recs if args.force or (r.parent.name, r.name) not in done]
    print(f"{len(folders)} matches, {len(recs)} rounds, {len(todo)} to scan")

    t0 = time.time()
    ok = failed = 0
    with args.out.open("a", encoding="utf-8") as fh:
        for i, rec in enumerate(todo, 1):
            if args.limit and i > args.limit:
                break
            raw = dissect(rec)
            if not raw:
                failed += 1
                print(f"  [{i}/{len(todo)}] {rec.name}: dissect failed")
                continue
            try:
                row = round_record(rec, raw)
            except Exception as e:                                    # noqa: BLE001
                failed += 1
                print(f"  [{i}/{len(todo)}] {rec.name}: {type(e).__name__}: {e}")
                continue
            fh.write(json.dumps(row) + "\n")
            fh.flush()
            ok += 1
            s = row["shots"]
            if i % 25 == 0 or i == 1:
                rate = (time.time() - t0) / i
                left = (len(todo) - i) * rate
                print(f"  [{i}/{len(todo)}] {row['match'][:28]} R{row['round_number']} "
                      f"{row['recorder_role']}: {s['total_shots']} shots, "
                      f"{s['players_resolved']} resolved  ({rate:.1f}s/round, ~{left/60:.0f} min left)")
    print(f"\nscanned {ok}, failed {failed}, {time.time()-t0:.0f}s -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
