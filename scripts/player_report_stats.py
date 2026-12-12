"""
The numbers behind a full player report, from scripts/player_rounds.py rows: form over time, against
his teammates and the enemy in the SAME rounds, by side, operator, map, gun, and how he plays
(pace, spacing, site distance, droning, reinforcing, gadget use).

  python scripts/player_report_stats.py rows.pkl --player LightningMusic6 > stats.txt

Every average prints the sample it was measured over. Intervals are 95% bootstraps over MATCHES, not
rounds -- rounds of one match are not independent -- so a difference that clears them is real.
"""
from __future__ import annotations

import argparse
import collections
import math
import pickle
import random
import statistics as st
from pathlib import Path

NAMES = {"LightningMusic6": "Elijah", "lammtozzz": "Zander", "Teddy_Dance": "James", "K3nyooo": "Hector",
         "benten_910": "Carter", "Bli1z08": "Will", "demanajking": "Austin", "kleckner79": "Dillion"}
CURRENT = {"lammtozzz", "Teddy_Dance", "K3nyooo", "benten_910", "Bli1z08"}


def era(ts):
    y = ts[:7]
    return ("1 Oct-Dec 2025" if y <= "2025-12" else "2 Jan-Feb 2026" if y <= "2026-03" else
            "3 Apr 2026" if y <= "2026-08" else "4 Sep 2026" if y == "2026-09" else
            "5 Oct 2026" if y == "2026-10" else "6 Nov-Dec 2026")


def mean(v):
    v = [x for x in v if x is not None]
    return (sum(v) / len(v), len(v)) if v else (None, 0)


def med(v):
    v = [x for x in v if x is not None]
    return (st.median(v), len(v)) if v else (None, 0)


def core(rs):
    n = len(rs)
    if not n:
        return {}
    k, d, hs = (sum(r[x] for r in rs) for x in ("k", "d", "hs"))
    f = [r["fire"] for r in rs if r.get("fire")]
    dm = [x for x in f if x.get("damage_shots")]
    g = [x for x in f if x.get("shots_toward_enemy") is not None]
    tow, aw = sum(x["shots_toward_enemy"] for x in g), sum(x.get("shots_away") or 0 for x in g)
    ds = sum(x["damage_shots"] for x in dm)
    both = [x for x in g if x.get("damage_shots")]
    btow = sum(x["shots_toward_enemy"] for x in both)
    return {"rounds": n, "kpr": k / n, "dpr": d / n, "kd": k / d if d else None, "hs%": hs / k if k else None, "k": k,
            "kost": sum(r["kost"] for r in rs) / n, "surv": 1 - d / n, "win": sum(r["win"] for r in rs) / n,
            "openK": sum(r["open_k"] for r in rs) / n, "openD": sum(r["open_d"] for r in rs) / n,
            "multi": sum(r["k"] >= 2 for r in rs) / n, "zero": sum(r["k"] == 0 for r in rs) / n,
            "traded": mean([r["traded"] for r in rs if r["d"]])[0], "apr": sum(r["a"] for r in rs) / n,
            "shots/r": sum(x["shots"] for x in f) / len(f) if f else None,
            "shots/k": sum(r["fire"]["shots"] for r in rs if r.get("fire")) / max(1, sum(r["k"] for r in rs if r.get("fire"))) if f else None,
            "dmg/r": sum(x["damage"] for x in dm) / len(dm) if dm else None,
            "dmg/shot": sum(x["damage"] for x in dm) / ds if ds else None,
            "toward": tow / (tow + aw) if tow + aw else None,
            "dmg/aimed": sum(x["damage"] for x in both) / btow if btow else None}


def show(label, c):
    if not c:
        return
    f = lambda x, p="{:.2f}": "-" if x is None else p.format(x)
    print(f"{label[:24]:24} R{c['rounds']:5} kpr {f(c['kpr'])} dpr {f(c['dpr'])} kd {f(c['kd'])} hs {f(c['hs%'],'{:.0%}')} "
          f"kost {f(c['kost'],'{:.0%}')} win {f(c['win'],'{:.0%}')} oK {f(c['openK'],'{:.1%}')} oD {f(c['openD'],'{:.1%}')} "
          f"2k+ {f(c['multi'],'{:.0%}')} 0k {f(c['zero'],'{:.0%}')} trd {f(c['traded'],'{:.0%}')} apr {f(c['apr'])} | sh/r {f(c['shots/r'],'{:.1f}')} "
          f"sh/k {f(c['shots/k'],'{:.1f}')} dmg/r {f(c['dmg/r'],'{:.0f}')} d/s {f(c['dmg/shot'])} tow {f(c['toward'],'{:.0%}')} d/aim {f(c['dmg/aimed'])}")


def boot(rs, fn, n=1000):
    by = collections.defaultdict(list)
    for r in rs:
        by[r["match"]].append(r)
    ks, rnd, out = list(by), random.Random(7), []
    for _ in range(n):
        v = fn([r for k in rnd.choices(ks, k=len(ks)) for r in by[k]])
        if v is not None:
            out.append(v)
    out.sort()
    return (out[int(.025 * len(out))], out[int(.975 * len(out))]) if out else (None, None)


def style(rs):
    """How he plays: medians over measured rounds."""
    out = {}
    for k in ("path_m", "mate_m", "site_m", "on_site_share", "site_first_t", "alone_at_end"):
        out[k] = med([r.get(k) for r in rs])
    out["m_per_min"] = med([60 * r["path_m"] / r["alive_s"] for r in rs if r.get("alive_s")])
    out["moving%"] = med([r["moving_s"] / r["alive_s"] for r in rs if r.get("alive_s")])
    out["kill_m"] = med([x for r in rs for x in r["kill_m"]])
    out["death_m"] = med([x for r in rs for x in r["death_m"]])
    out["first_kill_s"] = med([min(r["kill_t"]) - 45 for r in rs if r["kill_t"] and min(r["kill_t"]) is not None])
    out["death_s"] = med([r["death_t"] - 45 for r in rs if r["death_t"] is not None])
    return "  ".join(f"{k}={'-' if v[0] is None else f'{v[0]:.2f}'}({v[1]})" for k, v in out.items())


def drones(rs):
    a = [r for r in rs if r["side"] == "att" and r.get("drones") is not None and r.get("drones_named")]
    if not a:
        return "not measured"
    prep = [sum(d["m"] for d in r["drones"] if d["prep"]) for r in a]
    act = [[d for d in r["drones"] if not d["prep"]] for r in a]
    used = [x for x in act if x]
    first = [min(d["t"] for d in x) - 45 for x in used]
    return (f"att rounds {len(a)}  prep drone m median {st.median(prep):.0f}  action drones/round {sum(map(len, act)) / len(a):.2f}"
            f"  rounds with an action drone {len(used) / len(a):.0%}  action m when used "
            f"{st.median([sum(d['m'] for d in x) for x in used]) if used else 0:.0f}  first action drone s {st.median(first) if first else 0:.0f}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("rows", type=Path)
    ap.add_argument("--player", default="LightningMusic6")
    a = ap.parse_args()
    rows = pickle.loads(a.rows.read_bytes())
    for r in rows:
        r["era"] = era(r["ts"])
    me = [r for r in rows if r["user"] == a.player]
    roster = collections.defaultdict(set)
    for r in rows:
        if r["ally"]:
            roster[r["match"]].add(r["user"])
    team_m = {m for m, u in roster.items() if len(u & CURRENT) >= 2}
    H = lambda s: print("\n=== " + s)

    H("COVERAGE")
    print(len({r["match"] for r in me}), "matches", len(me), "rounds", min(r["ts"] for r in me), max(r["ts"] for r in me))
    print("types", collections.Counter((r["type"]) for r in {x["match"]: x for x in me}.values()), "| with 2+ current teammates:", len(team_m))
    print("won", sum(1 for m in roster if sum((1 if r["win"] else -1) for r in me if r["match"] == m) > 0), "matches by round count")

    H("OVER TIME: him, then everyone else in the same rounds (allies / enemies)")
    for e in sorted({r["era"] for r in me}):
        show(e, core([r for r in me if r["era"] == e]))
        show("   allies", core([r for r in rows if r["era"] == e and r["ally"] and r["user"] != a.player]))
        show("   enemies", core([r for r in rows if r["era"] == e and not r["ally"]]))
    show("ALL", core(me))
    show("   allies", core([r for r in rows if r["ally"] and r["user"] != a.player]))
    show("   enemies", core([r for r in rows if not r["ally"]]))
    for q in ("kpr", "dpr", "kost", "hs%", "dmg/shot", "dmg/aimed", "openK", "openD"):
        print("  95% CI", q, *(f"{e[:1]}:" + "/".join("-" if x is None else f"{x:.2f}" for x in
              boot([r for r in me if r['era'] == e], lambda z, q=q: core(z)[q], 400)) for e in sorted({r['era'] for r in me})))

    H("LOBBY RANK: where his score (kills, then fewer deaths) lands of 10 / of his own 5")
    for e in sorted({r["era"] for r in me}) + [None]:
        l10, l5 = [], []
        for m in {r["match"] for r in me if e in (None, r["era"])}:
            t = collections.defaultdict(lambda: [0, 0, False, 0])
            for r in rows:
                if r["match"] == m:
                    x = t[r["user"]]; x[0] += r["k"]; x[1] += r["d"]; x[2] = r["ally"]; x[3] += 1
            full = max(x[3] for x in t.values())
            sc = {u: x[0] - x[1] + x[0] / 1000 for u, x in t.items() if x[3] >= full / 2}
            if a.player in sc and len(sc) >= 8:
                l10.append(1 + sum(v > sc[a.player] for v in sc.values()))
                l5.append(1 + sum(v > sc[a.player] for u, v in sc.items() if t[u][2]))
        if l10:
            print(f"{e or 'ALL':18} matches {len(l10)}  avg {st.mean(l10):.1f}/10  avg {st.mean(l5):.1f}/5  team-best {sum(x == 1 for x in l5)}  team-worst {sum(x >= 5 for x in l5)}")

    H("BY MATCH TYPE"); [show(str(t), core([r for r in me if r["type"] == t])) for t in sorted({r["type"] for r in me}, key=str)]
    show("with the team", core([r for r in me if r["match"] in team_m]))
    show("without", core([r for r in me if r["match"] not in team_m]))

    H("THE TEAM, same matches (2+ current teammates present)")
    for u in [a.player, *sorted(CURRENT)]:
        rs = [r for r in rows if r["user"] == u and r["match"] in team_m and r["ally"]]
        show(NAMES[u], core(rs))
        for s in ("att", "def"):
            x = [r for r in rs if r["side"] == s]
            if x:
                print(f"      {s} style: {style(x)}")
        print("      drones:", drones(rs))
    H("HEAD TO HEAD on shared rounds")
    mine = {(r["match"], r["n"]): r for r in me}
    for u in sorted(CURRENT | {"demanajking", "kleckner79"}):
        o = [r for r in rows if r["user"] == u and r["ally"] and (r["match"], r["n"]) in mine]
        if len(o) >= 20:
            show("him", core([mine[(r["match"], r["n"])] for r in o])); show("  vs " + NAMES[u], core(o))

    H("BY SIDE"); [show(s, core([r for r in me if r["side"] == s])) for s in ("att", "def")]
    for s in ("att", "def"):
        print(s, "style him    :", style([r for r in me if r["side"] == s]))
        print(s, "style allies :", style([r for r in rows if r["side"] == s and r["ally"] and r["user"] != a.player]))
        print(s, "style enemies:", style([r for r in rows if r["side"] == s and not r["ally"]]))
    for e in sorted({r["era"] for r in me}):
        for s in ("att", "def"):
            print(e, s, style([r for r in me if r["era"] == e and r["side"] == s]))

    H("OPERATORS"); ops = collections.Counter((r["side"], r["op"]) for r in me)
    for (s, o), n in ops.most_common():
        rs = [r for r in me if r["op"] == o and r["side"] == s]
        if n >= 8:
            show(f"{s} {o}", core(rs))
    print("under 8 rounds:", ", ".join(f"{o} {n}" for (s, o), n in ops.most_common() if n < 8))
    for e in sorted({r["era"] for r in me}):
        print(e, {s: collections.Counter(r["op"] for r in me if r["era"] == e and r["side"] == s).most_common(5) for s in ("att", "def")})
    print("GADGET use, him vs the same operator played by others:")
    for (s, o), n in ops.most_common(14):
        f = lambda z: mean([r["gad_used"] / r["gad_start"] for r in z if r.get("gad_start")])
        x, y = f([r for r in me if r["op"] == o]), f([r for r in rows if r["op"] == o and r["user"] != a.player])
        print(f"   {o}: him {x[0] if x[0] is None else round(x[0], 2)} ({x[1]}) others {y[0] if y[0] is None else round(y[0], 2)} ({y[1]})")

    H("MAPS"); [show(m, core([r for r in me if r["map"] == m])) for m, n in collections.Counter(r["map"] for r in me).most_common() if n >= 20]

    H("GUNS")
    gs = collections.defaultdict(lambda: collections.Counter()); ot = collections.defaultdict(lambda: collections.Counter())
    for r in rows:
        for w in (r.get("fire") or {}).get("weapons") or []:
            if not w.get("name") or not w.get("shots"):
                continue
            t = gs if r["user"] == a.player else ot
            c = t[w["name"]]; c["shots"] += w["shots"]; c["rounds"] += 1
            if w.get("damage_shots"): c["dmg"] += w["damage"]; c["ds"] += w["damage_shots"]; c["hits"] += w.get("hits") or 0
            if w.get("shots_toward_enemy") is not None: c["tow"] += w["shots_toward_enemy"]; c["aw"] += w.get("shots_away") or 0
    q = lambda a_, b_: "-" if not b_ else f"{a_ / b_:.2f}"
    for n, c in sorted(gs.items(), key=lambda x: -x[1]["shots"]):
        if c["shots"] >= 60:
            o = ot[n]
            print(f"{n:20} rounds {c['rounds']:4} shots {c['shots']:5} dmg/shot {q(c['dmg'], c['ds'])} (others {q(o['dmg'], o['ds'])}, {o['ds']} shots) hit% {q(100 * c['hits'], c['ds'])} (oth {q(100 * o['hits'], o['ds'])}) toward {q(c['tow'], c['tow'] + c['aw'])}")

    H("KILLS AND DEATHS")
    for lab, grp in (("him", me), ("allies", [r for r in rows if r["ally"] and r["user"] != a.player]), ("enemies", [r for r in rows if not r["ally"]])):
        for key in ("kill_m", "death_m"):
            v = [x for r in grp for x in r[key]]
            if v:
                print(lab, key, len(v), "under 5 m", f"{sum(x < 5 for x in v) / len(v):.0%}", "5-15", f"{sum(5 <= x < 15 for x in v) / len(v):.0%}", "15+", f"{sum(x >= 15 for x in v) / len(v):.0%}")
        d = [r["death_t"] - 45 for r in grp if r["death_t"] is not None]
        print(lab, "deaths in first 30 s", f"{sum(x < 30 for x in d) / len(d):.0%}", "30-90", f"{sum(30 <= x < 90 for x in d) / len(d):.0%}", "90+", f"{sum(x >= 90 for x in d) / len(d):.0%}",
              "| killed by a headshot", f"{mean([r['killed_hs'] for r in grp if r['d']])[0]:.0%}")
        al = [r for r in grp if r["d"] and r.get("alone_at_end") is not None]
        if al:
            print(lab, "died with nearest mate >15 m", f"{sum(r['alone_at_end'] > 15 for r in al) / len(al):.0%}", "traded when near(<=8)", mean([r["traded"] for r in al if r["alone_at_end"] <= 8]), "far(>15)", mean([r["traded"] for r in al if r["alone_at_end"] > 15]))
        cr = [r["fire"]["caught_reloading"] for r in grp if (r.get("fire") or {}).get("died_at") is not None]
        print(lab, "caught reloading", mean(cr))
    print("killed most by:", collections.Counter(r["killer_op"] for r in me if r["killer_op"]).most_common(12))
    print("he kills most:", collections.Counter(o for r in me for o in r["victims_op"]).most_common(12))

    H("OBJECTIVE AND SUPPORT")
    for lab, grp in (("him", me), ("allies", [r for r in rows if r["ally"] and r["user"] != a.player])):
        at_, de = [r for r in grp if r["side"] == "att"], [r for r in grp if r["side"] == "def"]
        print(lab, "plants/att round", mean([r["plant"] for r in at_]), "defuses", sum(r["defuse"] for r in de), "clutches", sum(r["clutch"] for r in grp),
              "walls/def round", mean([r.get("walls") for r in de]), "gadget used", mean([r["gad_used"] / r["gad_start"] for r in grp if r.get("gad_start")]),
              "secondary used", mean([r["sec_used"] / r["sec_start"] for r in grp if r.get("sec_start")]))
        print("   drones:", drones(grp))
    for e in sorted({r["era"] for r in me}):
        print("   his drones", e, drones([r for r in me if r["era"] == e]))
    H("DOES DRONING HELP HIM (attack rounds)")
    aa = [r for r in me if r["side"] == "att" and r.get("drones") is not None and r.get("drones_named")]
    show("action drone used", core([r for r in aa if any(not d["prep"] for d in r["drones"])]))
    show("none used", core([r for r in aa if not any(not d["prep"] for d in r["drones"])]))
    H("IMPACT: round win rate by what he did")
    for lab, f in (("got opening kill", lambda r: r["open_k"]), ("died first", lambda r: r["open_d"]), ("2+ kills", lambda r: r["k"] >= 2),
                   ("1 kill", lambda r: r["k"] == 1), ("0 kills", lambda r: r["k"] == 0), ("survived", lambda r: not r["d"]), ("died", lambda r: r["d"])):
        x = [r for r in me if f(r)]
        print(f"   {lab:18} {mean([r['win'] for r in x])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
