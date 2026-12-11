"""
Reads the shots_archive.jsonl written by scan_shots.py and answers one question honestly:
how does one player's shooting compare with their team's?

Three passes, because they have very different sample sizes and it matters which one a claim
rests on:

  A  AIM, shared rounds        -- kills and headshots come from the match stats, so this covers
                                  every round in the scan. Compared only on rounds both players
                                  actually played, because one player's 760 rounds and another's
                                  262 are not the same games.
  B  FIRE DISCIPLINE, measured -- shots and reloads come from the replay's ammo stream, which only
                                  resolves a player on rounds they DEFENDED (and not even all of
                                  those). A player absent from a round was NOT MEASURED, which is
                                  not the same as not shooting.
  C  MAGAZINE USE, like-for-like

WHY C EXISTS. The obvious metric -- average shots fired before reloading -- is worthless across
different weapons, and comparing it directly produces a confident wrong answer. Measured here:
Elijah's raw figure was 7.0 shots per magazine against the team's 9.6-11.5, with 61% of his
magazines "topped off" after <=5 shots against their 21-36%, which reads as a glaring reload
problem. It was an artefact. His measured rounds are mostly Kaid and Lesion, whose TCSG12 and
Q-929 hold ELEVEN rounds; the team's were mostly 31-round rifles, and the <=5-shot threshold was
calibrated for rifles. Restricted to 26-31 round weapons he spends 12.9 shots a magazine, the
highest on the team. So magazine use is only ever reported per weapon class, and normalised as the
SHARE of the magazine spent.

  python scripts/fire_profile.py --jsonl <file> --me LightningMusic6
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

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
# 80, 41 or 35 fit no real magazine), so only a plausible band is used.
PLAUSIBLE = range(6, 32)
RIFLE = range(26, 32)          # rifle / SMG class -- the only like-for-like comparison available
SHORT = 5                      # "topped off" threshold, valid for rifle-class magazines ONLY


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
    # ---- B: fire discipline, only rounds where the ammo stream resolved the player ------------
    fire: dict[str, dict] = defaultdict(lambda: {"rounds": 0, "shots": 0, "kills": 0, "mags": [],
                                                 "short": 0, "elim": 0})
    # per-round index for the paired pass
    per_round: list[dict] = []

    # magazines kept per weapon class, because mixing classes is what produced the false result
    mags: dict[str, dict[str, list[int]]] = defaultdict(lambda: {"rifle": [], "small": []})
    share: dict[str, list[float]] = defaultdict(list)
    ops: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    attack_rounds: dict[str, int] = defaultdict(int)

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
            k = (kills.get(user) or {}).get("kills", 0)
            f = fire[key]
            f["rounds"] += 1
            f["shots"] += sh["shots"]
            f["kills"] += k
            f["elim"] += 1 if sh.get("by_elimination") else 0
            for w in sh.get("weapons") or []:
                ms = w.get("mag_size")
                if ms not in PLAUSIBLE:
                    continue
                for n in w.get("reload_after") or []:
                    if n <= 0:
                        continue
                    mags[key]["rifle" if ms in RIFLE else "small"].append(n)
                    share[key].append(min(1.0, n / ms))
        if any(u.lower() == me for u in kills) and r.get("recorder_role") == "Attack":
            attack_rounds[me] += 1
        per_round.append({"kills": {u.lower(): v for u, v in kills.items()}})

    print("=" * 78)
    print("A.  AIM -- compared only on rounds BOTH players played")
    print("=" * 78)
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
    print("=" * 78)
    print("B.  FIRE DISCIPLINE -- only rounds the ammo stream resolved (DEFENCE side)")
    print("=" * 78)
    print(f"{'player':<9}{'rounds':>7}{'shots':>7}{'kills':>7}{'sh/kill':>9}{'sh/round':>10}")
    for key, f in sorted(fire.items(), key=lambda kv: -kv[1]["rounds"]):
        spk = f["shots"] / f["kills"] if f["kills"] >= 3 else None
        mark = "  <-- you" if key == me else ""
        print(f"{TEAM[key]:<9}{f['rounds']:>7}{f['shots']:>7}{f['kills']:>7}{fmt(spk):>9}"
              f"{fmt(f['shots']/f['rounds']):>10}{mark}")
    n_elim = sum(f["elim"] for f in fire.values())
    if n_elim:
        print(f"\n  {n_elim} of those player-rounds are the recorder's own weapons, recovered by")
        print("  elimination rather than a decoded link -- weaker evidence (see shot_owners.py).")
    if attack_rounds.get(me):
        print(f"  NOT COVERED: {attack_rounds[me]} rounds where you attacked. Attacker weapons carry")
        print("  no owner link in the replay, so per-player attack fire does not exist yet.")

    print()
    print("=" * 78)
    print("C.  MAGAZINE USE -- per weapon class, never across them (see the module docstring)")
    print("=" * 78)
    print(f"{'player':<9}{'rifle mags':>11}{'shots/mag':>11}{'<=5 shots':>11}"
          f"{'small mags':>12}{'shots/mag':>11}{'share spent':>13}")
    for key in sorted(mags, key=lambda x: -len(mags[x]["rifle"])):
        rf, sm = mags[key]["rifle"], mags[key]["small"]
        shr = share[key]
        short = 100 * sum(1 for n in rf if n <= SHORT) / len(rf) if rf else None
        mark = "  <-- you" if key == me else ""
        print(f"{TEAM[key]:<9}{len(rf):>11}{fmt(sum(rf)/len(rf)) if rf else '--':>11}"
              f"{(f'{short:.0f}%' if short is not None else '--'):>11}"
              f"{len(sm):>12}{fmt(sum(sm)/len(sm)) if sm else '--':>11}"
              f"{(f'{100*sum(shr)/len(shr):.0f}%' if shr else '--'):>13}{mark}")
    print("\n  'share spent' mixes classes on purpose -- it is the one cross-class figure that is")
    print("  meaningful, because it is normalised by each weapon's own magazine size.")

    if ops.get(me):
        print(f"\n  {TEAM.get(me, args.me)}'s most-played operators (all rounds):")
        top = sorted(ops[me].items(), key=lambda kv: -kv[1])[:10]
        print("    " + ", ".join(f"{o} {c}" for o, c in top))
    return 0


if __name__ == "__main__":
    sys.exit(main())
