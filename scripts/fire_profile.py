"""
Reads the shots_archive.jsonl written by scan_shots.py and answers one question honestly:
how does one player's shooting compare with their team's?

Three passes, because they have very different sample sizes and it matters which one a claim
rests on:

  A  AIM, shared rounds        -- kills and headshots come from the match stats, so this covers
                                  every round in the scan. Compared only on rounds both players
                                  actually played, because one player's 760 rounds and another's
                                  262 are not the same games.
  B  FIRE DISCIPLINE, measured -- shots and reloads come from the replay's ammo stream. Since the
                                  slot-item chain landed (2026-12-10) this resolves BOTH sides, so
                                  attack and defence are reported separately: they are different
                                  jobs and averaging them hides exactly what you want to see. A
                                  player absent from a round was NOT MEASURED, which is still not
                                  the same as not shooting.
  C  MAGAZINE USE, like-for-like

WHY C EXISTS. The obvious metric -- average shots fired before reloading -- is worthless across
different weapons, and comparing it directly produces a confident wrong answer. Measured here:
Elijah's raw figure was 7.0 shots per magazine against the team's 9.6-11.5, with 61% of his
magazines "topped off" after <=5 shots against their 21-36%, which reads as a glaring reload
problem. It was an artefact. His measured rounds are mostly Kaid and Lesion, whose TCSG12 and
Q-929 hold ELEVEN rounds; the team's were mostly 31-round rifles, and the <=5-shot threshold was
calibrated for rifles. Restricted to 26-31 round weapons he spends 12.9 shots a magazine, the
highest on the team. So magazine use is only ever reported per weapon class, and normalised as the
SHARE of the magazine spent. The "topped off" column now uses integration.shots.short_mag_for,
which scales the threshold to each weapon's own magazine.

  python scripts/fire_profile.py --jsonl <file> --me LightningMusic6
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from integration.shots import short_mag_for          # noqa: E402

# The linked roster, from the client database's player_aliases.
TEAM = {
    "lightningmusic6": "Elijah",
    "lammtozzz": "Zander",
    "teddy_dance": "James",
    "bli1z08": "Will",
    "k3nyooo": "Hector",
    "benten_910": "Carter",
}

# mag_size comes from the replay's `loaded` field, which is unreliable at the extremes (values of
# 80, 70, 41 or 35 fit no real magazine), so only a plausible band is used. 32 IS plausible -- a
# 31-round magazine plus the chambered round -- and was wrongly excluded before 2026-12-10.
PLAUSIBLE = range(6, 33)
RIFLE = range(26, 33)          # rifle / SMG class -- the only like-for-like comparison available
ROLES = ("Attack", "Defence")


def norm_role(value) -> str | None:
    """dissect writes "Defense"; this module displays "Defence". Both spellings are accepted, since
    a mismatch here empties the whole table silently instead of raising."""
    v = str(value or "").strip().lower()
    if v.startswith("att"):
        return "Attack"
    if v.startswith("def"):
        return "Defence"
    return None


def load(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def fmt(x, nd=1, dash="--"):
    return dash if x is None else f"{x:.{nd}f}"


def role_of(row: dict, user: str) -> str | None:
    """Which side `user` played on. The row records only the RECORDER's role, so everyone else is
    read off team membership: same team as the recorder means the same role."""
    teams = row.get("teams") or {}
    recorder = row.get("recorder")
    rrole = norm_role(row.get("recorder_role"))
    if not recorder or rrole is None or user not in teams or recorder not in teams:
        return None
    if teams[user] == teams[recorder]:
        return rrole
    return "Defence" if rrole == "Attack" else "Attack"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jsonl", required=True, type=Path)
    ap.add_argument("--me", default="LightningMusic6")
    ap.add_argument("--min-shared", type=int, default=20,
                    help="shared rounds needed before a head-to-head line is shown")
    args = ap.parse_args()

    rows = load(args.jsonl)
    me = args.me.lower()
    print(f"{len(rows)} rounds scanned from {args.jsonl}\n")

    # ---- A: aim, every round in which the player appears -------------------------------------
    aim: dict[str, dict] = defaultdict(lambda: {"rounds": 0, "kills": 0, "deaths": 0, "hs": 0})
    # ---- B: fire discipline, per player PER SIDE ----------------------------------------------
    fire: dict[tuple[str, str], dict] = defaultdict(
        lambda: {"rounds": 0, "shots": 0, "kills": 0, "elim": 0})
    per_round: list[dict] = []

    # magazines kept per weapon class, because mixing classes is what produced the false result
    mags: dict[str, dict[str, list[int]]] = defaultdict(lambda: {"rifle": [], "small": []})
    short_hits: dict[str, list[int]] = defaultdict(list)   # 1/0 per rifle magazine, own threshold
    share: dict[str, list[float]] = defaultdict(list)
    ops: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))

    for r in rows:
        kills = r.get("kills") or {}
        players = (r.get("shots") or {}).get("players") or {}
        operators = r.get("operators") or {}
        for user, st in kills.items():
            key = user.lower()
            if key not in TEAM:
                continue
            a = aim[key]
            a["rounds"] += 1
            a["kills"] += st["kills"]
            a["hs"] += st["headshots"]
            if operators.get(user):
                ops[key][operators[user]] += 1
        for user, sh in players.items():
            key = user.lower()
            if key not in TEAM:
                continue
            role = role_of(r, user)
            if role is None:
                continue
            k = (kills.get(user) or {}).get("kills", 0)
            f = fire[(key, role)]
            f["rounds"] += 1
            f["shots"] += sh["shots"]
            f["kills"] += k
            f["elim"] += 1 if sh.get("by_elimination") else 0
            for w in sh.get("weapons") or []:
                ms = w.get("mag_size")
                if ms not in PLAUSIBLE:
                    continue
                limit = short_mag_for(ms)
                for n in w.get("reload_after") or []:
                    if n <= 0:
                        continue
                    if ms in RIFLE:
                        mags[key]["rifle"].append(n)
                        short_hits[key].append(1 if n <= limit else 0)
                    else:
                        mags[key]["small"].append(n)
                    share[key].append(min(1.0, n / ms))
        per_round.append({"kills": {u.lower(): v for u, v in kills.items()}})

    print("=" * 84)
    print("A.  AIM -- compared only on rounds BOTH players played")
    print("=" * 84)
    a_me = aim.get(me)
    if not a_me:
        print(f"  {args.me} never appears in the scan.")
        return 0
    print(f"  {TEAM.get(me, args.me)}: {a_me['rounds']} rounds, {a_me['kills']} kills, "
          f"{100*a_me['hs']/a_me['kills'] if a_me['kills'] else 0:.0f}% headshots overall")
    print(f"\n{'vs':<9}{'shared':>8}{'your k/rd':>11}{'their k/rd':>12}"
          f"{'your HS%':>10}{'their HS%':>11}")
    for key in sorted(TEAM):
        if key == me:
            continue
        n = mk = tk = mh = th = 0
        for pr in per_round:
            kl = pr["kills"]
            if me in kl and key in kl:
                n += 1
                mk += kl[me]["kills"]; mh += kl[me]["headshots"]
                tk += kl[key]["kills"]; th += kl[key]["headshots"]
        if n < args.min_shared:
            print(f"{TEAM[key]:<9}{n:>8}   (too few shared rounds)")
            continue
        print(f"{TEAM[key]:<9}{n:>8}{mk/n:>11.2f}{tk/n:>12.2f}"
              f"{100*mh/mk if mk else 0:>9.0f}%{100*th/tk if tk else 0:>10.0f}%")
    print("\n  Deaths are not populated in the replay round stats, so there is no K/D here.")

    print()
    print("=" * 84)
    print("B.  FIRE DISCIPLINE -- per side. Both sides resolve now; averaging them hides the point")
    print("=" * 84)
    print(f"{'player':<9}{'side':>9}{'rounds':>8}{'shots':>8}{'kills':>7}"
          f"{'sh/kill':>9}{'sh/round':>10}")
    keys = sorted({k for k, _ in fire}, key=lambda k: -sum(
        fire[(k, rl)]["rounds"] for rl in ROLES if (k, rl) in fire))
    for key in keys:
        for role in ROLES:
            f = fire.get((key, role))
            if not f or not f["rounds"]:
                continue
            spk = f["shots"] / f["kills"] if f["kills"] >= 3 else None
            mark = "  <-- you" if key == me else ""
            print(f"{TEAM[key]:<9}{role:>9}{f['rounds']:>8}{f['shots']:>8}{f['kills']:>7}"
                  f"{fmt(spk):>9}{fmt(f['shots']/f['rounds']):>10}{mark}")
    n_elim = sum(f["elim"] for f in fire.values())
    if n_elim:
        print(f"\n  {n_elim} of those player-rounds are the recorder's own weapons, recovered by")
        print("  elimination rather than a decoded link -- weaker evidence (see shot_owners.py).")
    else:
        print("\n  No round relies on the by-elimination fallback: every player resolved directly.")

    print()
    print("=" * 84)
    print("C.  MAGAZINE USE -- per weapon class, never across them (see the module docstring)")
    print("=" * 84)
    print(f"{'player':<9}{'rifle mags':>11}{'shots/mag':>11}{'topped off':>12}"
          f"{'small mags':>12}{'shots/mag':>11}{'share spent':>13}")
    for key in sorted(mags, key=lambda x: -len(mags[x]["rifle"])):
        rf, sm = mags[key]["rifle"], mags[key]["small"]
        shr, sht = share[key], short_hits[key]
        short = 100 * sum(sht) / len(sht) if sht else None
        mark = "  <-- you" if key == me else ""
        print(f"{TEAM[key]:<9}{len(rf):>11}{fmt(sum(rf)/len(rf)) if rf else '--':>11}"
              f"{(f'{short:.0f}%' if short is not None else '--'):>12}"
              f"{len(sm):>12}{fmt(sum(sm)/len(sm)) if sm else '--':>11}"
              f"{(f'{100*sum(shr)/len(shr):.0f}%' if shr else '--'):>13}{mark}")
    print("\n  'topped off' uses each weapon's OWN threshold (shots.short_mag_for), not a flat 5.")
    print("  'share spent' mixes classes on purpose -- it is the one cross-class figure that is")
    print("  meaningful, because it is normalised by each weapon's own magazine size.")

    if ops.get(me):
        print(f"\n  {TEAM.get(me, args.me)}'s most-played operators (all rounds):")
        top = sorted(ops[me].items(), key=lambda kv: -kv[1])[:10]
        print("    " + ", ".join(f"{o} {c}" for o, c in top))
    return 0


if __name__ == "__main__":
    sys.exit(main())
