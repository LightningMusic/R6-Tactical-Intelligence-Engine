"""Roadmap step 1: man-advantage, clutches, plants, drone and reinforcement use, on small made-up rounds.
The same fixes are checked on real matches in test_backups_2026_12_12.py."""
from types import SimpleNamespace as NS

import pytest

from analysis.man_advantage import clutches, man_advantage
from analysis.metrics_engine import MetricsEngine, plants_by_player
from analysis.round_sides import match_sides, readable_rounds
from analysis.team_usage import Usage, drones_used, reinforcements_used

US = [f"u{i}" for i in range(5)]
THEM = [f"t{i}" for i in range(5)]


def _stat(name, op="Thermite", deaths=0, kills=0, **kw):
    base = dict(player=NS(name=name, is_team_member=False), player_id=name, operator=NS(name=op), kills=kills,
                deaths=deaths, assists=0, engagements_taken=0, engagements_won=0, plant_attempted=False,
                plant_successful=False, ability_used=0, ability_start=0, secondary_used=0, secondary_start=0)
    return NS(**{**base, **kw})


def _round(n=1, outcome="win", side="attack", names=None, **kw):
    return NS(round_number=n, outcome=outcome, side=side, resources=None,
              player_stats=[_stat(x) for x in (names or US + THEM)], **kw)


def _feed(*kills):
    return {"kills": [{"t": 10 * i, "killer": a, "victim": b} for i, (a, b) in enumerate(kills, 1)]}


def _pos(side="attack", us=US, them=THEM, **kw):
    """We are team 0; the defenders are team 1 when we attack."""
    return {"def_team": 1 if side == "attack" else 0,
            "players": {**{n: {"team": 0} for n in us}, **{n: {"team": 1} for n in them}}, **kw}


# ── sides ────────────────────────────────────────────────────────────────

def test_a_roster_is_not_the_whole_team():
    """In a pug `ours` is only the saved roster. The random teammates must not become enemies."""
    events = {1: _feed(("u3", "t0"), ("t1", "u4"), ("u0", "t1"))}
    m = NS(rounds=[_round()])
    sides = match_sides(m, events, ours={"u0"}, positions={1: _pos()})
    assert all(sides[n] for n in US) and not any(sides[n] for n in THEM)
    # without positions, the kills alone place everyone who fought
    sides = match_sides(m, events, ours={"u0"})
    assert sides["u4"] and not sides["t1"]


def test_sides_need_no_linked_players_at_all():
    m = NS(rounds=[_round()])
    assert man_advantage(m, {1: _feed(("u0", "t0"))}, None, {1: _pos()})["man_up"] == {
        "rounds": 1, "wins": 1, "win_rate": 1.0}


def test_a_leaver_makes_a_real_4v5_but_a_gap_does_not():
    four = US[:4] + THEM
    events = {n: _feed(("u0", "t0")) for n in (1, 2)}
    left = NS(rounds=[_round(1), _round(2, names=four)])
    got = list(readable_rounds(left, events, None, {1: _pos(), 2: _pos(us=US[:4])}))
    assert [(r.ours, r.theirs) for r in got] == [(5, 5), (4, 5)]
    gap = NS(rounds=[_round(1, names=four), _round(2)])           # u4 is back in round 2: round 1 lost them
    got = list(readable_rounds(gap, events, None, {1: _pos(us=US[:4]), 2: _pos()}))
    assert [r.round.round_number for r in got] == [2]


def test_an_unnamed_player_still_counts():
    m = NS(rounds=[_round(1, names=US + THEM[:4]), _round(2, names=US + THEM[:4])])
    events = {1: _feed(("u0", "")), 2: _feed(("u0", "t0"))}
    pos = {n: _pos(them=THEM[:4]) for n in (1, 2)}
    got = list(readable_rounds(m, events, None, pos))
    assert [(r.ours, r.theirs, r.deaths) for r in got] == [(5, 5, [False]), (5, 5, [False])]


def test_unreadable_rounds_are_left_out():
    m = NS(rounds=[_round()])
    assert not list(readable_rounds(m, {}, None, {1: _pos()}))                      # no events stored
    untimed = {1: {"kills": [{"t": None, "killer": "u0", "victim": "t0"}]}}
    assert not list(readable_rounds(m, untimed, None, {1: _pos()}))
    m.rounds[0].player_stats[5].deaths = m.rounds[0].player_stats[6].deaths = 1     # two died, one in the feed
    assert not list(readable_rounds(m, {1: _feed(("u0", "t0"))}, None, {1: _pos()}))


# ── clutches ─────────────────────────────────────────────────────────────

def test_clutch_counts_attempts_not_big_kill_rounds():
    last_alive = [("t0", u) for u in US[:4]]
    m = NS(rounds=[_round(1, "loss"), _round(2, "win"), _round(3, "win")])
    events = {1: _feed(*last_alive), 2: _feed(*last_alive[:3], ("u4", "t0"), ("t1", "u3"), ("u4", "t1")),
              3: _feed(*[("u0", t) for t in THEM])}                # an ace is not a clutch
    c = clutches(m, events, None, {n: _pos() for n in (1, 2, 3)})
    assert (c["attempts"], c["wins"], c["by_enemies"]) == (2, 1, {5: [1, 0], 4: [1, 1]})


# ── the engine: measured or None, never a made-up 0% ─────────────────────

def test_engine_says_not_measured_instead_of_zero():
    e = MetricsEngine(NS(rounds=[_round(), _round(2, side="defense")]))
    assert (e.man_advantage_conversion(), e.clutch_rate(), e.drone_use_rate(), e.reinforcement_usage_rate()) == (None,) * 4


def test_report_prints_not_measured():
    from analysis.report_generator import _pct
    assert _pct(None) == "not measured" and _pct(0.5) == "50%"


# ── plants ───────────────────────────────────────────────────────────────

def test_plants_come_from_the_replay_countdowns():
    ev = {"objective_attempts": [{"kind": "plant", "username": "U0", "completed": False},
                                 {"kind": "plant", "username": "u1", "completed": True},
                                 {"kind": "defuse", "username": "t0", "completed": True}]}
    assert plants_by_player(ev) == {"u0": False, "u1": True}
    m = NS(rounds=[NS(round_number=1, outcome="loss", side="attack", resources=None,
                      player_stats=[_stat("Shown", deaths=1), _stat("u0", deaths=1)])])
    s = MetricsEngine(m, {1: ev}, aliases={"shown": {"u1"}}).player_summary()
    assert (s["Shown"]["plants_successful"], s["Shown"]["kost_rounds"]) == (1, 1)      # the O in KOST
    assert (s["u0"]["plants_attempted"], s["u0"]["plants_successful"], s["u0"]["kost_rounds"]) == (1, 0, 0)


# ── drones and reinforcements ────────────────────────────────────────────

def test_reinforcements_are_the_pool_we_spent():
    pos = {"walls": {"start": 10, "end": 4}}
    assert reinforcements_used("defense", pos) == Usage(6, 10)
    assert reinforcements_used("attack", pos) is None              # that pool is theirs
    assert reinforcements_used("defense", {}) is None


def test_drones_count_prep_and_one_more_each():
    r = _round()
    r.player_stats[1].operator.name = "Twitch"                     # u1: gadget looks like a drone
    drones = [{"prep": True, "who": None}] * 4 + [
        {"prep": False, "who": "u0"}, {"prep": False, "who": "u0"}, {"prep": False, "who": "u1"},
        {"prep": False, "who": "t0"}, {"prep": False, "who": None}]
    assert drones_used(r, _pos(drones=drones)) == Usage(4 + 1, 5 + 4)
    assert drones_used(_round(side="defense"), _pos("defense", drones=drones)) is None
    assert drones_used(r, _pos()) is None                          # never decoded


@pytest.mark.parametrize("saved,expected", [(0, None), (7, 0.7)])
def test_saved_reinforcement_zero_means_unknown(saved, expected):
    r = _round(side="defense")
    r.resources = NS(team_reinforcements_used=saved, team_reinforcements_start=10)
    assert MetricsEngine(NS(rounds=[r])).reinforcement_usage_rate() == expected
