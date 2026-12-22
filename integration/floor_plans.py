"""
integration/floor_plans.py

The floor plans the app draws heatmaps and replays on. Two kinds:
  * drawn      made from the replays by scripts/draw_floor_plans.py and shipped with the app (resources/floor_plans).
               They are in the replay's own coordinates, so they can't be out of line, and they come first.
  * lined up   a picture the host placed by hand on the server's /rooms page, copied to data/floor_plans. Used for a floor
               with no drawn plan: the ones checked against the game's own room names sat about 6 m off.
Rooms the host named on /rooms win over the names that came with a drawn plan. A floor with neither kind is drawn over
where players have walked.

Placement: a picture's pixel (px, py) is at world (x, y) = (tx, ty) + R(rot) · (scale·(−1 if flip else 1)·px, −scale·py).
Floors are matched by height, not by name, because the app and the server learn floor names from different matches.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlencode

INDEX = "plans.json"
SAME_FLOOR_M = 1.5            # a plan belongs to the floor whose height is this close
OLD_AFTER_S = 7 * 86400       # copies older than this are fetched again when the server can be reached


@dataclass
class Plan:
    map: str
    floor: str                # the server's name for it
    z: Optional[float]        # that floor's height
    transform: dict
    image: Path
    drawn: bool = False       # made from the replays, not a picture lined up by hand

    def to_world(self, px: float, py: float) -> tuple[float, float]:
        t = self.transform
        s = float(t.get("scale") or 1.0)
        a = float(t.get("rot") or 0.0)
        u, v = s * (-1 if t.get("flip") else 1) * px, -s * py
        return (float(t.get("tx") or 0) + math.cos(a) * u - math.sin(a) * v,
                float(t.get("ty") or 0) + math.sin(a) * u + math.cos(a) * v)


@dataclass
class MapPlans:
    map: str
    plans: list[Plan] = field(default_factory=list)
    rooms: list[dict] = field(default_factory=list)       # labelled rooms: {name, floor, kind, x, y, z}

    def for_floor(self, z: float) -> Optional[Plan]:
        """The plan of the floor at height z, if one was lined up."""
        near = [p for p in self.plans if p.z is not None and abs(p.z - z) <= SAME_FLOOR_M]
        return min(near, key=lambda p: abs(p.z - z)) if near else None

    def rooms_near(self, z: float) -> list[dict]:
        return [r for r in self.rooms if r.get("z") is not None and abs(float(r["z"]) - z) <= SAME_FLOOR_M + 1.0]


def folder() -> Path:
    from app.config import DATA_DIR
    return DATA_DIR / "floor_plans"


def drawn_folder() -> Path:
    """Where the plans shipped with the app are, in a build and in a checkout."""
    from app.config import BASE_DIR, BUNDLE_DIR
    for root in (BUNDLE_DIR, BASE_DIR, Path(__file__).resolve().parent.parent):
        if (Path(root) / "resources" / "floor_plans" / INDEX).exists():
            return Path(root) / "resources" / "floor_plans"
    return Path(BASE_DIR) / "resources" / "floor_plans"


def _index(where: Path) -> dict:
    try:
        return json.loads((where / INDEX).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def load(map_name: str, where: Optional[Path] = None) -> MapPlans:
    """The map's plans and room names. `where`: only what that folder holds; left out, the shipped plans and the copies
    from the server together."""
    if where is None:
        drawn, lined = load(map_name, drawn_folder()), load(map_name, folder())
        extra = [p for p in lined.plans if p.z is None or drawn.for_floor(p.z) is None]
        return MapPlans(map_name, drawn.plans + extra, lined.rooms or drawn.rooms)
    index = _index(where)
    entry = (index.get("maps") or {}).get(map_name) or {}
    plans = [Plan(map_name, p["floor"], p.get("z"), p["transform"], where / p["file"], bool(index.get("drawn")))
             for p in entry.get("plans") or [] if p.get("transform") and (where / p.get("file", "")).exists()]
    return MapPlans(map_name, plans, list(entry.get("rooms") or []))


def fetched_at(where: Optional[Path] = None) -> Optional[float]:
    return _index(where or folder()).get("fetched")


def stale(where: Optional[Path] = None) -> bool:
    when = fetched_at(where)
    return when is None or time.time() - when > OLD_AFTER_S


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in name).strip("_") or "x"


def fetch(where: Optional[Path] = None, http: Any = None, url: Optional[str] = None,
          key: Optional[str] = None) -> dict:
    """Copies every lined-up plan from the server. Returns {"maps": n, "plans": n} or {"error": why}. What was
    copied before stays when the server can't be reached or a map fails."""
    where = where or folder()
    if url is None or key is None:
        from app.config import settings
        from app.uploader import resolve_api_key
        url, key = url or settings.SERVER_URL, key or resolve_api_key()
    if not url or not key:
        return {"error": "No server is set up in Settings."}
    if http is None:
        import requests as http
    base, auth = url.rstrip("/"), {"Authorization": f"Bearer {key}"}

    def get(path: str, **q):
        r = http.get(f"{base}/api/v1/{path}" + (f"?{urlencode(q)}" if q else ""), headers=auth, timeout=60)
        if r.status_code != 200:
            raise RuntimeError(f"{path}: the server said {r.status_code}")
        return r

    try:
        maps = [m["map"] for m in get("rooms/maps").json().get("maps") or []]
    except Exception as e:                                       # noqa: BLE001 - offline is normal
        return {"error": f"Couldn't reach the server ({e})."}
    where.mkdir(parents=True, exist_ok=True)
    index = _index(where)
    known = index.setdefault("maps", {})
    count = 0
    for name in maps:
        try:
            scatter = get("rooms/scatter", map=name).json()
            heights = {f["name"]: f.get("z") for f in scatter.get("floors") or []}
            plans = []
            for floor, z in heights.items():
                bd = get("rooms/backdrop", map=name, floor=floor).json()
                if not bd.get("transform"):
                    continue
                img = get("rooms/backdrop/image", map=name, floor=floor)
                kind = (img.headers.get("content-type") or "").split("/")[-1].split(";")[0] or "png"
                file = f"{_safe(name)}_{_safe(floor)}.{'jpg' if kind == 'jpeg' else kind}"
                (where / file).write_bytes(img.content)
                plans.append({"floor": floor, "z": z, "transform": bd["transform"], "file": file})
            rooms = [r for r in scatter.get("rooms") or [] if r.get("name")]
            if plans or rooms:
                known[name] = {"plans": plans, "rooms": rooms}
                count += len(plans)
            else:
                known.pop(name, None)
        except Exception as e:                                   # noqa: BLE001 - one map must not stop the rest
            print(f"[FloorPlans] {name}: {e}")
    index["fetched"] = time.time()
    (where / INDEX).write_text(json.dumps(index, indent=1), encoding="utf-8")
    return {"maps": sum(1 for v in known.values() if v.get("plans")), "plans": count}
