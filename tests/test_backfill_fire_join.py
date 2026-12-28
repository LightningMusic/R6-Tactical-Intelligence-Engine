"""scripts/backfill_fire.py writes a replay round onto a stored round only when the operators agree (2026-12-28: a
roster + time join put a second game of one night onto matches 147, 154, 174 and 179)."""
import sqlite3

from scripts import backfill_fire as BF


def _db():
    c = sqlite3.connect(":memory:")
    c.executescript("""
        CREATE TABLE players (player_id INTEGER, name TEXT);
        CREATE TABLE player_aliases (player_id INTEGER, alias TEXT);
        CREATE TABLE operators (operator_id INTEGER, name TEXT);
        CREATE TABLE rounds (round_id INTEGER, match_id INTEGER, round_number INTEGER);
        CREATE TABLE player_round_stats (round_id INTEGER, player_id INTEGER, operator_id INTEGER);
        INSERT INTO players VALUES (1, 'Elijah'), (2, 'K3nyooo'), (3, 'kleckner79'), (4, 'DemanAJKing');
        INSERT INTO player_aliases VALUES (1, 'LightningMusic6');
        INSERT INTO operators VALUES (10, 'Finka'), (11, 'Nøkk'), (12, 'Thermite'), (13, 'Dokkaebi');
        INSERT INTO rounds VALUES (100, 147, 1);
        INSERT INTO player_round_stats VALUES (100, 1, 10), (100, 2, 11), (100, 3, 12), (100, 4, 13);
    """)
    return c


def _raw(*ops):
    names = ["LightningMusic6", "K3nyooo", "kleckner79", "DemanAJKing"]
    return {"players": [{"username": n, "roleName": o} for n, o in zip(names, ops)]}


def test_the_stored_game_is_written_and_another_game_that_night_is_not():
    stored = BF.stored_operators(_db(), 147, 1)
    assert stored["lightningmusic6"] == "Finka"                          # found by alias too
    assert BF.same_round(_raw("FINKA", "NØKK", "THERMITE", "DOKKAEBI"), stored) is True
    assert BF.same_round(_raw("FROST", "MAESTRO", "KAID", "CASTLE"), stored) is False   # the Border game, 18:44
    assert BF.same_round(_raw("FINKA", "NØKK", "KAID", "CASTLE"), stored) is True       # half agree: still this game


def test_too_few_players_to_compare_is_no_verdict():
    stored = BF.stored_operators(_db(), 147, 1)
    assert BF.same_round({"players": [{"username": "LightningMusic6", "roleName": "FROST"}]}, stored) is None
    assert BF.same_round(_raw("FROST", "MAESTRO", "KAID", "CASTLE"), {}) is None
