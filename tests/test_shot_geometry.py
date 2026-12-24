"""Shot direction: toward a living enemy inside the cone, or not."""
from integration import shot_geometry as G


def _track(x, y, yaw, t0=40, t1=60):
    return {"pts": [[t / 4, x, y, 0.0, yaw] for t in range(t0 * 4, t1 * 4)]}


TEAMS = {"me": 0, "mate": 0, "foe": 1}


def test_shot_toward_an_enemy_in_the_cone():
    pos = {"players": {"me": _track(0, 0, 0.0), "foe": _track(10, 2, 90.0)}, "died": {}}
    out = G.aimed_shots([(50, "me", 3, 7)], pos, TEAMS)            # foe at ~11 degrees
    assert out["me"]["toward_enemy"] == 3 and out["me"]["away"] == 0
    assert out["me"]["weapons"][7] == {"toward_enemy": 3, "away": 0}


def test_shot_away_from_every_enemy_and_teammates_never_count():
    pos = {"players": {"me": _track(0, 0, 0.0), "mate": _track(10, 0, 0.0),
                       "foe": _track(-10, 0, 0.0)}, "died": {}}
    out = G.aimed_shots([(50, "me", 2, 7)], pos, TEAMS)            # teammate ahead, foe behind
    assert out["me"]["away"] == 2 and out["me"]["toward_enemy"] == 0


def test_a_dead_enemy_is_not_a_target():
    pos = {"players": {"me": _track(0, 0, 0.0), "foe": _track(10, 0, 0.0)}, "died": {"foe": 45.0}}
    assert G.aimed_shots([(50, "me", 1, 7)], pos, TEAMS)["me"]["away"] == 1


def test_no_facing_that_second_is_unknown_not_away():
    pos = {"players": {"me": _track(0, 0, None), "foe": _track(10, 0, 0.0)}, "died": {}}
    out = G.aimed_shots([(50, "me", 4, 7)], pos, TEAMS)
    assert out["me"]["unknown"] == 4 and out["me"]["away"] == 0


def test_debrief_reports_share_toward_enemy_and_damage_per_such_shot():
    from analysis.team_facts import fire_discipline, fire_discipline_lines
    rnd = {"players": {"Eli": {"shots": 60, "reloads": 1, "reload_after": [20], "weapons": [],
                               "damage": 120, "damage_shots": 60, "hits": 3,
                               "shots_toward_enemy": 40, "shots_away": 20}}}
    fd = fire_discipline({1: rnd}, {"eli"})
    text = "\n".join(fire_discipline_lines(fd, {"eli": "Elijah"}))
    assert "67% of shots toward an enemy (3.00 damage per such shot)" in text
    assert "upper bound" in text


def test_a_shot_is_judged_by_where_the_shooter_faced_when_it_was_fired(monkeypatch):
    # 2026-12-24: a burst stamped at late-stream second 50 was fired about LAG s earlier on the movement clock.
    # The shooter faces the foe until 49.25, then turns away.
    pts = [[t / 4, 0.0, 0.0, 0.0, 0.0 if t / 4 < 49.25 else 180.0] for t in range(160, 240)]
    pos = {"players": {"me": {"pts": pts}, "foe": _track(10, 0, 0.0)}, "died": {}}
    assert G.aimed_shots([(50, "me", 2, 7)], pos, TEAMS)["me"]["toward_enemy"] == 2
    monkeypatch.setattr(G, "LAG", 0.0)
    assert G.aimed_shots([(50, "me", 2, 7)], pos, TEAMS)["me"]["away"] == 2
