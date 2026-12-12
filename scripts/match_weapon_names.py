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
    "shotgun": (2, 13), "slug shotgun": (2, 32),
    # Glaz's OTs-03 reads 16 (a 15-round magazine); the first cap of 12 left it unmatched
    "sniper rifle": (3, 17),
    # every marksman rifle in the loadouts is a 10- or 20-rounder. The first version allowed 27, and
    # the SR-25 stole the AR33's 26/150 on Flores.
    "marksman rifle": (5, 22), "assault rifle": (20, 66), "submachine gun": (20, 66),
    "light machine gun": (40, 202),
}

# Single guns that sit outside their class. Widen ONE gun, never its whole class: dropping the SMG
# floor to 12 for the P10 RONI let the 64-round MBZ-19 claim 16/90 on Jager and Warden, which
# pushed the P-10C out and left Thunderbird's real MBZ-19 (65/127) unexplained.
WEAPON_RANGE = {
    "P10 RONI": (12, 20),        # a 15-round SMG -- reads 16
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
        lo, hi = WEAPON_RANGE.get(name) or TYPE_RANGE.get(wtype[name], (1, 999))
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

    assigned: dict[str, set] = collections.defaultdict(set)        # weapon -> its fingerprints
    claimed: dict[str, dict] = collections.defaultdict(dict)       # op -> {fp: weapon}
    collisions: list[tuple] = []                                    # (op, fp, weapon kept, weapon also)

    def try_assign(name, fp, allow_variant=False):
        """Claim `fp` for `name` on every one of its operators where the fp is still free.

        Succeeds if it is free on AT LEAST ONE operator. The first version demanded it be free on
        all of them, so the P-10C failed everywhere: on Jager the P12 had already taken 16/90 (both
        read 16/90 there), which blocked the P-10C even on Warden, where 16/90 can only be the
        P-10C. Where the fp is already another gun's, that is recorded as a collision rather than
        overwritten.
        """
        if assigned[name] and not allow_variant:
            return False
        ops = [op for op in carriers_of[name] if fp in observed.get(op, {})]
        free = [op for op in ops if fp not in claimed[op]]
        if not free:
            return False
        assigned[name].add(fp)
        for op in ops:
            if op in free:
                claimed[op][fp] = name
            elif claimed[op][fp] != name:
                collisions.append((op, fp, claimed[op][fp], name))
        return True

    # pass 1: guns shared by several operators, which the data pins down
    for share, n_ops, car, name, fp in evidence:
        if n_ops >= 2:
            try_assign(name, fp)

    # pass 1b: SEASON VARIANTS. A gun whose ammo changed mid-archive has two fingerprints -- the
    # SMG-12 went from 32 rounds to 22 in Split Fire, so it reads 33/96 in older replays and 23/88
    # in newer ones. A one-fingerprint-per-gun rule left 33/96 loose, and the new MBZ-19 grabbed it
    # on Warden. An extra fingerprint is accepted only when it appears on EVERY operator that
    # carries the gun: 33/96 is on exactly Dokkaebi, Vigil and Warden -- the SMG-12's three.
    for share, n_ops, car, name, fp in evidence:
        if assigned[name] and fp not in assigned[name] and n_ops >= 2 \
                and n_ops == len(carriers_of[name]):
            try_assign(name, fp, allow_variant=True)

    # pass 2..n: elimination -- an operator's last unassigned gun takes its strongest remaining
    # type-compatible fingerprint. Repeats until nothing changes.
    changed = True
    while changed:
        changed = False
        for op, lo in loadouts.items():
            # `not assigned[n]`, not `n not in assigned`: assigned is a defaultdict, and merely
            # checking a gun creates an empty entry that would make it look already assigned
            guns = [n for s in ("primary", "secondary") for n, _t in lo[s] if not assigned[n]]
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

    # report -- a collision keeps BOTH names, joined, so the analysis never claims to know which
    catalog = {}
    for op, fps in claimed.items():
        for fp, name in fps.items():
            catalog[(op, fp[0], fp[1])] = (name, wslot[name])
    for op, fp, kept, also in collisions:
        key = (op, fp[0], fp[1])
        names = sorted({kept, also})
        catalog[key] = (" or ".join(names), wslot[kept])
    total = sum(shots.values()) or 1
    covered = sum(shots.get(k, 0) for k in catalog)
    named = [n for n, fps in assigned.items() if fps]
    print(f"guns in the game's loadouts: {len(carriers_of)}; named from the data: {len(named)}")
    variants = {n: sorted(f) for n, f in assigned.items() if len(f) > 1}
    if variants:
        print("season variants (one gun, two fingerprints): "
              + "; ".join(f"{n} {', '.join(f'{a}/{b}' for a, b in fps)}" for n, fps in variants.items()))
    if collisions:
        print("true collisions (two guns read identically on one operator; both names kept):")
        for op, fp, kept, also in sorted(set(collisions)):
            print(f"   {op:10} {fp[0]}/{fp[1]}: {kept} or {also}")
    print(f"catalogue entries: {len(catalog)}; they cover {covered / total:.1%} of solid-fingerprint shots")

    unexplained = sorted(((shots.get((op, fp[0], fp[1]), 0), op, fp, c)
                          for op, fps in observed.items() for fp, c in fps.items()
                          if fp not in claimed[op]), reverse=True)
    print(f"\nunexplained solid fingerprints: {len(unexplained)} (top 15 by shots)")
    for sh, op, fp, c in unexplained[:15]:
        print(f"   {op:12} loaded={fp[0]:<4} reserve={fp[1]:<4} carriers={c:<4} shots={sh}")
    unnamed = sorted(n for n in carriers_of if not assigned[n])
    print(f"\nguns not matched to any fingerprint ({len(unnamed)}): {', '.join(unnamed)}")

    out = Path(sys.argv[1]).with_name("weapon_name_matches.json")
    out.write_text(json.dumps({f"{op}|{l}|{r}": v for (op, l, r), v in sorted(catalog.items())},
                              indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"\n-> {out}")
    write_catalog(catalog)
    return 0


def write_catalog(catalog: dict) -> None:
    """Writes integration/weapon_catalog.py from the matched names.

    This replaced a SPEC of names typed from memory (scripts/build_weapon_catalog.py, removed).
    Checked against it before switching over: all 39 hand-typed names matched what the loadouts
    and the replays derived independently -- the only difference was "Mk" vs the game's "MK".
    """
    lines = [
        '"""',
        "Names for weapon fingerprints: (operator, loaded, reserve) -> (gun, slot).",
        "",
        "GENERATED by scripts/match_weapon_names.py -- do not edit by hand. Names come from the",
        "game's own operator-select screen (integration/operator_loadouts.json); fingerprints come",
        "from the replays. A gun is matched to the fingerprint its operators share, the rest by",
        "elimination, with weapon type as a sanity filter.",
        "",
        "A name containing \" or \" is a TRUE collision: two guns that read identically on that",
        "operator (Jager's P12 and P-10C both read 16/90). Both are kept rather than one guessed.",
        "",
        "Keyed on the raw `loaded`: the magazine plus the chambered round for most guns, the bare",
        "magazine for open-bolt LMGs and revolvers. A fingerprint not listed is still a distinct,",
        "identified gun -- lookup() gives it a stable descriptive label. Unknown is never dropped.",
        '"""',
        "from __future__ import annotations",
        "",
        "from typing import Optional",
        "",
        "CATALOG: dict[tuple[str, int, Optional[int]], tuple[str, str]] = {",
    ]
    for (op, loaded, res), (name, slot) in sorted(catalog.items()):
        lines.append(f"    ({op!r}, {loaded}, {res}): ({name!r}, {slot!r}),")
    lines += [
        "}",
        "",
        "",
        "def lookup(operator: Optional[str], loaded: Optional[int],",
        "           reserve: Optional[int]) -> tuple[str, Optional[str]]:",
        '    """(name, slot). Unknown fingerprints get a stable label that still tells two guns apart,',
        '    and a slot of None -- which means "not catalogued", never a guess."""',
        "    if operator and loaded is not None:",
        "        hit = CATALOG.get((operator, loaded, reserve))",
        "        if hit:",
        "            return hit",
        '    mag = (loaded - 1) if loaded else "?"',
        '    res = reserve if reserve is not None else "?"',
        '    return f"{operator or \'?\'} {mag}-round ({res} reserve)", None',
        "",
    ]
    target = REPO / "integration" / "weapon_catalog.py"
    target.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {target} ({len(catalog)} entries)")


if __name__ == "__main__":
    sys.exit(main())
