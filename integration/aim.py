"""
The sensitivity each player was on, read from a replay's movement stream (integration/positions.py).

The game turns a player by a whole number of mouse steps, and one step is STEP x the in-game sensitivity (with the
default multiplier, 0.02). The replay keeps the facing at full precision, so the small turns pile up on multiples of
one number: the sensitivity. Aiming down sights has its own, smaller step, so only turns made while running are read,
which gives the hip sensitivity.

Checked 2026-12-16 on the host's 79 archived matches since 2026-09-29: the two played on a known 31 read 31, and the
rounds of a match agree with each other, down to a change from 85 to 75 between two rounds.

What it can't see: the mouse's DPI (two PCs can show the same sensitivity and feel different), or a multiplier other
than 0.02 (the number read is then sensitivity x multiplier / 0.02). Other players often can't be read. Overshooting
was tried too (where the last big swing before a kill stopped) and dropped: one or two usable swings a match, and the
host's looked the same as everyone's.
"""
from __future__ import annotations

import collections
import math
from typing import Iterable, Optional

STEP = 0.00572957795       # degrees a mouse step turns you at sensitivity 1 (SensBridge's Siege constant)
RUNNING = 3.6              # metres a second: nobody aiming down sights moves this fast
MIN_STEPS = 60             # readable small turns needed before a sensitivity is believed
MIN_STRENGTH = 8.0         # how far the turns on multiples must stand out from the turns beside them


def running_steps(pts: Iterable) -> list[float]:
    """Sizes of the turns made while running, in mouse steps at sensitivity 1. pts: (t, x, y, z, yaw or None) at
    full precision and full rate; the stored positions are too coarse for this."""
    out, last, spot, speed = [], None, None, 0.0
    for t, x, y, _z, yaw in pts:
        if spot is None:
            spot = (t, x, y)
        elif t - spot[0] >= 0.2:
            speed = math.hypot(x - spot[1], y - spot[2]) / (t - spot[0])
            spot = (t, x, y)
        if yaw is None:
            continue
        if last is not None and t - last[0] < 0.4 and speed >= RUNNING:
            d = abs((yaw - last[1] + 180.0) % 360.0 - 180.0) / STEP
            if 2 < d < 320:
                out.append(d)
        last = (t, yaw)
    return out


def sensitivity(steps: list[float]) -> Optional[int]:
    """The sensitivity these turns were made on, or None when they don't show one clearly."""
    if len(steps) < MIN_STEPS:
        return None
    h = collections.Counter(round(s * 4) for s in steps)
    near = lambda c: sum(h[i] for i in range(round(c * 4) - 2, round(c * 4) + 3))
    best, strength = None, MIN_STRENGTH
    for s in range(3, 101):
        on, beside, per = 0, 0.0, []
        for m in (1, 2, 3):
            a, b = near(m * s), (near(m * s - 2.5) + near(m * s + 2.5)) / 2
            on, beside = on + a, beside + b
            per.append(a - b)
        # Half the real number also has hits, on every second multiple only: its own first one must stand out too.
        if per[0] <= 0 or per[0] < per[1] / 2:
            continue
        z = (on - beside) / math.sqrt(beside + 1)
        if z >= strength:
            best, strength = s, z
    return best


def measure(tracks: dict[str, Iterable]) -> dict[str, int]:
    """{player: sensitivity} for one round, from full-precision tracks. Players who can't be read are left out."""
    read = {name: sensitivity(running_steps(pts)) for name, pts in tracks.items()}
    return {name: s for name, s in read.items() if s}
