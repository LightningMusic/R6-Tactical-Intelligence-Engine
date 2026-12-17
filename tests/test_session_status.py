"""
The status popup: what it says, when it comes up by itself, and that matches played before Start are not lost.

2026-12-17: six ranked matches were played with the app open and no session running, and nothing said so.
"""
import sys
import time
import types
from pathlib import Path

import pytest

from app.session_status import BAD, GOOD, WARN, AutoRecord, Reminder, describe, idle_seconds, is_problem

ROOT = Path("C:/replays")
A, B, C = ROOT / "Match-A", ROOT / "Match-B", ROOT / "Match-C"


def test_the_night_nobody_pressed_start():
    r = Reminder()
    assert r.tick(False, ROOT, [A], session=False) is None          # app opened; A is from yesterday
    assert r.tick(True, ROOT, [A], session=False) == "game"
    assert r.tick(True, ROOT, [A], session=False) is None           # once, not every ten seconds
    assert r.tick(True, ROOT, [A, B], session=False) == "match"
    assert r.tick(True, ROOT, [A, B], session=False) is None
    assert r.tick(True, ROOT, [A, B, C], session=False) == "match"
    assert r.take_missed() == {B, C}                                # not A: it was there before
    assert r.take_missed() == set()


def test_quiet_while_a_session_runs_and_its_matches_are_not_missed():
    r = Reminder()
    r.tick(False, ROOT, [], session=False)
    assert r.tick(True, ROOT, [A], session=True) is None
    assert r.tick(True, ROOT, [A], session=False) is None           # stopped: the session already imported A
    assert r.missed == set()


def test_choosing_another_replay_folder_is_not_a_night_of_missed_matches():
    r = Reminder()
    r.tick(True, None, [], session=False)
    assert r.tick(True, ROOT, [A, B], session=False) is None
    assert r.missed == set()


def test_start_imports_the_missed_matches_but_not_old_ones(tmp_path, monkeypatch):
    for name in ("Match-old", "Match-missed"):
        (tmp_path / name).mkdir()
    try:
        import discord  # noqa: F401
    except ImportError:                                             # only the app's own environment has it
        monkeypatch.setitem(sys.modules, "integration.discord_capture",
                            types.SimpleNamespace(DiscordCapture=object))
    from app.session_manager import SessionManager
    m = SessionManager.__new__(SessionManager)
    m.replay_folder = tmp_path
    monkeypatch.setattr(m, "_start_background_sync", lambda: None)
    m.start_session(also_import={tmp_path / "Match-missed"})
    assert m._scan_match_folders() - m._snapshot == {tmp_path / "Match-missed"}
    m.start_session()
    assert m._scan_match_folders() - m._snapshot == set()


RUNNING = {"session": True, "obs_connected": True, "matches": 2, "discord": True, "free_gb": 90}


def test_recording_shows_the_time_obs_reports():
    level, headline, lines = describe({**RUNNING, "recording": {"active": True, "seconds": 2530, "mb": 812.4}})
    assert (level, headline) == (GOOD, "RECORDING  0:42:10")
    assert lines == ["812 MB recorded, 2 matches saved so far."]


@pytest.mark.parametrize("facts", [
    {"session": False, "obs_connected": True, "start_key": "Ctrl+F9"},
    {"session": False, "obs_connected": False},
    {**RUNNING, "recording": {"active": False}},                    # OBS stopped by itself
    {**RUNNING, "recording": None},                                 # OBS gone or stuck
])
def test_never_green_unless_obs_says_it_is_recording(facts):
    assert describe(facts)[0] == BAD


def test_no_session_says_how_to_start_and_what_is_still_saved():
    _, _, lines = describe({"session": False, "obs_connected": True, "start_key": "Ctrl+F9", "missed": 2})
    assert "Ctrl+F9" in lines[0] and "2 matches" in lines[1]


def test_discord_closed_or_a_full_stick_is_a_warning_and_problems_are_listed():
    ok = {**RUNNING, "recording": {"active": True, "seconds": 5, "mb": 1}}
    level, headline, lines = describe({**ok, "discord": False, "problems": [("21:04", "⚠ NO SOUND " + "x" * 300)]})
    assert level == WARN and headline.startswith("RECORDING") and "Discord" in lines[1]
    assert lines[2].startswith("21:04  ⚠ NO SOUND") and len(lines[2]) < 170
    assert describe({**ok, "free_gb": 4})[0] == WARN


def test_which_log_lines_count_as_problems():
    assert is_problem("  ⚠ NO SOUND in this match's comms audio") and is_problem("Failed to connect to OBS.")
    assert not is_problem("✓ OBS recording active.") and not is_problem("Session started. OBS recording.")


def _auto(steps):
    """Runs (minute, game_on, idle minutes, session, ready) through one AutoRecord."""
    a = AutoRecord()
    return a, [a.tick(m * 60, game, idle * 60, session, ready) for m, game, idle, session, ready in steps]


def test_starts_when_siege_is_played_and_stops_ten_minutes_after_it_closes():
    a = AutoRecord()
    assert a.tick(0, False, 0, False, True) is None
    assert a.tick(60, True, 0, False, True) == "start"
    a.started_it = True                                             # OBS confirmed it
    assert a.tick(70, True, 0, True, True) is None
    assert a.tick(80, False, 0, True, True) is None                 # closed, or crashed and coming back
    assert a.tick(600, False, 0, True, True) is None
    assert a.tick(671, False, 0, True, True) == "stop"
    assert a.tick(681, False, 0, True, True) is None                # once, while it saves


def test_siege_left_open_overnight_is_not_recorded_all_night():
    a = AutoRecord()
    a.started_it = True
    a.tick(0, True, 0, True, True)
    said = [(m, a.tick(m * 60, True, m * 60, True, True)) for m in range(1, 400)]
    assert [m for m, s in said if s == "stop"] == [39]              # 30 idle minutes, then the 10
    assert a.tick(30000, True, 20000, False, True) is None          # still away: no new session
    assert a.tick(30010, True, 1, False, True) == "start"           # back


def test_a_session_the_host_started_is_never_stopped_by_itself():
    a, said = _auto([(0, True, 0, True, True), (60, False, 60, True, True), (600, False, 600, True, True)])
    assert said == [None, None, None]


def test_pressing_stop_is_respected_until_siege_is_closed():
    a = AutoRecord()
    a.started_it = True
    a.stopped_by_host()
    assert a.tick(0, True, 0, False, True) is None
    assert a.tick(3600, True, 0, False, True) is None
    a.tick(3610, False, 0, False, True)
    assert a.tick(3620, True, 0, False, True) == "start"


def test_keeps_trying_when_obs_is_not_there_but_not_every_ten_seconds():
    a = AutoRecord()
    said = [a.tick(s, True, 0, False, False) for s in range(0, 900, 10)]
    assert said[0] == "connect" and said.count("connect") == 6      # 0, 1, 2, 3 minutes, then every 5
    assert a.tick(1000, True, 0, False, True) is None               # waits its turn even when ready again
    assert a.tick(1100, True, 0, False, True) == "start"


def test_an_automatic_session_says_teammates_are_off():
    rec = {"active": True, "seconds": 5, "mb": 1}
    _, _, lines = describe({**RUNNING, "recording": rec, "team": False, "start_key": "Ctrl+F9"})
    assert any("Teammates' recorders are off" in x and "Ctrl+F9" in x for x in lines)
    assert not any("Teammates" in x for x in describe({**RUNNING, "recording": rec, "team": True})[2])


def test_idle_time_is_a_sane_number():
    assert 0 <= idle_seconds() < 60 * 60 * 24 * 50


@pytest.mark.skipif(sys.platform != "win32", reason="Windows keys")
def test_the_key_reaches_the_app_and_is_released():
    import ctypes
    from app.global_hotkey import _WM_HOTKEY, GlobalHotkeys
    got = []
    keys = GlobalHotkeys(lambda: got.append("show"), lambda: got.append("start"))
    other = GlobalHotkeys(lambda: None, lambda: None)
    try:
        if keys.listen("Pause"):
            pytest.skip("another program holds this key")
        assert other.listen("Pause") == ["Pause", "Ctrl+Pause"]     # taken, and it says so
        for ident in (1, 2):                                        # what Windows posts; no key is really pressed
            ctypes.windll.user32.PostThreadMessageW(keys._thread_id, _WM_HOTKEY, ident, 0)
        for _ in range(40):
            if len(got) == 2:
                break
            time.sleep(0.05)
        assert got == ["show", "start"]
        assert keys.listen("Off") == []
        assert other.listen("Pause") == []                          # free again
    finally:
        keys.stop()
        other.stop()
