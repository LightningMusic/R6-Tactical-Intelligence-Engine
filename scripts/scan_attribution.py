"""
Attributes each round's damage to the players who dealt it (integration/damage.py) and writes one
JSON line per round.

This supersedes the regression in scripts/damage_per_shot.py, which existed only because damage
could not be attributed to a shooter. It can be: shots and health updates share the late stream, so
one clock times both, and crediting a health drop to whichever enemy fired most in the window just
before it reproduces the kill feed's named killer about 80-93% of the time.

  python scripts/scan_attribution.py --out D:\\R6_Archive\\reports\\replay_re\\attr.jsonl SOURCE [...]

Each line carries the round's per-player damage/shots/hits plus the self-check counts, so the
output can be filtered on attribution quality rather than trusted blindly.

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
    if sys.platform == "win32":
        try:
            ctypes.windll.kernel32.SetPriorityClass(
                ctypes.windll.kernel32.GetCurrentProcess(), BELOW_NORMAL)
        except Exception:                                            # noqa: BLE001
            pass


def match_folders(sources: list[Path]):
    for src in sources:
        if not src.is_dir():
            continue
        if any(src.glob("*.rec")):
            yield src
        else:
            for child in sorted(p for p in src.iterdir() if p.is_dir()):
                yield from match_folders([child])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("sources", nargs="+", type=Path)
    args = ap.parse_args()

    from integration import damage as DM
    from integration.replay_utility import read_rec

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

    recs = [r for f in match_folders(args.sources) for r in sorted(f.glob("*.rec"))]
    todo = [r for r in recs if args.force or (r.parent.name, r.name) not in done]
    print(f"{len(recs)} rounds, {len(todo)} to scan")

    t0 = time.time()
    ok = failed = 0
    with args.out.open("a", encoding="utf-8") as fh:
        for i, rec in enumerate(todo, 1):
            try:
                p = subprocess.run([str(DISSECT), str(rec), "--format", "json"],
                                   capture_output=True, text=True, timeout=300,
                                   creationflags=NO_WINDOW)
                raw = json.loads(p.stdout)
                res = DM.attribute(read_rec(rec), raw)
            except Exception as e:                                    # noqa: BLE001
                failed += 1
                print(f"  [{i}/{len(todo)}] {rec.name}: {type(e).__name__}: {e}")
                continue
            row = {"match": rec.parent.name, "file": rec.name,
                   "timestamp": raw.get("timestamp"), "round_number": raw.get("roundNumber"),
                   **res}
            fh.write(json.dumps(row) + "\n")
            fh.flush()
            ok += 1
            if i % 25 == 0 or i == 1:
                rate = (time.time() - t0) / i
                print(f"  [{i}/{len(todo)}] {rec.name[:32]} "
                      f"att={res['damage_attributed']}/{res['damage_total']} "
                      f"chk={res['correct']}/{res['checked']} "
                      f"({rate:.1f}s/round, ~{(len(todo)-i)*rate/60:.0f} min left)")
    print(f"\nscanned {ok}, failed {failed}, {time.time()-t0:.0f}s -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
