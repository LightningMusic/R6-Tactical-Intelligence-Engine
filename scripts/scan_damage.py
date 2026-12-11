"""
Decodes each round's total damage (integration/health.py) and writes one JSON line per round.

Pairs with scripts/scan_shots.py: that file already holds per-player SHOTS, this one holds the
round's total DAMAGE. Together they allow a per-player damage-per-shot to be solved for without
attributing individual hits -- see scripts/damage_per_shot.py.

  python scripts/scan_damage.py --out D:\\R6_Archive\\reports\\replay_re\\damage.jsonl SOURCE [...]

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

    from integration import health as HL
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
                data = read_rec(rec)
                res = HL.damage_per_shot(data)
                kills = None
                p = subprocess.run([str(DISSECT), str(rec), "--format", "json"],
                                   capture_output=True, text=True, timeout=300,
                                   creationflags=NO_WINDOW)
                try:
                    raw = json.loads(p.stdout)
                    kills = sum(1 for m in (raw.get("matchFeedback") or [])
                                if ((m.get("type") or {}) or {}).get("name") == "Kill")
                except ValueError:
                    pass
                row = {"match": rec.parent.name, "file": rec.name, "kills": kills, **res}
                row.pop("points", None)
            except Exception as e:                                    # noqa: BLE001
                failed += 1
                print(f"  [{i}/{len(todo)}] {rec.name}: {type(e).__name__}: {e}")
                continue
            fh.write(json.dumps(row) + "\n")
            fh.flush()
            ok += 1
            if i % 25 == 0 or i == 1:
                rate = (time.time() - t0) / i
                print(f"  [{i}/{len(todo)}] {rec.name[:34]} dmg={row['damage']} "
                      f"shots={row['shots']} ({rate:.1f}s/round, ~{(len(todo)-i)*rate/60:.0f} min left)")
    print(f"\nscanned {ok}, failed {failed}, {time.time()-t0:.0f}s -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
