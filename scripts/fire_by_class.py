"""
Shots per kill BANDED BY WEAPON CLASS, over shared rounds on the same side.

Why this exists: comparing raw shots-per-kill between players compares the guns, not the players.
Elijah mostly carries a DMR (~11 or ~21 rounds) or an 11-round slug shotgun; a teammate spraying a
31-round rifle has a completely different shot economy. Two corrections are therefore applied at
once, and neither is optional:

  1. **Shared rounds only, same side.** The archive is mostly Elijah's own replays (745 rounds
     against James's 259), so an unrestricted comparison put his pug fire against their scrim fire.
  2. **Within a weapon-class band.** A round is attributed to the class of the weapon that fired
     the most shots in it, since kills are recorded per player per round, not per weapon.

  python scripts/fire_by_class.py SCAN.jsonl [--player LightningMusic6]

Bands are magazine capacities as the replay reports them (`loaded`, which is magazine + 1 for the
chambered round -- see integration/shot_owners.py). Only capacities in MAG_TRUST are believed;
`loaded` reads 80/70/41/35 on things that are not magazines.
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

# Capacity bands, named for what Elijah actually carries (2026-12-11). The boundaries are the
# classes he described, not quantiles: an 11-round DMR and a 31-round rifle are different jobs.
#
# The LMG band exists because `integration.shots.MAG_TRUST` stops at 32, so a 100-round box
# magazine was thrown away as implausible and every LMG round vanished from this table. Left to
# himself he would run an LMG on every operator that has one, so those are the rounds worth
# measuring. MAG_TRUST is NOT widened -- it guards the reload threshold, where a 100-round
# magazine really is meaningless.
#
# The band is 90..120 and NOT "33 and up", which was the first attempt and was wrong. `loaded`
# misreads as 80/70/41/35 on some weapons (that is why MAG_TRUST was narrowed in the first place),
# and a wide band swallowed them: on 2026-12-11 three Frost rounds reading 35 were labelled "LMG"
# and would have been reported as his best weapon class at 11.7 shots/kill -- on a gun Frost does
# not have. 100-round boxes (6P41, M249) are above every known misread, so they can be trusted.
# The 80/81-round LMGs (DP27, ALDA 5.56) sit exactly on the 80 misread and CANNOT be separated by
# capacity alone, so they stay unclassified rather than be mislabelled. Naming the weapon model
# would fix that; see the plan's attacker weapon-naming item.
BANDS = ((1, 12, "<=11  DMR / slug shotgun"),
         (12, 22, "12-21 DMR / SMG"),
         (22, 26, "22-25 SMG"),
         (26, 33, "26-32 assault rifle"),
         (90, 121, "90+   LMG (100-round box)"))

LMG_MIN, LMG_MAX = 90, 120
JUNK_MAGS = frozenset({35, 41, 70, 80})      # measured `loaded` misreads, not capacities


def plausible_mag(mag: object) -> int | None:
    """A believable magazine capacity, or None.

    Accepts the 100-round LMG boxes MAG_TRUST rejects, but never a known misread.
    """
    from integration.shots import MAG_TRUST
    try:
        n = int(mag or 0)
    except (TypeError, ValueError):
        return None
    if n in JUNK_MAGS:
        return None
    if n in MAG_TRUST or LMG_MIN <= n <= LMG_MAX:
        return n
    return None


def band_of(mag: object) -> str | None:
    n = plausible_mag(mag)
    if n is None:
        return None
    for lo, hi, name in BANDS:
        if lo <= n < hi:
            return name
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("scan", type=Path)
    ap.add_argument("--player", default="LightningMusic6")
    ap.add_argument("--min-rounds", type=int, default=8)
    ap.add_argument("--min-kills", type=int, default=5)
    args = ap.parse_args()

    from integration.shot_owners import norm_role

    # (player, round key) -> {"shots", "kills", "band", "side", "operator"}
    seen: dict[tuple[str, str], dict] = {}
    for line in args.scan.open(encoding="utf-8"):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        key = f"{row.get('match')}/{row.get('file')}"
        shots = (row.get("shots") or {}).get("players") or {}
        sides = (row.get("shots") or {}).get("sides") or {}
        roles = {str(k): norm_role(v) for k, v in (row.get("roles") or {}).items()}
        teams = row.get("teams") or {}
        kills = row.get("kills") or {}
        ops = row.get("operators") or {}
        for user, p in shots.items():
            weapons = sorted((p.get("weapons") or []), key=lambda w: -(w.get("shots") or 0))
            band = band_of(weapons[0].get("mag_size")) if weapons else None
            side = sides.get(user) or roles.get(str(teams.get(user)))
            if not band or not side:
                continue
            seen[(user, key)] = {"shots": p.get("shots") or 0,
                                 "kills": int((kills.get(user) or {}).get("kills") or 0),
                                 "hs": int((kills.get(user) or {}).get("headshots") or 0),
                                 "band": band, "side": side, "operator": ops.get(user)}

    me = args.player
    my_rounds = {k[1] for k in seen if k[0] == me}
    print(f"{len(seen)} player-rounds with a usable weapon class; "
          f"{len(my_rounds)} of them are {me}'s\n")

    # ── 1. his own profile per class ──────────────────────────────────────────────
    own: dict[tuple[str, str], list] = collections.defaultdict(lambda: [0, 0, 0, 0])
    for (user, key), r in seen.items():
        if user != me:
            continue
        acc = own[(r["band"], r["side"])]
        acc[0] += r["shots"]; acc[1] += r["kills"]; acc[2] += 1; acc[3] += r["hs"]
    print(f"=== {me}: his own shot economy per weapon class ===")
    print(f"{'class':28} {'side':8} {'rounds':>6} {'shots':>7} {'kills':>6} {'per kill':>9} {'HS%':>6}")
    for (band, side), (s, k, n, hs) in sorted(own.items()):
        if n < args.min_rounds:
            continue
        pk = f"{s/k:.1f}" if k >= args.min_kills else "-"
        hsp = f"{100*hs/k:.0f}%" if k >= args.min_kills else "-"
        print(f"{band:28} {side:8} {n:>6} {s:>7} {k:>6} {pk:>9} {hsp:>6}")

    # ── 2. like-for-like against each teammate: same rounds, same side, same class ──
    print(f"\n=== vs each teammate, restricted to SHARED rounds, SAME side, SAME class ===")
    print("(a round counts only when both players were in it, on the same side, each using a gun\n"
          " from the same capacity band -- so the comparison is of the players, not the guns)")
    others = {u for u, _ in seen} - {me}
    for other in sorted(others):
        their_rounds = {k[1] for k in seen if k[0] == other}
        shared = my_rounds & their_rounds
        rows: dict[str, list] = collections.defaultdict(lambda: [0, 0, 0, 0, 0, 0])
        for key in shared:
            a, b = seen.get((me, key)), seen.get((other, key))
            if not a or not b or a["side"] != b["side"] or a["band"] != b["band"]:
                continue
            acc = rows[a["band"]]
            acc[0] += a["shots"]; acc[1] += a["kills"]
            acc[2] += b["shots"]; acc[3] += b["kills"]
            acc[4] += 1
        total_rounds = sum(v[4] for v in rows.values())
        if total_rounds < args.min_rounds:
            continue
        print(f"\n  {other}  ({total_rounds} comparable rounds)")
        for band, (ms, mk, ts, tk, n, _) in sorted(rows.items()):
            if n < 4:
                continue
            mine = f"{ms/mk:.1f}" if mk >= 3 else "-"
            thrs = f"{ts/tk:.1f}" if tk >= 3 else "-"
            print(f"    {band:28} {n:>3} rds   {me[:16]:16} {mine:>7} /kill   "
                  f"{other[:16]:16} {thrs:>7} /kill")

    # ── 3. per operator, with the class he carries on it ──────────────────────────
    print(f"\n=== {me}: per operator (class = the gun he actually fired most) ===")
    ops: dict[tuple[str, str], list] = collections.defaultdict(lambda: [0, 0, 0, 0])
    for (user, key), r in seen.items():
        if user != me or not r["operator"]:
            continue
        acc = ops[(r["operator"], r["band"])]
        acc[0] += r["shots"]; acc[1] += r["kills"]; acc[2] += 1; acc[3] += r["hs"]
    for (op, band), (s, k, n, hs) in sorted(ops.items(), key=lambda t: -(t[1][0] / max(t[1][1], 1))):
        if n < args.min_rounds or k < args.min_kills:
            continue
        print(f"    {op:14} {band:28} {n:>4} rds {s:>6} shots {s/k:>7.1f} /kill  {100*hs/k:>4.0f}% HS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
