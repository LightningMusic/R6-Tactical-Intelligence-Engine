"""
Caught reloading -- a player who died while a reload was still going on.

Phase 3 of SHOT_DECODING_PLAN.md called this NOT POSSIBLE: ammo events carry no timestamp. That
stopped being true once damage.late_clock existed. The ammo events ride in the late stream with
the round clock, so every magazine change has a second, on the same scale as the kill feed's
elapsedSeconds.

What a reload looks like in the current-mag field (measured 2026-12-11, see shots.without_reserve):

    8 -> 157 -> 127 -> 30        reload STARTS: the field jumps to the reserve pool (above the
    ^    ^^^^^^^^^^    ^^         gun's capacity), then the reserve after the new magazine, then
    old  reserve        new mag   the new magazine -- the reload is OVER.
    4 -> 106 -> 4                a reload started and was CANCELLED (back to the old magazine).

So a reload is in progress from the first above-capacity reading until the next reading within
capacity. A player is CAUGHT RELOADING when they die inside that span, within RELOAD_WINDOW
seconds of its start. Seen on real data: "4 -> 138 -> 123", then death 3 s later with no magazine
value ever written back.

Deaths come from the kill feed, which is known to be incomplete, so a count here is a floor: it
can miss a caught reload but should not invent one.
"""
from __future__ import annotations

import collections
from typing import Optional

from integration import shots as _shots

RELOAD_WINDOW = 6          # seconds from reload start: a slow full reload (LMG) can take ~5 s


def _feed_deaths(raw: dict) -> dict[str, int]:
    """{victim username: elapsed second of death} from the kill feed."""
    out: dict[str, int] = {}
    for m in raw.get("matchFeedback") or []:
        if ((m.get("type") or {}) or {}).get("name") != "Kill":
            continue
        who, when = m.get("target"), m.get("elapsedSeconds")
        if who and isinstance(when, (int, float)):
            out.setdefault(str(who), int(when))
    return out


def reload_spans(seq: list[tuple[int, int]], cap: Optional[int]) -> list[tuple[int, Optional[int]]]:
    """[(start second, end second or None if never ended)] over one weapon's (second, value) series.

    A span starts at the first above-capacity reading after a within-capacity one and ends at the
    next within-capacity reading. Without a capacity (or a gadget-sized one) nothing can be said.
    """
    if not cap or cap < 2:
        return []
    spans: list[tuple[int, Optional[int]]] = []
    start: Optional[int] = None
    for t, v in seq:
        if v > cap:
            if start is None:
                start = t
        elif start is not None:
            spans.append((start, t))
            start = None
    if start is not None:
        spans.append((start, None))
    return spans


def caught_reloading(data: bytes, raw: dict, owners: dict[int, str], clock=None) -> dict[str, dict]:
    """{user: {"died_at", "caught": bool, "reload_at"}} for every player the feed shows dying whose
    weapons we can see.

    Players who did not die (or whose death the feed missed) are absent -- "not measured", never
    "not caught".
    """
    if clock is None:
        from integration.damage import late_clock
        clock, _n = late_clock(data)
    events = _shots.ammo_events(data)
    caps = _shots.capacities(data, events)
    series: dict[int, list[tuple[int, int]]] = collections.defaultdict(list)
    for off, eid, fields in events:
        if eid in owners and _shots.H_CURRENT_MAG in fields:
            series[eid].append((clock(off), fields[_shots.H_CURRENT_MAG]))
    spans: dict[str, list[tuple[int, Optional[int]]]] = collections.defaultdict(list)
    for eid, seq in series.items():
        spans[owners[eid]] += reload_spans(seq, caps.get(eid))
    seen = set(owners.values())
    out: dict[str, dict] = {}
    for user, died in _feed_deaths(raw).items():
        if user not in seen:
            continue
        hit = [s for s, e in spans.get(user, ())
               if died - RELOAD_WINDOW <= s <= died and (e is None or e > died)]
        out[user] = {"died_at": died, "caught": bool(hit), "reload_at": max(hit) if hit else None}
    return out
