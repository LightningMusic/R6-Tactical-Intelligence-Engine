"""scripts/reread_replays.py: what may be written over a stored round, and what may not."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "reread_replays", Path(__file__).resolve().parent.parent / "scripts" / "reread_replays.py")
rr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rr)

NAMES = {"a": {1}, "b": {2}, "c": {3}, "d": {4}}


def names(u):
    return NAMES.get(str(u).lower(), ())


def _round(side="attack", outcome="win", **kd):
    kd = kd or {"a": (2, 0), "b": (0, 1), "c": (1, 1)}
    return {"side": side, "outcome": outcome, "stats": [{"username": u, "kills": k, "deaths": d} for u, (k, d) in kd.items()]}


STORED = {"side": "attack", "outcome": "win"}
ROWS = {1: {"kills": 2, "deaths": 0}, 2: {"kills": 0, "deaths": 1}, 3: {"kills": 1, "deaths": 1}}


def test_only_the_same_round_is_accepted():
    assert rr.same_round(STORED, ROWS, _round(), names) == ""
    assert rr.same_round(STORED, ROWS, _round(outcome="loss"), names)
    assert rr.same_round(STORED, ROWS, _round(side="defense"), names)
    assert rr.same_round(STORED, ROWS, _round(a=(3, 0), b=(0, 1), c=(1, 1)), names)
    assert rr.same_round(STORED, ROWS, _round(a=(2, 0), x=(0, 1), y=(1, 1)), names)      # one name in common


def test_a_player_with_two_names_does_not_hide_the_round_but_anyone_else_still_does():
    rows = {**ROWS, 3: {"kills": 0, "deaths": 0}}                           # c was saved before their names were matched
    r = _round()
    assert rr.same_round(STORED, rows, r, names)                            # no proof of a second name: not the same round
    r["stats"][2]["feed_name"] = "other"
    assert rr.same_round(STORED, rows, r, names) == "" and rr.two_names(rows[3], r["stats"][2])
    assert not rr.two_names({"kills": 1, "deaths": 0}, r["stats"][2])       # a row with numbers is never overwritten


def test_a_kill_feed_is_never_made_worse():
    timed = {"kills": [{"t": 1.0}, {"t": 2.0}]}
    untimed = {"kills": [{"t": None}, {"t": None}]}
    assert rr.better_events(untimed, timed) and rr.better_events(None, timed) and rr.better_events(timed, timed)
    assert not rr.better_events(timed, untimed)
    assert not rr.better_events(timed, {"kills": [{"t": 1.0}]})          # a cut-off replay
    assert not rr.better_events(timed, None)


def test_positions_are_only_replaced_by_at_least_as_many_players():
    five, ten = {"players": dict.fromkeys(range(5))}, {"players": dict.fromkeys(range(10))}
    assert rr.better_positions(five, ten) and rr.better_positions({}, five)
    assert not rr.better_positions(ten, five) and not rr.better_positions(five, None)


def test_a_match_archived_twice_is_read_once(tmp_path):
    for where, n in (("one", 2), ("two", 3)):
        d = tmp_path / where / "Match-1"
        d.mkdir(parents=True)
        for i in range(n):
            (d / f"R{i}.rec").write_bytes(b"")
    assert rr.match_folders([tmp_path]) == [tmp_path / "two" / "Match-1"]
