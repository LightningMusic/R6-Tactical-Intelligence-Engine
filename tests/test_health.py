"""Tests for integration/health.py -- health and damage from the raw .rec stream.

The decode rests on three facts about the numbers, each of which cost a wrong conclusion before it
was understood, so each gets a test:

  * maxima are Siege's armour ratings (100/110/125), which is what identifies the field at all;
  * health can EXCEED the maximum (Doc overheal) and the overheal decays by exactly 1 a tick, so a
    1-step drop is not a hit;
  * a 0 is Siege's DOWNED state as well as a death, so a series continues past it -- truncating
    there threw away every hit landed after a revive.
"""
import struct

import pytest

from integration import health as HL


def _record(entity: int, props: list[tuple[int, int]], marker: int = 0x1A) -> bytes:
    """One record: [marker][entity][0000] then [hash][tag 0x04][u32 value] per property."""
    out = bytes([marker]) + struct.pack("<I", entity) + b"\x00\x00\x00\x00"
    for h, v in props:
        out += struct.pack("<I", h) + b"\x04" + struct.pack("<I", v)
    return out


def _stream(entity: int, values: list[int], pad: bytes = b"\x99" * 40) -> bytes:
    """One record per reading, so the readings land in stream order."""
    return pad.join(_record(entity, [(HL.HP_HASH, v)]) for v in values)


def test_reads_a_health_series_in_stream_order():
    data = _stream(0xF013FE0F, [110, 68, 37, 6, 0])
    per = HL.hp_readings(data)
    assert [v for _o, v in per[0xF013FE0F]] == [110, 68, 37, 6, 0]


def test_damage_is_the_sum_of_the_drops():
    s = HL.clean_series([(0, 110), (1, 68), (2, 37), (3, 6), (4, 0)])
    assert s["damage"] == 110
    assert s["hits"] == 4
    assert s["start"] == 110
    assert s["died_at"] == 4


def test_a_series_that_never_shows_a_legal_maximum_is_rejected():
    """Identification rests on the armour ratings; without one of them this is some other field."""
    assert HL.clean_series([(0, 47), (1, 31), (2, 12)]) is None
    assert HL.clean_series([]) is None


def test_leading_junk_before_the_first_real_reading_is_skipped():
    """Records open with a stray value or a zero -- measured: [11, 0, 110, ...], [0, 125, ...]."""
    s = HL.clean_series([(0, 11), (1, 0), (2, 110), (3, 80), (4, 0)])
    assert s["start"] == 110
    assert s["damage"] == 110, "the junk must not count as 30 damage, nor the leading 0 as a death"
    assert s["died_at"] == 4


def test_overheal_decay_is_not_damage():
    """Doc's stim overheals ABOVE the maximum and it then decays by exactly 1 a tick. Counting
    those steps as hits turned a 145->141 decay into 4 phantom hits."""
    s = HL.clean_series([(0, 125), (1, 145), (2, 144), (3, 143), (4, 142), (5, 141)])
    assert s["hits"] == 0
    assert s["damage"] == 0
    assert s["revives"] == 1, "the rise to overheal is recorded"
    assert HL.MIN_DAMAGE == 2


def test_a_real_two_point_drop_still_counts():
    s = HL.clean_series([(0, 110), (1, 108)])
    assert s["hits"] == 1 and s["damage"] == 2


def test_the_series_continues_past_a_zero():
    """A 0 is DBNO as well as death. Over 32 rounds there are consistently MORE zeros than
    kill-feed kills, and cutting at the first one discarded all post-revive damage."""
    s = HL.clean_series([(0, 110), (1, 0), (2, 110), (3, 60), (4, 0)])
    assert s["zeros"] == 2
    # downed (110), revived, then chipped to 60 and finished off: 110 + 50 + 60
    assert s["damage"] == 220, "the revive is a rise; every later drop is real damage"
    assert s["hits"] == 3
    assert s["revives"] == 1
    assert s["died_at"] == 1, "died_at is still the FIRST zero"


def test_a_revive_cannot_invent_damage():
    s = HL.clean_series([(0, 110), (1, 0), (2, 110)])
    assert s["damage"] == 110 and s["hits"] == 1


def test_a_survivor_keeps_their_remaining_health():
    """A series simply ending mid-bar is a player who lived -- measured as [110, 66]."""
    s = HL.clean_series([(0, 110), (1, 66)])
    assert s["died_at"] is None and s["zeros"] == 0
    assert s["damage"] == 44


def test_round_health_keeps_only_entities_that_look_like_players():
    data = _stream(0xF013FE0F, [110, 60, 0]) + b"\x99" * 40 + _stream(0xF0009999, [47, 20, 3])
    out = HL.round_health(data)
    assert set(out) == {0xF013FE0F}


def test_values_above_the_ceiling_are_not_health():
    data = _stream(0xF013FE0F, [110, 60]) + b"\x99" * 40 + _record(0xF013FE0F, [(HL.HP_HASH, 70000)])
    per = HL.hp_readings(data)
    assert all(v <= HL.HP_CEILING for _o, v in per[0xF013FE0F])


def test_an_entity_ref_in_the_hash_slot_stops_the_record():
    """A property whose 'hash' has a 0xF0 high byte is an entity link, not a property, and reading
    past it walks into the next entity's data."""
    data = (bytes([0x1A]) + struct.pack("<I", 0xF013FE0F) + b"\x00\x00\x00\x00"
            + struct.pack("<I", 0xF0001234) + b"\x04" + struct.pack("<I", 7)
            + struct.pack("<I", HL.HP_HASH) + b"\x04" + struct.pack("<I", 110))
    assert HL.hp_readings(data) == {}


def test_damage_per_shot_is_round_level():
    """Deliberately not per-player: the write names the victim, not the shooter."""
    data = _stream(0xF013FE0F, [110, 70, 0])
    out = HL.damage_per_shot(data, shots=50)
    assert out["damage"] == 110
    assert out["shots"] == 50
    assert out["damage_per_shot"] == pytest.approx(2.2)
    assert out["players_measured"] == 1
    assert out["downs"] == 1


def test_damage_per_shot_with_no_shots_is_none_not_zero():
    data = _stream(0xF013FE0F, [110, 70])
    out = HL.damage_per_shot(data, shots=0)
    assert out["damage_per_shot"] is None, "unmeasurable, not a rate of zero"


def test_linking_uses_death_order():
    health = {0xA: {"died_at": 300, "damage": 1, "hits": 1, "zeros": 1, "start": 110,
                    "points": [], "revives": 0},
              0xB: {"died_at": 100, "damage": 1, "hits": 1, "zeros": 1, "start": 110,
                    "points": [], "revives": 0},
              0xC: {"died_at": None, "damage": 0, "hits": 0, "zeros": 0, "start": 110,
                    "points": [], "revives": 0}}
    out = HL.link_to_players(health, ["FirstToDie", "SecondToDie"])
    assert out == {0xB: "FirstToDie", 0xA: "SecondToDie"}
    assert 0xC not in out, "a survivor is never guessed at"
