"""The competition gate's classifier (analysis/match_type.py)."""
from analysis import match_type as mt


def test_custom_lobbies_are_competitions():
    for v in ({"name": "CustomGameOnline", "id": 4}, {"name": "CustomGameLocal", "id": 5}, "CustomGameOnline"):
        assert mt.is_custom(v) is True
        assert mt.is_competition(v) is True
        assert mt.label(v).lower().startswith("custom")


def test_matchmaking_is_not_a_competition():
    for v in ({"name": "Ranked", "id": 2}, {"name": "Standard", "id": 1}, "Quick Match"):
        assert mt.is_custom(v) is False
        assert mt.is_competition(v) is False


def test_unknown_match_type_falls_back_to_the_unknown_flag():
    for v in (None, {}, {"id": 4}, "", 123):
        assert mt.is_custom(v) is None
        assert mt.is_competition(v) is True            # default: don't drop a real debrief
        assert mt.is_competition(v, unknown=False) is False
        assert mt.label(v) == "unknown"


def test_a_custom_game_with_one_player_is_practice_not_a_scrim():
    """2026-12-30: his solo gas-pipe walk on Bank (CustomGameLocal, one player) was stored as a scrim round won."""
    local = {"name": "CustomGameLocal", "id": 5}
    assert mt.is_solo_custom(local, 1) is True
    assert mt.game_kind(local, 1) == "Practice"
    assert mt.is_competition(local, players=1) is False
    for n in (None, 0, 2, 4, 10):                   # nothing stored to count, or a real (even small) lobby
        assert mt.is_solo_custom(local, n) is False
        assert mt.game_kind(local, n) == "Scrim"
        assert mt.is_competition(local, players=n) is True
    assert mt.game_kind("MatchType(7)", 1) == "Unranked"    # only custom games become practice
    assert mt.is_competition("Ranked", players=1) is False


def test_players_in_counts_stored_and_raw_players_once():
    from types import SimpleNamespace as NS
    stored = NS(rounds=[NS(player_stats=[NS(player=NS(name="LightningMusic6"))]),
                        NS(player_stats=[NS(player=NS(name="lightningmusic6"))])])
    assert mt.players_in(stored) == 1
    raw = NS(rounds=[NS(player_stats=[], raw_player_stats=[{"username": "A"}, {"username": "B"}])])
    assert mt.players_in(raw) == 2
    assert mt.players_in(NS(rounds=[NS(player_stats=[])])) is None
    assert mt.players_in(NS(rounds=None)) is None


def test_label_and_name_read_both_shapes():
    assert mt.match_type_name({"name": "Ranked"}) == "Ranked"
    assert mt.match_type_name("  CustomGameOnline  ") == "CustomGameOnline"
    assert mt.match_type_name(None) is None
