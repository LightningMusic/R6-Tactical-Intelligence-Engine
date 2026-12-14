"""
The adjusted half of the player report: the same player against OTHER PEOPLE in the same situation.

  python scripts/player_report_deep.py rows.pkl --player LightningMusic6 > deep.txt

Raw tables mislead in three ways this corrects for: a support operator gets fewer kills than an entry
(so compare with everyone else on that operator), a slug hits harder than an SMG round (so compare
hit rate with everyone else on that gun), and a player who droned at 0:40 was by definition alive at
0:40 (so compare only with rounds where he also was). Intervals are 95% bootstraps over matches.
"""
from __future__ import annotations

import argparse
import collections
import pickle
import random
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from player_report_stats import CURRENT, NAMES, era  # noqa: E402

C = collections.Counter
DD = collections.defaultdict


def boot(groups, fn, n=600):
    """groups: {match: payload}; fn(list of payloads) -> value."""
    ks, rnd, out = list(groups), random.Random(11), []
    for _ in range(n):
        v = fn([groups[k] for k in rnd.choices(ks, k=len(ks))])
        if v is not None:
            out.append(v)
    out.sort()
    return f"[{out[int(.025 * len(out))]:.2f}, {out[int(.975 * len(out))]:.2f}]" if out else "-"


def ratio(a, b):
    return a / b if b else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("rows", type=Path)
    ap.add_argument("--player", default="LightningMusic6")
    a = ap.parse_args()
    rows = pickle.loads(a.rows.read_bytes())
    rd = DD(list)
    for r in rows:
        r["era"] = era(r["ts"]); rd[(r["match"], r["n"])].append(r)
    me = [r for r in rows if r["user"] == a.player]
    oth = [r for r in rows if r["user"] != a.player]
    eras = sorted({r["era"] for r in me})
    H = lambda s: print("\n=== " + s)
    by_match = lambda rs: {m: [r for r in rs if r["match"] == m] for m in {r["match"] for r in rs}}
    flat = lambda ps: [r for p in ps for r in p]

    H("GAP TO HIS OWN TEAMMATES in the same rounds (him minus the average of the other four)")
    for q, f in (("kills/round", lambda r: r["k"]), ("deaths/round", lambda r: r["d"]), ("KOST", lambda r: r["kost"])):
        for e in [*eras, None]:
            g = DD(lambda: [0, 0, 0, 0])
            for r in rows:
                if r["ally"] and e in (None, r["era"]):
                    i = 0 if r["user"] == a.player else 2
                    g[r["match"]][i] += f(r); g[r["match"]][i + 1] += 1
            fn = lambda ps: sum(p[0] for p in ps) / sum(p[1] for p in ps) - sum(p[2] for p in ps) / sum(p[3] for p in ps)
            print(f"  {q:12} {e or 'ALL':16} {fn(list(g.values())):+.2f} {boot(g, fn)}")

    H("AGAINST EVERYONE ELSE ON THE SAME OPERATOR AND SIDE (1.00 = same as them)")
    base = DD(lambda: [0, 0, 0, 0, 0.0, 0])
    for r in oth:
        b = base[(r["side"], r["op"])]
        b[0] += 1; b[1] += r["k"]; b[2] += r["d"]; b[3] += r["kost"]
        if (r.get("fire") or {}).get("damage_shots"): b[4] += r["fire"]["damage"]; b[5] += 1
    ok = {k for k, b in base.items() if b[0] >= 25}
    for i, q in ((1, "k"), (2, "d"), (3, "kost")):
        for e in [*eras, None]:
            x = [r for r in me if (r["side"], r["op"]) in ok and e in (None, r["era"])]
            fn = lambda ps: ratio(sum(r[q] for r in flat(ps)), sum(base[(r["side"], r["op"])][i] / base[(r["side"], r["op"])][0] for r in flat(ps)))
            g = by_match(x)
            print(f"  {q:5} {e or 'ALL':16} rounds {len(x):4}  actual/expected {fn(list(g.values())):.2f} {boot(g, fn)}   expected per round {sum(base[(r['side'], r['op'])][i] / base[(r['side'], r['op'])][0] for r in x) / len(x):.2f}")
    print("  per operator: him vs others   kpr | dpr | kost | rounds")
    for (s, o), n in C((r["side"], r["op"]) for r in me).most_common(22):
        b = base[(s, o)]; x = [r for r in me if (r["side"], r["op"]) == (s, o)]
        if b[0] >= 15 and n >= 11:
            print(f"    {s} {str(o):11} {sum(r['k'] for r in x) / n:.2f} v {b[1] / b[0]:.2f} | {sum(r['d'] for r in x) / n:.2f} v {b[2] / b[0]:.2f} | {sum(r['kost'] for r in x) / n:.0%} v {b[3] / b[0]:.0%} | {n} v {b[0]}")

    H("AIM: hits and damage against everyone else WITH THE SAME GUN (1.00 = same)")
    gun = DD(lambda: [0, 0, 0])
    for r in oth:
        for w in (r.get("fire") or {}).get("weapons") or []:
            if w.get("name") and w.get("damage_shots"):
                g = gun[w["name"]]; g[0] += w["damage_shots"]; g[1] += w.get("hits") or 0; g[2] += w["damage"]
    good = {k for k, g in gun.items() if g[0] >= 400}
    def shots_of(rs):
        return [(w["name"], w["damage_shots"], w.get("hits") or 0, w["damage"], w.get("shots_toward_enemy"), w.get("shots_away"))
                for r in rs for w in (r.get("fire") or {}).get("weapons") or [] if w.get("name") in good and w.get("damage_shots")]
    def index(i, j):
        return lambda ps: ratio(sum(s[i] for p in ps for s in p), sum(s[1] * gun[s[0]][j] / gun[s[0]][0] for p in ps for s in p))
    for u in [a.player, *sorted(CURRENT)]:
        for e in ([*eras, None] if u == a.player else [None]):
            g = {m: shots_of(x) for m, x in by_match([r for r in rows if r["user"] == u and e in (None, r["era"])]).items()}
            v = list(g.values()); n = sum(s[1] for p in v for s in p)
            if n > 300:
                print(f"  {NAMES[u]:8} {e or 'ALL':16} shots {n:6}  hits {index(2, 1)(v):.2f} {boot(g, index(2, 1))}  damage {index(3, 2)(v):.2f} {boot(g, index(3, 2))}")
    auto = {"T-95 LSW", "T-5 SMG", "6P41", "Vector .45 ACP", "9mm C1", "AK-12", "UZK50GI", "Commando 9", "MP7", "DP27", "556XI", "AR33", "PARA-308", "P90", "L85A2", "M249", "Bearing 9", "SMG-11", "SPEAR .308", "G8A1", "V308"}
    lmg = {"T-95 LSW", "6P41", "DP27", "M249", "G8A1"}
    single = {"TCSG12", "417", "PMR90A2", "MK17 CQB", "ARX200", "SR-25", "CSRX 300", "AR-15.50"}
    for lab, grp in (("single-shot (DMR/slug)", single), ("LMG", lmg), ("other full-auto", auto - lmg)):
        g = {m: [s for s in shots_of(x) if s[0] in grp] for m, x in by_match(me).items()}; g = {k: v for k, v in g.items() if v}
        v = list(g.values()); n = sum(s[1] for p in v for s in p)
        print(f"  by class {lab:24} shots {n:6} hits {index(2, 1)(v):.2f} {boot(g, index(2, 1))}  damage {index(3, 2)(v):.2f} {boot(g, index(3, 2))}  raw hit rate {sum(s[2] for p in v for s in p) / n:.1%}")

    H("DUELS BY DISTANCE: kills / (kills + deaths)")
    for lab, grp in (("him", me), ("allies", [r for r in oth if r["ally"]])):
        print("  " + lab, {n: (round(k / (k + d), 2), k + d) for n, lo, hi in (("<5m", 0, 5), ("5-10", 5, 10), ("10-15", 10, 15), ("15-25", 15, 25), ("25+", 25, 999))
              for k, d in [(sum(lo <= x < hi for r in grp for x in r["kill_m"]), sum(lo <= x < hi for r in grp for x in r["death_m"]))] if k + d})

    H("WHEN IN THE ROUND: kills and deaths per 100 rounds, by seconds into the action phase")
    for s in ("att", "def"):
        for lab, grp in (("him", [r for r in me if r["side"] == s]), ("allies", [r for r in oth if r["ally"] and r["side"] == s])):
            f = lambda ts: [round(100 * sum(lo <= t - 45 < hi for t in ts) / len(grp), 1) for lo, hi in ((0, 30), (30, 60), (60, 90), (90, 120), (120, 150), (150, 400))]
            print(f"  {s} {lab:7} kills {f([t for r in grp for t in r['kill_t'] if t is not None])} deaths {f([r['death_t'] for r in grp if r['death_t'] is not None])}")

    H("MAN COUNT when he kills / dies (from the kill feed), and last-alive rounds")
    st8 = {"him": C(), "allies": C()}; last = {"him": [0, 0], "allies": [0, 0]}; vs = DD(lambda: [0, 0]); tr = {"him": [0, 0], "allies": [0, 0]}
    for rs in rd.values():
        ev = sorted((r["death_t"], r["user"], r["ally"], r["killer"]) for r in rs if r["death_t"] is not None)
        al = {True: {r["user"] for r in rs if r["ally"]}, False: {r["user"] for r in rs if not r["ally"]}}
        win = next((r["win"] for r in rs if r["ally"]), False); done = set()
        for i, (t, u, ally, killer) in enumerate(ev):
            d = len(al[True]) - len(al[False])
            lab = "even" if d == 0 else "up" if d > 0 else "down"
            if not ally and killer in al[True] | {x[1] for x in ev if x[2]}:
                st8["him" if killer == a.player else "allies"]["kill " + lab] += 1
            if ally:
                st8["him" if u == a.player else "allies"]["death " + lab] += 1
                for m in al[True] - {u}:            # could a living teammate trade it, and did they
                    w = "him" if m == a.player else "allies"
                    tr[w][1] += 1
                    tr[w][0] += any(v == killer and k == m and 0 <= t2 - t <= 10 for t2, v, _, k in ev[i + 1:])
            al[ally].discard(u)
            if len(al[True]) == 1 and al[False] and not done:
                done.add(1); m = next(iter(al[True])); w = "him" if m == a.player else "allies"
                last[w][0] += win; last[w][1] += 1
                if w == "him": vs[len(al[False])][0] += win; vs[len(al[False])][1] += 1
    for w, c in st8.items():
        for q in ("kill", "death"):
            n = sum(v for k, v in c.items() if k.startswith(q)); print(f"  {w:7} {q}s", n, {k: f"{v / n:.0%}" for k, v in sorted(c.items()) if k.startswith(q)})
    print("  trades made per teammate death while alive:", {k: (f"{v[0] / v[1]:.1%}", v[1]) for k, v in tr.items()})
    print("  last alive: rounds won / faced", {k: (v[0], v[1], f"{v[0] / v[1]:.0%}") for k, v in last.items()}, "| him by enemies left", {k: tuple(v) for k, v in sorted(vs.items())})

    H("DRONING, only among attack rounds where he was still alive at that second")
    aa = [r for r in me if r["side"] == "att" and r.get("drones") is not None and r.get("drones_named")]
    ally_a = [r for r in oth if r["ally"] and r["side"] == "att" and r.get("drones") is not None and r.get("drones_named")]
    for lab, grp in (("him", aa), ("allies", ally_a)):
        for T in (40, 60):
            live = [r for r in grp if r["death_t"] is None or r["death_t"] - 45 > T]
            for nm, x in (("droned before", [r for r in live if any(not d["prep"] and d["t"] - 45 <= T for d in r["drones"])]),
                          ("had not", [r for r in live if not any(not d["prep"] and d["t"] - 45 <= T for d in r["drones"])])):
                later = lambda r: sum(t is not None and t - 45 > T for t in r["kill_t"])
                print(f"  {lab:7} alive at {T}s, {nm:14} n {len(x):4} kills after {sum(map(later, x)) / len(x):.2f}  survived {sum(not r['d'] for r in x) / len(x):.0%}  round won {sum(r['win'] for r in x) / len(x):.0%}")
    pd = lambda grp: f"prep drone driven: none {sum(not any(d['prep'] for d in r['drones']) for r in grp) / len(grp):.0%}, median m {st.median([sum(d['m'] for d in r['drones'] if d['prep']) for r in grp]):.0f}"
    print("  him", pd(aa), "| allies", pd(ally_a))
    for (o, n) in C(r["op"] for r in aa).most_common(7):
        x = [r for r in aa if r["op"] == o]; print(f"    {o}: {n} rounds, action drone in {sum(any(not d['prep'] for d in r['drones']) for r in x) / n:.0%}, prep m {st.median([sum(d['m'] for d in r['drones'] if d['prep']) for r in x]):.0f}")

    H("MAPS BY SIDE, SITES")
    for m, n in C(r["map"] for r in me).most_common(16):
        x = [r for r in me if r["map"] == m]; f = lambda z: f"{sum(r['k'] for r in z) / max(1, sum(r['d'] for r in z)):.2f} kd {sum(r['win'] for r in z) / len(z):.0%} won ({len(z)})" if z else "-"
        print(f"  {m:17} {n:4}  att {f([r for r in x if r['side'] == 'att']):30} def {f([r for r in x if r['side'] == 'def'])}")
    for (m, s), n in C((r["map"], r["site"]) for r in me if r["side"] == "def").most_common(14):
        x = [r for r in me if r["side"] == "def" and (r["map"], r["site"]) == (m, s)]
        print(f"    def {m} {s}: {n} rounds, kd {sum(r['k'] for r in x) / max(1, sum(r['d'] for r in x)):.2f}, won {sum(r['win'] for r in x) / n:.0%}, {C(r['op'] for r in x).most_common(2)}")

    H("ENEMY OPERATORS: deaths to each per 100 rounds faced (him) vs his allies; and his kills on each")
    face, dth, kl, aface, adth = C(), C(), C(), C(), C()
    for rs in rd.values():
        en = {r["op"] for r in rs if not r["ally"]}; m = next((r for r in rs if r["user"] == a.player), None)
        for o in en: face[o] += 1; aface[o] += sum(r["ally"] and r["user"] != a.player for r in rs)
        if m and m["killer_op"]: dth[m["killer_op"]] += 1
        for r in rs:
            if r["ally"] and r["user"] != a.player and r["killer_op"]: adth[r["killer_op"]] += 1
        for o in (m or {}).get("victims_op") or []: kl[o] += 1
    tab = [(100 * dth[o] / n, 100 * adth[o] / aface[o], 100 * kl[o] / n, o, n) for o, n in face.items() if n >= 80 and o]
    print("  worst:", [f"{o} {d:.0f} v {x:.0f} (he kills {k:.0f}; {n} rds)" for d, x, k, o, n in sorted(tab, key=lambda z: z[0] - z[2], reverse=True)[:9]])
    print("  best :", [f"{o} {d:.0f} v {x:.0f} (he kills {k:.0f}; {n} rds)" for d, x, k, o, n in sorted(tab, key=lambda z: z[0] - z[2])[:9]])

    H("SESSIONS: nth match of the day, and time of day")
    day = DD(list)
    for m in sorted({(r["ts"], r["match"]) for r in me}): day[m[0][:10]].append(m[1])
    nth = {m: i + 1 for ms in day.values() for i, m in enumerate(dict.fromkeys(ms))}
    for lab, f in (("1st", lambda r: nth[r["match"]] == 1), ("2nd-3rd", lambda r: nth[r["match"]] in (2, 3)), ("4th+", lambda r: nth[r["match"]] >= 4)):
        x = [r for r in me if f(r)]; print(f"  {lab:8} rounds {len(x):4} kd {sum(r['k'] for r in x) / sum(r['d'] for r in x):.2f} kpr {sum(r['k'] for r in x) / len(x):.2f} kost {sum(r['kost'] for r in x) / len(x):.0%}")
    H("SETTING BY ERA")
    tm = {m for m in {r["match"] for r in me} if len({r["user"] for r in rows if r["match"] == m and r["ally"]} & (CURRENT | {"demanajking", "kleckner79"})) >= 2}
    for e in eras:
        for lab, f in (("with team", lambda r: r["match"] in tm), ("solo/pug", lambda r: r["match"] not in tm)):
            x = [r for r in me if r["era"] == e and f(r)]
            if x: print(f"  {e:16} {lab:10} rounds {len(x):4} kpr {sum(r['k'] for r in x) / len(x):.2f} kd {sum(r['k'] for r in x) / sum(r['d'] for r in x):.2f} kost {sum(r['kost'] for r in x) / len(x):.0%} died first {sum(r['open_d'] for r in x) / len(x):.0%}")
    H("BEST AND WORST MATCHES")
    ms = []
    for m, x in by_match(me).items():
        if len(x) >= 5: ms.append((sum(r["k"] for r in x) - sum(r["d"] for r in x), x[0]["ts"][:10], x[0]["map"], f"{sum(r['k'] for r in x)}-{sum(r['d'] for r in x)}", len(x), C(r["op"] for r in x).most_common(2)))
    ms.sort(key=lambda z: z[0]); print("  best", ms[::-1][:6]); print("  worst", ms[:5])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
