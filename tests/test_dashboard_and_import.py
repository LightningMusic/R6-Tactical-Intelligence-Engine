"""Bulk match loading, dashboard stats, duplicate-import guard, fast stability."""
import os
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from analysis.dashboard_stats import build_dashboard, effective_result
from analysis.match_builder import build_matches_from_import_results
from analysis.timeline_aligner import TimelineAligner
from database.db_manager import DatabaseManager
from database.migrations import run_migrations
from database.repositories import Repository
from database.seed_operators import seed_database
from models.import_result import ImportResult, ImportStatus
from models.round import Round

SCHEMA = Path(__file__).resolve().parent.parent / "database" / "schema.sql"


@pytest.fixture
def repo(tmp_path: Path) -> Repository:
    db = DatabaseManager(tmp_path / "m.db", SCHEMA)
    run_migrations(db)
    seed_database(db)
    return Repository(db)


def _raw(name, op, k, d, ours, side):
    return {"username": name, "operator": op, "kills": k, "deaths": d, "assists": 0,
            "is_our_team": ours, "side": side}


def _result(played_at, outcomes, map_name="Villa", map_game_id=409325881472):
    rounds = []
    for i, (side, outcome) in enumerate(outcomes, 1):
        enemy = "defense" if side == "attack" else "attack"
        ours_op, theirs_op = ("Ash", "Jäger") if side == "attack" else ("Jäger", "Ash")
        r = Round(round_id=None, match_id=None, round_number=i, side=side, site="1F Kitchen",
                  outcome=outcome, resources=None, player_stats=[])
        r.raw_player_stats = [_raw("me", ours_op, 2, 1, True, side), _raw("them", theirs_op, 1, 2, False, enemy)]
        r.round_events = None
        rounds.append(r)
    wins = sum(o == "win" for _, o in outcomes)
    return ImportResult(status=ImportStatus.SUCCESS, map_name=map_name, map_game_id=map_game_id,
                        dissect_map_name=map_name, played_at=played_at, rounds=rounds,
                        score_us=wins, score_them=len(outcomes) - wins)


def test_bulk_loader_matches_the_single_match_loader(repo):
    build_matches_from_import_results(repo, [
        _result("2026-09-24T16:44:12Z", [("attack", "win"), ("defense", "loss"), ("attack", "win")]),
        _result("2026-09-24T17:31:36Z", [("defense", "loss"), ("attack", "loss")], "Coastline", 436375283234),
    ])
    bulk = repo.get_all_matches_full()
    single = [repo.get_match_full(m.match_id) for m in repo.get_all_matches()]

    def key(m):
        return (m.match_id, m.map, m.result, [(r.round_number, r.side, r.outcome,
                [(s.player.name, s.operator.name, s.kills, s.deaths) for s in r.player_stats]) for r in m.rounds])

    assert [key(m) for m in bulk] == [key(m) for m in single]
    assert len(bulk) == 2 and all(len(m.rounds) for m in bulk)


def test_the_same_replay_is_never_imported_twice(repo):
    first = _result("2026-09-24T16:44:12Z", [("attack", "win"), ("defense", "win")])
    build_matches_from_import_results(repo, [first])
    again = _result("2026-09-24T16:44:12Z", [("attack", "win"), ("defense", "win")])
    build_matches_from_import_results(repo, [again])
    assert again.match_id == first.match_id
    assert len(repo.get_all_matches()) == 1


def test_a_different_match_is_still_imported(repo):
    build_matches_from_import_results(repo, [_result("2026-09-24T16:44:12Z", [("attack", "win")])])
    build_matches_from_import_results(repo, [_result("2026-09-24T17:31:36Z", [("attack", "loss")])])
    assert len(repo.get_all_matches()) == 2


def test_data_signature_changes_only_when_data_does(repo):
    s1 = repo.data_signature()
    assert repo.data_signature() == s1
    build_matches_from_import_results(repo, [_result("2026-09-24T16:44:12Z", [("attack", "win")])])
    assert repo.data_signature() != s1


def test_dashboard_counts_old_matches_without_a_stored_result(repo):
    build_matches_from_import_results(repo, [_result("2026-09-24T16:44:12Z", [("attack", "win"), ("defense", "win")])])
    with repo.db.get_connection() as conn:
        conn.execute("UPDATE matches SET result = NULL")
        conn.commit()
    m = repo.get_all_matches_full()[0]
    assert effective_result(m) == ("win", True)
    vm = build_dashboard([m], set(), [], competitions_only=False)   # no roster: gate not under test
    assert (vm["decided"], vm["wins"]) == (1, 1)


def test_operator_table_only_counts_your_teams_picks(repo):
    # We attack with Ash (and win), the enemy defends with Jäger.
    build_matches_from_import_results(repo, [_result("2026-09-24T16:44:12Z", [("attack", "win"), ("attack", "win")])])
    vm = build_dashboard(repo.get_all_matches_full(), set(), [], competitions_only=False)
    assert [o["operator"] for o in vm["operators"]["attack"]] == ["Ash"]
    assert vm["operators"]["defense"] == []
    assert vm["operators"]["attack"][0]["win_rate"] == 1.0


def test_frequent_unlinked_players_are_found(repo):
    stamps = ["2026-09-20T10:00:00Z", "2026-09-21T10:00:00Z", "2026-09-22T10:00:00Z"]
    build_matches_from_import_results(repo, [_result(s, [("attack", "win")]) for s in stamps])
    names = dict(repo.get_frequent_unlinked_players(min_matches=3))
    assert names.get("me") == 3 and names.get("them") == 3


def test_round_timestamps_give_the_same_window_as_parsing_the_files():
    stamps = ["2026-09-24T16:44:12Z", "2026-09-24T17:07:02Z"]
    epochs = TimelineAligner.epochs_from_stamps(stamps)
    assert epochs == sorted(datetime.fromisoformat(s.rstrip("Z")).timestamp() for s in stamps)


def test_finished_folders_are_stable_without_waiting(tmp_path: Path):
    pytest.importorskip("discord")
    from app.session_manager import SessionManager

    folder = tmp_path / "Match-old"
    folder.mkdir()
    rec = folder / "R01.rec"
    rec.write_bytes(b"x" * 100)
    old = time.time() - 600
    os.utime(rec, (old, old))
    sm = SessionManager.__new__(SessionManager)
    sm.stability_checks, sm.stability_wait = 10, 15.0
    t = time.time()
    assert sm._is_folder_stable(folder) is True
    assert time.time() - t < 1.0


# --- smarter analysis: team trends over time + record per opponent ---------
#
# _trends and _opponents take `decided` = [(match, result, derived), ...] and do
# not touch MetricsEngine, so they're unit-tested directly on lightweight stand-in
# matches (a real Match would drag in the whole import path for nothing here).


def _ns_match(match_id, played_at, result, opponent, rounds):
    """A stand-in match: just the attributes _trends/_opponents read."""
    rnds = [SimpleNamespace(side=side, outcome=outcome) for side, outcome in rounds]
    return SimpleNamespace(
        match_id=match_id, datetime_played=played_at, result=result,
        opponent_name=opponent, rounds=rnds,
    )


def _decided(match):
    return (match, match.result, False)


def test_team_trend_compares_recent_matches_against_earlier_ones():
    from analysis.dashboard_stats import _trends

    # Six early losses, then three recent wins. One attack + one defense round
    # per match, each echoing the match result, so every rate moves together.
    def m(i, result):
        oc = "win" if result == "win" else "loss"
        return _ns_match(i, f"2026-11-{i:02d}T10:00:00Z", result, None,
                         [("attack", oc), ("defense", oc)])

    decided = [_decided(m(i, "loss")) for i in range(1, 7)] + \
              [_decided(m(i, "win")) for i in range(7, 10)]
    t = _trends(decided)

    assert t is not None
    assert t["earlier"]["matches"] == 6 and t["recent"]["matches"] == 3
    assert t["earlier"]["win_rate"] == 0.0 and t["recent"]["win_rate"] == 1.0
    assert t["delta_win"] == 1.0 and t["delta_round"] == 1.0
    assert t["delta_atk"] == 1.0 and t["delta_def"] == 1.0


def test_team_trend_orders_by_date_not_insertion():
    from analysis.dashboard_stats import _trends

    # Feed them out of order; the recent third must still be the latest by date.
    def m(day, result):
        oc = "win" if result == "win" else "loss"
        return _ns_match(day, f"2026-11-{day:02d}T10:00:00Z", result, None, [("attack", oc)])

    decided = [_decided(m(9, "win")), _decided(m(1, "loss")), _decided(m(8, "win")),
               _decided(m(2, "loss")), _decided(m(7, "win")), _decided(m(3, "loss"))]
    t = _trends(decided)
    # split = max(2, 6//3) = 2 -> recent = the two latest days (8, 9), both wins;
    # earlier = days 1,2,3 (losses) + day 7 (win) = 1 win of 4.
    assert t["recent"]["matches"] == 2 and t["recent"]["win_rate"] == 1.0
    assert t["earlier"]["matches"] == 4 and t["earlier"]["win_rate"] == 0.25


def test_team_trend_is_none_without_enough_history():
    from analysis.dashboard_stats import _trends

    few = [_decided(_ns_match(i, "2026-11-01T10:00:00Z", "win", None, [("attack", "win")]))
           for i in range(5)]
    assert _trends(few) is None


def test_opponents_group_by_name_with_our_record():
    from analysis.dashboard_stats import _opponents

    def m(i, opp, result, rw, rl):
        rounds = [("attack", "win")] * rw + [("defense", "loss")] * rl
        return _ns_match(i, "2026-11-01T10:00:00Z", result, opp, rounds)

    decided = [
        _decided(m(1, "Imported", "win", 7, 3)),
        _decided(m(2, "Imported", "loss", 4, 7)),
        _decided(m(3, "UNI", "loss", 2, 7)),
        _decided(m(4, None, "win", 7, 1)),     # no opponent name -> the "—" bucket
    ]
    by_name = {o["opponent"]: o for o in _opponents(decided)}

    imp = by_name["Imported"]
    assert imp["played"] == 2 and imp["wins"] == 1 and imp["losses"] == 1
    assert imp["rounds_won"] == 11 and imp["rounds_lost"] == 10
    assert imp["win_rate"] == 0.5

    assert by_name["UNI"]["played"] == 1 and by_name["UNI"]["win_rate"] == 0.0
    assert by_name["—"]["played"] == 1

    # Sorted most-played first.
    assert _opponents(decided)[0]["opponent"] == "Imported"
