"""
Fights from the replay (roadmap step 13): the fire record keeps every credited health drop and burst of fire
(fire_enrich version 6), and analysis/replay_fights runs the night report's fight rules on them, so the Stats tab can
show fights for every stored game.
"""
from analysis import replay_fights as RF
from analysis import stats_page as SP
from integration import damage as D
from integration import fire_enrich as FE

SIDES = {"Me": "Attack", "Mate": "Attack", "Foe": "Defence", "Foe2": "Defence"}


def _record(hits):
    return {"sides": SIDES, "hit_log": hits}


def _kill(t, killer, victim):
    return {"t": t, "killer": killer, "victim": victim}


# -- what the fire record keeps --------------------------------------------------------------------------------

def test_the_trace_marks_bullet_hits_and_their_place_in_the_stream():
    ev = {"users": ["Me", "Foe"], "team": {"Me": 0, "Foe": 1}, "feed": [], "clock_ticks": 200,
          "bursts": [(50, "Foe", 2, 7, 480)], "gadgets": [], "uses": [],
          "health": {0xF0000001: [(0, 100, 10), (50, 70, 500), (90, 60, 900)]}}
    trace = []
    D.attribute_evidence(ev, {0xF0000001: "Me"}, trace=trace)
    assert [(x["t"], x["who"], x["gun"], x["place"]) for x in trace] == [(50, "Foe", True, 500), (90, None, False, 900)]


def test_the_logs_keep_the_streams_order_inside_a_second():
    trace = [{"t": 10, "who": "Foe", "victim": "Me", "drop": 30, "left": 70, "gun": True, "place": 900},
             {"t": 10, "who": "Me", "victim": "Foe", "drop": 25, "left": 75, "gun": True, "place": 400},
             {"t": 12, "who": "Foe", "victim": "Me", "drop": 70, "left": 0, "gun": True, "place": None},
             {"t": 12, "who": "Foe", "victim": "Me", "drop": 5, "left": 70, "gun": False, "place": 1200}]
    ev = {"bursts": [(10, "Me", 2, 1, 390), (10, "Me", 1, 1, 395), (10, "Foe", 3, 2, 880)]}
    out = FE.logs(trace, ev)
    assert out["hit_log"] == [[10, "Me", "Foe", 25, 75, 1], [10, "Foe", "Me", 30, 70, 1],
                              [12, "Foe", "Me", 5, 70, 0], [12, "Foe", "Me", 70, 0, 1]]   # the unwritten last hit goes last
    assert out["shot_log"] == [[10, "Foe", 3], [10, "Me", 3]]


def test_refining_a_match_writes_the_logs_on_each_round():
    ev = {"users": ["Me", "Foe"], "team": {"Me": 0, "Foe": 1}, "feed": [(52, "Foe", "Me")], "clock_ticks": 200,
          "bursts": [(50, "Foe", 2, 7, 480)], "gadgets": [], "uses": [],
          "health": {0xF0000001: [(0, 100, 10), (50, 70, 500), (52, 0, 700)]}}
    shots = {"players": {"Foe": {"shots": 2, "weapons": []}, "Me": {"shots": 0, "weapons": []}}}
    FE.refine_match([(shots, ev)])
    assert shots["hit_log"][0] == [50, "Foe", "Me", 30, 70, 1]
    assert shots["shot_log"] == [[50, "Foe", 2]]


# -- fights ------------------------------------------------------------------------------------------------------

def test_hitting_first_and_losing():
    rec = _record([[10, "Me", "Foe", 30, 70, 1], [10, "Foe", "Me", 40, 60, 1], [11, "Foe", "Me", 60, 0, 1]])
    out = RF.round_fights(rec, [_kill(12, "Foe", "Me")])
    me, foe = out["me"], out["foe"]
    assert me.count("first_n") == 1 and me.count("first_lost") == 1 and me.count("first_won") == 0
    assert foe.count("second_n") == 1 and foe.count("second_won") == 1
    (d,) = me.deaths
    assert d.killer == "foe" and d.hit_killer and not d.repeek and d.first_of_round
    assert me.fights[0].hit_first and me.fights[0].won is False and me.fights[0].opponent == "foe"


def test_a_gap_over_three_seconds_starts_a_new_fight_and_dying_in_it_is_a_repeek():
    rec = _record([[10, "Me", "Foe", 20, 80, 1], [11, "Foe", "Me", 20, 80, 1],
                   [20, "Foe", "Me", 80, 0, 1]])
    out = RF.round_fights(rec, [_kill(20, "Foe", "Me")])
    assert out["me"].count("first_n") == 1 and out["me"].count("second_n") == 1
    (d,) = out["me"].deaths
    assert d.repeek


def test_gadget_damage_makes_no_fight_but_counts_as_hitting_the_killer():
    rec = _record([[10, "Me", "Foe", 40, 60, 0], [30, "Foe", "Me", 100, 0, 1]])
    out = RF.round_fights(rec, [_kill(30, "Foe", "Me")])
    assert out["me"].count("first_n") == 0 and out["me"].count("second_n") == 1
    assert out["me"].deaths[0].hit_killer


def test_the_last_enemy_and_the_team_ahead_are_counted_just_before_the_death():
    rec = _record([[50, "Foe2", "Me", 100, 0, 1]])
    kills = [_kill(30, "Me", "Foe"), _kill(50, "Foe2", "Me")]          # 2v1 when he dies, 20 s after his kill
    (d,) = RF.round_fights(rec, kills)["me"].deaths
    assert d.last_enemy and not d.ahead2 and d.after_own_kill and not d.first_of_round


def test_traded_means_a_teammate_killed_the_killer_within_five_seconds():
    rec = _record([[50, "Foe", "Me", 100, 0, 1]])
    assert RF.round_fights(rec, [_kill(50, "Foe", "Me"), _kill(55, "Mate", "Foe")])["me"].deaths[0].traded
    assert not RF.round_fights(rec, [_kill(50, "Foe", "Me"), _kill(56, "Mate", "Foe")])["me"].deaths[0].traded


def test_a_record_without_a_hit_log_has_no_fights():
    assert RF.round_fights({"sides": SIDES}, []) == {}
    assert RF.round_fights(None, []) == {}


# -- the Stats tab ----------------------------------------------------------------------------------------------

def _pr(name, pf):
    return SP.PlayerRound(1, name, "Ash", 0, 0, fights=pf, fought_as=name.lower())


def test_totals_add_fights_and_deaths():
    rec = _record([[10, "Me", "Foe", 30, 70, 1], [10, "Foe", "Me", 40, 60, 1], [11, "Foe", "Me", 60, 0, 1]])
    pf = RF.round_fights(rec, [_kill(12, "Foe", "Me")])["me"]
    t = SP.Totals()
    t.add_player(_pr("Me", pf))
    t.add_player(SP.PlayerRound(2, "Old", "Ash", 0, 0))                   # a round read before version 6: not counted
    assert t.fight_rounds == 1 and t.fights_per_round == 1.0
    assert t.fight_rate("first_lost") == 1.0 and t.fight_rate("second_won") is None
    assert t.fight_deaths == 1 and t.died_no_hit == 0


def test_everyone_else_leaves_out_the_chosen_players_and_counts_a_split_round_once():
    rows = (("me", (1, 0, 1, 0, 0, 0)), ("mate", (0, 0, 0, 1, 1, 0)), ("foe", (1, 1, 0, 1, 0, 1)))
    a = SP.RoundFacts(7, None, "Bank", "x", "attack", True, "Scrim", None, [_pr("Me", None)], 1, fight_rows=rows)
    b = SP.RoundFacts(7, None, "Bank", "x", "defense", False, "Scrim", None, [_pr("Foe", None)], 1, fight_rows=rows)
    t = SP.fight_others([a, b])
    assert t.fight_rounds == 1 and t.fights["second_n"] == 1 and t.fights["second_won"] == 1   # only Mate's


def _stored_round(record):
    """One stored round (Me and Mate on the roster, attacking) with the fire record `record`, as match_rounds reads it."""
    from datetime import datetime
    from types import SimpleNamespace as NS
    kills = [{"t": 12.0, "killer": "Foe", "victim": "Me", "headshot": False, "killer_ours": False, "victim_ours": True},
             {"t": 40.0, "killer": "Mate", "victim": "Foe", "headshot": True, "killer_ours": True, "victim_ours": False}]
    names = ["Me", "Mate", "Foe", "Foe2"]
    stats = [NS(player_id=i, player=NS(name=n, player_id=i), assists=0,
                operator=NS(name={"Me": "Ash", "Mate": "Thermite", "Foe": "Mute", "Foe2": "Jager"}[n],
                            side="attack" if SIDES[n] == "Attack" else "defense"),
                kills=sum(k["killer"] == n for k in kills), deaths=sum(k["victim"] == n for k in kills),
                plant_successful=False, ability_start=0, ability_used=0, secondary_start=0, secondary_used=0)
             for i, n in enumerate(names, 1)]
    rnd = NS(round_number=1, side="attack", site="Office", outcome="loss", player_stats=stats)
    match = NS(match_id=7, map="Chalet", match_type="CustomGameOnline", datetime_played=datetime(2026, 11, 12),
               rounds=[rnd])
    (r,) = SP.match_rounds(match, {1, 2}, {1: {"kills": kills}}, None, {}, None, {1: record}, None)
    return r


FOUGHT = _record([[5, "Me", "Foe", 20, 80, 1], [6, "Foe", "Me", 20, 80, 1],          # a first fight nobody won
                  [10, "Me", "Foe", 30, 50, 1], [10, "Foe", "Me", 40, 40, 1], [11, "Foe", "Me", 40, 0, 1],
                  [38, "Mate", "Foe", 30, 20, 1], [39, "Foe", "Mate", 10, 90, 1], [40, "Mate", "Foe", 20, 0, 1]])


def test_the_stats_tab_counts_fights_from_the_stored_round():
    r = _stored_round(FOUGHT)
    p = {x.name: x for x in r.players}
    assert p["Me"].fights.count("first_n") == 2 and p["Me"].fights.count("first_lost") == 1  # the 4 s gap splits them
    assert p["Me"].fights.deaths[0].repeek
    moments = SP.moments([r], "Hit first and lost")
    assert [(m.t, m.what) for m in moments] == [(10, "Me (Ash) hit Mute first and lost the fight")]
    assert [m.what for m in SP.moments([r], "Re-peeks")] == ["Me (Ash) fought Mute again and died"]
    s = SP.summarize([r])
    me = dict(s.players)["Me"]
    assert me.fight_rate("first_lost") == 0.5 and me.repeeks == 1 and me.died_traded == 0
    assert s.fight_others.fight_rounds == 2                                  # Foe and Foe2, not the roster
    assert SP.round_fights({"players": {}}, []) == {} and _stored_round({"players": {}}).players[0].fights is None


def test_the_stats_tab_shows_the_fights_tables():
    import pytest
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from gui.stats_view import EVERYONE_ELSE, StatsView
    v = StatsView()
    v._on_loaded(("x",), [_stored_round(FOUGHT)])
    rows = {v.fight_table.item(i, 0).text(): [v.fight_table.item(i, j).text() for j in range(7)]
            for i in range(v.fight_table.rowCount())}
    assert rows["Me"][4] == "50%  (1 of 2)"                                 # hit first: lost
    assert EVERYONE_ELSE in rows
    deaths = {v.death_table.item(i, 0).text(): v.death_table.item(i, 7).text() for i in range(v.death_table.rowCount())}
    assert deaths["Me"].startswith("100%")                                 # re-peeks
    assert "A fight is the bullets" in v.fight_note.text()
    v.moment_box.setCurrentIndex(v.moment_box.findData("Hit first and lost"))
    assert v.moment_table.rowCount() == 1
    v.deleteLater()
    app.processEvents()


def test_fight_moments_are_listed():
    rec = _record([[10, "Me", "Foe", 30, 70, 1], [10, "Foe", "Me", 40, 60, 1], [11, "Foe", "Me", 60, 0, 1]])
    assert "Hit first and lost" in SP.MOMENT_KINDS and "Re-peeks" in SP.MOMENT_KINDS
    pf = RF.round_fights(rec, [_kill(12, "Foe", "Me")])["me"]
    assert [(f.t0, f.won) for f in pf.fights if f.hit_first] == [(10, False)]
