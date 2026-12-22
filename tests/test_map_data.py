"""Step 11: the fixed map objects (integration/walls.py), a map's older version (integration/map_frames.py), and the floor
plans drawn from the replays (scripts/draw_floor_plans.py, integration/floor_plans.py)."""
import json
import math
import sqlite3
import struct

import pytest

from integration import floor_plans as F
from integration import map_frames as M
from integration import walls as W

CAM, BOMB = 0x725A7F58, 0x2959F6D0


def packet(oid, kind, xyz):
    head = W.OBJECT + struct.pack("<Q", oid) + b"\0" * 4 + struct.pack("<3f", *xyz) + struct.pack("<4f", 0, 0, 0, 1)
    return head + b"\0" * (57 - len(head)) + struct.pack("<I", kind) + b"\0" * 16


def test_cameras_and_bomb_spots_come_out_and_the_map_marker_doesnt():
    marker = 0x5EE463488D                                                   # Chalet's
    data = packet(1, CAM, (1, 2, 3)) + packet(marker, CAM, (0, 0, 0)) + packet(2, BOMB, (4, 5, 6)) + packet(2, BOMB, (4, 5, 6))
    assert [f[:4] for f in W.map_features(data)] == [("cam", 1, 2, 3), ("bomb", 4, 5, 6)]


def test_the_old_villa_lands_on_the_new_one_and_nothing_else_moves():
    def pos():
        return {"v": 1, "died": {"A": 9.0}, "players": {"A": {"team": 1, "pts": [[0.5, 3.57, -322.95, 4.6, None]]}},
                "walls": {"reinforcements": [{"t": 6.8, "x": 49.1, "y": -320.3, "z": 4.6}], "other": [["A7", 4.6]]},
                "gadgets": [{"t": 1.0, "x": -0.0, "y": 0.0, "z": 0.0}, {"t": 2.0, "x": 58.3, "y": -330.6, "z": 5.9}]}
    old = M.to_current(pos(), 88107330328)
    assert old["players"]["A"]["pts"] == [[0.5, 3.57, -22.95, 14.6, None]]
    assert old["walls"] == {"reinforcements": [{"t": 6.8, "x": 49.1, "y": -20.3, "z": 14.6}], "other": [["A7", 4.6]]}
    assert old["gadgets"] == [{"t": 1.0, "x": -0.0, "y": 0.0, "z": 0.0}, {"t": 2.0, "x": 58.3, "y": -30.6, "z": 15.9}]
    assert old["died"] == {"A": 9.0}
    for world in (409325881472, 407558616688, None):
        assert M.to_current(pos(), world) == pos()
    assert M.to_current(None, 88107330328) is None


def test_a_stored_match_on_the_old_villa_is_read_in_the_new_ones_place(tmp_path):
    from analysis.match_builder import load_round_positions
    from integration.positions import encode
    path = tmp_path / "m.db"
    conn = sqlite3.connect(path)
    conn.executescript("CREATE TABLE matches (match_id INTEGER, map_game_id INTEGER);"
                       "CREATE TABLE derived_metrics (match_id INTEGER, metric_name TEXT, metric_text TEXT);")
    blob = encode({"v": 1, "players": {"A": {"team": 1, "pts": [[0.0, 1.0, -300.0, 4.0, None]]}}})
    for mid, world in ((1, 88107330328), (2, 409325881472)):
        conn.execute("INSERT INTO matches VALUES (?, ?)", (mid, world))
        conn.execute("INSERT INTO derived_metrics VALUES (?, 'round_3_positions', ?)", (mid, blob))
    conn.commit()
    conn.close()

    class DB:
        def get_connection(self):
            return sqlite3.connect(path)
    at = lambda mid: load_round_positions(DB(), mid)[3]["players"]["A"]["pts"][0][1:4]
    assert at(1) == [1.0, 0.0, 14.0] and at(2) == [1.0, -300.0, 4.0]


SHIPPED = json.loads((F.drawn_folder() / F.INDEX).read_text(encoding="utf-8"))["maps"]


def test_every_map_with_replays_has_a_shipped_plan():
    assert set(SHIPPED) == set(M.MAP_OF.values())


@pytest.mark.parametrize("name", sorted(SHIPPED))
def test_a_shipped_plan_opens_and_its_rooms_are_on_it(name, tmp_path, monkeypatch):
    from PIL import Image
    monkeypatch.setattr(F, "folder", lambda: tmp_path)
    got = F.load(name)
    assert got.plans and len(got.plans) == len(SHIPPED[name]["plans"]) and all(p.drawn for p in got.plans)
    heights = sorted(p.z for p in got.plans)
    assert all(b - a > F.SAME_FLOOR_M for a, b in zip(heights, heights[1:]))
    boxes = {}
    for p in got.plans:
        with Image.open(p.image) as im:
            boxes[p.z] = (p.to_world(0, im.height), p.to_world(im.width, 0))
    for r in got.rooms:
        (x0, y0), (x1, y1) = boxes[min(boxes, key=lambda z: abs(z - r["z"]))]
        assert x0 < r["x"] < x1 and y0 < r["y"] < y1, r


def _folder(where, drawn, floors, rooms):
    where.mkdir()
    for z in floors:
        (where / f"{z}.png").write_bytes(b"x")
    plans = [{"floor": f"{z}", "z": z, "transform": {"scale": 0.1}, "file": f"{z}.png"} for z in floors]
    (where / F.INDEX).write_text(json.dumps({"drawn": drawn, "maps": {"Chalet": {"plans": plans, "rooms": rooms}}}))
    return where


def test_drawn_plans_come_first_and_a_lined_up_one_fills_the_gap(tmp_path, monkeypatch):
    a = _folder(tmp_path / "drawn", True, [0.0, 4.5], [{"name": "Office", "z": 4.5}])
    b = _folder(tmp_path / "lined", False, [0.5, 9.0], [])
    monkeypatch.setattr(F, "drawn_folder", lambda: a)
    monkeypatch.setattr(F, "folder", lambda: b)
    got = F.load("Chalet")
    assert [(p.z, p.drawn) for p in got.plans] == [(0.0, True), (4.5, True), (9.0, False)]
    assert [r["name"] for r in got.rooms] == ["Office"]
    (b / F.INDEX).write_text(json.dumps({"maps": {"Chalet": {"rooms": [{"name": "Mine", "z": 0.0}]}}}))
    assert [r["name"] for r in F.load("Chalet").rooms] == ["Mine"]            # the host's own names win


def test_the_stats_map_shows_the_drawn_plan_with_its_room_names(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from types import SimpleNamespace as NS
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from analysis import heatmap as H
    from gui import map_view as MV
    monkeypatch.setattr(F, "folder", lambda: tmp_path)
    monkeypatch.setattr(F, "stale", lambda where=None: False)
    v = MV.MapView()
    v.resize(900, 700)
    floors = [(p["z"], p["floor"]) for p in SHIPPED["Chalet"]["plans"]]
    pts = [[k * 1.0, 0.0, 0.0, 4.5, 0.0] for k in range(100)]
    data = H.MapData("Chalet", {(7, 1): {"players": {"A": {"team": 1, "pts": pts}}, "died": {}}}, {}, floors,
                     [(x, y, z) for x in range(20) for y in range(20) for z, _n in floors])
    v._data["Chalet"] = (data, {})
    v.show_for("Chalet", [NS(map="Chalet", match_id=7, round_number=1, players=[])])
    for i in range(len(floors)):
        v.floor_group.button(i).click()
        assert v.canvas.plan.drawn and v.canvas.plan_image is not None and v.canvas.rooms
        assert "bomb spots" in v.legend.text() and "no floor plan" not in v.legend.text()
    assert not v.canvas.grab().isNull()
    v.deleteLater()
    app.processEvents()
