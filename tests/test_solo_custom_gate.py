"""The server's competition gate leaves a custom game played alone (a map walk) undebriefed."""
from pathlib import Path

from analysis import match_type as mt


def test_the_gate_takes_the_player_count_from_the_metadata_first(monkeypatch):
    from server.services.session_processing import SessionProcessingService as S
    from integration.rec_importer import RecImporter
    peeked = []
    monkeypatch.setattr(RecImporter, "peek_player_count", classmethod(lambda cls, f, dissect_path=None: peeked.append(f) or 1))
    assert S._resolve_players(Path("."), {"player_count": 10}) == 10
    assert peeked == []                                     # no dissect when the client said
    assert S._resolve_players(Path("."), {}) == 1           # older package: one-round peek
    assert len(peeked) == 1


def test_a_one_player_custom_game_is_not_debriefed():
    local = {"name": "CustomGameLocal", "id": 5}
    assert mt.is_solo_custom(local, 1)
    assert not mt.is_solo_custom(local, 10)
    assert not mt.is_solo_custom({"name": "Ranked"}, 1)    # the ordinary gate already skips matchmaking
