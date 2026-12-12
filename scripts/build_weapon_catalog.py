"""
Builds integration/weapon_catalog.py's name table from OBSERVED fingerprints, and a review sheet
for everything not yet named.

  python scripts/build_weapon_catalog.py RAW.json

RAW.json is scripts/scan_weapons.py's output. Every name below is checked against it: an entry is
emitted only if that exact (operator, displayed magazine, reserve) was actually seen, carried by at
least MIN_CARRIERS different players. A name typed wrong, or for a gun nobody used, is reported and
dropped -- never written into the catalogue on trust.

The displayed magazine is `loaded - 1`. That is the printed capacity for most guns, but NOT for
open-bolt LMGs or revolvers, which never chamber an extra round: Fuze's 100-round 6P41 shows as 99
and the 6-round LFP586 as 5. Names are matched on what the data shows, and the catalogue is keyed on
the raw `loaded`, so this never needs correcting by hand.

Names are for the operators measured most; the rest stay as descriptive labels until confirmed --
loadouts change between seasons, and the user knows the current game better than any table.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

MIN_CARRIERS = 3

# operator -> [(displayed magazine, reserve, name, slot)]. Only guns there is good reason to be sure
# of; anything uncertain is left out on purpose and lands on the review sheet instead.
SPEC: dict[str, list[tuple[int, int, str, str]]] = {
    "Kaid":     [(10, 110, "TCSG12", "primary"), (31, 155, "AUG A3", "primary"),
                 (7, 63, ".44 Mag Semi-Auto", "secondary"), (5, 55, "LFP586", "secondary")],
    "Goyo":     [(25, 150, "Vector .45 ACP", "primary"), (10, 110, "TCSG12", "primary"),
                 (12, 84, "P229", "secondary")],
    "Twitch":   [(25, 150, "F2", "primary"), (20, 140, "417", "primary"),
                 (16, 96, "P9", "secondary"), (5, 55, "LFP586", "secondary")],
    "Lesion":   [(30, 150, "T-5 SMG", "primary"), (10, 90, "Q-929", "secondary")],
    "Fuze":     [(30, 150, "AK-12", "primary"), (99, 201, "6P41", "primary"),
                 (18, 90, "GSH-18", "secondary"), (8, 72, "PMM", "secondary")],
    "Thermite": [(30, 150, "556XI", "primary"), (20, 100, "5.7 USG", "secondary"),
                 (7, 70, "M45 MEUSOC", "secondary")],
    "Osa":      [(30, 150, "556XI", "primary"), (50, 150, "PDW9", "primary"),
                 (8, 72, "PMM", "secondary")],
    "Ela":      [(40, 160, "Scorpion EVO 3 A1", "primary"), (15, 90, "RG15", "secondary")],
    "Thorn":    [(22, 154, "UZK50GI", "primary"), (26, 104, "C75 Auto", "secondary"),
                 (8, 64, "1911 TACOPS", "secondary")],
    "Frost":    [(34, 136, "9mm C1", "primary")],
    "Flores":   [(25, 150, "AR33", "primary"), (18, 90, "GSH-18", "secondary")],
    "Bandit":   [(30, 150, "MP7", "primary")],
    "Mozzie":   [(25, 150, "Commando 9", "primary")],
    "Lion":     [(50, 150, "V308", "primary")],
    # open-bolt drum LMG: 70 rounds, no chambered round, so `loaded` reads 70 and it SHOWS as 69
    "Tachanka": [(69, 211, "DP27", "primary")],
    "Thatcher": [(30, 150, "L85A2", "primary"), (25, 150, "AR33", "primary"),
                 (15, 81, "P226 Mk 25", "secondary")],
    "Brava":    [(30, 150, "PARA-308", "primary")],
    # Deliberately NOT named, pending the user (2026-12-11):
    #   Thatcher 20/120 -- 16 carriers, 1,998 shots; the same 20/120 also appears on Flores and
    #     Brava, so it looks like a DMR from a newer loadout pool.
    #   Flores 80/160  -- 3,519 shots but only 5 carriers, and no Flores LMG is known.
}


def main() -> int:
    raw = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    seen = {(r["operator"], r["magazine"], r["reserve"]): r for r in raw}

    catalog, rejected = {}, []
    for op, guns in SPEC.items():
        for mag, res, name, slot in guns:
            r = seen.get((op, mag, res))
            if not r or r["distinct_players"] < MIN_CARRIERS:
                rejected.append((op, mag, res, name,
                                 "not observed" if not r else f"only {r['distinct_players']} carrier(s)"))
                continue
            catalog[(op, r["loaded"], res)] = (name, slot)

    named = {(op, r["loaded"], r["reserve"]) for (op, _m, _r2), r in seen.items()
             if (op, r["loaded"], r["reserve"]) in catalog}
    solid = [r for r in raw if r["distinct_players"] >= MIN_CARRIERS]
    total = sum(r["shots"] for r in raw) or 1
    named_shots = sum(r["shots"] for r in solid if (r["operator"], r["loaded"], r["reserve"]) in catalog)
    print(f"named {len(catalog)} guns; they account for {named_shots / total:.0%} of all shots")
    print(f"solid fingerprints (>= {MIN_CARRIERS} carriers): {len(solid)}, "
          f"covering {sum(r['shots'] for r in solid) / total:.0%} of shots")
    for op, mag, res, name, why in rejected:
        print(f"  NOT emitted: {op} {name} ({mag}/{res}) -- {why}")

    # the catalogue module
    lines = [
        '"""',
        "Names for weapon fingerprints: (operator, loaded, reserve) -> (gun, slot).",
        "",
        "GENERATED by scripts/build_weapon_catalog.py from the observed fingerprints -- edit the SPEC",
        "there, not this file. Every entry was checked against the data: the exact fingerprint exists",
        f"and was carried by at least {MIN_CARRIERS} different players.",
        "",
        "Keyed on the raw `loaded`, which is the magazine plus the chambered round for most guns but",
        "the bare magazine for open-bolt LMGs and revolvers (they never chamber an extra round).",
        "",
        "A fingerprint not in the table is still a distinct, identified gun: lookup() gives it a stable",
        "descriptive label. Unknown is never dropped.",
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
    out = Path(__file__).resolve().parent.parent / "integration" / "weapon_catalog.py"
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {out}")

    # the review sheet: every solid fingerprint not yet named, biggest first
    sheet = Path(sys.argv[1]).with_name("weapons_to_name.md")
    rows = sorted((r for r in solid if (r["operator"], r["loaded"], r["reserve"]) not in catalog),
                  key=lambda r: -r["shots"])
    md = ["# Weapons still to name",
          "",
          "Every fingerprint below is a real, distinct gun (carried by at least "
          f"{MIN_CARRIERS} different players). It is already identified and analysed -- this list is",
          "only about putting the right NAME on it. Fill in the name, then add it to SPEC in",
          "`scripts/build_weapon_catalog.py` and rerun.",
          "",
          "`shown` is loaded - 1. For open-bolt LMGs and revolvers that is one LESS than the printed",
          "magazine (they never chamber an extra round).",
          "",
          "| operator | shown | reserve | carriers | shots | name |",
          "|---|---|---|---|---|---|"]
    for r in rows:
        md.append(f"| {r['operator']} | {r['magazine']} | {r['reserve']} | {r['distinct_players']} "
                  f"| {r['shots']} |  |")
    sheet.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"review sheet: {sheet}  ({len(rows)} guns to name)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
