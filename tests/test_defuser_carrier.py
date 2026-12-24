"""Who carried the defuser: from where its drop bursts start (integration/defuser_carrier.py)."""
from integration import defuser_carrier as DC


def _pos(**tracks):
    return {"players": {n: {"pts": [[t / 4, x, y, 0.0, 0.0] for t in range(0, 240 * 4)]} for n, (x, y) in tracks.items()},
            "died": {}}


def test_the_first_drop_names_the_first_carrier_and_each_drop_its_carrier():
    pos = _pos(Ash_P=(10.0, 0.0), Sledge_P=(30.0, 0.0), Thatcher_P=(50.0, 0.0))
    pos["died"] = {"Ash_P": 95.0}
    out = DC.carriers([(95.3, 10.2, 0.1, 0.0), (140.0, 30.4, 0.0, 0.0)], pos, ["Ash_P", "Sledge_P", "Thatcher_P"])
    assert out == {"first": "Ash_P", "how": "first drop", "drops": [(95.3, "Ash_P"), (140.0, "Sledge_P")]}


def test_a_drop_far_from_every_attacker_names_nobody():
    pos = _pos(Ash_P=(10.0, 0.0))
    out = DC.carriers([(100.0, 15.0, 0.0, 0.0)], pos, ["Ash_P"])
    assert out["drops"] == [(100.0, None)] and out["first"] is None


def test_without_a_drop_the_planter_carried_it_and_otherwise_nobody_can_say():
    pos = _pos(Ash_P=(10.0, 0.0))
    assert DC.carriers([], pos, ["Ash_P"], planter="Ash_P") == {"first": "Ash_P", "how": "planter", "drops": []}
    assert DC.carriers([], pos, ["Ash_P"]) == {"first": None, "how": None, "drops": []}


def test_a_player_dead_for_a_while_is_not_the_dropper():
    pos = _pos(Ash_P=(10.0, 0.0), Sledge_P=(11.5, 0.0))
    pos["died"] = {"Ash_P": 60.0}
    assert DC.dropper((100.0, 10.0, 0.0, 0.0), pos["players"], ["Ash_P", "Sledge_P"], pos["died"]) == "Sledge_P"
