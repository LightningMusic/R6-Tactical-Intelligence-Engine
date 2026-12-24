"""
Was a shot fired TOWARD an enemy? Separates "how often shots land" from "how many shots were never
aimed at a person" -- the one thing damage-per-shot alone cannot tell apart.

For each burst of shots (integration/damage._bursts, timed to the second by the late-stream clock),
look through the shooter's facing samples within that second (positions.decode_round, 4 Hz) and
take the smallest angle between where they faced and any living enemy. Inside AIM_CONE degrees:
toward an enemy. Otherwise: at nothing a person was standing in -- walls, drones, gadgets,
pre-fire.

Validated 2026-12-12. First pass, 14 rounds: of the shots fired in a kill's own second, 94% had the
actual victim inside 30 degrees (80% inside 20). Then through this module over 10 matches spread
across 2026-09..12 (55 rounds): 96.2% of 818 killing-second shots toward the victim, against 76.2% of
all 11,321 shots toward any enemy. So about a quarter of all shots go where no enemy is, and the
rule misfiles ~4% of real fight shots.

2026-12-24: that timing looked about 1.3 s after each shot (the late stream runs behind the movement
clock, LAG below). Read at the shot's own moment, on stats.cc's labelled bullet hits over 18 matches
(shots that certainly hit a person): the victim is in the cone for 98.5% (82.6% before), and 82.6% of
all shots go toward an enemy (76.9% before). So about one shot in six goes where no enemy is.

Two limits, stated wherever the number is shown:
  * No walls in the model: an enemy behind cover in the cone still counts as "toward an enemy",
    so the share is an UPPER bound on shots at a visible person.
  * Facing is the body's horizontal yaw; vertical aim (shooting a floor hatch at someone below)
    is not seen, and those shots count as toward the enemy only if they are also in the cone.
"""
from __future__ import annotations

import collections
import math
from typing import Optional

from integration import positions as _positions

AIM_CONE = 30.0            # degrees; 94% of killing-second shots fall inside it (see above)
MIN_RANGE = 0.5            # metres: an enemy on top of you has no meaningful bearing
SECOND_PAD = 0.25          # facing samples just outside the shot's second still count
# Bursts are timed by the late-stream clock, which runs behind the movement clock the facing samples are on: look at
# the second the shot really happened (positions.LATE_STREAM_LAG). Measured 2026-12-24 on stats.cc's labelled bullet
# hits over 18 matches: the victim was inside the cone for 82.6% of them with the old timing, 98.5% with the lag; all
# shots toward an enemy 76.9% -> 82.6%. 0 = the old timing.
LAG = _positions.LATE_STREAM_LAG


def _best_angle(me_pts: list, enemy_pts: list, t: float) -> Optional[float]:
    best: Optional[float] = None
    for p in me_pts:
        if p[4] is None or not (t - SECOND_PAD <= p[0] <= t + 1 + SECOND_PAD):
            continue
        q = _positions.at(enemy_pts, p[0])
        if not q:
            continue
        dx, dy = q[1] - p[1], q[2] - p[2]
        if math.hypot(dx, dy) < MIN_RANGE:
            continue
        d = abs((math.degrees(math.atan2(dy, dx)) - p[4] + 180) % 360 - 180)
        if best is None or d < best:
            best = d
    return best


def aimed_shots(bursts: list[tuple], positions: dict, teams: dict[str, object],
                cone: float = AIM_CONE) -> dict[str, dict]:
    """{user: {"toward_enemy": shots, "away": shots, "unknown": shots,
               "weapons": {eid: {"toward_enemy", "away"}}}}

    `bursts` is damage._bursts output: (second, user, shots, weapon eid, ...). "unknown" is fire whose
    shooter has no track or no facing that second -- not measured, never counted as either.
    """
    players = (positions or {}).get("players") or {}
    died = (positions or {}).get("died") or {}
    out: dict[str, dict] = collections.defaultdict(
        lambda: {"toward_enemy": 0, "away": 0, "unknown": 0, "weapons": {}})
    for t, who, n, eid, *_ in bursts:
        row = out[who]
        t = t - LAG                                      # the shot's own moment on the movement clock
        me = players.get(who)
        if not me or not any(p[4] is not None and t - SECOND_PAD <= p[0] <= t + 1 + SECOND_PAD
                             for p in me["pts"]):
            row["unknown"] += n
            continue
        best: Optional[float] = None
        for other, o in players.items():
            if other == who or teams.get(other) == teams.get(who):
                continue
            if other in died and died[other] < t - 0.5:
                continue                                 # already dead before this second
            d = _best_angle(me["pts"], o["pts"], t)
            if d is not None and (best is None or d < best):
                best = d
        key = "toward_enemy" if best is not None and best <= cone else "away"
        row[key] += n
        w = row["weapons"].setdefault(eid, {"toward_enemy": 0, "away": 0})
        w[key] += n
    return dict(out)
