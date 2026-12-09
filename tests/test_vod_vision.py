"""VOD vision fallback: parsing a VLM scoreboard reply + orchestrating a reconstruction.

The real VLM read needs a downloaded model, so it isn't exercised here; the deterministic parts are — the
JSON parser (tolerant of fences/prose) and reconstruct_from_vod with an injected fake reader and fake frames.
"""
from pathlib import Path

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
