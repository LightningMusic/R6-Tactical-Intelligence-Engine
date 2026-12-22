"""Step 5: the Stats tab's map (analysis/heatmap.py), the floor plans the app keeps (integration/floor_plans.py) and the
round replay the app writes out (analysis/replay_data.py, gui/replay_launch.py)."""
import json
import math
import re
import sqlite3
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from analysis import heatmap as H
from analysis.replay_data import round_data
from analysis.stats_page import Filters, PlayerRound, RoundFacts
from integration import floor_plans as F

CLIENT = Path(r"D:\R6_Archive\game_types_2026-12-17\matches_after.db")     # the stick's database, 2026-12-17


def still(x, y, z, t0=0.0, t1=120.0):
    return [[t0 + k, x, y, z, 90.0] for k in range(int(t1 - t0) + 1)]


def _map(positions, events, floors=((0.0, "1F"), (4.0, "2F"))):
    return H.MapData("Chalet", positions, events, list(floors), [])


def _round(players, n=1, match=7, map_name="Chalet"):
    return RoundFacts(match, None, map_name, "2F Office", "defense", True, "Scrim", None, players, round_number=n)


def _me(deaths=1, name="Elijah", op="Kaid"):
    return PlayerRound(20, name, op, kills=1, deaths=deaths)


POS = {(7, 1): {"died": {"LightningMusic6": 100.0, "Bad": 60.0, "Mate": 70.0},
                "players": {"LightningMusic6": {"team": 1, "pts": still(1, 2, 4.4)},
                            "Mate": {"team": 1, "pts": still(9, 9, 0.0)},
                            "Bad": {"team": 0, "pts": still(5, 5, 4.5)}}}}
EVENTS = {(7, 1): {"kills": [{"t": 60.0, "killer": "LightningMusic6", "victim": "Bad"},
                             {"t": 70.0, "killer": "LightningMusic6", "victim": "Mate"},          # a team kill
                             {"t": 100.0, "killer": "Bad2", "victim": "LightningMusic6"}]}}
ALIASES = {"elijah": {"lightningmusic6"}}


def test_a_death_and_a_kill_are_placed_where_the_player_was():
    pic = H.picture(_map(POS, EVENTS), [_round([_me()])], ALIASES)
    assert [(d.x, d.y, d.z, d.t, d.player, d.operator) for d in pic.deaths] == [(1, 2, 4.4, 100.0, "Elijah", "Kaid")]
    assert [(k.x, k.y, k.t) for k in pic.kills] == [(1, 2, 60.0)]                   # the team kill is left out
    assert len(pic.stood) == 100 and all(p == (1, 2, 4.4) for p in pic.stood)      # alive from 0 to 99 s
    assert H.by_floor(pic.deaths, [(0.0, "1F"), (4.0, "2F")]) == {"2F": 1}


def test_only_deaths_the_scoreboard_counts_are_placed():
    """The movement can say someone died when the scoreboard says they didn't; the page follows the scoreboard."""
    pic = H.picture(_map(POS, EVENTS), [_round([_me(deaths=0)])], ALIASES)
    assert pic.deaths == [] and len(pic.stood) == 121


def test_the_phase_picks_the_seconds():
    prep = H.picture(_map(POS, EVENTS), [_round([_me()])], ALIASES, phase="prep")
    action = H.picture(_map(POS, EVENTS), [_round([_me()])], ALIASES, phase="action")
    assert (len(prep.stood), len(action.stood)) == (45, 55)
    assert prep.deaths == [] and len(action.deaths) == 1 and len(action.kills) == 1


def test_rounds_without_movement_and_other_maps_are_counted_apart():
    pic = H.picture(_map(POS, EVENTS), [_round([_me()]), _round([_me()], n=2), _round([_me()], map_name="Villa")],
                    ALIASES)
    assert (pic.rounds, pic.without, len(pic.deaths)) == (1, 1, 1)


def test_a_player_who_isnt_in_the_movement_is_skipped_not_a_crash():
    pic = H.picture(_map(POS, EVENTS), [_round([_me(name="Nobody")])], ALIASES)
    assert (pic.rounds, pic.deaths, pic.kills, pic.stood) == (1, [], [], [])


def test_density_peaks_at_one_and_leaves_off_map_points_out():
    grid, cell = H.density([(1.0, 1.0)] * 5 + [(3.0, 1.0)] + [(500.0, 500.0)] * 50, (0, 0, 10, 10), cell=0.5)
    assert grid.shape == (21, 21) and grid.max() == pytest.approx(1.0)
    assert grid[2, 2] == pytest.approx(1.0) and grid[2, 6] < grid[2, 2]
    assert grid[:, -1].max() < 0.01 and grid[-1, :].max() < 0.01                  # nothing piled up on the far edges
    small, _ = H.density([(1.0, 1.0)], (0, 0, 4, 2), cell=0.5)                       # blur wider than the grid
    assert small.shape == (5, 9)


def test_one_stray_point_cant_shrink_the_map():
    pts = [(x, y) for x in range(50) for y in range(50)] + [(5000.0, -5000.0)]
    x0, y0, x1, y1 = H.extent(pts, margin=0)
    assert (x0, y0) == (0, 0) and x1 <= 49 and y1 <= 49


# -- floor plans ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("t", [{"scale": 0.1, "rot": 0.0, "tx": 49.9, "ty": -49.4, "flip": False},
                               {"scale": 0.08, "rot": 0.3, "tx": -5.0, "ty": 7.0, "flip": True}])
def test_a_plan_is_placed_the_way_the_rooms_page_places_it(t):
    """/rooms draws translate(tx, ty) · rotate(rot) · scale(scale·flip, −scale) in world space."""
    plan = F.Plan("Border", "2F", 4.0, t, Path("x.png"))
    px, py = 120.0, 340.0
    u, v = t["scale"] * (-1 if t["flip"] else 1) * px, -t["scale"] * py
    want = (t["tx"] + math.cos(t["rot"]) * u - math.sin(t["rot"]) * v, t["ty"] + math.sin(t["rot"]) * u + math.cos(t["rot"]) * v)
    assert plan.to_world(px, py) == pytest.approx(want)


def test_a_plan_is_found_by_the_floors_height_not_its_name():
    plans = F.MapPlans("Kanal", [F.Plan("Kanal", "2F", 7.5, {}, Path("a")), F.Plan("Kanal", "B?", 0.5, {}, Path("b"))])
    assert plans.for_floor(7.0).floor == "2F" and plans.for_floor(0.0).floor == "B?" and plans.for_floor(4.0) is None


class _Http:
    def __init__(self, fail=()):
        self.fail, self.asked = set(fail), []

    def get(self, url, headers, timeout):
        self.asked.append(url)
        assert headers == {"Authorization": "Bearer k"}
        path = url.split("/api/v1/")[1]
        ok = lambda body, ctype="application/json": NS(status_code=200, json=lambda: body, content=b"PNG" + path.encode(),
                                                        headers={"content-type": ctype})
        if any(f in path for f in self.fail):
            return NS(status_code=500)
        if path == "rooms/maps":
            return ok({"maps": [{"map": "Border"}, {"map": "Villa"}]})
        if path.startswith("rooms/scatter"):
            border = "Border" in path
            return ok({"floors": [{"name": "1F", "z": 0.0}, {"name": "2F", "z": 4.0}] if border else [{"name": "1F", "z": 0}],
                       "rooms": [{"name": "Armory", "floor": "2F", "x": 1, "y": 2, "z": 4}] if border else []})
        if path.startswith("rooms/backdrop/image"):
            return ok(None, "image/png")
        if path.startswith("rooms/backdrop"):
            has = "Border" in path and "2F" in path
            return ok({"has_image": has, "transform": {"scale": 0.1, "tx": 1, "ty": 2} if has else None})
        raise AssertionError(path)


def test_the_plans_are_copied_from_the_server_and_read_back(tmp_path):
    assert F.fetch(tmp_path, http=_Http(), url="https://srv/", key="k") == {"maps": 1, "plans": 1}
    got = F.load("Border", tmp_path)
    assert [(p.floor, p.z, p.image.read_bytes()[:3]) for p in got.plans] == [("2F", 4.0, b"PNG")]
    assert [r["name"] for r in got.rooms_near(4.0)] == ["Armory"] and got.rooms_near(-5.0) == []
    assert F.load("Villa", tmp_path).plans == [] and not F.stale(tmp_path)


def test_what_was_copied_stays_when_the_server_is_away(tmp_path):
    F.fetch(tmp_path, http=_Http(), url="https://srv", key="k")
    assert "error" in F.fetch(tmp_path, http=_Http(fail=["rooms/maps"]), url="https://srv", key="k")
    assert len(F.load("Border", tmp_path).plans) == 1
    F.fetch(tmp_path, http=_Http(fail=["Border"]), url="https://srv", key="k")      # one map failing keeps its copy
    assert len(F.load("Border", tmp_path).plans) == 1


# -- the round replay ----------------------------------------------------------------------------------

def _match():
    stats = [NS(player=NS(name="Elijah"), operator=NS(name="Kaid")), NS(player=NS(name="Bad"), operator=NS(name="Ash"))]
    return NS(match_id=7, map="Chalet", opponent_name="X", result="win", match_score=lambda: "7-3",
              rounds=[NS(round_number=1, site="2F Office", outcome="win", player_stats=stats)])


def test_enemies_are_shown_by_operator_and_never_by_name():
    d = round_data(_match(), 1, {"players": {"Elijah": {"team": 1, "pts": still(1, 2, 3, t1=2)},
                                             "Bad": {"team": 0, "pts": still(4, 5, 6, t1=2)}},
                                 "gadgets": [{"t": 3, "x": 0, "y": 0, "z": 0, "type": "Mat", "who": "Bad"}]},
                   {"elijah"}, {})
    by = {p["op"]: p for p in d["players"]}
    assert by["Kaid"]["name"] == "Elijah" and by["Ash"]["name"] == ""
    assert "Bad" not in json.dumps(d)


def test_the_app_writes_the_page_with_the_match_inside(tmp_path):
    from gui import replay_launch as RL
    data = {"match": {"map": "Chalet", "date": "2026-12-12"}, "rounds": {"1": {"note": "</script><b>"}},
            "floors": [], "plans": [], "start": {"round": 1, "t": 12.0}}
    page = RL.write_page(data, tmp_path).read_text(encoding="utf-8")
    embed = page.index("window.R6_EMBED=")
    assert embed < page.index("(function(){") and "</script><b>" not in page
    got = json.loads(re.search(r"window\.R6_EMBED=(.*?);</script>", page, re.S).group(1).replace("<\\/", "</"))
    assert got == data and "<title>Replay · Chalet 2026-12-12</title>" in page


def test_the_page_can_take_a_match_and_a_moment():
    page = (Path(__file__).resolve().parent.parent / "server" / "static" / "replay.html").read_text(encoding="utf-8")
    for hook in ("window.R6_EMBED", "URLSearchParams(location.search)", "START.t", "d.plans", "namedFloors(d.floors)"):
        assert hook in page


# -- the real matches ----------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def real(tmp_path_factory):
    if not CLIENT.exists():
        pytest.skip("the archived December 17 database is not on this PC")
    import shutil
    from analysis.dashboard_stats import team_name_aliases
    from analysis.stats_page import load_rounds
    from database.db_manager import DatabaseManager
    from database.repositories import Repository
    copy = tmp_path_factory.mktemp("heat") / "m.db"
    shutil.copyfile(CLIENT, copy)
    repo = Repository(DatabaseManager(copy))
    return NS(repo=repo, rounds=load_rounds(repo), aliases=team_name_aliases(repo), conn=sqlite3.connect(copy))


@pytest.mark.parametrize("map_name", ["Chalet", "Border"])
def test_the_map_never_shows_more_than_the_numbers_and_misses_little(real, map_name):
    from analysis.stats_page import select, summarize
    data = H.load_map(real.repo, map_name)
    for f in (Filters(map=map_name), Filters(map=map_name, player_id=20), Filters(map=map_name, side="defense")):
        chosen = select(real.rounds, f)
        pic, t = H.picture(data, chosen, real.aliases), summarize(chosen).total
        moving = [r for r in chosen if (r.match_id, r.round_number) in data.positions]
        deaths = sum(p.deaths for r in moving for p in r.players)
        kills = sum(p.feed_kills for r in moving for p in r.players)
        assert pic.rounds + pic.without == t.rounds
        assert len(pic.deaths) <= deaths and len(pic.deaths) >= 0.97 * deaths
        assert len(pic.kills) <= kills and len(pic.kills) >= 0.97 * kills


def test_a_real_round_replays_with_every_player_and_no_enemy_name(real):
    from gui import replay_launch as RL
    mid = next(m for (m, _n) in H.load_map(real.repo, "Chalet").positions)
    data = RL.match_page(real.repo, mid, plans_dir=Path("nowhere"))
    rd = next(iter(data["rounds"].values()))
    assert len(rd["players"]) >= 8 and all(p["pts"] for p in rd["players"])
    enemies = [p for p in rd["players"] if p["team"] != rd["our_team"]]
    assert enemies and all(p["name"] == "" and p["op"] for p in enemies)
    assert [n for _z, n in data["floors"]] == ["B", "1F", "2F"]


# -- the map on the page, and the server's replay ------------------------------------------------------

def test_the_map_draws_each_floor_and_keeps_one_button_a_floor(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from gui import map_view as MV
    monkeypatch.setattr(F, "folder", lambda: tmp_path)                     # no plans: drawn over where people walked
    monkeypatch.setattr(F, "drawn_folder", lambda: tmp_path)
    monkeypatch.setattr(F, "stale", lambda where=None: False)
    v = MV.MapView()
    v.resize(900, 700)
    data = _map(POS, EVENTS)
    data.walked = [(x / 2, y / 2, z) for x in range(40) for y in range(40) for z in (0.0, 4.4)]
    v._data["Chalet"] = (data, ALIASES)
    v.show_for("Chalet", [_round([_me()])])
    assert [b.text() for b in v.floor_group.buttons()] == ["1F · 0", "2F · 1"]
    assert v.floor_group.checkedId() == 1 and len(v.canvas.spots) == 1 and v.canvas.layers
    assert "1 of 1 deaths are on 2F" in v.legend.text() and "no floor plan" in v.legend.text()
    for what in range(3):
        v.show_box.setCurrentIndex(what)
        v.floor_group.button(0).click()
        v.floor_group.button(1).click()
    assert len(v.floor_group.buttons()) == 2 and v.canvas.spots == []       # time spent has no dots
    assert not v.canvas.grab().isNull()
    picked = []
    v.watch.connect(lambda *a: picked.append(a))
    v._watch(H.Spot(1, 2, 4.4, 100.0, 7, 1, "Elijah", "Kaid"))
    assert picked == [(7, 1, 100.0, [(0.0, "1F"), (4.0, "2F")])]
    v.show_for(None, [])
    assert v.canvas.bounds is None and v.floor_group.buttons() == []
    v.deleteLater()
    app.processEvents()


def test_the_servers_replay_names_the_floors_and_lists_the_plans(real, monkeypatch):
    from server.services import film, replay, rooms
    monkeypatch.setattr(replay, "get_match_repo", lambda: real.repo)
    monkeypatch.setattr(film, "_ours", lambda repo, mid: {"lightningmusic6"})
    monkeypatch.setattr(rooms, "backdrop_floors", lambda m: ["2F", "3F?"])
    monkeypatch.setattr(rooms, "get_backdrop", lambda m, f: {"transform": {"scale": 0.1}} if f == "2F" else None)
    replay._FLOORS.clear()
    mid = next(m for (m, _n) in H.load_map(real.repo, "Chalet").positions)
    drawn = replay._drawn("Chalet")                          # shipped in resources/floor_plans (step 11)
    monkeypatch.setattr(replay, "_drawn", lambda m: [])
    d = replay.replay_round(mid)
    assert [n for _z, n in d["floors"]] == ["B", "1F", "2F"]
    assert d["plans"] == [{"floor": "2F", "z": 4.5, "transform": {"scale": 0.1}}]
    assert d["rounds"] and d["match"]["map"] == "Chalet"

    # with the drawn plans: they come first, with the picture inside, and the lined-up 2F gives way to a drawn one
    assert drawn and all(p["src"].startswith("data:image/") and p["transform"] for p in drawn)
    monkeypatch.setattr(replay, "_drawn", lambda m: drawn)
    plans = replay.replay_round(mid)["plans"]
    assert plans[:len(drawn)] == drawn
    has_2f = any(p["z"] is not None and abs(p["z"] - 4.5) <= 1.5 for p in drawn)
    assert (len(plans) == len(drawn)) == has_2f
