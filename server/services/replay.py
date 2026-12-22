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


def _drawn(map_name: str) -> list[dict]:
    """The floor plans drawn from the replays (resources/floor_plans, roadmap step 11), as the app's copy of the page
    gets them: {floor, z, transform, src} with the picture inside, since an <img> can't send the API key."""
    try:
        import base64
        import mimetypes
        from integration import floor_plans
        out = []
        for p in floor_plans.load(map_name, floor_plans.drawn_folder()).plans:
            kind = mimetypes.guess_type(p.image.name)[0] or "image/png"
            out.append({"floor": p.floor, "z": p.z, "transform": p.transform,
                        "src": f"data:{kind};base64," + base64.b64encode(p.image.read_bytes()).decode("ascii")})
        return out
    except Exception:
        return []


def _plans(map_name: str, floors: list) -> list[dict]:
    """The map's floor plans: {floor, z, transform[, src]}. z is that floor's height, so the page can match a plan to a
    floor even when it names floors differently. Drawn plans come first; a plan lined up on /rooms is kept only for a
    floor with no drawn one (the same rule as the app: lined-up pictures were found about 6 m off)."""
    out = _drawn(map_name)
    try:
        from server.services import rooms
        for name in rooms.backdrop_floors(map_name):
            bd = rooms.get_backdrop(map_name, name) or {}
            if not bd.get("transform"):
                continue
            z = next((fz for fz, fn in floors if fn == name), None)
            if z is not None and any(d["z"] is not None and abs(d["z"] - z) <= 1.5 for d in out):
                continue
            out.append({"floor": name, "z": z, "transform": bd["transform"]})
    except Exception:
        pass
    return out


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
