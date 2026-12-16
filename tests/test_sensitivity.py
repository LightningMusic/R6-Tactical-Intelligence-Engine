"""The host's settings, SensBridge and the per-sensitivity results (integration/sensitivity.py, sens_results.py)."""
import json
import sqlite3
import urllib.request
from datetime import datetime
from types import SimpleNamespace

import pytest

from analysis import sens_results
from integration import sensitivity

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
