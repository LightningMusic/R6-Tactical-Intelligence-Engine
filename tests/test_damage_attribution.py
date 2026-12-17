"""Tests for integration/damage.py -- crediting a health drop to whoever caused it.

The whole module rests on one fact that was expensive to establish: shots and health updates ride
in the SAME late stream as the round clock, while movement sits at lower offsets. Timing a shot
with positions.decode_round_timed's clock (built for the movement stream) returns the round-end
time for EVERY shot -- measured: all 256 shots in a round came back as 132.5 s, so nothing matched
and attribution looked impossible.
"""
import struct

import pytest

from integration import damage as DM
from integration import health as HL
from integration import positions as P


def _clock_readings(n: int, start: int = 0) -> bytes:
    """n clock readings, one per second, each as [CLOCK][0x04][u32 value]."""
    out = b""
    for k in range(n):
        out += P.CLOCK + b"\x04" + struct.pack("<I", max(0, start - k)) + b"\x55" * 8
    return out


def test_late_clock_makes_the_nth_reading_second_n():
    data = _clock_readings(10, start=44)
    at, n = DM.late_clock(data)
    assert n == 10
    # the first reading is second 0; a position after the fifth reading is second 4
    offs = []
    i = data.find(P.CLOCK)
    while i != -1:
        offs.append(i)
        i = data.find(P.CLOCK, i + 1)
    assert at(offs[0]) == 0
    assert at(offs[4]) == 4
    assert at(offs[-1]) == 9


def test_late_clock_before_any_reading_is_negative_not_a_crash():
    data = b"\x77" * 64 + _clock_readings(5)
    at, _n = DM.late_clock(data)
    assert at(0) == -1, "an offset ahead of the first tick has no second yet"
    assert at(10) == -1


def test_late_clock_with_no_readings_at_all():
    at, n = DM.late_clock(b"\x00" * 100)
    assert n == 0 and at(50) == -1


def test_shot_times_builds_its_own_clock_by_default(monkeypatch):
    """A regression guard for the bug that made attribution look impossible. Shots live in the LATE
    stream; positions.decode_round_timed's clock is built from movement samples at lower offsets
    and clamps every late-stream offset to the round end, so this module must use late_clock."""
    used = []
    monkeypatch.setattr(DM, "late_clock", lambda data: ((lambda o: used.append(o) or 7), 3))
    monkeypatch.setattr(DM._shots, "weapon_fire", lambda data: {1: {"shots": 2}})
    monkeypatch.setattr(DM._shots, "ammo_events", lambda data:
                        [(500, 1, {DM._shots.H_CURRENT_MAG: 30}),
                         (900, 1, {DM._shots.H_CURRENT_MAG: 28})])
    from integration import shot_owners
    monkeypatch.setattr(shot_owners, "chain_owners", lambda d, u, w: {1: "Shooter"})
    out = DM.shot_times(b"", ["Shooter"])
    assert out == [(7, "Shooter", 2)]
    assert used, "late_clock must actually be the clock that timed the shot"


def _stub_shots(monkeypatch, triples):
    """Stub the burst reader with (second, shooter, shots) bursts; each shooter fires one gun,
    whose entity id is derived from the name so per-gun damage can be checked too."""
    monkeypatch.setattr(DM, "_bursts", lambda data, users, c=None: [
        (t, who, n, hash(who) & 0xFFFF, t) for t, who, n in triples])


def _world(victim_team=1, shooter_team=0):
    """A dissect-shaped dict with two players on opposing sides."""
    return {
        "players": [{"username": "Shooter", "teamIndex": shooter_team},
                    {"username": "Mate", "teamIndex": shooter_team},
                    {"username": "Victim", "teamIndex": victim_team}],
        "matchFeedback": [{"type": {"name": "Kill"}, "username": "Shooter",
                           "target": "Victim", "elapsedSeconds": 5}],
    }


def test_attribution_credits_the_enemy_whose_shot_is_closest(monkeypatch):
    """The rule itself, with the stream reading stubbed out: the drop goes to the enemy whose shot sits
    closest to it, however much somebody else was firing, and never to the victim's own team."""
    clock = lambda off: off                      # offsets already in seconds, for the test
    monkeypatch.setattr(DM, "late_clock", lambda data: (clock, 10))
    _stub_shots(monkeypatch, [
        (5, "Shooter", 1), (4, "Mate", 6), (5, "Victim", 9),
    ])
    monkeypatch.setattr(HL, "round_health", lambda data: {
        0xF0A: {"start": 110, "points": [(0, 110), (5, 60)], "damage": 50, "hits": 1,
                "zeros": 0, "died_at": None, "revives": 0}})
    out = DM.attribute_evidence(DM.round_evidence(b"", {**_world(), "matchFeedback": []}), {0xF0A: "Victim"})
    assert out["players"]["Shooter"]["damage"] == 50
    assert out["players"]["Mate"]["damage"] == 0, "fired more, but further from the hit"
    assert out["players"]["Victim"]["damage"] == 0, "a victim never damages themselves"
    assert out["damage_attributed"] == 50 and out["damage_total"] == 50


def test_the_victims_own_side_is_excluded(monkeypatch):
    """A teammate of the victim who happened to be firing must not be credited."""
    monkeypatch.setattr(DM, "late_clock", lambda data: ((lambda o: o), 10))
    _stub_shots(monkeypatch, [
        (4, "Friendly", 50), (4, "Shooter", 2),
    ])
    monkeypatch.setattr(HL, "round_health", lambda data: {
        0xF0A: {"start": 110, "points": [(0, 110), (5, 0)], "damage": 110, "hits": 1,
                "zeros": 1, "died_at": 5, "revives": 0}})
    world = _world()
    world["players"].append({"username": "Friendly", "teamIndex": 1})   # the victim's side
    out = DM.attribute(b"", world)
    assert out["players"]["Shooter"]["damage"] == 110
    assert out["players"]["Friendly"]["damage"] == 0


def test_damage_with_no_candidate_is_left_unattributed(monkeypatch):
    """Unattributed damage is reported, never silently dropped onto someone."""
    monkeypatch.setattr(DM, "late_clock", lambda data: ((lambda o: o), 10))
    _stub_shots(monkeypatch, [(90, "Shooter", 5)])
    monkeypatch.setattr(HL, "round_health", lambda data: {
        0xF0A: {"start": 110, "points": [(0, 110), (5, 60)], "damage": 50, "hits": 1,
                "zeros": 0, "died_at": None, "revives": 0}})
    out = DM.attribute(b"", _world())
    assert out["damage_total"] == 50
    assert out["damage_attributed"] == 0
    assert out["players"]["Shooter"]["damage"] == 0


def test_overheal_decay_is_never_attributed(monkeypatch):
    """A 1-step drop is Doc's overheal decaying; crediting it would invent damage for a shooter."""
    monkeypatch.setattr(DM, "late_clock", lambda data: ((lambda o: o), 10))
    _stub_shots(monkeypatch, [(4, "Shooter", 5)])
    monkeypatch.setattr(HL, "round_health", lambda data: {
        0xF0A: {"start": 125, "points": [(0, 145), (5, 144), (6, 143)], "damage": 0, "hits": 0,
                "zeros": 0, "died_at": None, "revives": 0}})
    out = DM.attribute(b"", _world())
    assert out["damage_total"] == 0
    assert out["players"]["Shooter"]["damage"] == 0


def test_shots_are_counted_even_when_no_damage_is_attributed(monkeypatch):
    """damage-per-shot needs the denominator whether or not anything landed."""
    monkeypatch.setattr(DM, "late_clock", lambda data: ((lambda o: o), 10))
    _stub_shots(monkeypatch, [(2, "Shooter", 30)])
    monkeypatch.setattr(HL, "round_health", lambda data: {})
    out = DM.attribute(b"", _world())
    assert out["players"]["Shooter"]["shots"] == 30
    assert out["players"]["Shooter"]["damage_per_shot"] == 0.0
    assert out["shots_total"] == 30


def test_damage_per_shot_is_none_when_a_player_never_fired(monkeypatch):
    monkeypatch.setattr(DM, "late_clock", lambda data: ((lambda o: o), 10))
    _stub_shots(monkeypatch, [])
    monkeypatch.setattr(HL, "round_health", lambda data: {})
    out = DM.attribute(b"", _world())
    assert out["players"]["Shooter"]["damage_per_shot"] is None, "unmeasured, not zero"


def test_the_self_check_counts_agreement_with_the_kill_feed(monkeypatch):
    """The module grades itself: does its rule pick the killer the feed names?"""
    monkeypatch.setattr(DM, "late_clock", lambda data: ((lambda o: o), 10))
    _stub_shots(monkeypatch, [(4, "Shooter", 7)])
    monkeypatch.setattr(HL, "round_health", lambda data: {
        0xF0A: {"start": 110, "points": [(0, 110), (5, 0)], "damage": 110, "hits": 1,
                "zeros": 1, "died_at": 5, "revives": 0}})
    out = DM.attribute(b"", _world())
    assert out["checked"] == 1 and out["correct"] == 1
    assert out["victims_identified"] == 1
