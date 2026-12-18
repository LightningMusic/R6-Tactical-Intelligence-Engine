"""Operator bans from the replay (integration/bans.py) and where they show: the Stats tab and opponent scouting."""
import json
import sqlite3
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest

from analysis.match_builder import load_bans, save_round_bans
from analysis.opponent_scout import scout_opponent
from analysis.stats_page import RoundFacts, summarize, tally_bans
from integration.bans import PICTURES, match_bans, read_bans

ARCHIVE = Path(r"D:\R6_Archive\replays")
RANKED = ARCHIVE / "2026-12-15_statscc_check" / "Match-2026-12-15_20-16-41-38440"
RANKED_KEY = ARCHIVE / "2026-12-15_statscc_check" / "2026-12-16T02--39--16.924Z__006ba256-cea0-44c2-b6ac-84a387284ae6.json"
CUSTOM = ARCHIVE / "server_2026" / "Match-2026-09-21_17-03-18-6360"
QUICK = ARCHIVE / "2026-12-15_statscc_check" / "Match-2026-12-15_19-43-33-38440"
PIC = {name: pic for pic, name in PICTURES.items()}


def record(pic: int, side: int, team_plus_one: int) -> bytes:
    """One ban record as the replay writes it."""
    return (b"\xda\x69\x14\xd5\x08" + struct.pack("<Q", pic) + b"\x23" + b"\x11" * 8
            + b"\x18\xff\xca\x5e\x04" + struct.pack("<I", side) + b"\x22\x2e\x61\xa2\xa9\x04" + struct.pack("<I", team_plus_one)
            + b"\x22\x60\x39\xd5\xb5\x04" + struct.pack("<I", 3) + b"\x22\x32\x3d\xdc\xaa\x04" + struct.pack("<I", 1))


# -- reading -------------------------------------------------------------------------------------------------

def test_reads_each_ban_once_in_order_with_its_side_and_team():
    body = (b"junk" + record(PIC["Mira"], 2, 1) + b"x" * 50 + record(PIC["Solid Snake"], 1, 2)
            + b"more" + record(PIC["Mira"], 2, 1) + record(PIC["Solid Snake"], 1, 2))      # repeated at round end
    bans = read_bans(body, our_team=0)
    assert [(b["operator"], b["side"], b["team"], b["by_us"]) for b in bans] == [
        ("Mira", "defense", 0, True), ("Solid Snake", "attack", 1, False)]


def test_team_unknown_and_picture_unknown():
    bans = read_bans(record(PIC["Ace"], 1, 2) + record(999, 2, 1), our_team=None,
                     players=[{"roleImage": 999, "roleName": "NEWOP"}])
    assert [b["by_us"] for b in bans] == [None, None]
    assert [b["operator"] for b in bans] == ["Ace", "Newop"]
    assert read_bans(record(12345, 2, 1))[0]["operator"] is None


def test_nothing_when_there_are_no_records_and_bad_fields_are_ignored():
    assert read_bans(b"") == [] and read_bans(None) == []
    assert read_bans(record(PIC["Ace"], 7, 1) + record(PIC["Ace"], 1, 9)) == []


def test_a_ranked_ban_repeated_in_later_rounds_counts_once():
    r1 = [{"operator": "Mira", "side": "defense", "team": 0, "by_us": True}]
    r2 = r1 + [{"operator": "Ace", "side": "attack", "team": 1, "by_us": False}]
    assert match_bans({2: r2, 1: r1}) == [{"operator": "Mira", "side": "defense", "by_us": True, "round": 1},
                                          {"operator": "Ace", "side": "attack", "by_us": False, "round": 2}]


def test_saved_and_loaded_with_the_round():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE derived_metrics (metric_id INTEGER PRIMARY KEY, match_id INTEGER, metric_name TEXT, "
                 "metric_value REAL, is_ai_generated INTEGER, metric_text TEXT)")
    db = SimpleNamespace(get_connection=lambda: conn)
    save_round_bans(db, 7, 1, [{"operator": "Jäger", "side": "defense", "team": 0, "by_us": True}])
    save_round_bans(db, 7, 1, [{"operator": "Mute", "side": "defense", "team": 0, "by_us": True}])     # replaces
    save_round_bans(db, 7, 2, [])
    assert load_bans(db) == {7: {1: [{"operator": "Mute", "side": "defense", "team": 0, "by_us": True}], 2: []}}
    assert load_bans(db, [8]) == {}


# -- showing -------------------------------------------------------------------------------------------------

def facts(mid, n, won, bans):
    return RoundFacts(mid, None, "Villa", "x", "attack", won, "Ranked", None, [], round_number=n, bans=bans)


def test_stats_counts_a_ban_once_a_game_and_the_rounds_played_with_it():
    mira = {"operator": "Mira", "side": "defense", "ours": False}
    ace = {"operator": "Ace", "side": "attack", "ours": True}
    rounds = [facts(1, 1, True, [mira]), facts(1, 2, False, [mira, ace]), facts(1, 3, True, [mira, ace]),
              facts(2, 1, False, [mira]), facts(3, 1, True, None)]
    b = tally_bans(rounds)
    assert (b.games, b.read, b.with_bans) == (3, 2, 2)
    assert [(r.operator, r.games, r.won, r.decided) for r in b.theirs] == [("Mira", 2, 2, 4)]
    assert [(r.operator, r.games, r.won, r.decided) for r in b.ours] == [("Ace", 1, 1, 2)]
    assert summarize(rounds).bans == b


def test_scouting_lists_their_bans_and_ours():
    m = lambda mid: SimpleNamespace(match_id=mid, result="win", map="Chalet", rounds=[], opponent_name="Team X")
    bans = {1: {1: [{"operator": "Mira", "side": "defense", "team": 1, "by_us": False},
                    {"operator": "Ace", "side": "attack", "team": 0, "by_us": True}]},
            2: {1: [{"operator": "Mira", "side": "defense", "team": 1, "by_us": False}]}}
    s = scout_opponent([m(1), m(2), m(3)], bans=bans)
    assert s["their_bans"] == [{"operator": "Mira", "games": 2}]
    assert s["our_bans"] == [{"operator": "Ace", "games": 1}]
    assert s["games_with_bans_read"] == 2
    assert scout_opponent([m(1)])["games_with_bans_read"] == 0


def test_the_stats_tab_bans_table_follows_the_filters():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from analysis.stats_page import PlayerRound
    from gui.stats_view import StatsView
    me = lambda: [PlayerRound(20, "Me", "Ash", 1, 0)]
    mira = {"operator": "Mira", "side": "defense", "ours": False}
    thermite = {"operator": "Thermite", "side": "attack", "ours": True}
    rounds = [RoundFacts(1, None, "Chalet", "Office", "attack", True, "Scrim", None, me(), 1, [mira, thermite]),
              RoundFacts(2, None, "Bank", "Vault", "attack", False, "Ranked", None, me(), 1, [mira]),
              RoundFacts(3, None, "Bank", "Vault", "attack", False, "Quick match", None, me(), 1, None)]
    v = StatsView()
    v._on_loaded(("x",), rounds)
    cells = lambda: [[v.ban_table.item(i, j).text() for j in range(4)] for i in range(v.ban_table.rowCount())]
    assert sorted(cells()) == [["Them", "Mira", "Defense", "2"], ["Us", "Thermite", "Attack", "1"]]
    assert "Bans read for 2 of 3 games" in v.ban_note.text()
    v.map_box.setCurrentIndex(v.map_box.findData("Bank"))
    assert cells() == [["Them", "Mira", "Defense", "1"]]
    v.kind_box.setCurrentIndex(v.kind_box.findData("Quick match"))
    assert cells() == [] and "None of these games" in v.ban_note.text()
    v.deleteLater()
    app.processEvents()


# -- real replays ---------------------------------------------------------------------------------------------

def _round_bans(rec: Path, our_team: int) -> list:
    from integration.replay_utility import read_rec
    return read_bans(read_rec(rec), our_team)


@pytest.mark.skipif(not (RANKED.exists() and RANKED_KEY.exists()), reason="needs the archived 2026-12-15 matches")
def test_ranked_match_agrees_with_the_stats_cc_overlay_round_by_round():
    key = json.loads(RANKED_KEY.read_text(encoding="utf-8"))
    expected, running = [], []
    for r in key["match"]["rounds"]:
        if not r.get("events"):
            continue                                         # the file lists the rounds a full match could have had
        made = r["events"]["operatorBans"]
        if made and made[0]["index"] == 0:
            running = []                                     # the sides swapped: the list starts again
        running = running + [(b["operatorName"]["value"].title(), b["team"],
                              "attack" if b["side"] == "attacker" else "defense") for b in made]
        expected.append(running)
    recs = sorted(RANKED.glob("*.rec"))
    assert len(recs) == len(expected) == 6
    for rec, want in zip(recs, expected):
        got = [(b["operator"], b["team"], b["side"]) for b in _round_bans(rec, our_team=0)]
        assert sorted(got) == sorted(want), rec.name


@pytest.mark.skipif(not (CUSTOM.exists() and QUICK.exists()), reason="needs the archived matches")
def test_a_custom_scrim_has_four_bans_before_round_1_and_a_quick_match_none():
    first = sorted(CUSTOM.glob("*R01.rec"))[0]
    bans = _round_bans(first, our_team=0)
    assert len(bans) == 4 and sorted(b["team"] for b in bans) == [0, 0, 1, 1]
    assert {b["side"] for b in bans} == {"attack", "defense"} and all(b["operator"] for b in bans)
    assert _round_bans(sorted(QUICK.glob("*R01.rec"))[0], our_team=0) == []
