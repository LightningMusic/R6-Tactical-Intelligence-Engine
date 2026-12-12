"""
integration/shots.py  —  shots fired / fire discipline, decoded from the raw .rec stream.

Ammo lives in the movement stream as per-weapon events. Each event is:

    <weapon_eid: u32 LE, 0xF0-prefixed>  <00 00 00 00>  77 CA 96 DE  <TLV records...>

and each TLV record is 10 bytes, VALUE-FIRST:

    04  <value: u32 LE>  <tag: 0x22 or 0x23>  <hash: u32 LE>

The current-magazine hash (0x29C80A40) decrements by one per shot. So, per weapon entity, walking the
current-mag values in stream order: a step DOWN is shots fired, a jump UP is a reload (or the weapon being
re-armed). A different weapon (a swap) is a different entity id, so it gets its own series and can't create a
false drop. A drop larger than RESET_DROP is treated as a reset/swap artefact, not a burst, to stay honest.

Format from wnc-replay/replay-tool's analysis/ammo.go + docs/BINARY_FORMAT.md (the same project positions.py is
built on). Validated 2026-12-09 on a real round: 375 events, 30 weapon entities, 367 shots, mag ranges matching
pistols (<=20) vs ARs/LMGs (100+). See D:/R6_Archive/reports/replay_re/SHOT_FINDINGS.md and SHOT_DECODING_PLAN.md.

This reads shots PER WEAPON ENTITY. Tying a weapon entity to a player is Phase 2 (see the plan) — done
separately so this stays a clean, tested transform over bytes.
"""
from __future__ import annotations

import collections
import struct
from typing import Optional

AMMO_MARK = bytes([0x77, 0xCA, 0x96, 0xDE])
H_CURRENT_MAG = 0x29C80A40   # current rounds in the magazine — decrements per shot
H_LOADED = 0x3E6D5B6D        # loaded = magazine + chambered (a weapon's mag size, roughly)
H_RESERVE = 0xAA4BBC34       # reserve pool

MAX_TLV_RECORDS = 8          # ammo.go reads at most this many records per event
RESET_DROP = 20              # a single current-mag drop larger than this is a reset/swap, not a burst of shots
SHORT_MAG = 5                # legacy FLAT threshold -- right for a ~31-round rifle and nothing else
SHORT_MAG_SHARE = 1 / 6      # "topping off" = a reload after this share of the magazine or less
MAG_TRUST = range(6, 33)     # `loaded` is believable as a capacity only here (it reads 80/70/41/35)


def short_mag_for(mag_size: Optional[int], share: float = SHORT_MAG_SHARE,
                  fallback: int = SHORT_MAG) -> int:
    """The "topping off" threshold for a weapon of this magazine size.

    A flat threshold is wrong across weapon classes, and nearly produced a false coaching
    conclusion: 61% of Elijah's magazines ended after <= 5 shots, which read as a glaring reload
    problem until the weapons were checked -- most of those magazines were an 11-round TCSG12 or a
    Q-929 pistol, where 4 shots is two thirds of the magazine, not a twitch reload.

    A share of 1/6 is chosen so a 31-round rifle still gives 5, the value the flat threshold was
    calibrated on; only the other classes move. Sizes outside MAG_TRUST fall back to the flat
    value, since `loaded` is not a capacity for those entities.
    """
    if not mag_size or mag_size not in MAG_TRUST:
        return fallback
    return max(1, round(mag_size * share))


def _u32(d: bytes, o: int) -> int:
    return struct.unpack_from("<I", d, o)[0]


def ammo_events(data: bytes) -> list[tuple[int, int, dict[int, int]]]:
    """Every ammo event in the stream: (stream_offset, weapon_entity_id, {hash: value}). Guards exactly like
    the reference decoder: the 4 bytes before the marker are zero and the weapon id (8 before) is non-zero;
    a hash whose top byte is >= 0xF0 is an entity id in the hash slot, so that record is skipped."""
    out: list[tuple[int, int, dict[int, int]]] = []
    n = len(data)
    i = data.find(AMMO_MARK)
    while i != -1:
        if i >= 8 and i + 4 < n and _u32(data, i - 4) == 0:
            eid = _u32(data, i - 8)
            if eid != 0:
                fields: dict[int, int] = {}
                pos = i + 4
                for _ in range(MAX_TLV_RECORDS):
                    if pos + 9 >= n or data[pos] != 0x04:
                        break
                    value = _u32(data, pos + 1)
                    tag = data[pos + 5]
                    if tag not in (0x22, 0x23):
                        break
                    h = _u32(data, pos + 6)
                    if h >> 24 < 0xF0:
                        fields[h] = value
                    pos += 10
                if fields:
                    out.append((i, eid, fields))
        i = data.find(AMMO_MARK, i + 1)
    return out


def capacities(data: bytes, events: Optional[list] = None) -> dict[int, int]:
    """{weapon entity: the most rounds its magazine can hold, as the `loaded` value}.

    From the weapon's INIT record where there is one (integration/weapons.init_fingerprints -- the
    canonical starting value), else the largest `loaded` the round's ammo events report. No
    capacity is ever guessed from the current-mag values themselves: those are exactly what carries
    the reserve-pool readings this exists to remove.
    """
    caps: dict[int, int] = {}
    try:
        from integration.weapons import init_fingerprints        # local: weapons imports shots
        caps = {e: fp["loaded"] for e, fp in init_fingerprints(data).items() if fp.get("loaded")}
    except Exception:                                            # noqa: BLE001 - fall back below
        caps = {}
    fallback: dict[int, int] = {}
    for _off, eid, fields in (events if events is not None else ammo_events(data)):
        v = fields.get(H_LOADED)
        if v and eid not in caps:
            fallback[eid] = max(fallback.get(eid, 0), v)
    caps.update(fallback)
    return caps


def without_reserve(values: list[int], cap: Optional[int]) -> list[int]:
    """The current-mag values with the reserve-pool readings removed.

    During a reload the current-mag field briefly holds the RESERVE pool, then the reserve after the
    new magazine is taken from it, and only then the new magazine:  8 -> 157 -> 127 -> 30.
    Counted as-is, the 157 -> 127 step is a "drop" of 30, which RESET_DROP (20) happens to reject
    for a 31-round rifle -- but on any magazine of 20 or fewer the step is <= 20 and was counted
    as SHOTS: a TCSG12 reload (113 -> 103) added 10 phantom shots, a 417 reload up to 20.
    Measured 2026-12-11 over 6 matches: 12.6% of all counted shots were these phantoms, 31% of
    Elijah's (his guns are small-magazine), 49% of the TCSG12's. A magazine can never hold more
    than its capacity, so any reading above it is the reserve and is dropped.

    With no capacity known (or a capacity of 0/1, which is a gadget counter, not a magazine) the
    series is returned unchanged.
    """
    if not cap or cap < 2:
        return list(values)
    return [v for v in values if v <= cap]


def mag_series(events: list[tuple[int, int, dict[int, int]]]) -> dict[int, list[int]]:
    """{weapon_entity_id: [current-mag values in stream order]}."""
    by_eid: dict[int, list[int]] = collections.defaultdict(list)
    for _off, eid, fields in events:
        if H_CURRENT_MAG in fields:
            by_eid[eid].append(fields[H_CURRENT_MAG])
    return dict(by_eid)


def _count(seq: list[int], reset_drop: int = RESET_DROP) -> tuple[int, int, int]:
    """(shots, reloads, resets) over one weapon's current-mag series. shots = sum of step-downs up to
    reset_drop; reloads = jumps up; resets = drops bigger than reset_drop (treated as a swap/re-arm, not shots)."""
    shots = reloads = resets = 0
    for a, b in zip(seq, seq[1:]):
        d = a - b
        if d <= 0:
            if d < 0:
                reloads += 1
        elif d <= reset_drop:
            shots += d
        else:
            resets += 1
    return shots, reloads, resets


def mag_runs(seq: list[int], reset_drop: int = RESET_DROP) -> list[tuple[int, bool]]:
    """One entry per magazine the weapon worked through: (shots fired from it, did it end in a
    reload). A step down is shots, a jump up ends the magazine with a reload, a drop bigger than
    reset_drop ends it without one (a swap/re-arm, or the reserve pool briefly landing in this
    field). The last entry is the magazine the round ended on, so it never counts as a reload.

    This is deliberately free of any magazine-CAPACITY estimate. `loaded` is unreliable on some
    weapons (it reads 1, or 65) and the reserve pool leaks into the current-mag field as isolated
    large values, so neither a capacity nor a "fraction of the mag" can be trusted. Counting the
    shots that came out of each magazine needs neither.
    """
    runs: list[tuple[int, bool]] = []
    shots = 0
    for a, b in zip(seq, seq[1:]):
        d = a - b
        if d > 0:
            if d <= reset_drop:
                shots += d
            else:
                runs.append((shots, False))
                shots = 0
        elif d < 0:
            # A magazine nobody fired from isn't a magazine: a reload can't follow zero shots, so a
            # jump up with nothing spent is the same reload arriving in two updates (0 -> 2 -> 20).
            # Merge it rather than inventing an extra 0-shot reload, which would read as topping off.
            if shots:
                runs.append((shots, True))
                shots = 0
    runs.append((shots, False))
    return runs


def reload_discipline(seq: list[int], reset_drop: int = RESET_DROP,
                      short_mag: int = SHORT_MAG) -> dict:
    """How this weapon's magazines were used.

    reload_after    shots fired out of each magazine that was then reloaded, in order
    short_reloads   how many of those were reloads after <= short_mag shots -- "topping off"
    longest_mag     the most shots taken from one magazine
    shots_per_reload mean shots per reload, or None with no reload to divide by
    """
    runs = mag_runs(seq, reset_drop)
    reload_after = [n for n, reloaded in runs if reloaded]
    spent = [n for n, _ in runs if n]
    return {"reload_after": reload_after,
            "short_reloads": sum(1 for n in reload_after if n <= short_mag),
            "longest_mag": max(spent) if spent else 0,
            "shots_per_reload": round(sum(reload_after) / len(reload_after), 1)
            if reload_after else None}


def weapon_fire(data: bytes, reset_drop: int = RESET_DROP) -> dict[int, dict]:
    """Per weapon entity: {eid: {shots, reloads, resets, updates, mag_min, mag_max, mag_size}}. mag_size is the
    largest loaded value seen for that weapon (its magazine capacity, roughly). Weapons with no shots are kept
    (a held-but-unfired weapon), callers filter as they like."""
    events = ammo_events(data)
    series = mag_series(events)
    loaded_max: dict[int, int] = collections.defaultdict(int)
    for _off, eid, fields in events:
        if H_LOADED in fields:
            loaded_max[eid] = max(loaded_max[eid], fields[H_LOADED])
    caps = capacities(data, events)
    out: dict[int, dict] = {}
    for eid, raw_seq in series.items():
        # reserve-pool readings out first, or every small-magazine reload counts as shots
        seq = without_reserve(raw_seq, caps.get(eid)) or raw_seq
        shots, reloads, resets = _count(seq, reset_drop)
        size = loaded_max.get(eid) or max(seq)
        out[eid] = {"shots": shots, "reloads": reloads, "resets": resets, "updates": len(seq),
                    "mag_min": min(seq), "mag_max": max(seq), "mag_size": size,
                    # judged against THIS weapon's magazine, not a rifle's -- see short_mag_for
                    **reload_discipline(seq, reset_drop, short_mag=short_mag_for(size))}
    return out


def match_fire(data: bytes) -> dict:
    """A round-level summary over all weapons: total shots, how many weapon entities fired, and the per-weapon
    rows (most shots first). Player attribution is Phase 2; this is the weapon-level truth."""
    weapons = weapon_fire(data)
    rows = sorted(({"eid": eid, **w} for eid, w in weapons.items()), key=lambda r: -r["shots"])
    return {"total_shots": sum(r["shots"] for r in rows),
            "weapons_fired": sum(1 for r in rows if r["shots"] > 0),
            "weapons": rows}
