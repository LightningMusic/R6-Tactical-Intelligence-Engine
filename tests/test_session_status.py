"""
The status popup: what it says, when it comes up by itself, and that matches played before Start are not lost.

2026-12-17: six ranked matches were played with the app open and no session running, and nothing said so.
"""
import sys
import time
import types
from pathlib import Path

import pytest

from app.session_status import BAD, GOOD, WARN, Reminder, describe, is_problem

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
