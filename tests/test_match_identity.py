"""Tests for analysis/match_identity.py -- which stored match a replay belongs to.

The rule exists because matches.datetime cannot answer the question: for a run of 2026-09 matches
it holds the IMPORT time (five of them share a datetime to within six seconds) and for another
three it is exactly five hours out, from an old UTC/local bug. An exact-timestamp join found 5 of
the 22 matches we hold replays for and reported the other 17 as "not in the database", which is
what these tests pin down.
"""
from datetime import datetime, timedelta

import pytest

from analysis.match_identity import Index

TEAM = ["LightningMusic6", "lammtozzz", "Teddy_Dance", "Bli1z08", "K3nyooo"]
ENEMY_A = ["Scam_LIkely1", "BigPapaSmurf325", "killroyklinger", "Vxral6224", "Minor3245"]
ENEMY_B = ["Skilz05", "WiseGilbus", "Nut_inma_but", "zapper1205", "bellwuh"]
WHEN = datetime(2026, 9, 23, 15, 19, 5)


def _db(tmp_path, matches):
    """matches: {match_id: (datetime, [usernames], round count)}. Usernames go in as ALIASES, with
    a different display name on the player row -- which is how the real database stores them."""
    import sqlite3
    path = tmp_path / "m.db"
    c = sqlite3.connect(path)
    c.executescript(
        "CREATE TABLE matches (match_id int, datetime text);"
        "CREATE TABLE rounds (round_id integer primary key, match_id int, round_number int);"
        "CREATE TABLE players (player_id integer primary key, name text);"
        "CREATE TABLE player_aliases (player_id int, alias text);"
        "CREATE TABLE player_round_stats (round_id int, player_id int);")
    pid = {}
    for mid, (when, users, nrounds) in matches.items():
        c.execute("INSERT INTO matches VALUES (?, ?)", (mid, when.isoformat()))
        for u in users:
            if u not in pid:
                pid[u] = len(pid) + 1
                # display name deliberately NOT the username
                c.execute("INSERT INTO players VALUES (?, ?)", (pid[u], f"Player{pid[u]}"))
                c.execute("INSERT INTO player_aliases VALUES (?, ?)", (pid[u], u))
        for rn in range(1, nrounds + 1):
            cur = c.execute("INSERT INTO rounds (match_id, round_number) VALUES (?, ?)", (mid, rn))
            for u in users:
                c.execute("INSERT INTO player_round_stats VALUES (?, ?)", (cur.lastrowid, pid[u]))
    c.commit()
    return c


def test_finds_the_match_by_roster(tmp_path):
    conn = _db(tmp_path, {7: (WHEN, TEAM + ENEMY_A, 9)})
    assert Index(conn).find(WHEN, TEAM + ENEMY_A) == 7


def test_finds_it_when_the_stored_datetime_is_the_import_time(tmp_path):
    """THE CASE THAT MATTERS. Five real matches were stored with their import time instead of the
    match time, hours after the games; an exact-timestamp join missed every one of them."""
    conn = _db(tmp_path, {11: (WHEN + timedelta(hours=2, minutes=34), TEAM + ENEMY_A, 9)})
    assert Index(conn).find(WHEN, TEAM + ENEMY_A) == 11


def test_finds_it_across_the_old_utc_to_local_shift(tmp_path):
    """Three real matches sit exactly five hours out, from a since-fixed timezone bug in
    match_builder._played_at."""
    conn = _db(tmp_path, {27: (WHEN - timedelta(hours=5), TEAM + ENEMY_A, 4)})
    assert Index(conn).find(WHEN, TEAM + ENEMY_A) == 27


def test_the_opposing_five_are_what_discriminate(tmp_path):
    """Our own five are in every match, so they cannot identify one. Two games an hour apart in the
    same scrim block are told apart only by who we played."""
    conn = _db(tmp_path, {
        1: (WHEN, TEAM + ENEMY_A, 5),
        2: (WHEN + timedelta(hours=1), TEAM + ENEMY_B, 5),
    })
    index = Index(conn)
    assert index.find(WHEN, TEAM + ENEMY_A) == 1
    assert index.find(WHEN, TEAM + ENEMY_B) == 2


def test_an_ambiguous_join_returns_nothing(tmp_path):
    """Two stored matches with the identical roster inside the window. Picking either could write
    one game's shots onto another, so neither is chosen."""
    conn = _db(tmp_path, {
        1: (WHEN, TEAM + ENEMY_A, 5),
        2: (WHEN + timedelta(minutes=30), TEAM + ENEMY_A, 5),
    })
    index = Index(conn)
    assert index.find(WHEN, TEAM + ENEMY_A) is None
    assert len(index.candidates(WHEN, TEAM + ENEMY_A)) == 2, "both are still visible for diagnosis"


def test_our_five_alone_are_not_enough(tmp_path):
    """A pug where only the roster players are recognisable scores 5 of 10 and must not join."""
    conn = _db(tmp_path, {1: (WHEN, TEAM + ENEMY_A, 5)})
    assert Index(conn).find(WHEN, TEAM) is None


def test_a_match_outside_the_window_is_not_considered(tmp_path):
    conn = _db(tmp_path, {1: (WHEN + timedelta(days=3), TEAM + ENEMY_A, 5)})
    assert Index(conn).find(WHEN, TEAM + ENEMY_A) is None


def test_display_names_alone_would_score_zero(tmp_path):
    """The trap that made the first attempt report 0 overlap on all 129 replays: players.name holds
    the name we gave someone, while the replay only ever says the account name."""
    conn = _db(tmp_path, {1: (WHEN, TEAM + ENEMY_A, 5)})
    index = Index(conn)
    assert "lightningmusic6" in index.rosters[1]
    assert index.find(WHEN, ["Player1", "Player2", "Player3"]) is None


def test_round_count_is_independent_confirmation(tmp_path):
    conn = _db(tmp_path, {1: (WHEN, TEAM + ENEMY_A, 9)})
    index = Index(conn)
    assert index.same_rounds(1, 9)
    assert not index.same_rounds(1, 4)


def test_no_match_at_all(tmp_path):
    conn = _db(tmp_path, {})
    assert Index(conn).find(WHEN, TEAM + ENEMY_A) is None


def test_same_opponents_twice_in_a_night_is_settled_by_start_time_and_round_count(tmp_path):
    later = WHEN + timedelta(minutes=41)
    db = _db(tmp_path, {42: (WHEN, TEAM + ENEMY_A, 8), 43: (later, TEAM + ENEMY_A, 10)})
    ix = Index(db)
    assert ix.find(WHEN, TEAM + ENEMY_A) is None, "roster alone must still refuse to guess"
    assert ix.find(WHEN + timedelta(seconds=5), TEAM + ENEMY_A, n_rounds=8) == 42
    assert ix.find(later, TEAM + ENEMY_A, n_rounds=10) == 43
    assert ix.find(WHEN, TEAM + ENEMY_A, n_rounds=10) is None, "time and rounds must agree"
