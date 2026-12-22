"""
integration/map_frames.py

Which map each replay "world id" is, and how an older version's coordinates line up with the newest version's.

A re-released map gets a new id. Checked on every map with replays of two versions (docs/RESEARCH_FINDINGS.md, "Map
state and map data"): Coastline, Kanal, Outback, Oregon, Skyscraper, Plane and Yacht kept their coordinates; Villa's old
version sits 300 m south of the new one and 10 m lower. So that one is moved, and rounds of both land on one picture.
"""
from __future__ import annotations

from typing import Optional

MAP_OF: dict[int, str] = {
    413779563590: "Bank", 407987100456: "Border", 419965653950: "Calypso Casino", 407558616688: "Chalet",
    407193663917: "Clubhouse", 42090092951: "Coastline", 436375283234: "Coastline", 418126004176: "Consulate",
    453996545976: "Favela", 398899676157: "Fortress", 237873412352: "House", 413845419788: "Kafe Dostoyevsky",
    1460220617: "Kanal", 441408792952: "Kanal", 417890697769: "Lair", 418119057546: "Nighthaven Labs",
    231702797556: "Oregon", 434715462383: "Oregon", 362605108559: "Outback", 441825219764: "Outback",
    2609218856: "Plane", 459939189294: "Plane", 276279025182: "Skyscraper", 423767322185: "Skyscraper",
    430788891316: "Theme Park", 53627213396: "Tower", 88107330328: "Villa", 409325881472: "Villa",
    408127340483: "Yacht", 454336658645: "Yacht",
}
SHIFT: dict[int, tuple[float, float, float]] = {88107330328: (0.0, 300.0, 10.0)}


def shift_of(world: Optional[int]) -> tuple[float, float, float]:
    """What to add to this version's coordinates to get the newest version's."""
    return SHIFT.get(int(world or 0), (0.0, 0.0, 0.0))


def to_current(positions: dict, world: Optional[int]) -> dict:
    """One round's decoded positions moved into the newest version's coordinates (in place; returned as well)."""
    dx, dy, dz = shift_of(world)
    if not (dx or dy or dz) or not positions:
        return positions

    def move(v) -> None:
        if isinstance(v, dict):
            x, y, z = v.get("x"), v.get("y"), v.get("z")
            if x is not None and y is not None and (x or y or z):          # 0,0,0 is "not known", not a place
                v["x"], v["y"] = round(x + dx, 2), round(y + dy, 2)
                if z is not None:
                    v["z"] = round(z + dz, 2)
            for k, inner in v.items():
                if k == "pts":
                    for p in inner:
                        p[1], p[2], p[3] = round(p[1] + dx, 2), round(p[2] + dy, 2), round(p[3] + dz, 2)
                else:
                    move(inner)
        elif isinstance(v, list):
            for inner in v:
                move(inner)

    move(positions)
    return positions
