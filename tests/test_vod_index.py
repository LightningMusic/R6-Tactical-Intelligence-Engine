"""VOD index: placing a match's rounds and deaths inside the game VOD.

Uses synthetic OBS-named empty files (recording_segments reads only the filename and mtime), so no real
video is needed. Covers exact vs. estimated round starts, filename-based (drive-agnostic) VOD lookup, and
the moment list.
"""
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS

from analysis.vod_index import build_vod_index, round_start_epochs


def _round(n, side="attack", outcome="loss", site="B"):
    return NS(round_number=n, side=side, outcome=outcome, site=site)


def _iso(dt):
    return dt.isoformat()


def _match(dt, rounds, recording_path=None):
    return NS(match_id=1, datetime_played=_iso(dt), recording_path=recording_path, rounds=rounds, map="Chalet")


def _obs_file(folder: Path, dt: datetime, mtime: datetime) -> Path:
    p = folder / f"{dt:%Y-%m-%d %H-%M-%S}.mp4"
    p.write_bytes(b"x")
    import os
    os.utime(p, (mtime.timestamp(), mtime.timestamp()))
    return p


def test_round_start_epochs_exact_when_times_given():
    base = datetime(2026, 12, 2, 16, 17, 5)
    rounds = [_round(n) for n in range(1, 4)]
    times = {n: _iso(base + timedelta(minutes=3 * (n - 1))) for n in range(1, 4)}
    starts = round_start_epochs(_match(base, rounds), times, events={})
    assert set(starts) == {1, 2, 3}
    assert all(approx is False for _, approx in starts.values())
    # exact deltas preserved
    assert round(starts[2][0] - starts[1][0]) == 180
    assert round(starts[3][0] - starts[2][0]) == 180


def test_round_start_epochs_estimated_anchors_first_round_exactly():
    base = datetime(2026, 12, 2, 16, 17, 5)
    rounds = [_round(n) for n in range(1, 5)]
    # two kills per round so the content model has something to measure
    events = {n: {"kills": [{"t": 60.0}, {"t": 110.0}]} for n in range(1, 5)}
    starts = round_start_epochs(_match(base, rounds), {}, events)
    # round 1 == the match datetime (exact); the rest are estimates, strictly later and flagged approx
    assert starts[1] == (base.timestamp(), False)
    assert all(starts[n][1] is True for n in (2, 3, 4))
    epochs = [starts[n][0] for n in (1, 2, 3, 4)]
    assert epochs == sorted(epochs) and len(set(epochs)) == 4


def test_build_vod_index_places_rounds_and_deaths(tmp_path: Path):
    base = datetime(2026, 12, 2, 16, 17, 5)
    # one video opened 9m15s before the match, still being written (recent mtime)
    vod_start = base - timedelta(seconds=555)
    _obs_file(tmp_path, vod_start, datetime.now())
    rounds = [_round(1, side="attack", outcome="win"), _round(2, side="defense", outcome="loss")]
    times = {1: _iso(base), 2: _iso(base + timedelta(minutes=4))}
    events = {
        1: {"kills": [{"t": 70.0, "killer": "Them1", "victim": "Me1", "opening": True, "headshot": True},
                      {"t": 95.0, "killer": "Me2", "victim": "Them1"}],
            "plant_completed": True, "plant_clock": "1:09"},
        2: {"kills": [{"t": 40.0, "killer": "Them2", "victim": "Me1"}]},
    }
    idx = build_vod_index(_match(base, rounds, recording_path=r"E:\old\drive\x.mp4"),
                          round_times=times, recordings_dir=tmp_path, events=events,
                          ours={"me1", "me2"}, display={"me1": "Elijah", "me2": "James"})
    assert idx["found"] is True and idx["approx_any"] is False
    kinds = [m["kind"] for m in idx["moments"]]
    assert kinds.count("round") == 2
    assert "your_death" in kinds and "your_kill" in kinds and "plant" in kinds

    r1 = next(m for m in idx["moments"] if m["round"] == 1 and m["kind"] == "round")
    assert r1["offset_sec"] == 555.0 and r1["offset_hms"] == "9:15"

    death = next(m for m in idx["moments"] if m["kind"] == "your_death")
    assert death["label"].startswith("Elijah died — Them1")   # our name shown, enemy as-is
    # the death is 70s into round 1 -> 555 + 70 = 625s into the file
    assert death["offset_sec"] == 625.0
    kill = next(m for m in idx["moments"] if m["kind"] == "your_kill")
    assert kill["label"].startswith("James killed Them1")


def test_build_vod_index_name_of_renders_operators_and_op_username(tmp_path: Path):
    base = datetime(2026, 12, 2, 16, 17, 5)
    _obs_file(tmp_path, base - timedelta(seconds=555), datetime.now())
    rounds = [_round(1, side="attack", outcome="win")]
    times = {1: _iso(base)}
    events = {1: {"kills": [{"t": 70.0, "killer": "Them1", "victim": "Me1"},
                            {"t": 95.0, "killer": "Me2", "victim": "Them1"}]}}

    # enemies -> operator only; teammates -> "operator - username"
    ops = {("me1"): "Thatcher", ("me2"): "Thermite", ("them1"): "Ace"}

    def name_of(rn, user):
        u = str(user).lower()
        if u in {"me1", "me2"}:
            return f"{ops[u]} - {user}"
        return ops.get(u, user)

    idx = build_vod_index(_match(base, rounds), round_times=times, recordings_dir=tmp_path,
                          events=events, ours={"me1", "me2"}, name_of=name_of)
    death = next(m for m in idx["moments"] if m["kind"] == "your_death")
    assert death["label"].startswith("Thatcher - Me1 died — Ace")      # teammate op-username, enemy op
    kill = next(m for m in idx["moments"] if m["kind"] == "your_kill")
    assert kill["label"].startswith("Thermite - Me2 killed Ace")


def test_build_vod_index_all_kills_lists_every_kill(tmp_path: Path):
    base = datetime(2026, 12, 2, 16, 17, 5)
    _obs_video(tmp_path, base - timedelta(seconds=555), datetime.now())
    rounds = [_round(1, side="attack", outcome="win")]
    times = {1: _iso(base)}
    events = {1: {"kills": [
        {"t": 70.0, "killer": "Them1", "victim": "Me1"},     # enemy kills our player
        {"t": 95.0, "killer": "Me2", "victim": "Them1"},     # our player kills enemy
        {"t": 110.0, "killer": "Them2", "victim": "Them3"},  # enemy-on-enemy edge: still listed as a plain kill
    ]}}
    idx = build_vod_index(_match(base, rounds), round_times=times, recordings_dir=tmp_path,
                          events=events, ours={"me1", "me2"}, all_kills=True)
    kill_moments = [m for m in idx["moments"] if m["kind"] in ("kill", "your_kill", "your_death")]
    assert len(kill_moments) == 3                                   # every kill listed, both teams
    labels = [m["label"] for m in kill_moments]
    assert any("Them1 killed Me1" in l for l in labels)
    assert any("Me2 killed Them1" in l for l in labels)
    kinds = {m["kind"] for m in kill_moments}
    assert {"your_death", "your_kill", "kill"} <= kinds


def _obs_video(folder: Path, dt, mtime) -> Path:
    import os
    p = folder / f"{dt:%Y-%m-%d %H-%M-%S}.mp4"
    p.write_bytes(b"x")
    os.utime(p, (mtime.timestamp(), mtime.timestamp()))
    return p


def test_build_vod_index_reports_when_no_recordings(tmp_path: Path):
    base = datetime(2026, 12, 2, 16, 17, 5)
    idx = build_vod_index(_match(base, [_round(1)]), round_times={1: _iso(base)},
                          recordings_dir=tmp_path, events={})
    assert idx["found"] is False and "no recordings" in idx["reason"]


def test_build_vod_index_skips_rounds_outside_any_recording(tmp_path: Path):
    base = datetime(2026, 12, 2, 16, 17, 5)
    # a recording that starts AFTER the match and runs later: the match's rounds fall outside it
    _obs_file(tmp_path, base + timedelta(hours=2), datetime.now())
    idx = build_vod_index(_match(base, [_round(1)]), round_times={1: _iso(base)},
                          recordings_dir=tmp_path, events={})
    # a recording exists, so found is True, but no round lands inside it
    assert idx["found"] is True
    assert idx["moments"] == []
