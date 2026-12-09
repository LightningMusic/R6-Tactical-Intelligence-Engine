"""VOD vision fallback: parsing a VLM scoreboard reply + orchestrating a reconstruction.

The real VLM read needs a downloaded model, so it isn't exercised here; the deterministic parts are — the
JSON parser (tolerant of fences/prose) and reconstruct_from_vod with an injected fake reader and fake frames.
"""
from pathlib import Path

import pytest

import analysis  # noqa: F401 - ensure package import path
from integration import vod_vision as vv


def test_parse_scoreboard_plain_json():
    txt = '{"scoreboard": true, "our_score": 7, "their_score": 5, "players": [' \
          '{"name": "Elijah", "kills": 8, "deaths": 4, "assists": 1, "operator": "Thatcher", "team": "blue"}]}'
    d = vv.parse_scoreboard_json(txt)
    assert d is not None
    assert d["our_score"] == 7 and d["their_score"] == 5
    assert d["players"][0] == {"name": "Elijah", "kills": 8, "deaths": 4, "assists": 1,
                               "operator": "Thatcher", "team": "blue"}


def test_parse_scoreboard_with_markdown_fence_and_prose():
    txt = "Sure! Here is the scoreboard:\n```json\n" \
          '{"scoreboard": true, "our_score": 3, "their_score": 2, "players": ' \
          '[{"name": "A", "kills": 2}, {"name": "B", "kills": 1, "deaths": 2}]}\n```\nHope that helps.'
    d = vv.parse_scoreboard_json(txt)
    assert d is not None and len(d["players"]) == 2
    assert d["players"][0]["name"] == "A" and d["players"][1]["deaths"] == 2
    # missing numeric fields default to 0, not crash
    assert d["players"][0]["deaths"] == 0


def test_parse_rejects_non_scoreboard_and_junk():
    assert vv.parse_scoreboard_json('{"scoreboard": false}') is None
    assert vv.parse_scoreboard_json("not json at all") is None
    assert vv.parse_scoreboard_json('{"scoreboard": true, "players": []}') is None   # no usable players
    assert vv.parse_scoreboard_json("") is None


def test_merge_picks_final_scoreboard_by_total_score():
    early = {"our_score": 2, "their_score": 1, "players": [{"name": "x"}]}
    late = {"our_score": 7, "their_score": 6, "players": [{"name": "x"}]}
    merged = vv.merge_scoreboards([early, late])
    assert merged["our_score"] == 7 and merged["their_score"] == 6
    assert merged["frames_read"] == 2 and merged["confidence"] == "medium"


def test_merge_unions_players_across_frames_of_the_final_board():
    # two frames of the same final board, each clipping a different row; plus an earlier board to ignore
    a = {"our_score": 7, "their_score": 5, "players": [{"name": "P1"}, {"name": "P2"}]}   # missing P3
    b = {"our_score": 7, "their_score": 5, "players": [{"name": "P1"}, {"name": "P3"}]}   # missing P2
    earlier = {"our_score": 3, "their_score": 2, "players": [{"name": "PX"}]}
    merged = vv.merge_scoreboards([a, earlier, b])
    assert {p["name"] for p in merged["players"]} == {"P1", "P2", "P3"}   # unioned final board, PX ignored
    assert merged["our_score"] == 7 and merged["their_score"] == 5


def test_reconstruct_from_vod_with_injected_reader(tmp_path: Path, monkeypatch):
    vod = tmp_path / "2026-12-02 16-07-50.mp4"
    vod.write_bytes(b"not really video")   # exists; we stub frame grabbing so ffmpeg never runs

    # Fake 4 grabbed frames without touching ffmpeg.
    def fake_grab(vod_path, out_dir, interval_sec=20.0, at_seconds=None):
        return [(float(i * 20), Path(out_dir) / f"f{i}.png") for i in range(4)]
    monkeypatch.setattr(vv, "grab_frames", fake_grab)

    # Reader: two frames are scoreboards (one early, one final), two are not.
    def fake_read(path: Path):
        if path.name == "f1.png":
            return {"our_score": 3, "their_score": 2, "players": [{"name": "Elijah", "kills": 4, "deaths": 3}]}
        if path.name == "f3.png":
            return {"our_score": 7, "their_score": 5, "players": [{"name": "Elijah", "kills": 9, "deaths": 6}]}
        return None

    res = vv.reconstruct_from_vod(vod, model="qwen2-vl", out_dir=tmp_path / "frames", read_fn=fake_read)
    assert res["found"] is True
    assert res["frames_tried"] == 4 and res["frames_recognised"] == 2
    assert res["record"]["our_score"] == 7 and res["record"]["their_score"] == 5   # final one
    assert res["record"]["players"][0]["kills"] == 9


def test_reconstruct_reports_when_no_model_and_no_reader(tmp_path: Path):
    vod = tmp_path / "x.mp4"
    vod.write_bytes(b"v")
    res = vv.reconstruct_from_vod(vod, model="", out_dir=tmp_path / "frames")
    assert res["found"] is False and "vision model" in res["reason"]


def test_sample_biased_to_end_weights_the_tail():
    pts = vv._sample_biased_to_end(0.0, 100.0, 12)
    assert pts == sorted(pts)
    assert pts[0] >= 0.0 and pts[-1] <= 100.0
    # more samples in the last quarter (75-100) than in the first quarter (0-25)
    last_q = sum(1 for t in pts if t >= 75.0)
    first_q = sum(1 for t in pts if t <= 25.0)
    assert last_q > first_q


def _obs_video(folder: Path, dt, mtime) -> Path:
    import os
    p = folder / f"{dt:%Y-%m-%d %H-%M-%S}.mp4"
    p.write_bytes(b"x")
    os.utime(p, (mtime.timestamp(), mtime.timestamp()))
    return p


def test_recover_match_from_vod_targets_the_match_window(tmp_path: Path, monkeypatch):
    from datetime import datetime, timedelta
    from types import SimpleNamespace as NS

    base = datetime(2026, 12, 2, 16, 17, 5)
    _obs_video(tmp_path, base - timedelta(seconds=555), datetime.now())   # VOD opened 9m15s before round 1
    rounds = [NS(round_number=n, side="attack", outcome="win", site="B") for n in range(1, 4)]
    match = NS(match_id=1, datetime_played=base.isoformat(),
               recording_path=r"E:\old\x.mp4", rounds=rounds, map="Chalet")
    times = {n: (base + timedelta(minutes=4 * (n - 1))).isoformat() for n in range(1, 4)}

    sampled = {}

    def fake_grab(vod_path, out_dir, interval_sec=20.0, at_seconds=None):
        sampled["at"] = at_seconds
        return [(float(t), Path(out_dir) / f"f{i}.png") for i, t in enumerate(at_seconds or [])]
    monkeypatch.setattr(vv, "grab_frames", fake_grab)

    # only the latest sampled frame is a scoreboard (simulating the match-end board)
    def fake_read(path: Path):
        if path.name == f"f{len(sampled['at']) - 1}.png":
            return {"our_score": 7, "their_score": 3, "players": [{"name": "Elijah", "kills": 9, "deaths": 4}]}
        return None

    res = vv.recover_match_from_vod(match, times, tmp_path, model="qwen2.5vl:7b",
                                    read_fn=fake_read, out_dir=tmp_path / "fr", max_frames=10)
    assert res["found"] is True
    assert res["record"]["our_score"] == 7 and res["record"]["players"][0]["kills"] == 9
    assert res["vod"].endswith(".mp4")
    # window starts around round 1 (~555s into the VOD) and ends after the last round
    assert res["window"][0] == pytest.approx(555.0, abs=2.0)
    assert res["window"][1] > res["window"][0] + 230


def test_ensure_vision_ollama_uses_existing_when_model_present(monkeypatch):
    monkeypatch.setattr(vv, "model_available",
                        lambda url, model, timeout=20.0: url == "http://here:1" and model == "m")
    u, reason = vv.ensure_vision_ollama("m", url="http://here:1")
    assert u == "http://here:1" and reason == ""


def test_ensure_vision_ollama_reports_when_no_model():
    u, reason = vv.ensure_vision_ollama("", url="http://here:1")
    assert u is None and "no vision model" in reason


def test_parse_frame_reads_hud_and_killfeed():
    txt = ('{"scoreboard": false, "our_score": 3, "their_score": 2, "round": 6, "players": [], '
           '"killfeed": [{"killer":"BigSlime","victim":"Elijah","headshot":true,"killer_team":"orange"},'
           '{"killer":"James","victim":"Nomad","headshot":false,"killer_team":"blue"}]}')
    d = vv.parse_frame_json(txt)
    assert d["scoreboard"] is False and d["our_score"] == 3 and d["round"] == 6
    assert len(d["killfeed"]) == 2
    assert d["killfeed"][0]["killer"] == "BigSlime" and d["killfeed"][0]["headshot"] is True


def test_parse_frame_rejects_empty_frame():
    assert vv.parse_frame_json('{"scoreboard": false, "our_score": null, "players": [], "killfeed": []}') is None
    assert vv.parse_frame_json("junk") is None


def test_merge_killfeed_dedupes_across_frames():
    frames = [
        {"killfeed": [{"killer": "A", "victim": "B", "headshot": True}]},
        {"killfeed": [{"killer": "A", "victim": "B"}, {"killer": "C", "victim": "D"}]},  # A→B repeats
        {"killfeed": []},
    ]
    merged = vv.merge_killfeed(frames)
    assert [(k["killer"], k["victim"]) for k in merged] == [("A", "B"), ("C", "D")]
