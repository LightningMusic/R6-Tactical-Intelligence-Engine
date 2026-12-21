"""
The map in the Stats tab: the rounds the filters pick, drawn on the chosen map's floor plan. Where our players died,
where they stood when they got a kill, or where they spent the round, one floor at a time. The numbers come from
analysis/heatmap.py; the floor plans are drawn from the replays and shipped with the app (integration/floor_plans.py).
A map with no plan is drawn over everywhere anyone has walked on it, which shows its rooms.

Hover a dot to see whose death or kill it was; double-click it to open that round's replay at that moment.
"""
from __future__ import annotations

import threading
from typing import Callable, Optional

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QTransform
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QHBoxLayout, QLabel, QPushButton, QToolTip, QVBoxLayout,
                               QWidget)

from analysis import heatmap as H

SHOW = [("Where we died", "deaths"), ("Where we got kills", "kills"), ("Where we spent the round", "stood")]
WHEN = [("Whole round", "round"), ("Prep phase", "prep"), ("Action phase", "action")]
DOTS_UP_TO = 600                    # above this many, dots only hide the heat
HEIGHT = 560


def _floor_index(floors: list, z: float) -> int:
    return min(range(len(floors)), key=lambda i: abs(floors[i][0] - z)) if floors else 0


def _ramp(grid, colour: tuple[int, int, int], bright: tuple[int, int, int], top_alpha: int, floor_v: float = 0.03,
          gamma: float = 0.6):
    """A float grid (0..1, row 0 = lowest y) as a picture: see-through where it is 0, `colour` rising to `bright`."""
    import numpy as np
    v = np.clip(grid, 0, 1) ** gamma
    img = np.zeros(grid.shape + (4,), dtype=np.uint8)
    for i in range(3):
        img[..., i] = (colour[i] + (bright[i] - colour[i]) * v).astype(np.uint8)
    img[..., 3] = np.where(grid < floor_v, 0, 40 + (top_alpha - 40) * v).astype(np.uint8)
    h, w = grid.shape
    return QImage(np.ascontiguousarray(img).data, w, h, 4 * w, QImage.Format.Format_RGBA8888).copy()


class MapCanvas(QWidget):
    picked = Signal(object)                                     # a heatmap.Spot, double-clicked

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setMinimumHeight(HEIGHT)
        self.setMouseTracking(True)
        self.bounds: Optional[tuple] = None                     # world box to fit
        self.plan = None                                        # floor_plans.Plan
        self.plan_image: Optional[QImage] = None
        self.layers: list[tuple[QImage, tuple, float]] = []      # (picture, (x0, y0), cell) drawn in this order
        self.spots: list = []
        self.rooms: list[dict] = []
        self.message = ""
        self._zoom, self._pan, self._drag = 1.0, QPointF(0, 0), None

    def fit(self) -> None:
        self._zoom, self._pan = 1.0, QPointF(0, 0)
        self.update()

    def view(self) -> QTransform:
        """World metres to the widget's pixels, y up."""
        if not self.bounds:
            return QTransform()
        x0, y0, x1, y1 = self.bounds
        pad = 16
        s = min((self.width() - 2 * pad) / max(1.0, x1 - x0), (self.height() - 2 * pad) / max(1.0, y1 - y0)) * self._zoom
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        return QTransform(s, 0, 0, -s, self.width() / 2 + self._pan.x() - s * cx, self.height() / 2 + self._pan.y() + s * cy)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#15191e"))
        if not self.bounds:
            p.setPen(QColor("#9aa4ae"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.message or "Nothing to draw.")
            return
        view = self.view()
        if self.plan is not None and self.plan_image is not None:
            t = self.plan.transform
            import math
            sc, a, f = float(t.get("scale") or 1), float(t.get("rot") or 0), (-1 if t.get("flip") else 1)
            img_to_world = QTransform(math.cos(a) * sc * f, math.sin(a) * sc * f, math.sin(a) * sc, -math.cos(a) * sc,
                                      float(t.get("tx") or 0), float(t.get("ty") or 0))
            p.setTransform(img_to_world * view)
            p.setOpacity(1.0 if self.plan.drawn else 0.6)
            p.drawImage(0, 0, self.plan_image)
            p.setOpacity(1.0)
        for image, (x0, y0), cell in self.layers:
            p.setTransform(QTransform(cell, 0, 0, cell, x0, y0) * view)
            p.setOpacity(0.65 if self.plan is not None and self.plan.drawn else 1.0)       # the walls show through
            p.drawImage(0, 0, image)
        p.setOpacity(1.0)
        p.resetTransform()
        p.setFont(QFont(self.font().family(), 8))
        for colour, dx, dy in ((QColor(0, 0, 0, 190), 1, 1), (QColor(240, 244, 248, 220), 0, 0)):      # a shadow, then the name
            p.setPen(colour)
            for r in self.rooms:
                at = view.map(QPointF(float(r["x"]), float(r["y"])))
                p.drawText(QRectF(at.x() - 60 + dx, at.y() - 8 + dy, 120, 16), Qt.AlignmentFlag.AlignCenter, str(r["name"]))
        if len(self.spots) <= DOTS_UP_TO:
            p.setPen(QPen(QColor(20, 20, 20, 200), 1.2))
            p.setBrush(QColor(255, 255, 255, 215))
            for s in self.spots:
                p.drawEllipse(view.map(QPointF(s.x, s.y)), 3.2, 3.2)

    def _spot_at(self, pos: QPointF):
        if not self.spots or len(self.spots) > DOTS_UP_TO:
            return None
        view = self.view()
        best = min(self.spots, key=lambda s: (view.map(QPointF(s.x, s.y)) - pos).manhattanLength())
        return best if (view.map(QPointF(best.x, best.y)) - pos).manhattanLength() <= 9 else None

    def mouseMoveEvent(self, e) -> None:
        if self._drag is not None:
            self._pan += e.position() - self._drag
            self._drag = e.position()
            self.update()
            return
        s = self._spot_at(e.position())
        if s is None:
            QToolTip.hideText()
            return
        clock = (f"{int(H.PREP_S - s.t)} s left in prep" if s.t < H.PREP_S else
                 f"{int(s.t - H.PREP_S) // 60}:{int(s.t - H.PREP_S) % 60:02d} into the action")
        QToolTip.showText(e.globalPosition().toPoint(),
                          f"{s.player} on {s.operator}, round {s.round_number}, {clock}\nDouble-click to watch it", self)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag = e.position()

    def mouseReleaseEvent(self, _e) -> None:
        self._drag = None

    def mouseDoubleClickEvent(self, e) -> None:
        s = self._spot_at(e.position())
        if s is not None:
            self.picked.emit(s)
        else:
            self.fit()

    def wheelEvent(self, e) -> None:
        step = 1.15 if e.angleDelta().y() > 0 else 1 / 1.15
        new = max(0.5, min(12.0, self._zoom * step))
        at = e.position() - QPointF(self.width() / 2, self.height() / 2)
        self._pan = at - (at - self._pan) * (new / self._zoom)        # keep the point under the mouse still
        self._zoom = new
        self.update()


class MapView(QWidget):
    _loaded = Signal(str, object)                               # map, (MapData, aliases) or the error
    _plans_fetched = Signal(object)
    watch = Signal(int, int, float, object)                     # match, round, seconds into it, the map's floors

    def __init__(self, parent: Optional[QWidget] = None, make_repo: Optional[Callable] = None):
        super().__init__(parent)
        self._make_repo = make_repo
        self._data: dict[str, tuple] = {}                       # map -> (MapData, aliases)
        self._loading: set[str] = set()
        self._map: Optional[str] = None
        self._chosen: list = []
        self._floor = 0
        self._plans = None
        self._plan_images: dict[str, QImage] = {}
        self._backgrounds: dict[tuple, tuple] = {}
        self._walked_map, self._walked_split = None, []
        self._floor_names: list = []
        self._fetching = False
        self._asked_server = False
        self._loaded.connect(self._on_loaded)
        self._plans_fetched.connect(self._on_plans_fetched)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        title = QLabel("Map")
        title.setStyleSheet("font-size: 16px; font-weight: bold;")
        outer.addWidget(title)
        row = QHBoxLayout()
        self.show_box, self.when_box = QComboBox(), QComboBox()
        for box, items in ((self.show_box, SHOW), (self.when_box, WHEN)):
            for text, data in items:
                box.addItem(text, data)
            box.currentIndexChanged.connect(lambda _i: self._redraw())
            row.addWidget(box)
        self.floor_row = QHBoxLayout()
        self.floor_row.setSpacing(4)
        row.addLayout(self.floor_row)
        self.floor_group = QButtonGroup(self)
        self.floor_group.setExclusive(True)
        self.floor_group.idClicked.connect(self._pick_floor)
        row.addStretch()
        self.plans_button = QPushButton("Get floor plans from the server")
        self.plans_button.clicked.connect(lambda _c=False: self.fetch_plans())
        row.addWidget(self.plans_button)
        outer.addLayout(row)
        self.legend = QLabel("")
        self.legend.setWordWrap(True)
        self.legend.setStyleSheet("color: #aaa;")
        outer.addWidget(self.legend)
        self.canvas = MapCanvas()
        self.canvas.picked.connect(self._watch)
        outer.addWidget(self.canvas)
        self.show_for(None, [])

    # ── What to draw ──────────────────────────────────────

    def forget(self) -> None:
        """The matches changed: read the maps again when next shown."""
        self._data.clear()
        self._backgrounds.clear()
        self._walked_map = None

    def show_for(self, map_name: Optional[str], chosen: list) -> None:
        """The rounds the Stats filters picked, on `map_name` (None: no map chosen)."""
        new_map = map_name != self._map
        self._map, self._chosen = map_name, chosen
        if new_map:
            self._floor = -1
            self._plans = None
            self._plan_images.clear()
        if map_name is None:
            self._set_floors([])
            self.legend.setText("")
            self.canvas.bounds, self.canvas.message = None, "Pick a map in the filters above to see these rounds on it."
            self.canvas.update()
            return
        if map_name not in self._data:
            self.canvas.bounds, self.canvas.message = None, f"Reading every round on {map_name}…"
            self.canvas.update()
            self._load(map_name)
            return
        self._redraw()

    def _load(self, map_name: str) -> None:
        if map_name in self._loading:
            return
        self._loading.add(map_name)

        def work() -> None:
            try:
                from analysis.dashboard_stats import team_name_aliases
                if self._make_repo:
                    repo = self._make_repo()
                else:
                    from database.repositories import Repository
                    repo = Repository()
                result = (H.load_map(repo, map_name), team_name_aliases(repo))
            except Exception as e:                              # noqa: BLE001 - shown on the page
                result = e
            try:
                self._loaded.emit(map_name, result)
            except RuntimeError:                                # the page was closed meanwhile
                pass

        threading.Thread(target=work, daemon=True, name="MapLoad").start()

    def _on_loaded(self, map_name: str, result) -> None:
        self._loading.discard(map_name)
        if isinstance(result, Exception):
            if map_name == self._map:
                self.canvas.bounds, self.canvas.message = None, f"Couldn't read the rounds on {map_name}: {result}"
                self.canvas.update()
            return
        self._data[map_name] = result
        if map_name == self._map:
            self._redraw()

    def _map_plans(self):
        if self._plans is None or self._plans.map != self._map:
            from integration import floor_plans
            try:
                self._plans = floor_plans.load(self._map)
            except Exception:
                self._plans = floor_plans.MapPlans(self._map)
            if not self._plans.plans and not self._asked_server:
                self._asked_server = True                       # once a run: the server may simply be away
                try:
                    if floor_plans.stale():
                        self.fetch_plans(quiet=True)
                except Exception:
                    pass
        return self._plans

    def _set_floors(self, floors: list, counts: Optional[list] = None) -> None:
        """One button a floor, with how many of the shown deaths or kills are on it. Rebuilt only for another map."""
        if len(self.floor_group.buttons()) != len(floors) or self._floor_names != floors:
            for b in self.floor_group.buttons():
                self.floor_group.removeButton(b)
                self.floor_row.removeWidget(b)
                b.setParent(None)
                b.deleteLater()
            for i in range(len(floors)):
                b = QPushButton()
                b.setCheckable(True)
                self.floor_group.addButton(b, i)
                self.floor_row.addWidget(b)
            self._floor_names = list(floors)
        names = [n for _z, n in floors]
        for i, (z, name) in enumerate(floors):
            b = self.floor_group.button(i)
            text = name if names.count(name) == 1 else f"{name} ({z:g} m)"
            b.setText(text + (f" · {counts[i]}" if counts else ""))
            b.setChecked(i == self._floor)

    def _pick_floor(self, i: int) -> None:
        self._floor = i
        self.canvas.fit()
        self._redraw()

    def _redraw(self) -> None:
        if self._map is None or self._map not in self._data:
            return
        data, aliases = self._data[self._map]
        what, phase = self.show_box.currentData(), self.when_box.currentData()
        pic = H.picture(data, self._chosen, aliases, phase)
        floors = data.floors or [(0.0, "")]
        points = pic.of(what)
        z_of = (lambda s: s.z) if what != "stood" else (lambda s: s[2])
        counts = [0] * len(floors)
        for s in points:
            counts[_floor_index(floors, z_of(s))] += 1
        walked_on = self._walked(data, floors)
        if not 0 <= self._floor < len(floors):
            self._floor = max(range(len(floors)), key=lambda i: (counts[i], len(walked_on[i])))
        shown_counts = counts if what != "stood" else None
        self._set_floors(floors if len(floors) > 1 else [], shown_counts)
        z = floors[self._floor][0]
        on = [s for s in points if _floor_index(floors, z_of(s)) == self._floor]
        walked = walked_on[self._floor]
        bounds = H.extent(walked) or H.extent([(s.x, s.y) if what != "stood" else s for s in on])
        plans = self._map_plans()
        plan = plans.for_floor(z) if plans else None
        c = self.canvas
        c.bounds, c.plan, c.plan_image, c.layers, c.message = bounds, plan, None, [], ""
        if plan is not None:
            key = str(plan.image)
            if key not in self._plan_images:
                self._plan_images[key] = QImage(key)
            c.plan_image = self._plan_images[key] if not self._plan_images[key].isNull() else None
        if bounds:
            x0, y0 = bounds[0], bounds[1]
            if c.plan_image is None:
                key = (self._map, self._floor)
                if key not in self._backgrounds:
                    grid, cell = H.density([(q[0], q[1]) for q in walked], bounds, cell=0.5, blur_m=0.6)
                    self._backgrounds[key] = (_ramp(grid, (70, 80, 92), (150, 162, 175), 150, 0.01), (x0, y0), cell)
                c.layers.append(self._backgrounds[key])
            xy = [(s.x, s.y) for s in on] if what != "stood" else [(s[0], s[1]) for s in on]
            if xy:
                grid, cell = H.density(xy, bounds, cell=0.5, blur_m=1.6 if what != "stood" else 1.0)
                c.layers.append((_ramp(grid, (200, 70, 20), (255, 225, 120), 235, 0.02 if what == "stood" else 0.03,
                                       0.4 if what == "stood" else 0.6), (x0, y0), cell))
        else:
            c.message = "No movement is stored for these rounds."
        c.spots = on if what != "stood" else []
        c.rooms = plans.rooms_near(z) if plans and (plan is None or plan.drawn) else []   # a picture has its own names
        c.update()
        self.legend.setText(self._legend(what, pic, len(on), floors[self._floor][1], plan, plans))

    def _walked(self, data, floors: list) -> list[list]:
        """Everywhere anyone walked on the map, split by floor (worked out once a map)."""
        if self._walked_map is not data:
            split: list[list] = [[] for _ in floors]
            for q in data.walked:
                split[_floor_index(floors, q[2])].append(q)
            self._walked_map, self._walked_split = data, split
        return self._walked_split

    def _legend(self, what: str, pic, here: int, floor: str, plan, plans) -> str:
        total = len(pic.of(what))
        if not pic.rounds:
            return "None of these rounds was stored with the players' movement."
        lead = {"deaths": f"{here} of {total} deaths are on {floor or 'this floor'}",
                "kills": f"{here} of {total} kills were made from {floor or 'this floor'}",
                "stood": f"Where the time went on {floor or 'this floor'}"}[what]
        text = (f"{lead}, from {pic.rounds} round{'s' * (pic.rounds != 1)}. Brighter is more. ")
        if what != "stood" and here <= DOTS_UP_TO:
            text += "Hover a dot to see whose it was; double-click it to watch that round. "
        if pic.without:
            text += f"{pic.without} round{'s have' if pic.without != 1 else ' has'} no movement stored, so they aren't here. "
        if plan is not None and plan.drawn:
            text += "Green diamonds are bomb spots, blue dots security cameras, orange lines breakable walls and doorways. "
        if plan is None:
            text += ("There's no floor plan for this floor yet, so it's drawn over everywhere anyone walked. "
                     if plans and plans.plans else
                     "This map has no floor plan yet, so it's drawn over everywhere anyone walked. ")
        return text + "Scroll to zoom, drag to move, double-click empty space to fit."

    # ── Floor plans and the replay ────────────────────────

    def fetch_plans(self, quiet: bool = False) -> None:
        if self._fetching:
            return
        self._fetching = True
        self.plans_button.setEnabled(False)
        self.plans_button.setText("Getting floor plans…")

        def work() -> None:
            try:
                from integration import floor_plans
                result = floor_plans.fetch()
            except Exception as e:                              # noqa: BLE001 - shown on the page
                result = {"error": str(e)}
            result["quiet"] = quiet
            try:
                self._plans_fetched.emit(result)
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True, name="FloorPlans").start()

    def _on_plans_fetched(self, result: dict) -> None:
        self._fetching = False
        self.plans_button.setEnabled(True)
        self.plans_button.setText("Get floor plans from the server")
        if "error" in result:
            if not result.get("quiet"):
                self.plans_button.setToolTip(result["error"])
                self.legend.setText(f"{result['error']} The maps still work; they're drawn without a plan.")
            return
        self.plans_button.setToolTip(f"{result['plans']} floor plans on {result['maps']} maps, copied to this app.")
        self._plans = None
        self._plan_images.clear()
        self._redraw()

    def _watch(self, spot) -> None:
        floors = self._data.get(self._map, (None,))[0]
        self.watch.emit(spot.match_id, spot.round_number, spot.t, floors.floors if floors else None)
