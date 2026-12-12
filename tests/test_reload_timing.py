"""Reserve-pool readings are not shots, and dying mid-reload is detectable."""
import struct

from integration import reload_timing as RT
from integration import shots as S


def test_reserve_readings_are_removed_only_above_capacity():
    # the real TCSG12 shape: 4 left, reload spikes to the reserve (113, 103), new magazine 10
    assert S.without_reserve([10, 9, 4, 113, 103, 10, 9], 11) == [10, 9, 4, 10, 9]
    assert S.without_reserve([5, 4], None) == [5, 4]          # no capacity: untouched
    assert S.without_reserve([1, 0, 30], 1) == [1, 0, 30]     # a gadget counter, not a magazine


def test_small_magazine_reload_no_longer_counts_phantom_shots():
    seq = [10, 9, 8, 113, 103, 10, 9]                          # 3 real shots, one reload
    assert S._count(seq)[0] == 13, "the old reading: the 113 -> 103 step counted as 10 shots"
    assert S._count(S.without_reserve(seq, 11))[0] == 3


def _ev(eid, *pairs):
    out = struct.pack("<I", eid) + b"\x00" * 4 + S.AMMO_MARK
    for h, v in pairs:
        out += b"\x04" + struct.pack("<I", v) + b"\x22" + struct.pack("<I", h)
    return out


def test_weapon_fire_uses_the_capacity_from_loaded():
    eid = 0xF00A0001
    stream = b"".join([_ev(eid, (S.H_CURRENT_MAG, m), (S.H_LOADED, 11))
                       for m in (10, 9, 8, 113, 103, 10, 9)])
    row = S.weapon_fire(stream)[eid]
    assert row["shots"] == 3 and row["reloads"] == 1


def test_reload_spans_start_on_the_spike_and_end_on_the_next_magazine_value():
    seq = [(10, 8), (19, 157), (21, 127), (25, 30), (40, 4), (41, 106), (42, 4), (60, 3), (61, 138)]
    assert RT.reload_spans(seq, 31) == [(19, 25), (41, 42), (61, None)]
    assert RT.reload_spans(seq, None) == []


def _raw(victim, when):
    return {"matchFeedback": [{"type": {"name": "Kill"}, "target": victim, "username": "x",
                               "elapsedSeconds": when}]}


def test_caught_when_death_falls_inside_an_unfinished_reload(monkeypatch):
    eid = 0xF00A0002
    events = [(o, eid, {S.H_CURRENT_MAG: v}) for o, v in ((160, 4), (161, 138), (162, 123))]
    monkeypatch.setattr(S, "ammo_events", lambda data: events)
    monkeypatch.setattr(S, "capacities", lambda data, ev=None: {eid: 17})
    out = RT.caught_reloading(b"", _raw("CES", 164), {eid: "CES"}, clock=lambda o: o)
    assert out == {"CES": {"died_at": 164, "caught": True, "reload_at": 161}}


def test_not_caught_once_the_magazine_is_back_or_the_reload_is_old(monkeypatch):
    eid = 0xF00A0003
    events = [(o, eid, {S.H_CURRENT_MAG: v}) for o, v in ((10, 8), (11, 157), (13, 30), (50, 2),
                                                          (51, 140))]
    monkeypatch.setattr(S, "ammo_events", lambda data: events)
    monkeypatch.setattr(S, "capacities", lambda data, ev=None: {eid: 31})
    done = RT.caught_reloading(b"", _raw("A", 14), {eid: "A"}, clock=lambda o: o)
    assert done["A"]["caught"] is False                       # reload finished at 13
    stale = RT.caught_reloading(b"", _raw("A", 70), {eid: "A"}, clock=lambda o: o)
    assert stale["A"]["caught"] is False                      # started 19 s before the death
    unseen = RT.caught_reloading(b"", _raw("Other", 14), {eid: "A"}, clock=lambda o: o)
    assert unseen == {}                                       # no visible weapons: not measured


def test_debrief_names_who_was_caught_reloading():
    from analysis.team_facts import fire_discipline, fire_discipline_lines
    rnd = lambda caught: {"players": {"Eli": {"shots": 30, "reloads": 1, "reload_after": [10],
                                              "weapons": [], "died_at": 90,
                                              "caught_reloading": caught}}}
    fd = fire_discipline({1: rnd(True), 2: rnd(False), 3: rnd(False)}, {"eli"})
    assert fd["players"]["eli"]["caught_reloading"] == 1
    assert fd["players"]["eli"]["deaths_timed"] == 3
    text = "\n".join(fire_discipline_lines(fd, {"eli": "Elijah"}))
    assert "Caught reloading (died mid-reload): Elijah 1 of 3 deaths" in text
