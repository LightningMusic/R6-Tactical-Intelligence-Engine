"""Shot data is stored as its own round_<n>_shots metric, NOT inside the positions blob.

That separation is the whole point of these tests: the replay's ammo stream decodes on rounds whose
movement stream doesn't, and most stored rounds have no positions at all, so keeping shots inside
the positions blob silently threw most of the shot history away.
"""
import sqlite3
from types import SimpleNamespace as NS

from analysis.match_builder import load_round_positions, load_round_shots, save_round_shots


def _db(path):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE derived_metrics (match_id int, metric_name text, metric_value int, "
              "is_ai_generated int, metric_text text)")
    c.commit()
    c.close()
    return NS(get_connection=lambda: sqlite3.connect(path))


SHOTS = {"players": {"Elijah": {"shots": 40, "reloads": 2, "reload_after": [20, 18],
                               "by_elimination": True}},
         "players_resolved": 5, "total_shots": 180,
         "other_side": {"shots": 140, "reloads": 7, "reload_after": [20, 18]}}


def test_round_trips_through_the_database(tmp_path):
    db = _db(tmp_path / "m.db")
    save_round_shots(db, 7, 3, SHOTS)
    out = load_round_shots(db, 7)
    assert out == {3: SHOTS}


def test_shots_do_not_need_a_positions_blob(tmp_path):
    """The case that matters: a round with no positions must still carry its shots."""
    db = _db(tmp_path / "m.db")
    save_round_shots(db, 7, 1, SHOTS)
    assert load_round_positions(db, 7) == {}, "no positions stored for this round"
    assert 1 in load_round_shots(db, 7), "and the shots survive anyway"


def test_saving_twice_replaces_rather_than_duplicates(tmp_path):
    db = _db(tmp_path / "m.db")
    save_round_shots(db, 7, 2, SHOTS)
    save_round_shots(db, 7, 2, {"players": {}, "total_shots": 1})
    out = load_round_shots(db, 7)
    assert out[2]["total_shots"] == 1
    with db.get_connection() as conn:
        n = conn.execute("SELECT COUNT(*) FROM derived_metrics WHERE metric_name = 'round_2_shots'").fetchone()[0]
    assert n == 1


def test_a_round_never_decoded_is_absent_not_empty(tmp_path):
    """Absent means NOT MEASURED. It must not arrive as a zeroed row that reads as "nobody fired"."""
    db = _db(tmp_path / "m.db")
    save_round_shots(db, 7, 1, SHOTS)
    out = load_round_shots(db, 7)
    assert 2 not in out
    assert load_round_shots(db, 99) == {}


def test_other_matches_are_not_mixed_in(tmp_path):
    db = _db(tmp_path / "m.db")
    save_round_shots(db, 1, 1, SHOTS)
    save_round_shots(db, 2, 1, {"players": {}, "total_shots": 9})
    assert load_round_shots(db, 1)[1]["total_shots"] == 180
    assert load_round_shots(db, 2)[1]["total_shots"] == 9


def test_dashboard_loader_reads_the_metric(tmp_path):
    """The leaderboard column reads the same metric, in one query across every match on the board."""
    import sqlite3 as s3

    import pytest
    pytest.importorskip("PySide6", reason="GUI module; not installed in the test environment")
    from gui.dashboard_view import _load_shots_by_match
    path = tmp_path / "m.db"
    db = _db(path)
    save_round_shots(db, 4, 1, SHOTS)
    save_round_shots(db, 5, 2, SHOTS)

    def conn():
        c = s3.connect(path)
        c.row_factory = s3.Row
        return c

    repo = NS(db=NS(get_connection=conn))
    out = _load_shots_by_match(repo, [4, 5])
    assert set(out) == {4, 5}
    assert out[4][1]["players"]["Elijah"]["shots"] == 40
    assert _load_shots_by_match(repo, []) == {}
