"""The host's settings, SensBridge and the per-sensitivity results (integration/sensitivity.py, sens_results.py)."""
import json
import math
import random
import sqlite3
import urllib.request
from datetime import datetime
from types import SimpleNamespace

import pytest

from analysis import aim_advice, sens_results
from integration import aim, pc_setup, sensitivity

ACCOUNT = "04a33600-0000-4000-8000-000000000001"
INI = """;comment before any section
[DISPLAY_SETTINGS]
DefaultFOV=60.000000
[INPUT]
RawInputMouseKeyboard={raw}
MouseSensitivity=50
MouseYawSensitivity={yaw}
MousePitchSensitivity=31
MouseSensitivityMultiplierUnit=0.020000
AimDownSightsMouse=50
ADSMouseUseSpecific=0
ADSMouseSensitivity1x=40
ADSMouseMultiplierUnit=0.020000
"""
needs_tool = pytest.mark.skipif(sensitivity.tool() is None, reason="SensBridge isn't in git")


def _ini(docs, account=ACCOUNT, yaw=31, raw=0):
    folder = docs / "My Games" / "Rainbow Six - Siege" / account
    folder.mkdir(parents=True)
    (folder / "GameSettings.ini").write_text(INI.format(yaw=yaw, raw=raw), encoding="utf-8")
    return folder / "GameSettings.ini"


@pytest.fixture
def pc(tmp_path, monkeypatch):
    monkeypatch.setattr(sensitivity, "_documents", lambda: [tmp_path / "docs"])
    monkeypatch.setattr("app.config.DATA_DIR", tmp_path)
    return tmp_path / "docs"


class _Db:
    def __init__(self, path):
        self.path = path
        with self.get_connection() as c:
            c.execute("CREATE TABLE derived_metrics (metric_id INTEGER PRIMARY KEY, match_id, metric_name, "
                      "metric_value, is_ai_generated, metric_text)")

    def get_connection(self):
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        return c


def _result(**kw):
    return SimpleNamespace(**{"match_id": 7, "recorder_profile": ACCOUNT, "recorder_name": "Me",
                              "played_at": "2026-12-16T20:00:00Z", **kw})


NOW = datetime(2026, 12, 16, 21, 0)


def test_reads_sieges_own_file(pc):
    s = sensitivity.read_siege(_ini(pc))
    assert (s["MouseYawSensitivity"], s["DefaultFOV"], s["RawInputMouseKeyboard"]) == (31, 60, 0)
    assert "MouseSensitivity" not in s
    assert sensitivity.ads_value(s) == 50
    assert sensitivity.ads_value({**s, "ADSMouseUseSpecific": 1}) == 40


def test_a_match_gets_the_recording_accounts_settings_not_another_players(pc, tmp_path):
    _ini(pc)
    _ini(pc, account="ffffffff-0000-4000-8000-000000000002", yaw=5)
    db = _Db(tmp_path / "m.db")
    assert sensitivity.stamp_matches(db, [_result()], now=NOW) == 1
    assert sensitivity.stamps(db)[7]["siege"]["MouseYawSensitivity"] == 31
    assert sensitivity.stamps(db)[7]["player"] == "Me"


@pytest.mark.parametrize("why", [dict(recorder_profile="someone-elses-pc"), dict(recorder_profile=None),
                                 dict(played_at="2026-12-14T20:00:00Z"), dict(played_at=None), dict(match_id=None)])
def test_a_match_is_not_stamped_when_its_settings_arent_known(pc, tmp_path, why):
    _ini(pc)
    assert sensitivity.stamp_matches(_Db(tmp_path / "m.db"), [_result(**why)], now=NOW) == 0


def test_a_stamp_is_never_replaced(pc, tmp_path):
    f, db = _ini(pc), _Db(tmp_path / "m.db")
    sensitivity.stamp_matches(db, [_result()], now=NOW)
    f.write_text(INI.format(yaw=12, raw=0), encoding="utf-8")
    assert sensitivity.stamp_matches(db, [_result()], now=NOW) == 0
    assert sensitivity.stamps(db)[7]["siege"]["MouseYawSensitivity"] == 31


def test_acceleration_only_matters_without_raw_input():
    setup = lambda accel, raw: {"acceleration": accel, "siege": {"RawInputMouseKeyboard": raw}}
    assert sensitivity.acceleration_risk(setup(True, 0))
    assert not sensitivity.acceleration_risk(setup(True, 1))
    assert not sensitivity.acceleration_risk(setup(False, 0))


@needs_tool
def test_dpi_is_kept_in_sensbridge_and_fills_in_earlier_stamps(pc, tmp_path):
    _ini(pc)
    db = _Db(tmp_path / "m.db")
    sensitivity.stamp_matches(db, [_result()], now=NOW)
    assert sensitivity.stamps(db)[7]["dpi"] is None
    with pytest.raises(ValueError):
        sensitivity.save_profile(sensitivity.current(), "fast")
    p = sensitivity.save_profile(sensitivity.current(), "800")
    assert (p["sens"], p["vsens"], p["dpi"], p["ads_value"]) == (31, 31, 800, 50)
    assert sensitivity.stamps(db)[7]["dpi"] == 800
    assert sensitivity.cm360(31, 0.02, 800) == pytest.approx(6.435, abs=0.01)


@needs_tool
def test_the_tool_opens_on_the_real_settings_and_only_on_this_pc(pc, monkeypatch):
    _ini(pc)
    monkeypatch.setattr(sensitivity, "_running", {})
    sensitivity.save_profile(sensitivity.current(), "800")
    url = sensitivity.open_tool(open_browser=False)
    assert url.startswith("http://127.0.0.1:")
    with urllib.request.urlopen(url + "api/active", timeout=5) as r:
        active = json.load(r)
    assert active["profile"]["sens"] == 31 and active["basis_cm360"] == pytest.approx(6.44, abs=0.005)
    with urllib.request.urlopen(url + "protolab.html", timeout=5) as r:
        assert b"Practice range" in r.read()


def test_rates_need_enough_to_go_on():
    row = sens_results.SensRow(None, rounds=20, aimed_shots=100, hits=20)
    assert row.hit_rate is None and row.rating is None and row.headshot_rate is None and not row.enough
    assert sens_results.SensRow(None, aimed_shots=400, hits=60).hit_rate == 0.15


# ── The sensitivity in a replay ──────────────────────────────────────────────

def _track(sens, speed=5.0, n=600, seed=1):
    """A player running and turning by whole mouse steps, 30 times a second."""
    rnd, yaw, out = random.Random(seed), 0.0, []
    for i in range(n):
        yaw += rnd.choice((-3, -2, -1, 1, 2, 3, 5, 9)) * sens * aim.STEP
        out.append((i / 30, i / 30 * speed, 0.0, 0.0, (yaw + 180) % 360 - 180))
    return out


@pytest.mark.parametrize("sens", [12, 25, 31, 50, 55, 85])
def test_reads_the_sensitivity_and_not_half_or_double_of_it(sens):
    assert aim.measure({"me": _track(sens)}) == {"me": sens}


def test_nothing_is_read_from_aiming_or_smooth_turning():
    smooth = [(i / 30, i / 6, 0.0, 0.0, 40 * math.sin(i / 17.3)) for i in range(600)]
    assert aim.measure({"slow": _track(31, speed=1.5), "few": _track(31, n=40), "smooth": smooth}) == {}


def test_a_matchs_sensitivity_is_the_one_most_rounds_agree_on():
    rounds = {1: {"Me": 85, "Foe": 10}, 2: {"me": 75}, 3: {"ME": 75}, 4: {"Foe": 10}}
    assert sens_results.match_sensitivity(rounds, {"me"}) == 75
    assert sens_results.match_sensitivity(rounds, {"nobody"}) is None


# ── Matching two PCs ─────────────────────────────────────────────────────────

def _pc(name="HOME", sens=31, dpi=800, accel=False, hz=144, top=144, **siege):
    return {"pc": name, "dpi": dpi, "acceleration": accel, "pointer_speed": 10, "mice": [{"name": "M", "dpi": dpi}],
            "display": {"max_hz": top}, "seen": "2026-12-16",
            "siege": {"MouseYawSensitivity": sens, "MousePitchSensitivity": sens, "AimDownSightsMouse": 50,
                      "XFactorAiming": 0.02, "RawInputMouseKeyboard": 1, "DefaultFOV": 60, "AspectRatio": 0,
                      "RefreshRate": hz, "WindowMode": 0, "VSync": 0, **siege}}


@needs_tool
def test_the_same_feel_becomes_the_right_number_for_each_mouse():
    home, school = _pc(sens=10, dpi=800), _pc("SCHOOL", sens=55, dpi=1600)
    feel = aim_advice.feel_of(home)
    assert aim_advice.plan(home, feel) == []
    change, = aim_advice.plan(school, feel)
    assert change.ini == {"MouseYawSensitivity": 5, "MousePitchSensitivity": 5}
    school["siege"].update(MouseYawSensitivity=5, MousePitchSensitivity=5)
    assert aim_advice.plan(school, feel) == []
    assert aim_advice.cm_of(school) == pytest.approx(aim_advice.cm_of(home))


@needs_tool
def test_suggestion_keeps_a_normal_feel_and_steps_toward_it_otherwise():
    feel, _why = aim_advice.suggest({"a": _pc(sens=10, dpi=400), "b": _pc("B", sens=12, dpi=400)})
    assert feel["from"] == "HOME" and feel["cm"] == pytest.approx(39.9, abs=0.1)
    feel, why = aim_advice.suggest({"a": _pc(sens=31, dpi=800)})
    assert feel["cm"] == pytest.approx(6.435 * aim_advice.STEP, abs=0.1) and "faster" in why
    assert aim_advice.suggest({"a": _pc(dpi=None)})[0] is None


def test_general_settings_are_fixed_without_knowing_the_dpi():
    bad = _pc(dpi=None, accel=True, hz=60, top=100, RawInputMouseKeyboard=0, VSync=1)
    changes = aim_advice.plan(bad, None)
    assert [c.ini for c in changes] == [{"RawInputMouseKeyboard": 1}, None, {"RefreshRate": 100}, {"VSync": 0}]
    assert aim_advice.plan(_pc(dpi=None), None) == []
    assert not any("refresh" in c.name for c in aim_advice.plan(_pc(hz=60, WindowMode=2), None))


def test_differences_lists_only_what_differs():
    rows = aim_advice.differences(_pc(), _pc("B", sens=55, RawInputMouseKeyboard=0))
    assert {r[0] for r in rows} - {"Mouse travel for a full turn"} == {"Sensitivity", "Raw mouse input"}


# ── Reading and writing a PC ─────────────────────────────────────────────────

@pytest.fixture
def quiet(monkeypatch):
    """No real mouse, monitor, Windows setting or Siege process is looked at or changed."""
    mouse = {"value": [6, 10, 1], "mice": [{"name": "Razer", "dpi": None}]}
    monkeypatch.setattr(pc_setup, "siege_running", lambda: False)
    monkeypatch.setattr(pc_setup, "display", lambda: {"hz": 100, "max_hz": 100})
    monkeypatch.setattr(pc_setup, "mice", lambda ask_dpi=True: mouse["mice"])
    monkeypatch.setattr(pc_setup, "_read_windows_mouse", lambda: mouse["value"])
    monkeypatch.setattr(pc_setup, "_windows_mouse", lambda *v: mouse.update(value=list(v)))
    return mouse


def test_setting_up_changes_only_the_named_lines_and_undo_restores_them(pc, quiet):
    f = _ini(pc)
    f.write_bytes(f.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    before = f.read_bytes()
    pc_setup.apply({"MouseYawSensitivity": 12, "DefaultFOV": 70}, acceleration_off=True)
    changed = [(a, b) for a, b in zip(before.split(b"\r\n"), f.read_bytes().split(b"\r\n")) if a != b]
    assert changed == [(b"DefaultFOV=60.000000", b"DefaultFOV=70.000000"),
                       (b"MouseYawSensitivity=31", b"MouseYawSensitivity=12")]
    assert quiet["value"] == [0, 0, 0] and pc_setup.can_undo()
    pc_setup.undo()
    assert f.read_bytes() == before and quiet["value"] == [6, 10, 1] and not pc_setup.can_undo()


def test_nothing_is_written_while_siege_is_open_or_when_a_line_is_missing(pc, quiet, monkeypatch):
    f = _ini(pc)
    before = f.read_bytes()
    with pytest.raises(ValueError, match="nothing was changed"):
        pc_setup.apply({"MouseYawSensitivity": 12, "NoSuchLine": 1}, acceleration_off=True)
    monkeypatch.setattr(pc_setup, "siege_running", lambda: True)
    with pytest.raises(ValueError, match="Close Siege"):
        pc_setup.apply({"MouseYawSensitivity": 12}, acceleration_off=True)
    assert f.read_bytes() == before and quiet["value"] == [6, 10, 1] and not pc_setup.can_undo()


@needs_tool
def test_a_pc_is_remembered_and_a_new_mouse_needs_its_own_dpi(pc, quiet):
    _ini(pc)
    quiet["mice"] = [{"name": "Razer", "dpi": 1600}]
    assert pc_setup.snapshot()["dpi"] == 1600
    quiet["mice"] = [{"name": "Razer", "dpi": None}]                    # asleep: the DPI it gave before still holds
    assert pc_setup.snapshot()["dpi"] == 1600
    quiet["mice"] = [{"name": "Other", "dpi": None}]
    assert pc_setup.snapshot()["dpi"] is None and pc_setup.snapshot()["mouse_changed"]
    pc_setup.set_dpi(pc_setup.snapshot(), "800")
    assert pc_setup.snapshot()["dpi"] == 800
    assert list(pc_setup.load()["pcs"]) == [sensitivity.pc_name()]


def test_razers_dpi_question_and_answer():
    ask = pc_setup.razer_request(0x1F)
    assert (len(ask), ask[1], ask[5], ask[6], ask[7], ask[88]) == (90, 0x1F, 7, 4, 0x85, 7 ^ 4 ^ 0x85)
    reply = bytearray(ask)
    reply[0], reply[9], reply[10] = 2, 0x06, 0x40
    assert pc_setup.razer_dpi(bytes(reply)) == 1600
    reply[0] = 4                                                        # no answer: the mouse is asleep
    assert pc_setup.razer_dpi(bytes(reply)) is None


def test_a_paper_slide_lands_on_the_usual_dpi():
    assert pc_setup.measured_dpi(-8950) == 800
    assert pc_setup.measured_dpi(11 * 1600) == 1600
    assert pc_setup.measured_dpi(11 * 700) == 700
