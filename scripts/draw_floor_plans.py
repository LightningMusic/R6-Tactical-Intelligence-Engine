"""
Draws every map's floor plans from the replays themselves, for the Stats tab's map and the round replay.

  py -3.12 scripts/draw_floor_plans.py --objects m11_fixed.json --db COPY_OF/matches.db [--rooms m11_roompts.json]
                                       [--out resources/floor_plans] [--maps Chalet Border]

What is on a plan, and where it comes from (docs/RESEARCH_FINDINGS.md, "Map state and map data"):
  * floor       everywhere players walked on that floor, as wide as a body: rooms, halls, stairs, the ground outside
  * walls       the edge of the floor. Solid walls are not objects in a replay, so they are drawn where nobody can walk
  * breakable   the breakable surfaces standing on the floor (soft walls, barricades), from the introduction packets
  * bomb spots, security cameras: the fixed objects of integration/walls.py
  * room names  the game's own, where a hit in the stats.cc overlay's saved file gave one a place (--rooms)

A picture is placed by the same transform as a lined-up one (integration/floor_plans.py), but it needs no lining up: it
is drawn in the replay's coordinates. Maps re-released under a new id kept their coordinates (Villa moved as a block, see
integration/map_frames.py), so every version's movement and surfaces go into one plan.
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import sqlite3
import statistics
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

PX = 12                        # picture pixels a metre
OVER = 2                       # drawn this many times larger, then shrunk, for smooth edges
BODY_M = 0.65                  # how wide a walked line is drawn: about a body
USUAL = 0.03                   # floor walked in fewer of the rounds than this is drawn darker: gaps blown in walls, corners
FEW = 25                       # with fewer rounds than this, one visit is enough to be floor
FLOOR_REACH = 1.7              # a step belongs to the nearest floor within this
WALL_AT = 0.4                  # a breakable surface stands on the floor when its foot is this close to it
GROUND, RARE, FLOOR, WALL = (21, 25, 30), (42, 49, 58), (74, 86, 100), (150, 162, 175)
SOFT, BOMB, CAM = (226, 150, 60), (92, 200, 130), (90, 190, 230)


def read_world(conn, world: int):
    """[{"site", "positions"}] of every stored round on one map version, already in the map's current frame."""
    from integration.map_frames import to_current
    from integration.positions import decode_blob
    out = []
    for (mid,) in conn.execute("SELECT match_id FROM matches WHERE map_game_id = ?", (world,)).fetchall():
        sites = dict(conn.execute("SELECT round_number, site FROM rounds WHERE match_id = ?", (mid,)).fetchall())
        for name, text in conn.execute("SELECT metric_name, metric_text FROM derived_metrics WHERE match_id = ? "
                                       "AND metric_name LIKE 'round_%_positions'", (mid,)):
            pos = decode_blob(text)
            if pos:
                out.append({"site": sites.get(int(name.split("_")[1])) or "", "positions": to_current(pos, world)})
    return out


def steps_of(rounds):
    import numpy as np
    seg = [(a[1], a[2], a[3], b[1], b[2], b[3], i) for i, r in enumerate(rounds) for v in (r["positions"].get("players") or {}).values()
           for a, b in zip(v["pts"], v["pts"][1:]) if b[0] - a[0] < 1.2 and abs(a[1] - b[1]) + abs(a[2] - b[2]) < 5]
    return np.array(seg, dtype=np.float32).reshape(-1, 7)


def palette():
    """The plan's own colours and the steps between each two of them, so a picture is small and its colours exact."""
    from PIL import Image
    main = (GROUND, RARE, FLOOR, WALL, SOFT, BOMB, CAM)
    mixed = [tuple(round(p + (q - p) * k / 5) for p, q in zip(a, b)) for i, a in enumerate(main) for b in main[i + 1:]
             for k in range(1, 5)]
    im = Image.new("P", (1, 1))
    im.putpalette([v for c in (*main, *mixed) for v in c])
    return im


def draw_floor(steps, z, floors, objects, few: bool):
    """(picture, x of its left edge, y of its top edge) of one floor, or None when hardly anyone was on it."""
    import numpy as np
    from PIL import Image, ImageChops, ImageDraw, ImageFilter
    heights = np.array([f[0] for f in floors])
    near = lambda c: heights[np.abs(steps[:, c, None] - heights).argmin(axis=1)] == z
    on = steps[near(2) & near(5) & (np.abs(steps[:, 2] - z) < FLOOR_REACH) & (np.abs(steps[:, 5] - z) < FLOOR_REACH)]
    if len(on) < 200:
        return None
    cut = 0.0 if few else 0.05
    x0, x1 = np.percentile(on[:, 0], [cut, 100 - cut]) + (-3, 3)
    y0, y1 = np.percentile(on[:, 1], [cut, 100 - cut]) + (-3, 3)
    s = PX * OVER
    size = (int((x1 - x0) * PX) * OVER, int((y1 - y0) * PX) * OVER)
    at = lambda x, y: ((x - x0) * s, (y1 - y) * s)
    # in how many rounds someone was there: on a well-played map a place only one round reached is a stray sample
    visits = np.zeros((size[1], size[0]), dtype=np.uint16)
    r = BODY_M * s / 2
    played = np.unique(on[:, 6])
    for i in played:
        im = Image.new("L", size)
        d = ImageDraw.Draw(im)
        for a, b, _z, c, e, _z2, _i in on[on[:, 6] == i].tolist():
            p, q = at(a, b), at(c, e)
            d.line([p, q], fill=1, width=int(2 * r))
            d.ellipse([q[0] - r, q[1] - r, q[0] + r, q[1] + r], fill=1)
        visits += np.asarray(im)

    def region(least: int):
        im = Image.fromarray(np.where(visits >= least, 255, 0).astype(np.uint8))
        return im.filter(ImageFilter.GaussianBlur(0.08 * s)).point(lambda v: 255 if v > 127 else 0)
    walk = region(1 if few else 2)
    usual = walk if few else region(max(2, round(USUAL * len(played))))
    edge = ImageChops.subtract(walk.filter(ImageFilter.MaxFilter(2 * int(0.09 * s) + 1)), walk)
    out = Image.new("RGB", size, GROUND)
    out.paste(RARE, (0, 0), walk)
    out.paste(FLOOR, (0, 0), usual)
    out.paste(WALL, (0, 0), edge)
    d = ImageDraw.Draw(out)
    for kind, x, y, oz, a, b, c, e in objects:
        px, py = at(x, y)
        if not (0 <= px < size[0] and 0 <= py < size[1]):
            continue
        if kind == "surface" and abs(oz - z) < WALL_AT and abs(a) < 0.05 and abs(b) < 0.05:
            yaw = 2 * math.atan2(c, e)
            dx, dy = 0.45 * math.cos(yaw), 0.45 * math.sin(yaw)
            d.line([at(x - dx, y - dy), at(x + dx, y + dy)], fill=SOFT, width=int(0.14 * s))
        elif kind == "bomb" and heights[np.abs(heights - oz).argmin()] == z:
            r = 0.55 * s
            d.polygon([(px, py - r), (px + r, py), (px, py + r), (px - r, py)], fill=BOMB, outline=GROUND)
        elif kind == "cam" and heights[np.abs(heights - (oz - 2.6)).argmin()] == z:     # hung about 2.6 m up
            r = 0.4 * s
            d.ellipse([px - r, py - r, px + r, py + r], fill=CAM, outline=GROUND)
    return out.resize((size[0] // OVER, size[1] // OVER), Image.LANCZOS), float(x0), float(y1), len(on)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--objects", required=True)
    ap.add_argument("--db", required=True)
    ap.add_argument("--rooms")
    ap.add_argument("--out", default=str(REPO / "resources" / "floor_plans"))
    ap.add_argument("--maps", nargs="*")
    ap.add_argument("--part", default="0/1", help="k/n: only every n-th map, to share the work out; writes plans.k.json")
    a = ap.parse_args()
    from analysis import places
    from integration.floor_plans import INDEX, _safe
    from integration.map_frames import MAP_OF, shift_of
    from integration.walls import MAP_MARKERS
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    cat = json.loads(Path(a.objects).read_text(encoding="utf-8"))
    named = json.loads(Path(a.rooms).read_text(encoding="utf-8")) if a.rooms else {}
    by_map = collections.defaultdict(list)
    for w in cat:
        by_map[MAP_OF[int(w)]].append(w)
    k, n = map(int, a.part.split("/"))
    todo = [m for m in sorted(by_map, key=lambda m: -sum(cat[w]["rounds"] for w in by_map[m])) if not a.maps or m in a.maps][k::n]
    index = {}
    for m in todo:
        conn = sqlite3.connect(f"file:{Path(a.db).as_posix()}?mode=ro", uri=True)
        rounds, objects, seen, rooms = [], [], set(), collections.defaultdict(list)
        for w in sorted(by_map[m], key=lambda w: -int(w)):                    # the newest version first
            rounds += read_world(conn, int(w))
            sx, sy, sz = shift_of(int(w))
            for o in cat[w]["obj"]:
                kind, oid, x, y, z = o[0], int(o[1], 16), o[2] + sx, o[3] + sy, o[4] + sz
                spot = (kind, round(x * 2), round(y * 2), round(z * 2))
                if (kind == "cam" and oid in MAP_MARKERS) or spot in seen:
                    continue                                                  # two sites can share a bomb spot
                # bomb spots and cameras: only the newest version's that has them, and not a spot of a few odd rounds
                if kind != "surface" and (o[9] < 0.5 * cat[w]["rounds"] or any(q[0] == kind and q[-1] != w for q in objects)):
                    continue
                seen.add(spot)
                objects.append((kind, x, y, z, *o[5:9], w))
            for x, y, z, name in named.get(w, []):
                rooms[name].append((x + sx, y + sy, z + sz))
        steps = steps_of(rounds)
        if not len(steps):
            print(m, "no movement stored")
            continue
        floors = [(float(z), str(nm)) for z, nm in places.floors(rounds)]
        plans = []
        for z, nm in floors:
            got = draw_floor(steps, z, floors, [o[:8] for o in objects], few=len(rounds) < FEW)
            if got is None:
                continue
            im, left, top, count = got
            file = f"{_safe(m)}_{str(z).replace('.', '_').replace('-', 'm')}.png"
            im.quantize(palette=palette(), dither=0).save(out / file, optimize=True)
            plans.append({"floor": nm, "z": z, "transform": {"scale": 1 / PX, "rot": 0.0, "tx": left, "ty": top, "flip": False},
                          "file": file, "steps": count})
        labels = []
        for name, pts in rooms.items():
            if len(pts) >= 3 and not name.startswith("EXT"):
                x, y, z = (statistics.median(p[i] for p in pts) for i in range(3))
                x, y, z = min(pts, key=lambda p: math.dist(p, (x, y, z)))                  # a real spot, so it is inside
                labels.append({"name": name.split(" ", 1)[-1], "floor": name.split(" ", 1)[0], "kind": "room",
                               "x": x, "y": y, "z": min((f[0] for f in floors), key=lambda f: abs(f - (z - 1.0)))})
        index[m] = {"plans": plans, "rooms": labels, "rounds": len(rounds)}
        c = collections.Counter(o[0] for o in objects)
        print(f"{m}: {len(rounds)} rounds, {len(plans)} of {len(floors)} floors, {c['bomb']} bomb spots, {c['cam']} cameras, "
              f"{c['surface']} surfaces, {len(labels)} room names")
    (out / (INDEX if n == 1 else f"plans.{k}.json")).write_text(json.dumps({"drawn": True, "maps": index}, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
