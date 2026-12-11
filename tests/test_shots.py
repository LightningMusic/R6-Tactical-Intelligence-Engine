"""Shot decoding from the .rec ammo stream (integration/shots.py), on synthetic byte streams."""
import struct

from integration import shots as S

GAP = b"\xee" * 16   # filler that is neither 0x04 (TLV type) nor the marker


def _ev(eid, *field_pairs):
    """One ammo event: <eid><0000><77CA96DE> then value-first TLVs [04][value][22][hash]."""
    b = struct.pack("<I", eid) + b"\x00\x00\x00\x00" + S.AMMO_MARK
    for h, v in field_pairs:
        b += b"\x04" + struct.pack("<I", v) + b"\x22" + struct.pack("<I", h)
    return b


def _stream(*events):
    return GAP + GAP.join(events) + GAP


def test_ammo_events_parse_and_count_shots_and_reloads():
    a = [_ev(0xF0000001, (S.H_CURRENT_MAG, m), (S.H_LOADED, 30)) for m in (30, 29, 28, 30, 29)]
    b = [_ev(0xF0000002, (S.H_CURRENT_MAG, m)) for m in (20, 17, 20)]   # 3 shots then reload
    data = _stream(*a, *b)

    events = S.ammo_events(data)
    assert len(events) == 8
    assert events[0][1] == 0xF0000001 and events[0][2][S.H_CURRENT_MAG] == 30

    fire = S.weapon_fire(data)
    assert fire[0xF0000001]["shots"] == 3 and fire[0xF0000001]["reloads"] == 1
    assert fire[0xF0000001]["mag_size"] == 30           # from the loaded field
    assert fire[0xF0000002]["shots"] == 3
    assert fire[0xF0000002]["mag_size"] == 20           # no loaded field -> max current mag

    m = S.match_fire(data)
    assert m["total_shots"] == 6 and m["weapons_fired"] == 2
    assert m["weapons"][0]["shots"] >= m["weapons"][-1]["shots"]   # sorted most shots first


def test_short_mag_threshold_scales_with_the_magazine():
    """A rifle must keep the value the flat threshold was calibrated on, so only other classes
    move; the share exists because judging an 11-round shotgun by a rifle's 5 shots nearly
    produced a false coaching conclusion."""
    assert S.short_mag_for(31) == 5, "the legacy flat value, preserved for rifles"
    assert S.short_mag_for(26) == 4
    assert S.short_mag_for(11) == 2, "an 11-round slug shotgun"
    assert S.short_mag_for(7) == 1
    assert S.short_mag_for(6) == 1, "never zero, or every reload counts as topping off"


def test_short_mag_threshold_distrusts_impossible_capacities():
    """`loaded` reads 80/70/41/35 on some entities; those are not magazine sizes, so the flat
    fallback is used rather than inventing a threshold from a bad number."""
    for bogus in (0, None, 35, 41, 70, 80, 5):
        assert S.short_mag_for(bogus) == S.SHORT_MAG
    assert S.short_mag_for(32) == 5, "32 is legitimate: a 31-round magazine plus the chamber"


def test_weapon_fire_grades_short_reloads_per_weapon():
    # two magazines each reloaded after 4 of 11 shots, then a third still in hand (so it has no
    # reload after it and must not be counted as one)
    evs = [_ev(0xF00FA001, (S.H_CURRENT_MAG, m), (S.H_LOADED, 11)) for m in (11, 7, 11, 7, 11)]
    row = S.weapon_fire(_stream(*evs))[0xF00FA001]
    assert row["mag_size"] == 11
    assert row["reload_after"] == [4, 4]
    assert row["short_reloads"] == 0, "4 of 11 is most of the magazine, not a top-off"


def test_big_drop_is_a_reset_not_a_burst():
    data = _stream(*[_ev(0xF0000003, (S.H_CURRENT_MAG, m)) for m in (100, 70, 69)])
    fire = S.weapon_fire(data)
    assert fire[0xF0000003]["shots"] == 1               # 70->69; the 100->70 drop (30 > RESET_DROP) is a reset
    assert fire[0xF0000003]["resets"] == 1


def test_entity_id_in_hash_slot_is_skipped_and_empty_stream_is_safe():
    # a record whose "hash" is an entity id (top byte >= 0xF0) must be ignored
    data = _stream(_ev(0xF0000004, (0xF0ABCDEF, 5), (S.H_CURRENT_MAG, 30)),
                   _ev(0xF0000004, (S.H_CURRENT_MAG, 28)))
    events = S.ammo_events(data)
    assert all(0xF0ABCDEF not in f for _o, _e, f in events)       # the F0 hash was dropped
    assert S.weapon_fire(data)[0xF0000004]["shots"] == 2          # 30 -> 28

    assert S.ammo_events(b"") == []
    assert S.match_fire(b"\x00" * 64)["total_shots"] == 0
