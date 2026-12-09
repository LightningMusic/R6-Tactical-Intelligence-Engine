"""Coaching-lift: did the number a coaching cue targeted actually move after it was given?"""
from analysis import coaching as co


def _row(date, **metrics):
    return {"date": date, **metrics}


def test_lift_splits_before_after_and_computes_delta():
    series = [
        _row("2026-11-01T10:00:00", kost=0.40),
        _row("2026-11-05T10:00:00", kost=0.44),
        _row("2026-11-08T10:00:00", kost=0.42),      # cue given 2026-11-10
        _row("2026-11-12T10:00:00", kost=0.55),
        _row("2026-11-15T10:00:00", kost=0.57),
        _row("2026-11-18T10:00:00", kost=0.56),
    ]
    r = co.lift(series, "kost", "2026-11-10")
    assert r["n_before"] == 3 and r["n_after"] == 3
    assert round(r["before"], 2) == 0.42 and round(r["after"], 2) == 0.56
    assert round(r["delta"], 2) == 0.14 and r["meaningful"] is True


def test_lift_not_meaningful_with_thin_sample_or_tiny_move():
    thin = [_row("2026-11-01", kost=0.4), _row("2026-11-20", kost=0.9)]   # 1 before, 1 after
    assert co.lift(thin, "kost", "2026-11-10")["meaningful"] is False
    flat = [_row(f"2026-11-0{i}", kost=0.50) for i in range(1, 7)]
    assert co.lift(flat, "kost", "2026-11-04")["meaningful"] is False      # delta ~0


def test_cue_store_roundtrip(tmp_path):
    p = tmp_path / "cues.json"
    assert co.load_cues(p) == []
    c = co.add_cue("Elijah", "kost", "get into site faster", when="2026-11-10", path=p)
    assert c["id"] and c["player"] == "Elijah"
    cues = co.load_cues(p)
    assert len(cues) == 1 and cues[0]["metric"] == "kost"
    co.remove_cue(c["id"], path=p)
    assert co.load_cues(p) == []


def test_coaching_report_matches_cue_to_player_and_lift():
    series = {7: [_row("2026-11-01", kost=0.40), _row("2026-11-03", kost=0.41), _row("2026-11-05", kost=0.42),
                  _row("2026-11-12", kost=0.55), _row("2026-11-14", kost=0.56), _row("2026-11-16", kost=0.57)]}
    cues = [{"id": "a1", "player": "Elijah", "metric": "kost", "note": "site tempo", "date": "2026-11-10"}]
    rep = co.coaching_report(series, cues, name_to_pid={"elijah": 7})
    assert len(rep) == 1
    assert rep[0]["lift"]["meaningful"] is True and rep[0]["metric_label"] == "KOST"
    # a cue for an unknown player still returns a row, with an empty lift
    rep2 = co.coaching_report(series, [{"id": "b", "player": "Ghost", "metric": "kd", "note": "x", "date": "2026-11-10"}],
                              name_to_pid={"elijah": 7})
    assert rep2[0]["lift"]["n_before"] == 0 and rep2[0]["lift"]["delta"] is None
