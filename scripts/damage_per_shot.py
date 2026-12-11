"""
Per-player DAMAGE PER SHOT, solved from round totals.

The replay's health writes name the victim, not whoever caused the damage, so a hit cannot be
attributed to a shooter directly (health updates also live in a later stream than the shots, so
they cannot even be correlated by byte offset). But attribution is not actually needed to get a
per-player rate.

Every round gives one equation:

    total damage in the round  =  SUM over the ten players of (their shots x their damage-per-shot)

Per-player shots come from the slot-item chain (scripts/scan_shots.py) and the round total from the
health stream (scripts/scan_damage.py). Hundreds of rounds with different shot mixes make the
system heavily over-determined, so a non-negative least-squares fit recovers each player's rate.
Our own six appear in hundreds of rounds and come out well constrained; opponents, who change every
scrim, are lumped into one "others" column rather than fitted individually.

  python scripts/damage_per_shot.py SHOTS.jsonl DAMAGE.jsonl [--min-rounds 40]

Read the output with the caveats that matter:
  * It is a RATE, not an attribution: it says how much damage tends to accompany this player's
    fire, which is what the coaching question asks, but a single round's number is meaningless.
  * Damage is capped by reality -- about 41 per hit -- so a rate near 41 would mean almost every
    shot lands. Real values sit far below that.
  * A player who always fires alongside the same teammate is partly confounded with them; the
    bootstrap spread is what shows that.
"""
from __future__ import annotations

import argparse
import collections
import json
import random
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))


def load(path: Path) -> dict[tuple[str, str], dict]:
    out = {}
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("match") and r.get("file"):
                out[(r["match"], r["file"])] = r
    return out


def nnls(A: np.ndarray, y: np.ndarray, iters: int = 4000) -> np.ndarray:
    """Non-negative least squares by projected gradient descent.

    Hand-rolled because scipy is not installed in this environment, and a damage rate cannot be
    negative -- an unconstrained fit happily returns -3 damage per shot for a player who mostly
    fired in low-damage rounds, which is not a readable answer.
    """
    At, n = A.T, A.shape[1]
    AtA, Aty = At @ A, At @ y
    step = 1.0 / (np.linalg.norm(AtA, 2) + 1e-9)
    x = np.full(n, max(y.sum() / max(A.sum(), 1), 0.01))
    for _ in range(iters):
        x = np.maximum(0.0, x - step * (AtA @ x - Aty))
    return x


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("shots", type=Path)
    ap.add_argument("damage", type=Path)
    ap.add_argument("--min-rounds", type=int, default=40,
                    help="fit a player individually only with at least this many rounds")
    ap.add_argument("--boots", type=int, default=200)
    args = ap.parse_args()

    shots, dmg = load(args.shots), load(args.damage)
    keys = [k for k in shots if k in dmg and (dmg[k].get("shots") or 0) > 0
            and dmg[k].get("damage") is not None]
    print(f"{len(shots)} shot rounds, {len(dmg)} damage rounds, {len(keys)} joined")

    rounds = []
    appearances = collections.Counter()
    for k in keys:
        players = ((shots[k].get("shots") or {}).get("players")) or {}
        per = {u: (p or {}).get("shots") or 0 for u, p in players.items()}
        per = {u: s for u, s in per.items() if s > 0}
        if not per:
            continue
        rounds.append((per, float(dmg[k]["damage"])))
        for u in per:
            appearances[u] += 1
    named = [u for u, n in appearances.items() if n >= args.min_rounds]
    named.sort(key=lambda u: -appearances[u])
    idx = {u: i for i, u in enumerate(named)}
    OTHER = len(named)
    print(f"{len(rounds)} usable rounds; fitting {len(named)} players individually "
          f"plus one pooled 'others' column\n")

    def fit(sample):
        A = np.zeros((len(sample), OTHER + 1))
        y = np.zeros(len(sample))
        for r, (per, d) in enumerate(sample):
            for u, s in per.items():
                A[r, idx.get(u, OTHER)] += s
            y[r] = d
        return nnls(A, y), A, y

    x, A, y = fit(rounds)
    pred = A @ x
    ss_res = float(((y - pred) ** 2).sum())
    ss_tot = float(((y - y.mean()) ** 2).sum())
    print(f"fit quality: R^2 = {1 - ss_res / ss_tot:.3f}   "
          f"mean round damage {y.mean():.0f}, mean predicted {pred.mean():.0f}")

    # bootstrap over rounds for a spread
    boots = np.zeros((args.boots, OTHER + 1))
    rng = random.Random(7)
    for b in range(args.boots):
        sample = [rounds[rng.randrange(len(rounds))] for _ in range(len(rounds))]
        boots[b] = fit(sample)[0]
    lo = np.percentile(boots, 10, axis=0)
    hi = np.percentile(boots, 90, axis=0)

    print(f"\n{'player':20} {'rounds':>7} {'shots':>8} {'dmg/shot':>9} {'80% range':>16}")
    rows = []
    for u in named:
        i = idx[u]
        tot = sum(per.get(u, 0) for per, _d in rounds)
        rows.append((x[i], u, appearances[u], tot, lo[i], hi[i]))
    for v, u, n, tot, l, h in sorted(rows):
        print(f"{u[:20]:20} {n:>7} {tot:>8} {v:>9.2f} {f'{l:.2f} - {h:.2f}':>16}")
    print(f"{'(all others pooled)':20} {'':>7} {'':>8} {x[OTHER]:>9.2f} "
          f"{f'{lo[OTHER]:.2f} - {hi[OTHER]:.2f}':>16}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
