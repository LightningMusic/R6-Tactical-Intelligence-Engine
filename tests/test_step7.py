"""Roadmap step 7: comms, shots, damage and guns on the Stats tab, and every moment opened in the recording."""
import json
import sqlite3
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from analysis import stats_page as SP
from analysis.stats_page import Filters, moments, select, summarize

US, THEM = ["me", "mate", "r1", "r2", "r3"], ["e1", "e2", "e3", "e4", "e5"]
OPS = {"me": "Kaid", "mate": "Mira", "e1": "Ash", "e2": "Sledge"}


def _match(kills, side="defense"):
    """kills: (second, killer, victim, headshot). "me" and "mate" are on the roster."""
    feed = [{"t": t, "killer": k, "victim": v, "headshot": h, "killer_ours": k in US, "victim_ours": v in US}
            for t, k, v, h in kills]
    stats = [NS(player_id=i, player=NS(name=n, player_id=i), assists=0,
                operator=NS(name=OPS.get(n, "Ace"), side=side if n in US else SP.OTHER_SIDE[side]),
                kills=sum(k == n for _t, k, _v, _h in kills), deaths=sum(v == n for _t, _k, v, _h in kills),
                plant_successful=False, ability_start=0, ability_used=0, secondary_start=0, secondary_used=0)
             for i, n in enumerate(US + THEM, 1)]
    rnd = NS(round_number=1, side=side, site="Office", outcome="win", player_stats=stats)
    return NS(match_id=7, map="Chalet", match_type="CustomGameOnline", datetime_played=datetime(2026, 11, 12),
              rounds=[rnd]), {1: {"kills": feed}}


def _gun(name, shots, hits, damage):
    return {"name": name, "shots": shots, "hits": hits, "damage": damage, "damage_shots": shots}


FIRE = {"players": {
    "me": {"shots": 40, "hits": 4, "damage": 160, "damage_shots": 40,
           "weapons": [_gun("9mm C1", 30, 4, 160), _gun("Gonne-6", 10, 0, 0)]},
    "e1": {"shots": 50, "hits": 10, "damage": 400, "damage_shots": 50, "weapons": [_gun("9mm C1", 50, 10, 400)]},
    "e2": {"shots": 20, "hits": 1, "damage": 30, "damage_shots": 20, "weapons": [_gun("R4-C", 20, 1, 30)]}}}

COMMS = {"rounds": [{"round_number": 1, "ours": ["me", "mate"], "lines": [
    {"t": 5.0, "end": 7.5, "speaker": "me", "text": "one on stairs", "alert": True},
    {"t": 8.0, "end": 9.0, "speaker": "mate", "text": "ok", "alert": False},
    {"t": 20.0, "end": 21.0, "speaker": "me", "text": "nice", "alert": False}]}],
    "openings": [{"round": 1, "operator": "Ash", "victim": "mate", "called": False}]}

KILLS = [(30, "e1", "mate", True), (34, "me", "e1", False), (60, "e2", "me", False)]


def _facts(kills=KILLS, shots=None, comms=None):
    match, events = _match(kills)
    (r,) = SP.match_rounds(match, {1, 2}, events, None, {}, None, shots, comms)
    return r, {p.name: p for p in r.players}


# -- shots, damage and guns --------------------------------------------------------------------------------

def test_shots_hits_and_damage_come_from_the_fire_record():
    r, p = _facts(shots={1: FIRE})
    assert p["me"].fire == (40, 4, 160, 40) and p["me"].fired_as == "me"
    assert [g[0] for g in p["me"].guns] == ["9mm C1", "Gonne-6"]
    assert p["mate"].fire is None                     # a record that doesn't name you is not "fired nothing"
    t = summarize([r]).players
    me = dict(t)["me"]
    assert (me.fire_rounds, me.shots, me.hit_rate, me.damage_per_shot, me.damage_per_round) == (1, 40, 0.1, 4.0, 160)
    assert dict(t)["mate"].fire_rounds == 0 and dict(t)["mate"].hit_rate is None


def test_a_gun_is_compared_with_everyone_else_who_fired_it():
    r, _p = _facts(shots={1: FIRE})
    (c1, gonne) = summarize([r]).guns
    assert (c1.player, c1.gun, c1.shots, c1.hits) == ("me", "9mm C1", 30, 4)
    assert (c1.others_hits, c1.others_shots) == (10, 50)            # e1's 9mm C1, not e2's R4-C, not mine
    assert gonne.others_hit_rate is None


def test_team_kills_and_damage_to_teammates_are_counted_apart_from_kills_and_damage():
    fire = json.loads(json.dumps(FIRE))
    fire["players"]["me"]["friendly_damage"] = 120          # integration/damage.py: the team kill and the hits before it
    r, p = _facts(kills=[(20, "me", "mate", False), (34, "me", "e1", False)], shots={1: fire})
    assert (p["me"].team_kills, p["me"].feed_kills, p["me"].friendly_damage) == (1, 1, 120)
    me = dict(summarize([r]).players)["me"]
    assert (me.team_kills, me.friendly_damage, me.damage) == (1, 120, 160)    # never added to damage dealt
    assert [m.what for m in moments(select([r], Filters()), "Team kills")] == ["me (Kaid) killed teammate mate (Mira)"]
    r, p = _facts(kills=[(20, "me", "mate", False)])
    assert p["me"].team_kills == 1 and summarize([r]).total.friendly_damage == 0    # no fire record: not read


def test_in_a_respawn_mode_an_enemy_on_an_operator_of_our_side_is_not_a_teammate():
    # Lair, 2026-11-09: both teams picked attackers, and killing their Ash and Buck showed as two team kills
    match, events = _match([(20, "me", "e1", False), (40, "me", "mate", False)], side="attack")
    for s in match.rounds[0].player_stats:
        s.operator.side = "attack"
    (r,) = SP.match_rounds(match, {1, 2}, events, None, {}, None, None, None)
    me = {p.name: p for p in r.players}["me"]
    assert (me.feed_kills, me.team_kills) == (1, 1)
    assert [m.what for m in moments(select([r], Filters()), "Team kills")] == ["me (Kaid) killed teammate mate (Mira)"]


def test_a_round_without_a_fire_record_is_not_read():
    r, p = _facts()
    assert p["me"].fire is None and summarize([r]).total.fire_rounds == 0 and r.gun_rows == ()


# -- comms --------------------------------------------------------------------------------------------------

def test_comms_are_counted_per_player():
    r, p = _facts(comms=COMMS)
    assert p["me"].comms == (2, 4, 3.5, 1) and p["mate"].comms == (1, 1, 1.0, 0)
    me = dict(summarize([r]).players)["me"]
    assert (me.comms_rounds, me.lines_per_round, me.callouts) == (1, 2.0, 1)


def test_someone_not_in_the_call_is_not_silent_but_unknown():
    comms = json.loads(json.dumps(COMMS))
    comms["rounds"][0]["ours"] = ["me"]
    _r, p = _facts(comms=comms)
    assert p["mate"].comms is None and p["me"].comms is not None


def test_the_enemy_opening_pick_is_checked_only_when_this_copy_agrees_which_it_was():
    r, _p = _facts(comms=COMMS)
    assert r.opening_called is False
    assert summarize([r]).total.openings_checked == 1
    (m,) = moments([r], "Opening picks not called")
    assert m.what == "Ash opened on mate (Mira)" and m.t == 30
    wrong = json.loads(json.dumps(COMMS))
    wrong["openings"][0]["victim"] = "me"                   # the server saw a different first kill
    assert _facts(comms=wrong)[0].opening_called is None
    ours_first, _ = _facts(kills=[(10, "me", "e1", False)], comms=COMMS)
    assert ours_first.opening_called is None                # our pick is not an enemy pick to call


# -- moments ------------------------------------------------------------------------------------------------

def test_moments_name_us_by_name_and_the_enemy_by_operator():
    r, _p = _facts(comms=COMMS)
    rounds = select([r], Filters())
    assert [m.what for m in moments(rounds, "Kills")] == ["me (Kaid) killed Ash"]
    assert [m.what for m in moments(rounds, "Deaths")] == ["me (Kaid) died to Sledge", "mate (Mira) died to Ash"]
    assert [m.what for m in moments(rounds, "Trades")] == ["me (Kaid) traded Ash"]
    assert [m.what for m in moments(rounds, "Enemy callouts")] == ['me: "one on stairs"']
    assert all("e1" not in m.what and "e2" not in m.what for k in SP.MOMENT_KINDS for m in moments(rounds, k))
    assert [m.t for m in moments(rounds, "Deaths")] == [60, 30]


def test_a_moment_is_placed_in_the_recording_a_few_seconds_early():
    from analysis.vod_index import spot
    started = datetime(2026, 11, 12, 17, 29, 57).timestamp()          # round 2, the 12 Nov frame check
    rec = [(datetime(2026, 11, 12, 17, 21, 20).timestamp(), float("inf"), Path("2026-11-12 17-21-20.mp4"))]
    path, at = spot(started, 83.0, rec)
    assert path.name == "2026-11-12 17-21-20.mp4" and at == pytest.approx(517 + 83 - 5)
    assert spot(None, 83.0, rec) is None
    assert spot(started, 83.0, []) is None


# -- round start times --------------------------------------------------------------------------------------

def _header(pairs):
    out = b"junk" + b"dissect" + b"\x00" * 7 + b"\x05" + b"\x00" * 7
    for k, v in pairs:
        for s in (k, v):
            out += bytes([len(s)]) + b"\x00" * 7 + s.encode()
    return out + b"\x92body"


def test_a_round_start_is_read_from_the_plain_header(tmp_path):
    from integration.rec_header import read_header, round_timestamp
    f = tmp_path / "Match-R01.rec"
    f.write_bytes(_header([("version", "Y11S4"), ("datetime", "2026-12-16-22-28-41"), ("teamscore1", "0")]))
    assert read_header(f)["version"] == "Y11S4"
    assert round_timestamp(f) == "2026-12-16T22:28:41Z"
    (tmp_path / "bad.rec").write_bytes(b"\x00" * 100)
    assert round_timestamp(tmp_path / "bad.rec") is None


def test_a_real_round_start_matches_what_the_importer_saved():
    rec = Path(r"D:\R6_Archive\replays\2026-12-17_unranked_with_tanner\Match-2026-12-16_22-27-30-70548"
               r"\Match-2026-12-16_22-27-30-70548-R01.rec")
    if not rec.exists():
        pytest.skip("archive not here")
    from integration.rec_header import round_timestamp
    assert round_timestamp(rec) == "2026-12-16T22:28:41Z"


def _db():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE derived_metrics (metric_id INTEGER PRIMARY KEY AUTOINCREMENT, match_id INTEGER, "
                 "metric_name TEXT, metric_value REAL, is_ai_generated INTEGER, metric_text TEXT)")
    return NS(get_connection=lambda: conn), conn


def test_round_times_are_added_without_replacing_any():
    from analysis.match_builder import add_round_times, load_round_times
    db, _conn = _db()
    assert add_round_times(db, 1, {1: "2026-12-16T22:28:41Z"}) == 1
    assert add_round_times(db, 1, {1: "2026-12-16T22:00:00Z", 2: "2026-12-16T22:32:03Z"}) == 1
    assert load_round_times(db) == {1: {1: "2026-12-16T22:28:41Z", 2: "2026-12-16T22:32:03Z"}}
    assert add_round_times(db, 1, {}) == 0


# -- comms from the server ----------------------------------------------------------------------------------

class _Index:
    def __init__(self, conn):
        pass

    def find(self, when, users, n_rounds=None):
        return {"a": 11, "b": 12, "c": 12}.get(sorted(users)[0])


def test_each_server_match_goes_on_its_copy_here_or_nowhere(monkeypatch):
    import analysis.match_identity as mi
    from integration import server_comms
    monkeypatch.setattr(mi, "Index", _Index)
    entry = lambda u, mid: {"match_id": mid, "played_at": "2026-11-12T18:57:00", "users": [u], "n_rounds": 1,
                            "rounds": [{"round_number": 1, "ours": [], "lines": [{"t": 1, "speaker": "me"}]}]}
    data = {"matches": [entry("a", 1), entry("b", 2), entry("c", 3), entry("z", 4)]}
    http = NS(get=lambda url, headers=None, timeout=None: NS(status_code=200, json=lambda: data))
    db, _conn = _db()
    got = server_comms.fetch(db, http=http, url="http://server", key="k")
    assert got == {"matches": 1, "not_found": 3, "lines": 1}          # b and c both landed on 12: neither is kept
    assert list(server_comms.load_comms(db)) == [11]
    assert server_comms.load_comms(db)[11]["server_match_id"] == 1
    down = NS(get=lambda *a, **k: NS(status_code=404, json=lambda: {}))
    assert "404" in server_comms.fetch(db, http=down, url="http://server", key="k")["error"]
    assert list(server_comms.load_comms(db)) == [11]                  # what was saved stays


def test_the_server_sends_speech_flags_and_opening_checks(tmp_path):
    from database.db_manager import DatabaseManager
    from database.migrations import run_migrations
    from database.repositories import Repository
    from server.services.comms_export import export
    db = DatabaseManager(db_path=tmp_path / "m.db")
    run_migrations(db)
    repo = Repository(db_manager=db)
    with repo.db.get_connection() as c:
        c.execute("INSERT INTO matches (match_id, datetime, map, opponent_name, result) VALUES "
                  "(5, '2026-11-12T18:57:00', 'Chalet', 'X', 'win')")
        c.execute("INSERT INTO players (player_id, name, is_team_member) VALUES (1, 'Hector', 1)")
        c.execute("INSERT INTO player_aliases (player_id, alias) VALUES (1, 'K3nyooo')")
        timeline = {"rounds": [{"round_number": 1, "ours": ["Hector"], "items": [
            {"t": 3, "end": 4, "kind": "speech", "speaker": "Hector", "text": "Cav top of stairs", "alert": True,
             "source": "voice", "over": []},
            {"t": 9, "kind": "Kill", "killer": "Hector", "victim": "x"},
            {"t": 12, "end": 13, "kind": "speech", "speaker": "Hector", "text": "  ", "alert": False}]}],
            "flags": [{"kind": "talk_over", "round": 1}, {"kind": "callout_then_death", "round": 1, "t": 9,
                                                         "players": ["Hector"], "text": "x"}], "sources": ["voice"]}
        cov = {"findings": [{"round": 1, "operator": "Ash", "victim": "Hector", "called": True, "caller": "Hector",
                             "secs_before": 4.0, "snippet": "ash"}]}
        for name, value in (("comms_timeline", timeline), ("callout_coverage", cov)):
            c.execute("INSERT INTO derived_metrics (match_id, metric_name, metric_value, metric_text) VALUES (5, ?, 0, ?)",
                      (name, json.dumps(value)))
        c.commit()
    (m,) = export(repo)["matches"]
    assert m["played_at"] == "2026-11-12T18:57:00" and m["n_rounds"] == 0
    assert m["rounds"][0]["lines"] == [{"t": 3, "end": 4, "speaker": "Hector", "text": "Cav top of stairs",
                                        "alert": True}]                     # speech only, blank lines dropped
    assert [f["kind"] for f in m["flags"]] == ["callout_then_death"]       # talk-over is left out
    assert m["openings"][0]["called"] is True and "snippet" not in m["openings"][0]


# -- the page -----------------------------------------------------------------------------------------------

def test_the_stats_tab_shows_shooting_guns_comms_and_moments():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from gui.stats_view import StatsView
    r, _p = _facts(shots={1: FIRE}, comms=COMMS)
    r.started = datetime(2026, 11, 12, 17, 29, 57).timestamp()
    v = StatsView()
    v._on_loaded(("x",), [r])
    assert v.shooting_table.item(0, 0).text() in ("me", "mate")
    shooting = {v.shooting_table.item(i, 0).text(): v.shooting_table.item(i, 6).text()
                for i in range(v.shooting_table.rowCount())}
    assert shooting == {"me": "0", "mate": "–"}                            # mate's round wasn't read
    assert v.player_table.horizontalHeaderItem(12).text() == "Team kills"
    rows = {v.gun_table.item(i, 1).text(): v.gun_table.item(i, 6).text() for i in range(v.gun_table.rowCount())}
    assert rows["9mm C1"].startswith("20%")                                # everyone else: 10 of 50
    assert v.comms_table.rowCount() == 2 and "called out before it in 0 of 1" in v.comms_note.text()
    v.moment_box.setCurrentIndex(v.moment_box.findData("Deaths"))
    assert v.moment_table.rowCount() == 2 and not v.moment_table.cellWidget(0, 6).isEnabled()
    assert v.moment_table.item(0, 5).text() == "not recorded"
    v._segments = [(datetime(2026, 11, 12, 17, 21, 20).timestamp(), float("inf"), Path("2026-11-12 17-21-20.mp4"))]
    v._fill_moments()
    assert v.moment_table.cellWidget(0, 6).isEnabled()
    assert v.moment_table.item(0, 5).text() == "2026-11-12 17-21-20, 9:32"          # 517 + 60 - 5 seconds
    v.deleteLater()
    app.processEvents()
