"""Tests for the dashboard's Shots/Kill column (analysis/dashboard_stats._fire_totals).

Same honesty rules as the debrief section: defence rounds only, kills taken from the rounds the
shots came from, and unmeasured players absent rather than zero.
"""
from types import SimpleNamespace as NS

from analysis.dashboard_stats import _fire_totals

ALIASES = {"elijah": {"lightningmusic6"}, "james": {"jamesraw"}}


def _match(mid):
    return (NS(match_id=mid, rounds=[1]), "win", None)


def test_shots_and_kills_come_from_the_same_rounds():
    decided = [_match(1)]
    shots = {1: {3: {"players": {"LightningMusic6": {"shots": 60}}, "players_resolved": 5}}}
    events = {1: {3: {"kills": [{"killer": "LightningMusic6"}] * 3},
                  4: {"kills": [{"killer": "LightningMusic6"}] * 7}}}   # round 4 has no shot data
    out = _fire_totals(decided, shots, events, ALIASES)
    assert out["elijah"] == {"shots": 60, "kills": 3, "rounds": 1}, "round 4's kills must not count"


def test_raw_usernames_map_through_aliases():
    decided = [_match(1)]
    shots = {1: {1: {"players": {"JamesRaw": {"shots": 20}}}}}
    out = _fire_totals(decided, shots, {}, ALIASES)
    assert "james" in out and out["james"]["shots"] == 20


def test_unlinked_players_and_opponents_are_ignored():
    decided = [_match(1)]
    shots = {1: {1: {"players": {"SomeOpponent": {"shots": 99}}}}}
    assert _fire_totals(decided, shots, {}, ALIASES) == {}


def test_totals_add_up_across_matches_and_rounds():
    decided = [_match(1), _match(2)]
    shots = {1: {1: {"players": {"LightningMusic6": {"shots": 10}}},
                 2: {"players": {"LightningMusic6": {"shots": 15}}}},
             2: {1: {"players": {"LightningMusic6": {"shots": 5}}}}}
    events = {1: {1: {"kills": [{"killer": "LightningMusic6"}]},
                  2: {"kills": [{"killer": "LightningMusic6"}]}},
              2: {1: {"kills": []}}}
    out = _fire_totals(decided, shots, events, ALIASES)
    assert out["elijah"] == {"shots": 30, "kills": 2, "rounds": 3}


def test_no_shot_data_means_no_entry():
    decided = [_match(1)]
    assert _fire_totals(decided, {}, {}, ALIASES) == {}
    assert _fire_totals(decided, {1: {1: {"players": {}}}}, {}, ALIASES) == {}


def test_canonical_name_also_matches_itself():
    """A player whose replay username IS their canonical name needs no alias row."""
    decided = [_match(1)]
    shots = {1: {1: {"players": {"Elijah": {"shots": 12}}}}}
    out = _fire_totals(decided, shots, {}, {"elijah": set()})
    assert out["elijah"]["shots"] == 12
