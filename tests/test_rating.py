"""Roadmap step 3: the rating that replaced TPS, and counting trades once instead of twice."""
import shutil
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from analysis.metrics_engine import MetricsEngine
from analysis.rating import (AVERAGE, AVERAGE_KILL, AVENGED_DEATH, MIN_ROUNDS, OBJECTIVE, SCALE, UTILITY,
                             UTILITY_USUAL, WIN_CHANCE, Rating, describe, label_old_score, match_score, rate_match, round_points,
                             score, win_chance)
from analysis.round_sides import match_sides, readable_rounds
from analysis.trades import avenged_players, find_trades, stored_trades

CLIENT = Path(r"D:\R6_Archive\client_matches_2026-12-12.db")
US = [f"u{i}" for i in range(5)]
THEM = [f"t{i}" for i in range(5)]


def _stat(name, **kw):
    base = dict(player=NS(name=name, is_team_member=False), player_id=name, operator=NS(name="Thermite"), kills=0,
                deaths=0, assists=0, engagements_taken=0, engagements_won=0, plant_attempted=False,
                plant_successful=False, ability_used=0, ability_start=0, secondary_used=0, secondary_start=0)
    return NS(**{**base, **kw})


def _round(n=1, outcome="win", side="attack", **stats):
    return NS(round_number=n, outcome=outcome, side=side, resources=None,
              player_stats=[_stat(x, **stats.get(x, {})) for x in US + THEM])


def _pos(side="attack"):
    return {"def_team": 1 if side == "attack" else 0,
            "players": {**{n: {"team": 0} for n in US}, **{n: {"team": 1} for n in THEM}}}


def _ev(*kills, **kw):
    """Kills as (seconds, killer, victim)."""
    return {"kills": [{"t": t, "killer": a, "victim": b} for t, a, b in kills], **kw}


def _points(ev, outcome="win", side="attack"):
    m = NS(rounds=[_round(outcome=outcome, side=side)])
    pos = {1: _pos(side)}
    (rd,) = readable_rounds(m, {1: ev}, None, pos)
    return round_points(rd, match_sides(m, {1: ev}, None, pos))


# ── trades ───────────────────────────────────────────────────────────────

def test_a_trade_is_one_avenged_death_and_one_revenge_kill():
    t = find_trades([(10, "t0", "u0"), (12, "u1", "t0"), (30, "u2", "t1")])
    assert t.avenged == {0} and t.revenge == {1}


def test_trades_need_time_and_timing():
    assert find_trades([(10, "t0", "u0"), (15, "u1", "t0")]).avenged == set()           # five seconds: too late
    assert find_trades([(None, "t0", "u0"), (None, "u1", "t0")]).avenged == set()       # no clock: no claim
    assert find_trades([(12, "u1", "t0"), (10, "t0", "u0")]).revenge == {0}             # stored out of order
    assert find_trades([(10, "t0", "u0"), (11, "t0", "t0")]).avenged == set()           # blew themselves up


def test_the_saved_flag_is_not_trusted():
    """Both kills of a pair were saved as trade=True, so the avenger looked avenged too."""
    kills = [{"t": 10, "killer": "T0", "victim": "U0", "trade": True},
             {"t": 12, "killer": "U1", "victim": "T0", "trade": True}]
    assert avenged_players(kills) == {"u0"} and stored_trades(kills).revenge == {1}


def test_kost_counts_only_the_avenged_death():
    ev = _ev((10, "t0", "u0"), (12, "u1", "t0"))
    ev["player_derived"] = {"t0": {"traded": 1}, "u0": {"traded": 1}}                   # as old imports saved it
    m = NS(rounds=[_round(u0={"deaths": 1}, t0={"deaths": 1})])
    s = MetricsEngine(m, {1: ev}).player_summary()
    assert s["u0"]["kost"] == 1.0 and s["t0"]["kost"] == 0.0


# ── what a kill is worth ─────────────────────────────────────────────────

def test_the_table_makes_sense():
    for a in range(1, 6):
        for d in range(1, 6):
            assert 0 < win_chance(a, d) < 1
            if a < 5:
                assert win_chance(a + 1, d) >= win_chance(a, d)
            if d < 5:
                assert win_chance(a, d + 1) <= win_chance(a, d)
    assert win_chance(0, 3) == 0 and win_chance(3, 0) == 1


def test_a_kill_is_worth_what_it_changed():
    p = _points(_ev((10, "u0", "t0")))
    gained = win_chance(5, 4) - win_chance(5, 5)
    assert p["u0"]["entry"] == pytest.approx(gained) and p["t0"]["entry"] == pytest.approx(-gained)


def test_the_last_kill_of_a_stomp_is_worth_little_and_a_clutch_kill_a_lot():
    stomp = _points(_ev(*[(10 * i + 10, "u0", f"t{i}") for i in range(5)]))
    last = win_chance(5, 0) - win_chance(5, 1)
    assert last < 0.03
    assert stomp["t4"]["clutch"] == pytest.approx(-last)            # dying last in a 5v1 costs next to nothing
    lost_four = [(10 * i + 10, "t0", f"u{i}") for i in range(4)]
    ace = _points(_ev(*lost_four, *[(100 + 10 * i, "u4", f"t{i}") for i in range(5)]))
    assert ace["u4"]["clutch"] == pytest.approx(1 - win_chance(1, 5))
    assert ace["u4"]["clutch"] > sum(stomp["u0"].values())


def test_an_avenged_death_costs_half():
    p = _points(_ev((10, "t0", "u0"), (12, "u1", "t0")))
    cost = win_chance(5, 5) - win_chance(4, 5)
    assert sum(p["u0"].values()) == pytest.approx(-cost * (1 - AVENGED_DEATH))
    assert p["u1"]["trades"] == pytest.approx(win_chance(4, 4) - win_chance(4, 5))


def test_nobody_is_charged_for_a_teammate_they_did_not_trade():
    assert set(_points(_ev((10, "t0", "u0")), outcome="loss")) == {"t0", "u0"}


def test_running_out_the_clock_alone_is_a_clutch():
    kills = [(10 * i + 10, "t0", f"u{i}") for i in range(4)]
    p = _points(_ev(*kills, (90, "u4", "t0")), side="defense")       # 1v4 left, we were defending, and we won
    assert p["u4"]["clutch"] == pytest.approx(win_chance(4, 1) + (win_chance(5, 1) - win_chance(4, 1)))


def test_a_team_kill_costs_the_killer():
    p = _points(_ev((10, "u1", "u0")), outcome="loss")
    assert p["u1"]["fights"] < 0 and p["u0"]["entry"] < 0


# ── the score ────────────────────────────────────────────────────────────

def _rated(ev, **stats):
    m = NS(rounds=[_round(**stats)])
    return rate_match(m, {1: ev}, None, {1: _pos()})


def test_plants_and_utility_count():
    kill = (10, "u0", "t0")
    plain = _rated(_ev(kill))["u1"].points
    plant = _rated(_ev(kill, objective_attempts=[{"kind": "plant", "username": "U1", "completed": True}]))["u1"]
    assert plant.parts["objective"] == OBJECTIVE and plant.points == pytest.approx(plain + OBJECTIVE)
    cut = _rated(_ev(kill, objective_attempts=[{"kind": "plant", "username": "u1", "completed": False}]))["u1"]
    assert cut.parts["objective"] == 0
    seen = dict(utility_tracked=True, secondary_tracked=True,
                player_derived={"u1": {"secondary_start": 2, "secondary_used": 2}})
    used = _rated(_ev(kill, **seen), u1={"ability_start": 4, "ability_used": 4})["u1"]
    assert used.parts["utility"] == pytest.approx(UTILITY * (1 - UTILITY_USUAL["attack"]))
    assert _rated(_ev(kill), u1={"ability_start": 4})["u1"].parts["utility"] == 0       # not measured: neutral


def test_score_is_one_for_average_and_never_negative():
    assert score(0.0, 10) == 1.0 and score(-50.0, 10) == 0.0 and score(1.0, 0) is None
    assert match_score(None) is None and match_score(Rating(MIN_ROUNDS - 1, 0.5, {})) is None
    r = _rated(_ev((10, "u0", "t0")))["u0"]
    assert 1 + sum(r.part_scores().values()) == pytest.approx(r.score)
    assert "helped most by entry" in describe(r)


def test_a_linked_player_is_found_under_their_replay_name():
    m = NS(rounds=[_round()])
    m.rounds[0].player_stats[0].player.name = "Shown"
    got = rate_match(m, {1: _ev((10, "u0", "t0"))}, None, {1: _pos()}, {"shown": {"u0"}})
    assert got["u0"].parts["entry"] > 0


def test_rounds_that_cannot_be_followed_are_not_rated():
    m = NS(rounds=[_round()])
    assert rate_match(m, {1: _ev((None, "u0", "t0"))}, None, {1: _pos()}) == {}


# ── where it shows ───────────────────────────────────────────────────────

def test_the_old_score_is_labelled_and_cannot_be_picked_again():
    from analysis.coaching import METRIC_LABEL, METRICS
    assert "rating" in METRICS and "tps" not in METRICS
    assert "old formula" in METRIC_LABEL["tps"]
    once = label_old_score("a composite score (TPS) of 1.06")
    assert once == "a composite score (TPS (old formula)) of 1.06" and label_old_score(once) == once


def test_reports_show_the_rating(tmp_path, monkeypatch):
    import analysis.report_generator as rg
    from datetime import datetime
    monkeypatch.setattr(rg, "REPORTS_DIR", tmp_path)
    m = NS(rounds=[_round(n) for n in (1, 2, 3)], opponent_name="X", map="Villa", result="win", match_id=1,
           datetime_played=datetime(2026, 12, 15))
    for r in m.rounds:
        r.site = "A"
    e = MetricsEngine(m, {n: _ev((10, "u0", "t0")) for n in (1, 2, 3)}, {n: _pos() for n in (1, 2, 3)})
    metrics = dict.fromkeys(("win_rate", "attack_win_rate", "defense_win_rate", "engagement_win_rate",
                             "drone_use_rate", "reinforcement_usage_rate", "man_advantage_conversion",
                             "clutch_rate"), 0.5)
    g, summary, ratings = rg.ReportGenerator(), e.player_summary(), e.ratings()
    want = f"{match_score(ratings['u0']):.2f}"
    for path in (g._write_html(m, metrics, summary, ratings, "r"), g._write_csv(m, summary, ratings, "r"),
                 g._write_txt(m, metrics, summary, ratings, "r")):
        text = Path(path).read_text(encoding="utf-8")
        assert want in text and "Rating" in text and "TPS" not in text


# ── against the real rounds ──────────────────────────────────────────────

@pytest.mark.skipif(not CLIENT.exists(), reason="the December 12 backup is not on this PC")
def test_the_numbers_come_from_the_real_rounds(tmp_path):
    from analysis.dashboard_stats import load_events_by_match, load_sides_by_match, team_name_aliases
    from database.db_manager import DatabaseManager
    from database.repositories import Repository
    copy = tmp_path / "c.db"
    shutil.copyfile(CLIENT, copy)
    repo = Repository(DatabaseManager(copy))
    matches = repo.get_all_matches_full()
    ids = [m.match_id for m in matches]
    events, sides, aliases = load_events_by_match(repo, ids), load_sides_by_match(repo, ids), team_name_aliases(repo)
    seen, swings, pairs = {}, [], []
    for m in matches:
        ev, pos = events.get(m.match_id), sides.get(m.match_id)
        for rd in readable_rounds(m, ev, None, pos):
            if (rd.ours, rd.theirs) != (5, 5):
                continue
            attack = rd.round.side == "attack"
            won = (rd.round.outcome == "win") == attack
            alive = [5, 5]
            for k in [None, *rd.kills]:
                if k is not None:
                    before = win_chance(*alive)
                    alive[0 if k.victim_ours == attack else 1] -= 1
                    swings.append(abs(win_chance(*alive) - before))
                n = seen.setdefault(tuple(alive), [0, 0])
                n[0] += 1
                n[1] += won
        old = MetricsEngine(m, ev, aliases=aliases)
        summary, tps = old.player_summary(), old.tactical_performance_score()
        for pid, r in rate_match(m, ev, None, pos, aliases).items():
            if r.rounds >= 4:
                pairs.append((r.score, summary[pid]["kd_ratio"], tps[pid]))
    assert seen[(5, 5)][0] >= 700
    for a, row in WIN_CHANCE.items():
        for d, want in zip(range(5, 0, -1), row):
            assert seen[(a, d)][1] / seen[(a, d)][0] == pytest.approx(want, abs=0.02), (a, d)
    assert sum(swings) / len(swings) == pytest.approx(AVERAGE_KILL, abs=0.005)

    import statistics as st
    scores, kd, tps = zip(*pairs)
    assert len(pairs) > 1000
    assert st.mean(scores) == pytest.approx(1.0, abs=0.03) and st.pstdev(scores) == pytest.approx(0.30, abs=0.03)
    assert st.correlation(tps, kd) > 0.95                       # why it was replaced
    assert st.correlation(scores, kd) < 0.80
