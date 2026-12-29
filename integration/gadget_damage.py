"""
Damage from gadgets: whose it was (roadmap step 9).

`integration/damage.py` credits a health drop to the enemy shooting at that moment. A drop with no shot behind it
was credited to nobody. Two things in the replay say whose gadget it was:

  USE   the player's gadget-charge counter (replay_utility: the 0x4FBDD114 count on their ability or secondary item)
        dropped shortly before. Those counter records sit in the late stream, so `damage.late_clock` times them;
        timed that way the drops land where the charges were used (Kaid's claws at 44 s and 46 s appear at 44.3 s and
        46.2 s; Fuze's cluster pellets appear within a second of his counter dropping). Thrown and fused explosives
        hit 0-4 s after their counter drops, Fuze's cluster charge up to 16 s, Flores's drone up to 25 s, Smoke's gas
        for up to 18 s.
  TRAP  a placed object that hurts whoever is at it (step 8's gadget list: Razorbloom, Kapkan's device, Gu, Frost's
        mat, Surya gate, T.R.I.P., ...) sits right at the victim when the hit lands. Barbed wire is not named by the
        step 8 table; an unnamed object belonging to someone who can carry wire stands for it.

Each kind also does a typical amount a hit, which keeps a 5-damage wire tick from being given to Kapkan's 62-damage
device. All of it was measured against the stats.cc overlay's labelled hits on 10 matches (2026-12-15..17): of the
labelled gadget hits this moves from "nobody" to a player, 80% go to the right one, and gun credit is unchanged.
Evidence and scripts: docs/RESEARCH_FINDINGS.md, "Damage nobody is credited for".

A gadget only gets credit for damage it can do, and only for drops no shot explains: a gadget hit that lands while
someone is shooting the same player stays with the shooter (taking those over cost far more gun hits than it fixed).
"""
from __future__ import annotations

import bisect
import collections
import math
import struct
from typing import Any, Callable, Iterable, Optional

from integration import positions as _positions
from integration.gadgets import _norm

# Which operators can carry each damaging secondary gadget: from the database's operator options, which are synced
# from Ubisoft's operator pages (checked 2026-12-17). Copy again when a season changes loadouts.
SECONDARY_CARRIERS: dict[str, frozenset[str]] = {
    "Barbed Wire": frozenset(["Aruni", "Azami", "Bandit", "Clash", "Doc", "Ela", "Kaid", "Kapkan", "Maestro", "Mozzie",
                              "Noor", "Oryx", "Sentry", "Smoke", "Tachanka", "Thorn", "Thunderbird"]),
    "Frag Grenade": frozenset(["Blackbeard", "Deimos", "Finka", "Glaz", "Gridlock", "IQ", "Jackal", "Lion", "Maverick",
                               "Nøkk", "Osa", "Sens", "Sledge", "Solid Snake", "Striker"]),
    "Impact Grenade": frozenset(["Azami", "Caveira", "Clash", "Echo", "Ela", "Goyo", "Maestro", "Melusi", "Mozzie",
                                 "Rook", "Sentry", "Skopós", "Solis", "Valkyrie", "Vigil"]),
    "Nitro Cell": frozenset(["Bandit", "Kaid", "Mira", "Mozzie", "Mute", "Pulse", "Rook", "Sentry", "Tubarão",
                             "Valkyrie", "Wamai", "Warden"]),
    "Claymore": frozenset(["Ace", "Ash", "Blackbeard", "Brava", "Buck", "Capitão", "Flores", "Glaz", "Grim", "Hibana",
                           "IQ", "Jackal", "Kali", "Lion", "Maverick", "Osa", "Sens", "Striker", "Thatcher", "Twitch",
                           "Zero", "Zofia"]),
    "Breach Charge": frozenset(["Ash", "Blitz", "Dokkaebi", "Fuze", "Hibana", "IQ", "Kali", "Nomad", "Rauora",
                                "Solid Snake", "Striker", "Thatcher"]),
}
# The late stream (shots, health, gadget counters) is written after the moment it describes: a late-stream second t is
# movement-clock time (positions, gadget placements, the kill feed) of about t - LATE_LAG. Measured 2026-12-24 on the 18
# stats.cc matches: the shooter's replay position is nearest stats.cc's shot origin at late second + 0.5 - 1.8 s
# (median, the same in every match and all through the round), and there their facing is within 1.6 degrees of the
# shot's direction (median; 94% within 15). docs/RESEARCH_FINDINGS.md, "Two clocks". 0 = the old behaviour.
LATE_LAG = _positions.LATE_STREAM_LAG
# Also use LATE_LAG for where the victim stood and whether a trap was placed yet? Off: the trap distances were measured
# on the old timing, and with the lag gadget credit went 52 right / 8 wrong -> 49 / 5 on the 18 stats.cc matches (fewer
# wrong, fewer right; g14_score.txt). Facing always uses it.
TRAP_LAG = True                # 2026-12-26, on the frame clock with LATE_LAG 0.6: 49 right / 6 wrong (off: 49 / 7)
THROWN = ("Frag Grenade", "Impact Grenade", "Nitro Cell", "Claymore", "Breach Charge")
THROWN_BEFORE = 4.0            # seconds from a secondary charge being used to its hit
AFTER = 0.5                    # the counter can be written a moment after the hit

# abilities whose damage lands a while after the charge is used: operator -> (seconds before the hit, gadget)
ABILITY_USE: dict[str, tuple[float, str]] = {
    "fuze": (16, "Cluster Charge"), "flores": (25, "RCE-Ratero Charge"), "smoke": (18, "Remote Gas Grenade"),
    "ram": (8, "BU-GI Auto Breacher"), "ash": (6, "Breaching Round"), "zofia": (6, "KS79 LIFELINE"),
    "capitao": (12, "Tactical Crossbow"), "tachanka": (20, "Shumikha Launcher"), "hibana": (12, "X-KAIROS"),
    "twitch": (60, "Shock Drone"), "sledge": (3, "Breaching Hammer"),
}
# placed objects that hurt whoever is at them: gadget -> metres
TRAPS: dict[str, float] = {
    "Razorbloom Shell": 7.0, "Entry Denial Device": 4.0, "Welcome Mat": 2.5, "GU": 3.0, "Surya Gate": 4.0,
    "T.R.I.P. Connector": 4.0, "Volcán Canister": 6.0, "Shumikha Launcher": 6.0, '"Rtila" Electroclaw': 3.0,
    "Shock Wire": 3.0,
}
WIRE_M = 3.0
# what one hit does (stats.cc's labelled hits): gadget -> (least, most); None is no limit
AMOUNT: dict[str, tuple[Optional[int], Optional[int]]] = {
    "Entry Denial Device": (50, 75), "Surya Gate": (20, None), "Razorbloom Shell": (15, None), "GU": (None, 15),
    "T.R.I.P. Connector": (15, None), "Volcán Canister": (10, 20), "Shumikha Launcher": (10, 20),
    '"Rtila" Electroclaw': (None, 15), "Shock Wire": (None, 15), "Cluster Charge": (30, None),
    "Remote Gas Grenade": (None, 20), "Shock Drone": (None, 6), "Barbed Wire": (None, 6), "thrown": (15, None),
}
# Secondary gadgets by their own item (integration/secondary_items.py, the round's "items"): gadget -> (metres from
# where it came to rest to the victim, earliest and latest seconds from coming to rest to the hit; None = no limit).
# Measured 2026-12-27 on stats.cc's labelled hits (u37): wire within 2.6 m at any time after it was set; Nitro within
# 4.6 m, Frag 3.3, Impact 5.1, 2 s either side of the throw ending; claymores within 2 m, later. Of 152 hits from
# abilities, gas and fire, 4 had an enemy item that close.
ITEMS = True
ITEM_REACH: dict[str, tuple[float, Optional[float], Optional[float]]] = {
    "Barbed Wire": (3.0, -1.0, None), "Claymore": (3.0, -1.0, None),
    "Nitro Cell": (5.5, -2.5, 3.0), "Frag Grenade": (5.5, -2.5, 3.0), "Impact Grenade": (5.5, -2.5, 3.0),
}
# Item kinds that take a non-fatal drop even from a shooter firing at the victim then. Wire: 13 more right, none wrong,
# gun credit unchanged (u38). Adding Nitro took 10 real bullet hits wrongly, every item 16, so the rest stay with the gun.
ITEM_OVER_SHOT: frozenset[str] = frozenset({"Barbed Wire"})
# Any other item takes the drop from a shooter only when the drop is not tied to a shot: a bullet's health write sits
# right beside the shot in the late stream (stats.cc's bullet hits: median 180 bytes, 95% within 953), a blast's far
# from any (median 2,538). None = off. Measured 2026-12-27 (u41, u44): on the 25 non-fatal drops where an enemy shot and
# a different enemy's item both fit, 23 right at 600 (the shooter always: 15); the full attribution (u47): labelled
# secondary hits 77 of 88 (75 without), gun credit unchanged; 400 to 1000 score the same.
SHOT_TIE_BYTES: Optional[int] = 600
_CARRIES: dict[str, set[str]] = collections.defaultdict(set)
for _g, _ops in SECONDARY_CARRIERS.items():
    for _o in _ops:
        _CARRIES[_norm(_o)].add(_g)


# Operators' abilities by their own object (secondary_items.decode_items with ability_ids: the round's "abilities", fire
# record 14 on): gadget -> (metres from where it came to rest to the victim, earliest and latest seconds from rest to the
# hit, least and most damage a hit; None = no limit). Measured 2026-12-28 on stats.cc's labelled hits (abilities a10:
# Gu median 1.5 m, Kapkan's device 1.3, Denari 1.6, Frost's mat 2.0, Razorbloom 3.0, gas 3.3, Ash's round 3.3). Left out:
# Goyo's canister (its fire is credited to whoever sets it off, by shot or blast, often not Goyo), abilities that move
# (Twitch's drone, BU-GI) and ones whose own object is not what hurts.
ABILITIES = True
ABILITY_REACH: dict[str, tuple[float, Optional[float], Optional[float], Optional[int], Optional[int]]] = {
    "Razorbloom Shell": (4.5, -1.0, None, 7, None), "Remote Gas Grenade": (7.0, 0.0, None, None, 22),
    "Gu Mine": (3.0, -1.0, None, None, 12), "Entry Denial Device": (5.5, -1.0, None, 50, 75),
    "Breaching Round": (4.0, -1.0, None, None, None), "T.R.I.P. Connector": (3.0, -1.0, None, 15, None),
    "Welcome Mat": (3.0, -1.0, None, 30, None), "Surya Gate": (4.5, -1.0, None, None, None),
    "KS79 LIFELINE": (3.0, -1.0, 10.0, None, None),
    # Flores's drone blows where it parked (a19: 6 of stats.cc's 8 drone hits 1.9-4.2 m from it, 2-11 s after)
    "RCE-Ratero Charge": (4.5, 0.0, 12.0, None, None),
}
# An ability object its owner picked up again (fire record 19's "picked_up", secondary_items.picked_up) does nothing after
# that: it stops being a candidate PICKED_UP_SLACK s after it (the clocks' error).
PICKED_UP_ENDS = True
PICKED_UP_SLACK = 0.5
# What one hit of each usually does (stats.cc's labelled amounts): an ability whose usual amount the drop matches is
# chosen before a nearer one whose amount doesn't (gas victims often stood nearer a Gu, a Razorbloom or Kapkan's device).
ABILITY_SIG: dict[str, frozenset[int]] = {
    "Remote Gas Grenade": frozenset({15, 5}), "Gu Mine": frozenset({3, 12}), "Razorbloom Shell": frozenset({20}),
    "Entry Denial Device": frozenset({60, 61, 62}), "T.R.I.P. Connector": frozenset({20, 22}),
    "Surya Gate": frozenset({5, 30}), "Welcome Mat": frozenset({110}),
}
# abilities that also hurt their own side, credited as friendly / self damage when no enemy shot is near
OWN_SIDE_ABILITIES: frozenset[str] = frozenset({"Remote Gas Grenade", "Breaching Round", "KS79 LIFELINE"})
# Goyo's canister is set off by anyone who shoots it or blows it up, and stats.cc credits its fire to them (2026-12-28,
# abilities a15/a16: Ash's breaching round 0.1 m from the canister, Ace's S.E.L.M.A. 0.3 m, Goyo's own impact grenade
# 2 m; Ubisoft's Goyo page: set off by damaging it). A 14-point fire tick at a victim within CANISTER_REACH of a canister
# goes to whoever's explosive came to rest within SET_OFF_NEAR m of it in the SET_OFF_WINDOW s before, else to the Goyo:
# 16 of 19 labelled fire hits right (missed: a Twitch drone zapping it from afar, a BU-GI that drove off). Their own side
# included: friendly or self damage.
CANISTER = "Volcán Canister"
CANISTER_REACH, SET_OFF_NEAR, SET_OFF_WINDOW = 6.0, 3.0, 10.0
FIRE_TICKS: frozenset[int] = frozenset({14})
SET_OFF_BY: frozenset[str] = frozenset({
    "Impact Grenade", "Frag Grenade", "Nitro Cell", "Breach Charge", "Claymore", "Hard Breach Charge", "Breaching Round",
    "S.E.L.M.A. Aqua Breacher", "BU-GI Auto Breacher", "APM-6 Cluster Charge", "Shock Drone", "Kludge Drone",
    "LV Explosive Lance", "X-KAIROS", "KS79 LIFELINE", "Airjab Launcher", "Exothermic Charge"})
FIRE = True
# A blast writes property 0xFEBFF314 = 1 on several players' per-player component (the health entity's ref + 9, mostly)
# in the late stream, in the same tick, just before the health writes it causes (abilities a26-a28, 2026-12-28: within
# 600 bytes before 89% of stats.cc's Razorbloom hits and 1% of its bullet hits; who gets it is not a radius, meaning
# open). A Razorbloom's last world packet is its bloom (a23-a25: 25 of 29 labelled hits within 0.9 s of it). So a drop
# tied to a shot (SHOT_TIE_BYTES) still goes to an enemy BLAST_ABILITIES object that came to rest within BLAST_REST_S
# of it when a blast mark sits within BLAST_BACK bytes before its health write.
BLAST_FLAG = struct.pack("<I", 0xFEBFF314)
BLAST_TIE = True
BLAST_BACK = 600
BLAST_REST_S = 1.0
BLAST_ABILITIES: frozenset[str] = frozenset({"Razorbloom Shell"})
# and the thrown secondaries that went off within BLAST_REST_S of the drop (their resting spot is where they went off)
BLAST_ITEMS: frozenset[str] = frozenset({"Nitro Cell", "Frag Grenade", "Impact Grenade"})
# Scored on stats.cc's 18 matches (a30): labelled ability hits 104 -> 110 of 145, secondaries 81 -> 82 of 88, gun credit
# 1,759 -> 1,758 (a Razorbloom that bloomed a second after a real shot on the same player); the same at 0.7-1.5 s and
# 600-1000 bytes, and with every ability allowed.


def _fits(gadget: str, amount: int) -> bool:
    lo, hi = AMOUNT.get(gadget, (None, None))
    return (lo is None or amount >= lo) and (hi is None or amount <= hi)


def gadget_uses(data: bytes, usernames: Iterable[str], clock: Callable[[int], int]) -> list[tuple[int, str, str]]:
    """[(second, username, "ability" | "secondary")] for every charge a player used, timed with the late-stream clock."""
    from integration import replay_utility as RU
    users = list(usernames)
    owners = RU.loadout_owners(data, users)
    out: list[tuple[int, str, str]] = []
    for slot, hash_ in (("ability", RU.OWNER_ITEM_HASH), ("secondary", RU.SECONDARY_ITEM_HASH)):
        items = RU.operator_gadget_items(data, owners, hash_)
        ref_user = {ref: u for u, refs in items.items() for ref in refs}
        if not ref_user:
            continue
        series: dict[int, list[tuple[int, int]]] = collections.defaultdict(list)
        i = data.find(RU.PRIMARY_GADGET_COUNT)
        while i != -1:
            if data[i + 4:i + 5] == b"\x04" and i + 9 <= len(data):
                ref = RU._record_ref(data, i)
                if ref in ref_user:
                    series[ref].append((i, RU._u32(data, i + 5)))
            i = data.find(RU.PRIMARY_GADGET_COUNT, i + 4)
        for ref, s in series.items():
            for (_o0, a), (o, b) in zip(s, s[1:]):
                if b < a <= RU.MAX_COUNT:
                    out.append((clock(o), ref_user[ref], slot))
    return sorted(out)


def tracks(positions: Optional[dict], step: float = 1.0) -> dict[str, list[tuple]]:
    """{username: [(t, x, y, z, yaw or None)]} at about one sample a second: enough to say where a player was when
    hit, and which way a shooter faced (yaw in degrees, positions.yaw_deg's atan2(dy, dx) frame)."""
    out: dict[str, list[tuple]] = {}
    for name, pl in ((positions or {}).get("players") or {}).items():
        last, keep = -1e9, []
        for p in pl.get("pts") or []:
            if p[0] - last >= step:
                yaw = p[4] if len(p) > 4 else None
                keep.append((round(p[0], 2), round(p[1], 2), round(p[2], 2), round(p[3], 2),
                             None if yaw is None else round(yaw, 1)))
                last = p[0]
        out[name] = keep
    return out


def facing(ev: dict, shooter: str, victim: str, t: float, within: float = 25.0) -> Optional[bool]:
    """Was `shooter` facing `victim` at late-stream second t (within `within` degrees)? None when the replay can't
    say."""
    tr = ev.get("tracks") or {}
    a, b = tr.get(shooter) or [], tr.get(victim) or []
    if not a or not b:
        return None
    t = t - LATE_LAG
    k = bisect.bisect_left([p[0] for p in a], t)
    near = [a[j] for j in (k - 1, k) if 0 <= j < len(a) and a[j][4] is not None and abs(a[j][0] - t) <= 1.5]
    vp = _where(b, t)
    if not near or vp is None:
        return None
    s = min(near, key=lambda p: abs(p[0] - t))
    bearing = math.degrees(math.atan2(vp[1] - s[2], vp[0] - s[1]))
    return abs((s[4] - bearing + 180) % 360 - 180) <= within


def _where(track: list, t: float) -> Optional[tuple[float, float, float]]:
    if not track:
        return None
    k = bisect.bisect_left([p[0] for p in track], t)
    best = min((track[j] for j in (k - 1, k) if 0 <= j < len(track)), key=lambda p: abs(p[0] - t))
    return (best[1], best[2], best[3]) if abs(best[0] - t) <= 2.5 else None


def _item_cands(vp: tuple, tm: float, amount: int, ev: dict) -> list[tuple[int, float, str, str, str]]:
    """Secondary items (the round's "items") whose resting spot and timing fit a hit on a victim standing at vp at
    movement-clock second tm (ITEM_REACH)."""
    out = []
    for it in ev.get("items") or []:
        rule = ITEM_REACH.get(it.get("gadget"))
        if not rule or not it.get("who") or it.get("x_rest") is None:
            continue
        reach, lo, hi = rule
        rest = it["t_rest"] if it.get("t_rest") is not None else it["t"]
        d = math.dist((it["x_rest"], it["y_rest"], it["z_rest"]), vp)
        if d <= reach and (lo is None or tm - rest >= lo) and (hi is None or tm - rest <= hi) \
                and (it["gadget"] != "Barbed Wire" or _fits("Barbed Wire", amount)):
            out.append((-1, d, it["who"], it["gadget"], "item"))
    return out


def _ability_cands(vp: tuple, tm: float, amount: int, ev: dict) -> list[tuple[int, float, str, str]]:
    """[(0 if the amount is the ability's usual one else 1, metres, owner, gadget)] for the round's abilities whose
    resting spot, timing and damage fit a hit on a victim at vp at movement-clock second tm (ABILITY_REACH)."""
    if not ABILITIES:
        return []
    out = []
    for a in ev.get("abilities") or []:
        rule = ABILITY_REACH.get(a.get("gadget"))
        if not rule or not a.get("who"):
            continue
        if PICKED_UP_ENDS and a.get("picked_up") is not None and tm > a["picked_up"] + PICKED_UP_SLACK:
            continue                                  # its owner took it back (secondary_items.picked_up)
        reach, lo, hi, least, most = rule
        if a.get("x_rest") is not None:
            p, rest = (a["x_rest"], a["y_rest"], a["z_rest"]), (a["t_rest"] if a.get("t_rest") is not None else a["t"])
        else:
            p, rest = (a["x"], a["y"], a["z"]), a["t"]
        d = math.dist(p, vp)
        if d <= reach and (lo is None or tm - rest >= lo) and (hi is None or tm - rest <= hi) \
                and (least is None or amount >= least) and (most is None or amount <= most):
            out.append((0 if amount in ABILITY_SIG.get(a["gadget"], ()) else 1, d, a["who"], a["gadget"]))
    return out


def _rest(a: dict) -> tuple[tuple[float, float, float], float]:
    if a.get("x_rest") is not None:
        return (a["x_rest"], a["y_rest"], a["z_rest"]), (a["t_rest"] if a.get("t_rest") is not None else a["t"])
    return (a["x"], a["y"], a["z"]), a["t"]


def fire_by(vp: tuple, tm: float, amount: int, ev: dict) -> Optional[str]:
    """Who set off the Goyo canister whose fire this drop is (CANISTER, SET_OFF_*), or None when it isn't one."""
    if not (ABILITIES and FIRE) or amount not in FIRE_TICKS:
        return None
    cans = [a for a in ev.get("abilities") or [] if a.get("gadget") == CANISTER and a.get("who")
            and _rest(a)[1] <= tm and math.dist(_rest(a)[0], vp) <= CANISTER_REACH]
    if not cans:
        return None
    best = None
    for c in cans:
        cp = _rest(c)[0]
        for x in (ev.get("items") or []) + (ev.get("abilities") or []):
            if x.get("gadget") not in SET_OFF_BY or not x.get("who"):
                continue
            xp, xr = _rest(x)
            if math.dist(xp, cp) <= SET_OFF_NEAR and tm - SET_OFF_WINDOW <= xr <= tm + 0.5 and (best is None or xr > best[0]):
                best = (xr, x["who"])
    return best[1] if best else min(cans, key=lambda a: math.dist(_rest(a)[0], vp))["who"]


def _fire_sided(vp: tuple, tm: float, amount: int, ev: dict, victim: str, side: str) -> Optional[str]:
    who = fire_by(vp, tm, amount, ev)
    if who is None:
        return None
    team = ev.get("team") or {}
    mate = who == victim or (team.get(who) is not None and team.get(who) == team.get(victim))
    return who if mate == (side == "own") else None


def _sided(cands: list, victim: str, ev: dict, side: str) -> list:
    team = ev.get("team") or {}
    if side == "own":
        return [c for c in cands if c[3] in OWN_SIDE_ABILITIES and (c[2] == victim or (
            team.get(c[2]) is not None and team.get(c[2]) == team.get(victim)))]
    return [c for c in cands if c[2] != victim and team.get(c[2]) != team.get(victim)]


def _dying_shot(victim: str, t: float, ev: dict) -> bool:
    """Did the victim kill an enemy within damage.DYING_BEFORE / DYING_AFTER of this drop? Then the dying-shot rule
    explains it (their killer's last hit), and an ability doesn't take it."""
    from integration import damage as _damage
    team = ev.get("team") or {}
    return any(k == victim and y != victim and team.get(y) != team.get(victim)
               and when - _damage.DYING_BEFORE <= t <= when + _damage.DYING_AFTER for when, k, y in ev.get("feed") or [])


def blast_marks(data: bytes) -> list[int]:
    """Stream offsets, in order, of every record holding BLAST_FLAG = 1 (a 1-byte value)."""
    from integration.replay_utility import RECORD_MARKERS
    out = []
    i = data.find(BLAST_FLAG)
    while i != -1:
        if i >= 9 and i + 6 <= len(data) and data[i - 9] in RECORD_MARKERS and data[i - 4:i] == b"\0\0\0\0" \
                and data[i + 4] == 1 and data[i + 5] == 1:
            out.append(i)
        i = data.find(BLAST_FLAG, i + 1)
    return out


def _blast_before(place: Optional[int], ev: dict) -> bool:
    marks = ev.get("blasts")
    if not BLAST_TIE or place is None or not marks:
        return False
    k = bisect.bisect_right(marks, place)
    return k > 0 and place - marks[k - 1] <= BLAST_BACK


def _blast_cands(vp: tuple, tm: float, amount: int, ev: dict) -> list:
    """[(rank, metres, owner, gadget)]: BLAST_ITEMS that went off (came to rest) within BLAST_REST_S of the drop and
    within their ITEM_REACH of the victim, then _ability_cands limited to BLAST_ABILITIES objects whose last packet (a
    Razorbloom's bloom) is within BLAST_REST_S of it."""
    out = []
    for it in ev.get("items") or []:
        if it.get("gadget") in BLAST_ITEMS and it.get("who") and it.get("x_rest") is not None:
            p, rest = _rest(it)
            d = math.dist(p, vp)
            if d <= ITEM_REACH[it["gadget"]][0] and abs(tm - rest) <= BLAST_REST_S:
                out.append((-1, d, it["who"], it["gadget"]))
    return out + [c for c in _ability_cands(vp, tm, amount, ev) if c[3] in BLAST_ABILITIES
                  and any(a.get("who") == c[2] and a.get("gadget") == c[3] and abs(tm - _rest(a)[1]) <= BLAST_REST_S
                          and abs(math.dist(_rest(a)[0], vp) - c[1]) < 1e-6 for a in ev.get("abilities") or [])]


def _victim_at(victim: str, t: float, ev: dict) -> tuple[float, Optional[tuple]]:
    tm = t - LATE_LAG if TRAP_LAG else t
    return tm, _where((ev.get("tracks") or {}).get(victim) or [], tm)


def item_over_shot(victim: str, t: float, amount: int, ev: dict, gap: Optional[int] = None,
                   place: Optional[int] = None) -> Optional[tuple[str, str]]:
    """(owner, gadget) when an enemy secondary item fits this drop although someone was shooting the victim then
    (damage.attribute_evidence): a kind in ITEM_OVER_SHOT always, any other kind when `gap` (stream bytes from the
    nearest enemy shot to the drop) is over SHOT_TIE_BYTES; a tied drop right after a blast mark (`place`: its health
    write) goes to an enemy Razorbloom that bloomed then (BLAST_TIE)."""
    loose = SHOT_TIE_BYTES is not None and gap is not None and gap > SHOT_TIE_BYTES
    if not loose and _blast_before(place, ev):
        tm, vp = _victim_at(victim, t, ev)
        blast = _sided(_blast_cands(vp, tm, amount, ev), victim, ev, "enemy") if vp is not None else []
        if blast:
            return min(blast)[2], min(blast)[3]
    if not ITEMS or not (ITEM_OVER_SHOT or loose):
        return None
    tm = t - LATE_LAG if TRAP_LAG else t
    vp = _where((ev.get("tracks") or {}).get(victim) or [], tm)
    if vp is None:
        return None
    team = ev.get("team") or {}
    keep = [c for c in _item_cands(vp, tm, amount, ev) if (c[3] in ITEM_OVER_SHOT or loose) and c[2] != victim
            and team.get(c[2]) != team.get(victim)]
    if keep:
        return min(keep)[2], min(keep)[3]
    # an enemy ability takes it on the same test (abilities a13: labelled ability hits 88 -> 98 of 145, 1 bullet hit lost)
    fire = _fire_sided(vp, tm, amount, ev, victim, "enemy") if loose else None
    if fire is not None:
        return fire, CANISTER
    abil = _sided(_ability_cands(vp, tm, amount, ev), victim, ev, "enemy") if loose else []
    return (min(abil)[2], min(abil)[3]) if abil else None


def item_kill(victim: str, t: float, amount: int, ev: dict, killer: str, gap: Optional[int],
              place: Optional[int] = None) -> Optional[str]:
    """The killer's own secondary item that dealt this killing drop, or None: one of theirs fits it and the drop is not
    tied to a shot of theirs (`gap`: stream bytes from the killer's nearest shot, None when they fired none near it),
    the same test item_over_shot uses, or their Razorbloom bloomed right then with a blast mark before the health write
    (BLAST_TIE). Off when SHOT_TIE_BYTES is None."""
    if not ITEMS or SHOT_TIE_BYTES is None or not killer:
        return None
    tm = t - LATE_LAG if TRAP_LAG else t
    vp = _where((ev.get("tracks") or {}).get(victim) or [], tm)
    if vp is None:
        return None
    loose = gap is None or gap > SHOT_TIE_BYTES
    if not loose and _blast_before(place, ev):
        blast = [c for c in _blast_cands(vp, tm, amount, ev) if c[2] == killer]
        if blast:
            return min(blast)[3]
    keep = [c for c in _item_cands(vp, tm, amount, ev) if c[2] == killer and (c[3] in ITEM_OVER_SHOT or loose)]
    if keep:
        return min(keep)[3]
    abil = [c for c in _ability_cands(vp, tm, amount, ev) if c[2] == killer] if loose else []
    return min(abil)[3] if abil else None


# Own-side items that hurt their own side (the thrower included): wire and claymores don't.
OWN_SIDE_ITEMS: frozenset[str] = frozenset({"Nitro Cell", "Frag Grenade", "Impact Grenade"})
# credit them as friendly / self damage (damage.attribute_evidence). u47: labelled own-side secondary hits 3 -> 5 of 7,
# enemy secondary hits 77 -> 81 of 88 (a drop the victim's own grenade explains no longer goes to a shooter), gun credit
# unchanged.
OWN_ITEMS = True


def own_item(victim: str, t: float, amount: int, ev: dict, gap: Optional[int] = None) -> Optional[tuple[str, str]]:
    """(owner, gadget) when the victim's own Nitro / grenade, or a teammate's, fits this drop and the drop is not tied
    to an enemy shot (`gap` as in item_over_shot; None = no enemy shot near). The owner can be the victim."""
    if not ITEMS or not OWN_ITEMS or (gap is not None and (SHOT_TIE_BYTES is None or gap <= SHOT_TIE_BYTES)):
        return None
    tm = t - LATE_LAG if TRAP_LAG else t
    vp = _where((ev.get("tracks") or {}).get(victim) or [], tm)
    if vp is None:
        return None
    team = ev.get("team") or {}
    keep = [c for c in _item_cands(vp, tm, amount, ev) if c[3] in OWN_SIDE_ITEMS
            and (c[2] == victim or (team.get(c[2]) is not None and team.get(c[2]) == team.get(victim)))]
    if keep:
        return min(keep)[2], min(keep)[3]
    fire = _fire_sided(vp, tm, amount, ev, victim, "own")     # a canister they or a teammate set off
    if fire is not None:
        return fire, CANISTER
    # the own side's gas, breaching round or lifeline, only where no enemy shot is near at all
    if gap is not None or _dying_shot(victim, t, ev):
        return None
    abil = _sided(_ability_cands(vp, tm, amount, ev), victim, ev, "own")
    return (min(abil)[2], min(abil)[3]) if abil else None


def credit(victim: str, t: float, amount: int, ev: dict, side: str = "enemy") -> Optional[tuple[str, str, str]]:
    """(username, gadget, "item" | "ability" | "trap" | "use") for a drop no shot explains, or None.

    `ev` is a damage.round_evidence record holding "uses", "ops", "gadgets", "tracks", "team" and, when the round's
    fire record has them, "items" (its secondary gadgets, which come first: they name the very gadget) and "abilities"
    (the operators' own ability objects, next). `side`: "enemy"
    (the other side's gadgets) or "own" (the victim's side, the victim included: friendly fire, roadmap step 10)."""
    ops = ev.get("ops") or {}
    team = ev.get("team") or {}
    cands: list[tuple[int, float, str, str, str]] = []
    tm = t - LATE_LAG if TRAP_LAG else t                   # t on the movement clock, where tracks and gadgets live
    vp = _where((ev.get("tracks") or {}).get(victim) or [], tm)
    if vp is not None and ITEMS:
        cands += _item_cands(vp, tm, amount, ev)
    if vp is not None:
        for g in ev.get("gadgets") or []:
            who = g.get("who")
            if not who or g.get("t") is None or g["t"] > tm + AFTER:
                continue
            d = math.dist((g["x"], g["y"], g["z"]), vp)
            kind = g.get("type")
            if kind in TRAPS and d <= TRAPS[kind] and _fits(kind, amount):
                cands.append((0, d, who, kind, "trap"))
            elif kind == "Barbed Wire" and d <= WIRE_M and _fits("Barbed Wire", amount):     # named by integration/item_ids
                cands.append((0, d, who, kind, "trap"))
            elif kind == "unidentified" and "Barbed Wire" in _CARRIES[_norm(ops.get(who))] and d <= WIRE_M \
                    and _fits("Barbed Wire", amount):
                cands.append((0, d, who, "Barbed Wire", "trap"))
    for tu, who, slot in ev.get("uses") or []:
        if not (t - 25 <= tu <= t + AFTER):
            continue
        op = _norm(ops.get(who))
        if slot == "secondary":
            thrown = sorted(_CARRIES[op] & set(THROWN))
            if thrown and tu >= t - THROWN_BEFORE and _fits("thrown", amount):
                cands.append((1, t - tu, who, " or ".join(thrown), "use"))
        elif op in ABILITY_USE:
            before, gadget = ABILITY_USE[op]
            if tu >= t - before and _fits(gadget, amount):
                if gadget != "Shock Drone" and "Barbed Wire" in _CARRIES[op] and _fits("Barbed Wire", amount):
                    gadget = "Barbed Wire"         # a 5-point tick is wire (stats.cc: Smoke's gas ticks 15, his wire 5)
                cands.append((2, t - tu, who, gadget, "use"))
    if side == "own":
        keep = [c for c in cands if c[2] == victim or (team.get(c[2]) is not None and team.get(c[2]) == team.get(victim))]
    else:
        keep = [c for c in cands if c[2] != victim and team.get(c[2]) != team.get(victim)]
    pick = min(keep) if keep else None
    if pick is not None and pick[4] == "item":             # a secondary item names the very gadget: it comes first
        return pick[2], pick[3], pick[4]
    # then an ability's own object at the victim (ABILITY_REACH), unless the dying-shot rule explains the drop; before
    # step 8's placed gadgets and the charge-counter timing, which only infer the owner (abilities a13: labelled ability
    # hits 63 -> 98 of 145 right, to nobody 37 -> 15; gun credit 1,760 -> 1,759)
    if vp is not None and not _dying_shot(victim, t, ev):
        fire = _fire_sided(vp, tm, amount, ev, victim, side)     # Goyo's fire: whoever set the canister off
        if fire is not None:
            return fire, CANISTER, "ability"
        abil = _sided(_ability_cands(vp, tm, amount, ev), victim, ev, side)
        if abil:
            a = min(abil)
            return a[2], a[3], "ability"
    return (pick[2], pick[3], pick[4]) if pick is not None else None


def evidence(data: bytes, dissect: dict, clock: Callable[[int], int], positions: Optional[dict]) -> dict[str, Any]:
    """The extra fields damage.round_evidence keeps for gadget credit."""
    players = dissect.get("players") or []
    users = [p["username"] for p in players if p.get("username")]
    ops = {}
    for p in players:
        op = p.get("roleName") or p.get("operator") or ""
        ops[p.get("username")] = op.get("name", "") if isinstance(op, dict) else str(op)
    return {"uses": gadget_uses(data, users, clock), "ops": ops,
            "gadgets": (positions or {}).get("gadgets") or [], "tracks": tracks(positions), "blasts": blast_marks(data)}
