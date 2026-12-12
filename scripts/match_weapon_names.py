"""
Puts a NAME on every weapon fingerprint by matching the game's loadouts against the replays.

  python scripts/match_weapon_names.py RAW.json

Two independent sources, neither enough on its own:
  * integration/operator_loadouts.json -- every operator's guns, read from the game's own
    operator-select screen (names and weapon types, no magazine sizes);
  * RAW.json (scripts/scan_weapons.py) -- every (operator, loaded, reserve) fingerprint actually
    fired in the replays, with how many different players carried it.

The join works because a gun is the same gun on every operator that carries it. The P9 is on six
operators and the PMR90A2 on five, so a shared gun's fingerprint is whichever one ALL of its
operators have in common -- the data pins it down. Once shared guns claim their fingerprints, an
operator's remaining fingerprint belongs to its remaining gun by elimination. Weapon type is a
sanity filter, so an LMG can never be matched to a pistol-sized magazine.

Magazine sizes are deliberately not typed in anywhere: they come from the replays, so a season's
ammo change (Y11S4 cut one gun from 30 rounds to 20) can never make the result wrong.

Outputs the catalogue entries plus everything left unexplained, so nothing is silently guessed.
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MIN_CARRIERS = 3

# Loose bounds on raw `loaded` per weapon type. Only meant to stop absurd pairings; real values sit
# well inside. (A hand cannon is single-shot; LMG boxes and drums run 70-100+.)
TYPE_RANGE = {
    "hand cannon": (1, 3), "handgun": (5, 22), "revolver": (4, 9), "machine pistol": (12, 36),
    # pump and semi shotguns are all small tubes; only the ACS12 drum is large, and the game
    # classes that as a SLUG shotgun -- so the two get different ranges
    "shotgun": (2, 13), "slug shotgun": (2, 32), "sniper rifle": (3, 12),
    # every marksman rifle in the loadouts is a 10- or 20-rounder. The first version allowed 27, and
    # the SR-25 stole the AR33's 26/150 on Flores.
    "marksman rifle": (5, 22), "assault rifle": (20, 66), "submachine gun": (20, 66),
    "light machine gun": (40, 202),
}


def main() -> int:
    loadouts = json.loads((REPO / "integration" / "operator_loadouts.json").read_text(encoding="utf-8"))
    loadouts.pop("_source", None)
    raw = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))

    # observed[op] = {(loaded, reserve): carriers}
    observed: dict[str, dict] = collections.defaultdict(dict)
    shots: dict[tuple, int] = {}
    for r in raw:
        if r["distinct_players"] >= MIN_CARRIERS and r["operator"]:
            observed[r["operator"]][(r["loaded"], r["reserve"])] = r["distinct_players"]
            shots[(r["operator"], r["loaded"], r["reserve"])] = r["shots"]

    # weapon -> its operators, its type, and the slot it is in
    carriers_of: dict[str, list[str]] = collections.defaultdict(list)
    wtype: dict[str, str] = {}
    wslot: dict[str, str] = {}
    for op, lo in loadouts.items():
        for slot in ("primary", "secondary"):
            for name, typ in lo[slot]:
                carriers_of[name].append(op)
                wtype[name] = typ
                wslot.setdefault(name, slot)

    def fits(name, fp):
        lo, hi = TYPE_RANGE.get(wtype[name], (1, 999))
        return lo <= fp[0] <= hi

    # (weapon, fingerprint) -> how many of its operators observed it, and total carriers
    evidence = []
    for name, ops in carriers_of.items():
        tally = collections.defaultdict(lambda: [0, 0])
        for op in ops:
            for fp, c in observed.get(op, {}).items():
                if fits(name, fp):
                    tally[fp][0] += 1
                    tally[fp][1] += c
        for fp, (n_ops, car) in tally.items():
            evidence.append((n_ops / len(ops), n_ops, car, name, fp))
    # strongest first: seen on the largest SHARE of a gun's operators, then the most carriers
    evidence.sort(key=lambda e: (-e[1], -e[0], -e[2]))

    assigned: dict[str, tuple] = {}
    claimed: dict[str, dict] = collections.defaultdict(dict)       # op -> {fp: weapon}

    def try_assign(name, fp):
        if name in assigned:
            return False
        ops = [op for op in carriers_of[name] if fp in observed.get(op, {})]
        if not ops or any(fp in claimed[op] for op in ops):
            return False
        assigned[name] = fp
        for op in ops:
            claimed[op][fp] = name
        return True

    # pass 1: guns shared by several operators, which the data pins down
    for share, n_ops, car, name, fp in evidence:
        if n_ops >= 2:
            try_assign(name, fp)

    # pass 2..n: elimination -- an operator's last unassigned gun takes its strongest remaining
    # type-compatible fingerprint. Repeats until nothing changes.
    changed = True
    while changed:
        changed = False
        for op, lo in loadouts.items():
            guns = [n for s in ("primary", "secondary") for n, _t in lo[s] if n not in assigned]
            for name in guns:
                free = sorted(((c, fp) for fp, c in observed.get(op, {}).items()
                               if fp not in claimed[op] and fits(name, fp)), reverse=True)
                if not free:
                    continue
                rivals = [g for g in guns if g != name and any(fits(g, fp) for _c, fp in free)]
                # take it only when unambiguous: no other unassigned gun could also want it, or
                # this candidate clearly dominates the next one
                if not rivals or (len(free) == 1) or free[0][0] >= 3 * free[1][0]:
                    if try_assign(name, free[0][1]):
                        changed = True

    # report
    catalog = {}
    for name, fp in assigned.items():
        for op in carriers_of[name]:
            if fp in observed.get(op, {}):
                catalog[(op, fp[0], fp[1])] = (name, wslot[name])
    total = sum(shots.values()) or 1
    covered = sum(shots.get(k, 0) for k in catalog)
    print(f"guns in the game's loadouts: {len(carriers_of)}; named from the data: {len(assigned)}")
    print(f"catalogue entries: {len(catalog)}; they cover {covered / total:.1%} of solid-fingerprint shots")

    unexplained = sorted(((shots.get((op, fp[0], fp[1]), 0), op, fp, c)
                          for op, fps in observed.items() for fp, c in fps.items()
                          if fp not in claimed[op]), reverse=True)
    print(f"\nunexplained solid fingerprints: {len(unexplained)} (top 15 by shots)")
    for sh, op, fp, c in unexplained[:15]:
        print(f"   {op:12} loaded={fp[0]:<4} reserve={fp[1]:<4} carriers={c:<4} shots={sh}")
    unnamed = sorted(n for n in carriers_of if n not in assigned)
    print(f"\nguns not matched to any fingerprint ({len(unnamed)}): {', '.join(unnamed)}")

    out = Path(sys.argv[1]).with_name("weapon_name_matches.json")
    out.write_text(json.dumps({f"{op}|{l}|{r}": v for (op, l, r), v in sorted(catalog.items())},
                              indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"\n-> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
