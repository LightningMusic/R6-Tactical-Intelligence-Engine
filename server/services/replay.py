"""
Round playback data for the /replay viewer.

Where /film places our deaths, this hands the page the full movement for a round -- every
player's (x, y, z, yaw) trace at the decoded tick rate -- so the client can play the round back
like an in-game replay. The round itself is built by analysis/replay_data.py (the app's own copy
of the page uses the same code): our side carries names, the enemy side is blanked (shown by
operator on the page), and drone owners are dropped, since enemy handles never leave here.

It also names the map's floors and lists the floor plans the host lined up on /rooms, so the page
can draw the plan of the floor being watched (the image itself comes from /rooms/backdrop/image).
"""
from __future__ import annotations

import time
from typing import Optional

from analysis.match_builder import load_round_positions
from analysis.replay_data import map_floors, match_header, round_data
from server.match_db import get_match_repo
from server.services import film

_FLOORS: dict[str, tuple[float, list]] = {}       # map -> (when, floors): learning them reads every round on the map
FLOORS_FOR_S = 600


def _floors(repo, map_name: str) -> list:
    hit = _FLOORS.get(map_name)
    if hit and time.time() - hit[0] < FLOORS_FOR_S:
        return hit[1]
    try:
        floors = map_floors(repo, map_name)
    except Exception:
        floors = []
    _FLOORS[map_name] = (time.time(), floors)
    return floors


def _plans(map_name: str, floors: list) -> list[dict]:
    """The map's lined-up floor plans: {floor, z, transform}. z is that floor's height, so the page can match a plan
    to a floor even when it names floors differently."""
    try:
        from server.services import rooms
        out = []
        for name in rooms.backdrop_floors(map_name):
            bd = rooms.get_backdrop(map_name, name) or {}
            if not bd.get("transform"):
                continue
            z = next((fz for fz, fn in floors if fn == name), None)
            out.append({"floor": name, "z": z, "transform": bd["transform"]})
        return out
    except Exception:
        return []


def replay_round(match_id: int, round_number: Optional[int] = None) -> dict:
    """One round's full playback. round_number None -> the first round that has traces. The result
    always carries `rounds` (every round with traces) so the page can offer a round picker."""
    repo = get_match_repo()
    match = repo.get_match_full(match_id)
    if match is None:
        return {"error": f"Match {match_id} not found."}
    pos = load_round_positions(repo.db, match_id)
    if not pos:
        return {"error": "This match has no position traces (imported before positions, or none decoded)."}
    rounds = sorted(int(r) for r in pos.keys())
    rn = int(round_number) if round_number else rounds[0]
    if rn not in pos:
        return {"error": f"Round {rn} has no traces.", "rounds": rounds}
    ours = film._ours(repo, match_id) or set()
    data = round_data(match, rn, pos[rn], ours, film._events(repo, match_id).get(rn, {}))
    data["rounds"] = rounds
    data["match"] = match_header(match)
    floors = _floors(repo, match.map)
    data["floors"] = [[z, n] for z, n in floors]
    data["plans"] = _plans(match.map, floors)
    return data
