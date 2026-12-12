"""
Enumerates every weapon fingerprint across the archived rounds -- the ground truth the weapon
catalogue (integration/weapon_catalog.py) is built from.

  python scripts/scan_weapons.py --out D:\\R6_Archive\\reports\\replay_re\\weapons.json SOURCE [...]

A fingerprint is (operator, slot, loaded, reserve), read from each weapon's init record
(integration/weapons.py). The output counts how often each one occurs and how many shots were
fired with it, so a catalogue entry can be checked against how much evidence stands behind it.

Runs below normal priority: this machine is also the one the games are played on.
"""
from __future__ import annotations

import argparse
import collections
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


def be_polite() -> None:
    if sys.platform == "win32":
        try:
            ctypes.windll.kernel32.SetPriorityClass(
                ctypes.windll.kernel32.GetCurrentProcess(), 0x00004000)
        except Exception:                                            # noqa: BLE001
            pass


def match_folders(sources):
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
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("sources", nargs="+", type=Path)
    args = ap.parse_args()

    from integration import shots as S
    from integration import weapons as W
    from integration.replay_utility import read_rec

    be_polite()
    recs = [r for f in match_folders(args.sources) for r in sorted(f.glob("*.rec"))]
    if args.limit:
        recs = recs[:args.limit]
    print(f"{len(recs)} rounds")
    seen: dict[tuple, dict] = {}
    unresolved = resolved = 0
    t0 = time.time()
    for i, rec in enumerate(recs, 1):
        try:
            # encoding="utf-8" is required: dissect writes UTF-8, and text mode on Windows would
            # otherwise decode it as cp1252 -- "TUBARÃO" arrives as "TUBARÃƒO", "NØKK" as "NÃ˜KK".
            p = subprocess.run([str(DISSECT), str(rec), "--format", "json"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=300, creationflags=NO_WINDOW)
            raw = json.loads(p.stdout)
            data = read_rec(rec)
            weapons = W.round_weapons(data, raw)
            fire = S.weapon_fire(data)
        except Exception as e:                                        # noqa: BLE001
            print(f"  [{i}] {rec.name}: {type(e).__name__}: {e}")
            continue
        fp_all = W.init_fingerprints(data)
        unresolved += sum(1 for e in fp_all if e not in weapons)
        for eid, w in weapons.items():
            resolved += 1
            key = (w["operator"], w["loaded"], w["reserve"])
            row = seen.setdefault(key, {"operator": w["operator"],
                                        "loaded": w["loaded"], "reserve": w["reserve"],
                                        "magazine": w["magazine"], "rounds": 0, "shots": 0,
                                        "players": collections.Counter()})
            row["rounds"] += 1
            row["shots"] += (fire.get(eid) or {}).get("shots", 0)
            row["players"][w["user"]] += 1
        if i % 50 == 0 or i == 1:
            rate = (time.time() - t0) / i
            print(f"  [{i}/{len(recs)}] {len(seen)} fingerprints so far "
                  f"({rate:.1f}s/round, ~{(len(recs)-i)*rate/60:.0f} min left)")
    rows = sorted(seen.values(), key=lambda r: (str(r["operator"]), -r["rounds"]))
    for r in rows:
        r["distinct_players"] = len(r.pop("players"))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    print(f"\n{len(rows)} distinct fingerprints; {resolved} weapons resolved to a player+slot, "
          f"{unresolved} init records left without an owner -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
