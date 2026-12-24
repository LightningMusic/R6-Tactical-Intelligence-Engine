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


def test_the_stats_page_reads_the_carrier_for_attack_rounds_only():
    from analysis.stats_page import _carried
    rec = {"defuser": {"first": "Elijah_P", "how": "first drop", "drops": [[127.4, "Elijah_P"], [180.0, "James_P"]]}}
    assert _carried(rec, {"elijah_p"}, "attack", True) == (True, [(127.4, "Elijah_P")])
    assert _carried(rec, {"james_p"}, "attack", True) == (False, [(180.0, "James_P")])
    assert _carried(rec, {"elijah_p"}, "defense", True)[0] is None
    assert _carried({"defuser": {"first": None, "drops": []}}, {"elijah_p"}, "attack", True) == (None, [])
    assert _carried({}, {"elijah_p"}, "attack", True) == (None, [])         # a record from before version 9


def test_the_debrief_lists_our_first_carriers_and_drops():
    from analysis.team_facts import defuser_lines
    shots = {1: {"defuser": {"first": "Eli", "drops": [[107.0, "Eli"]]}},
             2: {"defuser": {"first": "Jim", "drops": []}},
             3: {"defuser": {"first": "Enemy1", "drops": [[90.0, "Enemy1"]]}},
             4: {"defuser": {"first": "Eli", "drops": []}}}
    lines = defuser_lines(shots, {"eli", "jim"}, {"eli": "Elijah", "jim": "James"})
    assert lines == ["- Carried the defuser first: Elijah (R1, R4), James (R2).",
                     "- Dropped the defuser (killed with it, or let it go): Elijah R1 at 1:47 in."]
    assert defuser_lines({1: {}}, {"eli"}) == []
