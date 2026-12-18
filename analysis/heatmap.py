"""
analysis/heatmap.py

The Stats tab's map: for the rounds the filters pick, where our players died, where they stood when they got a kill,
and where they spent the round, each placed on a floor. Only the roster players the filters pick count, the same as
every other number on the page.

Where a player died is their last known spot half a second before the death (analysis/film_room.py does the same):
someone standing still sends no movement, so the last spot is where they were. The movement is sampled about twice a
second, so "where they stood" counts samples, which is time.
"""
from __future__ import annotations

import collections
from dataclasses import dataclass, field
from typing import Iterable, Optional

from analysis.round_sides import norm

PREP_S = 45.0
PHASES = {"round": (0.0, 1e9), "prep": (0.0, PREP_S), "action": (PREP_S, 1e9)}
WALKED_EVERY = 4              # of everyone's movement on the map, keep 1 sample in this many for the background


@dataclass
class Spot:
    x: float
    y: float
    z: float
    t: float                  # seconds from the start of prep
    match_id: int
    round_number: int
    player: str
    operator: str


@dataclass
class MapData:
    """Everything stored for one map, read once: positions and kill feeds by (match, round), and the floors."""
    map: str
    positions: dict[tuple[int, int], dict]
    events: dict[tuple[int, int], dict]
    floors: list[tuple[float, str]]                 # (height, name), lowest first
    walked: list[tuple[float, float, float]]        # a thinned sample of everywhere anyone went


@dataclass
class Picture:
    deaths: list[Spot] = field(default_factory=list)
    kills: list[Spot] = field(default_factory=list)
    stood: list[tuple[float, float, float]] = field(default_factory=list)
    rounds: int = 0                                  # picked rounds that have movement
    without: int = 0                                 # picked rounds stored without movement

    def of(self, what: str) -> list:
        return {"deaths": self.deaths, "kills": self.kills, "stood": self.stood}[what]


def floor_name(floors: list[tuple[float, str]], z: float) -> str:
    return min(floors, key=lambda f: abs(f[0] - z))[1] if floors else ""


def floor_height(floors: list[tuple[float, str]], name: str) -> Optional[float]:
    return next((z for z, n in floors if n == name), None)


def load_map(repo, map_name: str) -> MapData:
    """Reads every stored round on the map. A few hundred rounds take a second or two, so call it off the window's thread."""
    from analysis import places
    from analysis.match_builder import load_round_positions
    from analysis.replay_data import events_of
    with repo.db.get_connection() as conn:
        ids = [r[0] for r in conn.execute("SELECT match_id FROM matches WHERE map = ?", (map_name,))]
        sites = {(r[0], int(r[1])): r[2] or "" for r in conn.execute(
            f"SELECT match_id, round_number, site FROM rounds WHERE match_id IN ({','.join('?' * len(ids))})", ids)} \
            if ids else {}
    positions, events = {}, {}
    for mid in ids:
        for rn, pos in load_round_positions(repo.db, mid).items():
            positions[(mid, rn)] = pos
        for rn, ev in events_of(repo, mid).items():
            events[(mid, rn)] = ev
    rounds = [{"site": sites.get(k, ""), "positions": p} for k, p in positions.items()]
    floors = [(float(z), str(n)) for z, n in places.floors(rounds)] if rounds else []
    walked = [(q[1], q[2], q[3]) for p in positions.values() for v in (p.get("players") or {}).values()
              for q in (v.get("pts") or [])[::WALKED_EVERY]]
    return MapData(map_name, positions, events, floors, walked)


def _nearest(pts: list, t: float) -> Optional[list]:
    return min(pts, key=lambda p: abs(p[0] - t)) if pts else None


def picture(data: MapData, chosen: Iterable, aliases: Optional[dict] = None, phase: str = "round") -> Picture:
    """`chosen`: stats_page.RoundFacts from select(), each holding the players the filters picked."""
    lo, hi = PHASES[phase]
    out = Picture()
    for r in chosen:
        if r.map != data.map:
            continue
        pos = data.positions.get((r.match_id, r.round_number))
        if not pos:
            out.without += 1
            continue
        out.rounds += 1
        players = pos.get("players") or {}
        by_norm = {norm(n): n for n in players}
        died = {norm(n): t for n, t in (pos.get("died") or {}).items()}
        kills = (data.events.get((r.match_id, r.round_number)) or {}).get("kills") or []
        for p in r.players:
            names = {norm(p.name)} | {norm(a) for a in (aliases or {}).get(norm(p.name)) or ()}
            me = next((by_norm[n] for n in names if n in by_norm), None)
            if me is None:
                continue
            pts = players[me].get("pts") or []
            team = players[me].get("team")
            t_dead = next((died[n] for n in names if n in died), None) if p.deaths else None    # as the scoreboard says
            if t_dead is None and p.deaths:
                t_dead = next((k["t"] for k in kills if norm(k.get("victim")) in names and k.get("t") is not None), None)
            spot = lambda q, t: Spot(q[1], q[2], q[3], t, r.match_id, r.round_number, p.name, p.operator)
            if t_dead is not None and lo <= t_dead < hi:
                q = _nearest(pts, t_dead - 0.5)
                if q is not None:
                    out.deaths.append(spot(q, t_dead))
            for k in kills:
                t = k.get("t")
                victim = by_norm.get(norm(k.get("victim")))
                if (t is None or norm(k.get("killer")) not in names or not lo <= t < hi or victim is None
                        or players[victim].get("team") == team):          # a team kill is not a kill
                    continue
                q = _nearest(pts, t)
                if q is not None:
                    out.kills.append(spot(q, t))
            end = t_dead if t_dead is not None else 1e9
            out.stood += [(q[1], q[2], q[3]) for q in pts if lo <= q[0] < hi and q[0] < end]
    return out


def by_floor(spots: Iterable, floors: list[tuple[float, str]]) -> collections.Counter:
    """How many of the spots are on each floor."""
    return collections.Counter(floor_name(floors, s.z if isinstance(s, Spot) else s[2]) for s in spots)


def extent(points: list, margin: float = 4.0, share: float = 0.002) -> Optional[tuple[float, float, float, float]]:
    """(min x, min y, max x, max y) around the points, leaving out the farthest few (a body flung off the map, a
    stray sample) so one of them can't shrink the map to a dot."""
    if not points:
        return None
    xs, ys = sorted(p[0] for p in points), sorted(p[1] for p in points)
    cut = int(len(xs) * share)
    lo, hi = cut, len(xs) - 1 - cut
    return xs[lo] - margin, ys[lo] - margin, xs[hi] + margin, ys[hi] + margin


def density(points: list[tuple[float, float]], bounds: tuple[float, float, float, float], cell: float = 0.5,
            blur_m: float = 1.2):
    """A blurred count of the points on a grid over bounds (min x, min y, max x, max y): row 0 is min y. Returns
    (grid, cell); grid is a float array that peaks at 1."""
    import numpy as np
    x0, y0, x1, y1 = bounds
    w, h = max(1, int((x1 - x0) / cell) + 1), max(1, int((y1 - y0) / cell) + 1)
    grid = np.zeros((h, w), dtype=np.float32)
    if points:
        a = np.asarray(points, dtype=np.float32)
        ix, iy = np.floor((a[:, 0] - x0) / cell).astype(int), np.floor((a[:, 1] - y0) / cell).astype(int)
        inside = (ix >= 0) & (ix < w) & (iy >= 0) & (iy < h)          # a point off the map is left out, not piled on its edge
        np.add.at(grid, (iy[inside], ix[inside]), 1.0)
    sigma = blur_m / cell
    if sigma > 0.3:
        r = int(3 * sigma)
        k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
        k /= k.sum()
        grid = np.pad(grid, r)                  # so the blur keeps the grid's size even when it is wider than the grid
        grid = np.apply_along_axis(lambda v: np.convolve(v, k, mode="same"), 1, grid)
        grid = np.apply_along_axis(lambda v: np.convolve(v, k, mode="same"), 0, grid)[r:-r, r:-r]
    top = float(grid.max())
    return (grid / top if top > 0 else grid), cell
