"""
Fights from the replay (roadmap step 13): the night report's fight rules (analysis/night_report.py) run on a round's
stored fire record instead of the stats.cc overlay's file, so every stored game has them, scrims included.

The fire record (integration/fire_enrich.py, version 6) keeps every health drop the replay wrote, who it was credited to
and whether it was a bullet ("hit_log"), and the round's events keep the kill feed. Together they become the same round
record the night report reads (night_report.Rnd), with names for ids and the round's elapsed seconds for times, and
night_report.summarise does the rest. A fight, hitting first and a re-peek therefore mean the same thing in both.

Where the replay differs from stats.cc, by what it holds:
  * a hit is a health change, so bullets landing inside one update are one hit (fights and who hit first don't change);
  * a down is a health reading of 0 credited to someone, where stats.cc saves downs as their own event;
  * a few percent of bullet damage is credited to the wrong shooter or to nobody (docs/RESEARCH_FINDINGS.md, steps 2
    and 10), and a fight with a hit credited to nobody is not seen at all;
  * in a trade that ends in a kill, the dying player's last hit is often credited to nobody or written after their
    death, which hands "hit first" to the winner. DYING_SHOT and LATE_WRITE below put those back.

Checked 2026-12-23 against stats.cc on its 18 games (D:\\R6_Archive\\reports\\step13_fights_2026-12-23): 90% of its
fights are found, 97% of those with the same first hitter and 96% the same winner; Elijah's 12-21 night comes out
exactly as stats.cc has it (hit first 25, won 12, lost 6).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional

from analysis import night_report as NR
from analysis.round_sides import norm

KEYS = ("first_n", "first_won", "first_lost", "second_n", "second_won", "second_lost")

# Two things the replay gets wrong in a trade that ends in a kill (found against stats.cc, 2026-12-23):
#  * the dying player's last shots are often missing from the ammo stream, so the hit they landed on their killer is
#    credited to nobody. DYING_SHOT: an uncredited drop on a killer from DYING_BEFORE seconds before to DYING_AFTER
#    after their kill goes to the player they killed, as a bullet.
#  * a hit can be written after its shooter's or its victim's death. LATE_WRITE: a bullet hit up to LATE_AFTER seconds
#    after either one's death is put just before that death.
DYING_SHOT = True
DYING_BEFORE, DYING_AFTER = 2, 1
LATE_WRITE = True
LATE_AFTER = 2


@dataclass(frozen=True)
class DeathFacts:
    t: float                    # seconds since the round's prep began, the kill feed's clock
    killer: str
    first_of_round: bool        # the round's first death
    hit_killer: bool            # he had damaged his killer this round (bullet or not)
    after_own_kill: bool        # within 25 s of one of his own kills
    ahead2: bool                # his team was two or more players up just before
    last_enemy: bool            # his team was up and only one enemy was left
    traded: bool                # a teammate killed his killer within 5 s
    repeek: bool                # he had already fought his killer this round, in a separate fight


@dataclass(frozen=True)
class FightFacts:
    t0: float
    t1: float
    opponent: str
    hit_first: bool
    won: Optional[bool]         # None: neither went down or died to the other


@dataclass(frozen=True)
class PlayerFights:
    counts: tuple               # KEYS, in order
    deaths: tuple               # DeathFacts
    fights: tuple               # FightFacts

    def count(self, key: str) -> int:
        return self.counts[KEYS.index(key)]


def to_round(record: Optional[dict], kills: Iterable[dict]) -> Optional[NR.Rnd]:
    """The night report's round record from a stored fire record and the round's kill feed; None when the record has no
    hit log (written before version 6, or no fire decoded)."""
    hits = (record or {}).get("hit_log")
    if hits is None:
        return None
    sides = record.get("sides") or {}
    players = {norm(n): NR.P(norm(n), norm(n), str(s), str(s)) for n, s in sides.items() if n and s}
    deaths = sorted(((float(k["t"]), norm(k.get("killer")), norm(k.get("victim")))
                     for k in kills or [] if k.get("t") is not None and k.get("victim")), key=lambda d: d[0])
    died = {}
    for t, _k, v in deaths:
        died.setdefault(v, t)
    enemies = lambda a, b: a in players and b in players and players[a].team != players[b].team  # noqa: E731
    rows = []                                   # (sort time, order, t, who, victim, amount, left, bullet)
    for i, (t, w, v, amt, left, gun) in enumerate(hits):
        w, v = norm(w) if w else "", norm(v) if v else ""
        if DYING_SHOT and not w and v:
            took = [(abs(tk - t), y) for tk, k, y in deaths
                    if k == v and enemies(v, y) and tk - DYING_BEFORE <= t <= tk + DYING_AFTER]
            if took:
                w, gun = min(took)[1], 1
        key = float(t)
        if LATE_WRITE and gun and w and v and left > 0:
            for p in (w, v):
                if p in died and died[p] <= t <= died[p] + LATE_AFTER and died[p] - 0.5 < key:
                    key, t = died[p] - 0.5, died[p]      # ahead of everything written in the second of the death
        rows.append((key, i, t, w, v, amt, left, gun))
    rows.sort()
    damage = [(t, w, v, amt, NR.BULLET if gun else 0, None) for _k, _i, t, w, v, amt, _l, gun in rows if w and v]
    downs = [(t, w, v) for _k, _i, t, w, v, _a, left, _g in rows if w and v and left == 0]
    return NR.Rnd(0, 0, 0, 0, players, None, False, damage, downs, deaths)


def round_fights(record: Optional[dict], kills: Iterable[dict]) -> dict[str, PlayerFights]:
    """{player (lowercased name): their fights and deaths in the round}, for every player the record names; {} when the
    round has no hit log."""
    r = to_round(record, list(kills or []))
    if r is None:
        return {}
    g = NR.Game(0, 0, 0, "", 0, [r], 0, 0, [])
    out: dict[str, PlayerFights] = {}
    for name in r.players:
        r.me = name
        s = NR.summarise([g])
        out[name] = PlayerFights(
            tuple(s.me[k] for k in KEYS),
            tuple(DeathFacts(d.t, d.killer or "", d.first_of_round, d.hit_killer, d.after_own_kill, d.ahead2,
                             d.ahead and d.theirs == 1, d.traded, d.earlier_fights >= 1) for d in s.death_list),
            tuple(FightFacts(f.t0, f.t1, f.b if f.a == name else f.a, f.a == name,
                             None if f.winner is None else f.winner == name) for f in s.fight_list))
    r.me = None
    return out
