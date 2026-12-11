"""Tests for picking the recording file a session is writing.

THE REGRESSION (2026-12-11): the recording file was resolved the instant StartRecord returned,
before OBS had created the new file, so "the newest file in the folder" was the PREVIOUS session's
recording. The session logged "Recording to: 2026-12-02 16-07-50.mp4" -- nine days stale -- and
the two matches packaged mid-session were cut from it and came out as pure digital silence, while
the one packaged at stop, by then from the right file, had real sound. The user's comms from the
match he talked most in were lost to it.
"""
import os
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest


def _touch(p: Path, mtime: float):
    p.write_bytes(b"x")
    os.utime(p, (mtime, mtime))


@pytest.fixture
def obs(tmp_path, monkeypatch):
    from integration import obs_controller as OC
    monkeypatch.setattr(OC, "RECORDINGS_DIR", tmp_path)
    return OC.OBSController.__new__(OC.OBSController), tmp_path


def test_without_since_the_newest_file_wins(obs):
    ctl, d = obs
    now = time.time()
    _touch(d / "2026-12-02 16-07-50.mp4", now - 9 * 86400)
    _touch(d / "2026-12-11 12-16-52.mp4", now)
    assert Path(ctl.get_active_recording_path()).name == "2026-12-11 12-16-52.mp4"


def test_the_previous_sessions_file_is_never_returned(obs):
    """Exactly 2026-12-11: StartRecord has returned but OBS has not created the new file yet, so
    the only file present is nine days old. It must NOT be taken for this session's recording."""
    ctl, d = obs
    started = time.time()
    _touch(d / "2026-12-02 16-07-50.mp4", started - 9 * 86400)
    assert ctl.get_active_recording_path(since=started) is None, \
        "None means 'not created yet, ask again' -- never the old file"


def test_once_obs_creates_the_file_it_is_found(obs):
    ctl, d = obs
    started = time.time()
    _touch(d / "2026-12-02 16-07-50.mp4", started - 9 * 86400)
    _touch(d / "2026-12-11 12-16-52.mp4", started + 2)
    assert Path(ctl.get_active_recording_path(since=started)).name == "2026-12-11 12-16-52.mp4"


def test_a_file_opened_a_moment_before_the_timestamp_still_counts(obs):
    """OBS can open the file a hair before our clock reading; a few seconds of slack keeps it."""
    ctl, d = obs
    started = time.time()
    _touch(d / "2026-12-11 12-16-52.mkv", started - 2)
    assert ctl.get_active_recording_path(since=started) is not None


# ── the session manager re-resolves at packaging time ─────────────────────────────────


def _manager():
    # session_manager imports discord_capture, which imports `discord` -- not installed in the test
    # environment (it also blocks test_local_regression and test_should_defer_transcription). A
    # stub is enough: nothing here touches Discord, and skipping would leave the fix untested.
    import sys
    import types
    sys.modules.setdefault("discord", types.ModuleType("discord"))
    from app.session_manager import SessionManager
    m = SessionManager.__new__(SessionManager)
    m.recording_path = None
    m.recording_started = None
    m.recording_resolver = None
    return m


def test_a_stale_path_is_replaced_before_packaging(tmp_path):
    """The path from session start was the old file; by the time a match finishes the real one
    exists, and packaging must use it."""
    started = time.time()
    old = tmp_path / "old.mp4"; _touch(old, started - 9 * 86400)
    new = tmp_path / "new.mp4"; _touch(new, started + 60)
    m = _manager()
    m.recording_path = old
    m.recording_started = started
    m.recording_resolver = lambda: str(new)
    assert m._current_recording() == new


def test_a_current_path_is_kept(tmp_path):
    started = time.time()
    cur = tmp_path / "cur.mp4"; _touch(cur, started + 1)
    m = _manager()
    m.recording_path = cur
    m.recording_started = started
    calls = []
    m.recording_resolver = lambda: calls.append(1) or "should-not-be-used"
    assert m._current_recording() == cur
    assert not calls, "no need to ask again when what we hold is already this session's file"


def test_a_missing_path_is_resolved(tmp_path):
    started = time.time()
    new = tmp_path / "new.mp4"; _touch(new, started + 5)
    m = _manager()
    m.recording_started = started
    m.recording_resolver = lambda: str(new)
    assert m._current_recording() == new


def test_a_resolver_that_fails_leaves_the_path_alone(tmp_path):
    m = _manager()
    m.recording_resolver = lambda: (_ for _ in ()).throw(RuntimeError("obs gone"))
    assert m._current_recording() is None


# ── the track layout: track 1 must always be a full mix ────────────────────────────────


def test_track_one_is_a_full_mix_so_a_single_track_recording_is_never_silent():
    """THE REGRESSION. The old layout put Discord ALONE on track 1. A fresh OBS profile recorded a
    single track (the live output is built in Simple mode before the profile is switched), so the
    file held Discord only -- and in a pug, where randoms talk through in-game voice, Discord was
    silent. Track 1 must carry every source."""
    from integration import obs_controller as OC
    assert OC.MIX_TRACK == 1
    assert OC.TRACK_LAYOUT["mix"] == 0, "stream 0 -- what a single-track file and ffmpeg's default hold"
    tracks = {OC.MIC_TRACK, OC.DISCORD_TRACK, OC.OTHER_TRACK}
    assert OC.MIX_TRACK not in tracks, "the mix is its own track, never shared with one stem"
    assert len(tracks) == 3, "each stem on a distinct track"


def test_every_stem_has_a_stream_index_matching_its_track():
    from integration import obs_controller as OC
    assert OC.TRACK_LAYOUT["self"] == OC.MIC_TRACK - 1
    assert OC.TRACK_LAYOUT["team"] == OC.DISCORD_TRACK - 1
    assert OC.TRACK_LAYOUT["other"] == OC.OTHER_TRACK - 1
    assert int(OC.REC_TRACKS_MASK) == 0b1111, "records tracks 1-4"


def test_old_recordings_keep_their_own_layout(tmp_path):
    """Recordings made under the old {"team":0,"self":1,"other":2} layout carry it in the layout
    file, so changing TRACK_LAYOUT must not re-map them."""
    import json
    from integration import obs_controller as OC
    f = tmp_path / "layouts.json"
    f.write_text(json.dumps([{"since": 1000.0, "layout": {"team": 0, "self": 1, "other": 2}}]))
    assert OC.track_layout_for(1001.0, path=f) == {"team": 0, "self": 1, "other": 2}
