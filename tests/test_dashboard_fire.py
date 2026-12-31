"""Tests for the dashboard's Shots/Kill column (analysis/dashboard_stats._fire_totals).

Same honesty rules as the debrief section: kills taken from the rounds the shots came from, and
unmeasured players absent rather than zero. Both teams resolve since the slot-item chain, so this
is no longer defence-only.

The kills must come from the stored STAT ROWS, not the kill feed -- see
test_kills_prefer_the_stat_rows_over_the_kill_feed for the measurement that forced that.
"""
from types import SimpleNamespace as NS

import pytest

from analysis.dashboard_stats import (FIRE_MIN_SPK_KILLS, _fire_totals, _round_kills,
                                      shots_per_kill)

ALIASES = {"elijah": {"lightningmusic6"}, "james": {"jamesraw"}}


def _match(mid):
    """A match with no usable stat rows, so these tests exercise the kill-feed FALLBACK."""
    return (NS(match_id=mid, rounds=[1]), "win", None)


def _stat_round(n, kills):
    """One stored round: {display name: kills}."""
    return NS(round_number=n,
              player_stats=[NS(player=NS(name=nm), kills=k) for nm, k in kills.items()])


def test_shots_and_kills_come_from_the_same_rounds():
    decided = [_match(1)]
    shots = {1: {3: {"players": {"LightningMusic6": {"shots": 60}}, "players_resolved": 5}}}
    events = {1: {3: {"kills": [{"killer": "LightningMusic6"}] * 3},
                  4: {"kills": [{"killer": "LightningMusic6"}] * 7}}}   # round 4 has no shot data
    out = _fire_totals(decided, shots, events, ALIASES)
    assert out["elijah"] == {"shots": 60, "kills": 3, "rounds": 1, "damage": 0, "damage_shots": 0}, "round 4's kills must not count"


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
    assert out["elijah"] == {"shots": 30, "kills": 2, "rounds": 3, "damage": 0, "damage_shots": 0}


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


# ── the kill SOURCE ───────────────────────────────────────────────────────────────────


def test_kills_prefer_the_stat_rows_over_the_kill_feed():
    """MEASURED BUG (2026-12-11). Over the 22 backfilled matches the feed held 22 kills for Elijah
    against 67 in player_round_stats, and 18 against 24 for Hector -- a shortfall that differs per
    player, so dividing by the feed put 142.6 shots/kill against Hector's 43.1 and REORDERED the
    column. With the stat rows it reads 46.8 against 32.3, which is what the per-round analysis of
    the same replays says."""
    match = (NS(match_id=1, rounds=[_stat_round(1, {"Elijah": 6})]), "win", None)
    shots = {1: {1: {"players": {"LightningMusic6": {"shots": 90}}}}}
    feed = {1: {1: {"kills": [{"killer": "LightningMusic6"}]}}}        # the feed saw one
    out = _fire_totals([match], shots, feed, ALIASES)
    assert out["elijah"]["kills"] == 6, "the stat rows win over the feed"


def test_the_feed_remains_the_fallback_for_a_round_with_no_stat_rows():
    """A round stored without stat rows must still produce a ratio, not silently read as 0 kills --
    which would make shots-per-kill infinite rather than unmeasured."""
    match = (NS(match_id=1, rounds=[_stat_round(1, {})]), "win", None)
    shots = {1: {1: {"players": {"LightningMusic6": {"shots": 60}}}}}
    feed = {1: {1: {"kills": [{"killer": "LightningMusic6"}] * 4}}}
    out = _fire_totals([match], shots, feed, ALIASES)
    assert out["elijah"]["kills"] == 4


def test_only_the_measured_rounds_kills_count_even_from_the_stat_rows():
    """Round 2 has stat rows but no shots, so its kills must not divide round 1's shots."""
    match = (NS(match_id=1, rounds=[_stat_round(1, {"Elijah": 2}),
                                    _stat_round(2, {"Elijah": 9})]), "win", None)
    shots = {1: {1: {"players": {"LightningMusic6": {"shots": 40}}}}}
    out = _fire_totals([match], shots, {}, ALIASES)
    assert out["elijah"] == {"shots": 40, "kills": 2, "rounds": 1, "damage": 0, "damage_shots": 0}


def _m(mid, kind, roster_ids=()):
    """A match whose rounds name the given roster player ids."""
    return NS(match_id=mid, match_type=kind,
              rounds=[NS(round_number=1,
                         player_stats=[NS(player=NS(player_id=p, name=f"P{p}"), kills=0)
                                       for p in roster_ids])])


def test_pug_matches_are_kept_out_of_team_numbers():
    """One database holds everything, including recovered matches with only ONE roster player.
    Those must not reach team win-rate or the leaderboard."""
    from analysis.dashboard_stats import competition_matches
    team = {1, 2, 3, 4, 5}
    kept = competition_matches([
        _m(1, "CustomGameOnline", (1, 2)),       # the game says custom: always ours
        _m(2, "QuickMatch", (1, 2, 3, 4, 5)),    # explicitly a pug, even with the whole roster
        _m(3, "Ranked", (1, 2, 3)),
        _m(4, None, (1, 2, 3, 4, 5)),            # pre-v6, whole roster: ours
        _m(5, "MatchType(7)", (1,)),             # unlabelled AND a single roster player: not ours
        _m(6, None, ()),                         # nobody of ours in it at all
    ], team)
    assert [m.match_id for m in kept] == [1, 4]


def test_a_custom_game_with_one_player_is_left_out():
    """A map walk alone (CustomGameLocal, one player) is practice, not one of our games."""
    from analysis.dashboard_stats import competition_matches
    kept = competition_matches([_m(1, "CustomGameLocal", (1,)), _m(2, "CustomGameOnline", (1, 2)),
                                _m(3, "CustomGameOnline", ())], {1, 2, 3, 4, 5})
    assert [m.match_id for m in kept] == [2, 3]


def test_an_unlabelled_match_is_kept_when_the_roster_cannot_be_checked():
    """Without team_ids there is nothing to count, so unknown stays kept rather than silently
    emptying the dashboard."""
    from analysis.dashboard_stats import competition_matches
    kept = competition_matches([_m(1, None, ()), _m(2, "Ranked", ())])
    assert [m.match_id for m in kept] == [1]


def test_roster_participation_counts_distinct_players():
    from analysis.dashboard_stats import roster_players
    m = NS(rounds=[NS(round_number=1, player_stats=[NS(player=NS(player_id=1), kills=0),
                                                    NS(player=NS(player_id=9), kills=0)]),
                   NS(round_number=2, player_stats=[NS(player=NS(player_id=1), kills=0)])])
    assert roster_players(m, {1, 2, 3}) == 1, "the same player in two rounds is still one player"
    assert roster_players(NS(), {1}) == 0


def test_round_kills_ignores_rounds_that_are_not_round_objects():
    """Older callers and test stubs pass plain values in `rounds`; that must not raise inside the
    dashboard, which has no try/except around this."""
    assert _round_kills(NS(rounds=[1, None, "x"]), {"elijah": "elijah"}) == {}
    assert _round_kills(NS(), {}) == {}


def test_the_column_withholds_a_ratio_off_one_or_two_kills():
    """Real data put "136.0 shots per kill" on the board off a SINGLE kill, which reads as a
    damning stat rather than as no sample. The shot COUNT is still shown; only the ratio is held."""
    assert shots_per_kill(136, 1) is None
    assert shots_per_kill(136, 2) is None
    assert shots_per_kill(3137, 67) == pytest.approx(46.8, abs=0.1)
    assert shots_per_kill(776, 24) == pytest.approx(32.3, abs=0.1)
    assert shots_per_kill(None, 10) is None, "unmeasured is not zero"
    assert shots_per_kill(0, 5) == 0.0, "a real zero is a real number"
    assert FIRE_MIN_SPK_KILLS > 1
