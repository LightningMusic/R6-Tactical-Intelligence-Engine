"""
Health and damage, decoded from the raw .rec stream — hits, not just shots.

Property **`0xC9762625`** is a player's health. It is written only when health CHANGES, so the
series IS the damage history. Reverse-engineered 2026-12-11; see
`D:/R6_Archive/reports/replay_re/phase5/FINDINGS.md` and Phase 5 in SHOT_DECODING_PLAN.md.

It sits on its own family of per-player entities — contiguous, ~15 apart, exactly ten a round
(`0xf013fdf1`…`0xf013fe6f` in the validation round). Those are NEITHER the body that
`positions.py` tracks NOR the controller `replay_utility.find_controllers` returns, which is why
an earlier search of both came up empty and wrongly concluded health was absent from the replay.

The readings must be parsed FORWARD from each record header (`[marker][ref][00 00 00 00]`, then
`[hash][type tag][value]`). Resolving the owning entity by scanning BACKWARDS from the property
instead attributes about half the readings to the wrong entity and silently scrambles the series.

Reading the series honestly needs three facts about what the numbers do:

  * **Maxima are 100 / 110 / 125** — Siege's armour ratings. That is the confirmation that this is
    health at all, and it is how a real series is told from the junk a record may open with.
  * **Health can exceed the maximum.** Doc's stim overheals, and the overheal then DECAYS by
    exactly one per tick. So a long `145, 144, 143, …` run is not damage. A drop of exactly 1 is
    therefore read as decay, and only drops of `MIN_DAMAGE` or more count as a hit.
  * **A record may open with junk or a zero** before the first real reading (`[0, 125, 116, …]`,
    `[11, 0, 110, …]`), and may carry a reset after a death (`[110, 0, 110]`). So a series starts
    at the first legal maximum and a death is the first zero after that.

A hit here is a health CHANGE, not a bullet: several rounds landing inside one update collapse into
a single drop. So `damage` is the trustworthy quantity and the hit COUNT is a floor — prefer
damage-per-shot over hits-per-shot, which is also the more useful measure, since a shot into a wall
does no damage at all.

What this module does NOT do: attribute damage to whoever caused it. The write names the victim
only. Health updates also live in a LATE stream (alongside the clock and kill feed) while shots and
movement are in the earlier stream, so the two cannot be correlated by byte offset — that needs
time alignment on both sides, and is the remaining Phase 5 work.
"""
from __future__ import annotations

import collections
import struct
from typing import Iterable, Optional

from integration.replay_utility import RECORD_MARKERS

HP_HASH = 0xC9762625
TYPE_SIZE = {0x01: 1, 0x02: 2, 0x04: 4, 0x08: 8}
MAX_HP = (100, 110, 120, 125)     # Siege armour ratings; 120 kept for older seasons
HP_CEILING = 255                  # a reading above this is not a health value at all
MIN_DAMAGE = 2                    # a drop of exactly 1 is Doc's overheal decaying, not a hit
MAX_PROPS = 24                    # properties read from one record before giving up


def _value(data: bytes, off: int, size: int) -> int:
    if size == 1:
        return data[off]
    fmt = "<H" if size == 2 else ("<I" if size == 4 else "<Q")
    return struct.unpack_from(fmt, data, off)[0]


def hp_readings(data: bytes) -> dict[int, list[tuple[int, int]]]:
    """{entity: [(stream offset, health)]} in stream order, every reading as written.

    Parsed forward from record headers -- see the module note on why backwards is wrong.
    """
    out: dict[int, list[tuple[int, int]]] = collections.defaultdict(list)
    n = len(data)
    for marker in RECORD_MARKERS:
        needle = bytes([marker])
        i = data.find(needle)
        while i != -1:
            if (i + 9 <= n and data[i + 4] >= 0xF0
                    and data[i + 5:i + 9] == b"\x00\x00\x00\x00"):
                ref = struct.unpack_from("<I", data, i + 1)[0]
                pos = i + 9
                for _ in range(MAX_PROPS):
                    if pos + 5 > n:
                        break
                    size = TYPE_SIZE.get(data[pos + 4])
                    if size is None or pos + 5 + size > n:
                        break
                    h = struct.unpack_from("<I", data, pos)[0]
                    if h >> 24 >= 0xF0:
                        break                       # an entity ref in the hash slot: not a property
                    if h == HP_HASH:
                        v = _value(data, pos + 5, size)
                        if v <= HP_CEILING:
                            out[ref].append((pos, v))
                    pos += 5 + size
            i = data.find(needle, i + 1)
    for v in out.values():
        v.sort()
    return dict(out)


def clean_series(readings: list[tuple[int, int]]) -> Optional[dict]:
    """One player's health history, or None if these readings never look like health.

    {"start": max HP, "points": [(offset, hp)], "damage": total, "hits": drops counted,
     "zeros": times health reached 0, "died_at": offset of the first zero or None,
     "revives": rises}

    The series is NOT cut at the first zero. Siege's downed state reads 0 too, and a downed player
    can be revived and then damaged again -- measured over 32 rounds there are consistently MORE
    zeros than kill-feed kills (14 against 7 in one round), so the zeros are downs *and* deaths.
    Truncating threw away every hit that landed after a revive. A revive arrives as a RISE, so
    leaving the whole series in place cannot invent damage.

    Leading junk is still skipped: a record may open with a stray value or a zero before the first
    real reading, so the series starts at the first legal maximum.
    """
    first = next((k for k, (_o, v) in enumerate(readings) if v in MAX_HP), None)
    if first is None:
        return None
    pts = readings[first:]
    damage = hits = revives = 0
    for (_oa, a), (_ob, b) in zip(pts, pts[1:]):
        if b < a:
            drop = a - b
            if drop >= MIN_DAMAGE:                  # a 1-step drop is overheal decay
                damage += drop
                hits += 1
        elif b > a:
            revives += 1
    zeros = [o for o, v in pts if v == 0]
    return {"start": pts[0][1], "points": pts, "damage": damage, "hits": hits,
            "zeros": len(zeros), "died_at": zeros[0] if zeros else None, "revives": revives}


def round_health(data: bytes) -> dict[int, dict]:
    """{entity: cleaned series} for every entity whose readings look like a player's health."""
    out = {}
    for ref, readings in hp_readings(data).items():
        s = clean_series(readings)
        if s is not None:
            out[ref] = s
    return out


def link_to_players(health: dict[int, dict], victims_in_order: Iterable[str]) -> dict[int, str]:
    """{entity: username} for the players who DIED, by matching death order to the kill feed.

    The kill feed lists victims in time order and the entities' first zero gives the same order,
    so the two zip. Survivors are left unnamed: nothing in the health stream identifies them, and
    guessing would put one player's damage on another.
    """
    dead = sorted((s["died_at"], ref) for ref, s in health.items() if s["died_at"] is not None)
    return {ref: name for (_o, ref), name in zip(dead, victims_in_order)}


def damage_per_shot(data: bytes, shots: Optional[int] = None) -> dict:
    """Round-level damage against shots fired -- what fraction of the round's fire landed.

    Deliberately round-level and not per-player: the health write names the victim, not who caused
    the damage, so splitting it per shooter is not yet possible (see the module note). Needs no
    entity-to-player linking, which is what makes it trustworthy today.
    """
    from integration import shots as _shots
    health = round_health(data)
    if shots is None:
        shots = sum(w["shots"] for w in _shots.weapon_fire(data).values())
    damage = sum(s["damage"] for s in health.values())
    hits = sum(s["hits"] for s in health.values())
    # "downs" rather than deaths: a 0 is Siege's DBNO as well as an outright kill, so this counts
    # both and runs HIGHER than the kill feed. Never report it as a death count.
    downs = sum(s["zeros"] for s in health.values())
    return {"players_measured": len(health), "damage": damage, "hits": hits, "downs": downs,
            "shots": shots,
            "damage_per_shot": round(damage / shots, 2) if shots else None,
            # a floor, not a rate: quick hits collapse into one health update
            "hits_per_shot": round(hits / shots, 4) if shots else None}
