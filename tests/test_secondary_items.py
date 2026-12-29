"""Secondary gadgets from the round's own item entities (integration/secondary_items.py)."""
import struct

import pytest

from integration import secondary_items as SI
from integration.gadgets import INTRO
from integration.positions import FC

FRAG = 0x37802D1FB9
WIRE = 0x37802D1FFA
IDS = {FRAG: ("Frag Grenade", "Sledge"), WIRE: ("Barbed Wire", "Smoke")}


def _intro(ref, rid, cls=0x16F69084):
    pkt = INTRO + struct.pack("<I", ref) + b"\x00" * 8 + struct.pack("<I", cls) + struct.pack("<Q", rid) + b"\x00" * 8
    return b"\x00" + struct.pack("<I", ref) + b"\x00" * 4 + struct.pack("<I", len(pkt)) + pkt


def _sample(ref, x, y, z, flags=0x0380):
    return b"\x00" * 4 + struct.pack("<I", ref) + b"\x00" * 4 + struct.pack("<I", 26) + FC + struct.pack("<H3f", flags, x, y, z) + b"\x00" * 8


def _round(*chunks):
    data = b"".join(chunks)
    return data, (lambda off: off / 1000.0)        # one "second" per kilobyte of stream


def _pos(**tracks):
    return {"players": {n: {"pts": [[t / 4, x, y, 0.0, 0.0] for t in range(0, 240 * 4)]} for n, (x, y) in tracks.items()}}


def test_a_thrown_item_is_named_by_its_id_and_belongs_to_the_player_on_that_operator():
    data, t_at = _round(_intro(0xF0000010, FRAG), _sample(0xF0000010, 0.0, 0.0, -100.0),
                        _sample(0xF0000010, 0.4, 0.2, 0.3, flags=0x0280),          # in the hand: skipped
                        b"\x00" * 400, _sample(0xF0000010, 20.5, 10.2, 1.5), _sample(0xF0000010, 24.0, 12.0, 0.1))
    out = SI.decode_items(data, _pos(Sledge_P=(20.0, 10.0), Ash_P=(40.0, 0.0)), t_at,
                          {"Sledge_P": "SLEDGE", "Ash_P": "ASH"}, ids=IDS)
    assert len(out) == 1
    g = out[0]
    assert (g["gadget"], g["op"], g["who"], g["type_id"]) == ("Frag Grenade", "Sledge", "Sledge_P", hex(FRAG))
    assert (g["x"], g["y"], g["x_rest"], g["y_rest"], g["z_rest"]) == (20.5, 10.2, 24.0, 12.0, 0.1)
    assert g["t"] < g["t_rest"]
    assert "opened" not in g                                     # it broke nothing


def test_what_an_item_broke_comes_from_the_destruction_stream_naming_it():
    data, t_at = _round(_intro(0xF0000010, FRAG), _sample(0xF0000010, 0.0, 0.0, -100.0),
                        b"\x00" * 400, _sample(0xF0000010, 20.5, 10.2, 1.5), _sample(0xF0000010, 24.0, 12.0, 0.1))
    broke = {0xF0000010: [(5200, 7), (5000, 9), (5100, 7)], 0xF0000099: [(6000, 3)]}
    g = SI.decode_items(data, _pos(Sledge_P=(20.0, 10.0)), t_at, {"Sledge_P": "SLEDGE"}, ids=IDS, broke=broke)[0]
    assert (g["opened"], g["t_opened"]) == (2, 5.0)


def test_a_wire_gets_its_destroyed_time_from_the_destroyed_packet_and_a_frag_never_does():
    data, t_at = _round(_intro(0xF0000030, WIRE), _sample(0xF0000030, 0.0, 0.0, -100.0),
                        _intro(0xF0000031, FRAG), _sample(0xF0000031, 0.0, 0.0, -100.0),
                        b"\x00" * 300, _sample(0xF0000030, 30.0, 5.0, 0.0), _sample(0xF0000031, 40.0, 5.0, 0.0),
                        _sample(0xF0000030, 0.0, 0.0, 0.0, flags=0x04C0),          # armed a second later: not destroyed
                        b"\x00" * 2000, _sample(0xF0000031, 0.0, 0.0, 0.0, flags=0x0880),
                        _sample(0xF0000030, 0.0, 0.0, 0.0, flags=0x1FC0),          # a state dump: skipped
                        _sample(0xF0000030, 0.0, 0.0, 0.0, flags=0x0880))
    out = {g["gadget"]: g for g in SI.decode_items(data, _pos(Smoke_P=(30.0, 5.0), Sledge_P=(40.0, 5.0)), t_at,
                                                   {"Smoke_P": "SMOKE", "Sledge_P": "SLEDGE"}, ids=IDS)}
    wire_end = len(data) - 26                                   # the last packet's FC marker (26 bytes from its end)
    assert out["Barbed Wire"]["t_destroyed"] == round(wire_end / 1000.0, 2)
    assert "t_destroyed" not in out["Frag Grenade"]             # the flag only means "destroyed" for placed kinds


def test_a_wire_nobody_destroyed_has_no_destroyed_time():
    data, t_at = _round(_intro(0xF0000032, WIRE), _sample(0xF0000032, 0.0, 0.0, -100.0),
                        b"\x00" * 300, _sample(0xF0000032, 30.0, 5.0, 0.0))
    assert "t_destroyed" not in SI.decode_items(data, _pos(Smoke_P=(30.0, 5.0)), t_at, {"Smoke_P": "SMOKE"}, ids=IDS)[0]


def test_unused_items_unknown_ids_and_objects_not_parked_at_the_start_are_left_out():
    data, t_at = _round(_intro(0xF0000011, WIRE), _sample(0xF0000011, 0.0, 0.0, -100.0),          # never used
                        _intro(0xF0000012, 0x1234567890), _sample(0xF0000012, 0.0, 0.0, -100.0),
                        _sample(0xF0000012, 30.0, 5.0, 0.0),                                   # unknown id
                        _intro(0xF0000013, WIRE), _sample(0xF0000013, 31.0, 5.0, 0.0),
                        _sample(0xF0000013, 31.0, 5.0, 0.0))                                   # not an item
    assert SI.decode_items(data, _pos(Smoke_P=(30.0, 5.0)), t_at, {"Smoke_P": "SMOKE"}, ids=IDS) == []


def test_two_players_on_the_operator_the_one_where_it_was_let_go_owns_it():
    data, t_at = _round(_intro(0xF0000020, WIRE), _sample(0xF0000020, 0.0, 0.0, -100.0),
                        b"\x00" * 200, _sample(0xF0000020, 50.0, 8.0, 0.0))
    ops = {"Smoke_A": "SMOKE", "Smoke_B": "SMOKE"}
    out = SI.decode_items(data, _pos(Smoke_A=(10.0, 0.0), Smoke_B=(50.5, 8.0)), t_at, ops, ids=IDS)
    assert out[0]["who"] == "Smoke_B"
    out = SI.decode_items(data, _pos(Smoke_A=(10.0, 0.0), Smoke_B=(70.0, 8.0)), t_at, ops, ids=IDS)
    assert out[0]["who"] is None                          # neither was there: can't say, never a guess


def test_no_positions_means_no_answer():
    assert SI.decode_items(b"", None, lambda o: 0.0, {}, ids=IDS) is None
    assert SI.decode_items(b"", {"players": {}}, None, {}, ids=IDS) is None


def test_the_stats_page_counts_uses_only_where_the_gadget_taken_can_be_seen():
    from analysis import stats_page as SP
    from integration.item_ids import ITEM_IDS
    gadget, op = next(iter(ITEM_IDS.values()))
    rec = {"items": [{"who": "Elijah_P", "gadget": gadget, "t": 30.0}, {"who": "James_P", "gadget": gadget, "t": 80.0}],
           "secondaries": {"Elijah_P": gadget, "James_P": None}}
    SP.set_operator_options({})
    assert SP._utility(rec, {"elijah_p"}, op) == ((gadget, 30.0),)
    assert SP._utility(rec, {"james_p"}, op) is None                 # the replay can't say what he took
    assert SP._utility({"secondaries": {}}, {"elijah_p"}, op) is None    # an older record: not read
    SP.set_operator_options({op: [gadget]})                          # every option of the operator has an id
    assert SP._utility(rec, {"james_p"}, op) == ((gadget, 80.0),)
    assert SP._utility(dict(rec, items=[]), {"james_p"}, op) == ()    # read, and nothing used
    SP.set_operator_options({})


def test_ability_ids_never_name_a_secondary_or_a_death_drop_and_bandits_battery_is_confirmed():
    from integration.ability_ids import ABILITY_IDS
    from integration.gadget_types import DEATH_DROPS
    from integration.item_ids import ITEM_IDS
    assert not [rid for rid in ABILITY_IDS if rid in ITEM_IDS or rid in DEATH_DROPS]
    assert SI.ability_ids()[0x5917D2F8F3] == ("Shock Wire", "Bandit")
    assert all(tier in ("CONFIRMED", "PROBABLE", "PART", "WITHDRAWN") for _a, _o, tier in ABILITY_IDS.values())
    assert not [rid for rid in SI.ability_ids() if ABILITY_IDS[rid][2] != "CONFIRMED"]


def test_a_battery_is_read_as_bandits_ability_with_the_ability_ids():
    bat = 0x5917D2F8F3
    data, t_at = _round(_intro(0xF0000040, bat, cls=0x9A86604C), _sample(0xF0000040, 0.0, 0.0, -100.0),
                        b"\x00" * 300, _sample(0xF0000040, 30.0, 5.0, 0.0))
    ops = {"LightningMusic6": "BANDIT"}
    g = SI.decode_items(data, _pos(LightningMusic6=(30.0, 5.0)), t_at, ops, ids=SI.ability_ids())[0]
    assert (g["gadget"], g["op"], g["who"]) == ("Shock Wire", "Bandit", "LightningMusic6")
    assert SI.decode_items(data, _pos(LightningMusic6=(30.0, 5.0)), t_at, ops, ids=IDS) == []   # not a secondary


def test_an_emp_switching_a_battery_off_is_not_it_being_destroyed():
    # match 110 r1 (d24): off 67.88, back on 76.43 and again 76.91 (stream order 67.88, 76.91, 76.43)
    assert SI.emp_spans([67.88, 76.91, 76.43], end=170.0) == ([[67.88, 76.43]], None)
    assert SI.emp_spans([40.0, 55.0, 90.0], end=170.0) == ([[40.0, 55.0]], 90.0)   # Thatcher's 15 s, then off for good
    assert SI.emp_spans([160.0], end=170.0) == ([], None)          # too near the end to tell an EMP from a kill
    assert "Bulletproof Camera" not in SI.DESTROYABLE                # its bit repeats 1-66 s apart (d25)


def test_a_battery_switched_off_by_an_emp_gets_its_off_span():
    bat = 0x5917D2F8F3
    data, t_at = _round(_intro(0xF0000041, bat, cls=0x9A86604C), _sample(0xF0000041, 0.0, 0.0, -100.0),
                        b"\x00" * 300, _sample(0xF0000041, 30.0, 5.0, 0.0),
                        b"\x00" * 2000, _sample(0xF0000041, 0.0, 0.0, 0.0, flags=0x0880),
                        b"\x00" * 9000, _sample(0xF0000041, 0.0, 0.0, 0.0, flags=0x0880), b"\x00" * 30000)
    g = SI.decode_items(data, _pos(B_P=(30.0, 5.0)), t_at, {"B_P": "BANDIT"}, ids=SI.ability_ids())[0]
    assert len(g["emp_off"]) == 1 and round(g["emp_off"][0][1] - g["emp_off"][0][0]) == 9
    assert "t_destroyed" not in g and "t_off" not in g


def test_the_stats_page_reads_abilities_only_where_the_record_and_the_operator_allow():
    from analysis import stats_page as SP
    rec = {"abilities": [{"who": "Elijah_P", "gadget": "Shock Wire", "t": 20.0, "opened": 0},
                         {"who": "James_P", "gadget": "Electroclaw", "t": 70.0}]}
    assert SP._abilities(rec, {"elijah_p"}, "Bandit") == (("Shock Wire", 20.0, 0),)
    assert SP._abilities(rec, {"elijah_p"}, "Montagne") is None        # his shield is not an object: not read
    assert SP._abilities({"items": []}, {"elijah_p"}, "Bandit") is None  # a record from before version 14
    assert SP._abilities(dict(rec, abilities=[]), {"elijah_p"}, "Bandit") == ()


def test_one_object_written_twice_is_one_use_but_a_gadget_set_again_on_its_spot_is_two():
    from integration.secondary_items import merge_twins
    claw = {"who": "Elijah_P", "type_id": "0x37802d1c97", "x_rest": 49.7, "y_rest": -18.9, "z_rest": 17.5}
    twins = [dict(claw, t=27.8, t_rest=43.76), dict(claw, t=42.2, t_rest=44.07)]
    assert merge_twins(twins) == [twins[0]]
    again = [dict(claw, t=20.0, t_rest=20.5), dict(claw, t=60.0, t_rest=60.4)]     # came to rest 40 s apart
    assert len(merge_twins(again)) == 2
    other = [twins[0], dict(twins[1], who="James_P")]                               # a different owner
    assert len(merge_twins(other)) == 2


def test_ability_ids_take_the_charge_counter_evidence():
    from integration.ability_ids import ABILITY_IDS
    assert ABILITY_IDS[0x512B6EFE33][1:] == ("Lesion", "CONFIRMED")
    assert ABILITY_IDS[0x5B52EDC335][1:] == ("Kali", "CONFIRMED")
    assert ABILITY_IDS[0x5BA42DDF84][1:] == ("Fenrir", "CONFIRMED")
    assert ABILITY_IDS[0x53D5D2C065][2] == "WITHDRAWN"                             # not a Razorbloom use


def test_the_stats_page_reads_counted_abilities_and_old_records_stay_unread():
    from analysis import stats_page as SP
    rec = {"enrich_version": 15, "abilities": [], "ability_charges": {"Elijah_P": [50.2, 101.0], "James_P": [12.0]}}
    assert SP._abilities(rec, {"elijah_p"}, "Lion") == (("EE-ONE-D scan", 50.2, 0), ("EE-ONE-D scan", 101.0, 0))
    assert SP._abilities({"abilities": []}, {"elijah_p"}, "Lion") is None          # no counter times: not read
    assert SP._abilities(rec, {"elijah_p"}, "Vigil") is None                       # switched on: not counted yet
    gu = {"who": "Elijah_P", "gadget": "Gu Mine", "t": 30.0, "type_id": "0x512b6efe33"}
    assert SP._abilities({"enrich_version": 14, "abilities": [gu]}, {"elijah_p"}, "Lesion") is None
    assert SP._abilities({"enrich_version": 15, "abilities": [gu]}, {"elijah_p"}, "Lesion") == (("Gu Mine", 30.0, 0),)
    thorn = {"who": "Elijah_P", "gadget": "Razorbloom Shell", "t": 30.0, "type_id": "0x53d5d2c065"}
    assert SP._abilities({"enrich_version": 14, "abilities": [thorn]}, {"elijah_p"}, "Thorn") == ()


def _meter_stream(ref, values):
    """[record header for ref][0x9B814FCB][len 4][float] for each (late second, value): one clock reading per second."""
    from integration import positions as P
    out, sec = b"", 0
    for s, v in values:
        while sec <= s:
            out += P.CLOCK + b"\x04" + struct.pack("<I", sec); sec += 1
        out += bytes([0x23]) + struct.pack("<I", ref) + b"\0\0\0\0" + struct.pack("<I", 0x9B814FCB) + b"\x04" + \
            struct.pack("<f", v)
    return out


def test_a_switched_on_ability_is_read_from_its_meter_draining():
    from integration.damage import late_clock
    from integration.secondary_items import meter_spans
    ref = 0xF0001234
    # full at the start, written again only when it changes: Vigil cloaks at 24 s for 5 s, then 60-62 s with a flicker
    data = _meter_stream(ref, [(0, 1.0), (24, 0.93), (25, 0.86), (26, 0.79), (28, 0.65), (29, 0.65), (35, 0.99),
                               (60, 0.9), (61, 0.85), (61, 0.86), (62, 0.8), (90, 0.995), (91, 0.99)])
    spans = meter_spans(data, {"Elijah_P": [ref]}, late_clock(data)[0])["Elijah_P"]
    assert [round(b - a) for a, b in spans] == [4, 2]     # from the first falling value, not the full one 24 s before
    assert spans[0][0] == pytest.approx(24 - 0.1, abs=0.01)  # late second + 0.5 - LATE_STREAM_LAG
    # a drop of 0.005 is not a use
    assert len(spans) == 2


def test_the_stats_page_reads_switched_on_abilities_from_the_meter_record():
    from analysis import stats_page as SP
    rec = {"enrich_version": 16, "abilities": [], "ability_meters": {"Elijah_P": [[23.9, 28.9], [59.9, 61.9]],
                                                                       "James_P": []}}
    assert SP._abilities(rec, {"elijah_p"}, "Vigil") == (("ERC-7 cloak", 23.9, 0), ("ERC-7 cloak", 59.9, 0))
    assert SP._abilities(rec, {"james_p"}, "Caveira") == ()                       # item found, never switched on
    assert SP._abilities(rec, {"hector_p"}, "Nøkk") is None                       # item not found: not read
    assert SP._abilities({"abilities": []}, {"elijah_p"}, "Vigil") is None        # before version 16
    assert SP._abilities(rec, {"elijah_p"}, "Warden") is None                     # no reading for Warden yet


def test_a_secondary_id_comes_before_the_ability_table():
    from integration import gadgets as G
    from integration.item_ids import ITEM_IDS
    clash = [rid for rid in ITEM_IDS if rid in G.TYPES]
    assert clash, "the test needs an id both tables name"
    rid = clash[0]
    assert (G.ITEM_IDS.get(rid) or G.TYPES.get(rid)) == ITEM_IDS[rid]


def test_stats_page_counts_ability_damage_apart_from_secondaries():
    # fire record 17: an ability's damage is credited to its own object; secondaries stay in the Utility table
    from analysis.stats_page import _ability_effect
    record = {"players": {"Thorn_P": {"by_gadget": {"Razorbloom Shell": 40, "Nitro Cell": 80, "Claymore or Frag Grenade": 30,
                                                    "Remote Gas Grenade": 15},
                                      "gadget_kills": {"Razorbloom Shell": 1, "Nitro Cell": 1}}}}
    assert _ability_effect(record, {"thorn_p"}, (("Razorbloom Shell", 20.0, 0),)) == (55, 1)
    assert _ability_effect(record, {"thorn_p"}, None) is None                    # not read: no number
    assert _ability_effect(record, {"someone"}, ()) == (0, 0)


def _razor_round(tail_flags, pad_after=30000):
    """A Razorbloom thrown, landing at (30, 5, 0), then packets with `tail_flags`; one "second" per kilobyte."""
    razor = 0x55192E34C1
    return _round(_intro(0xF0000050, razor, cls=0x9A86604C), _sample(0xF0000050, 0.0, 0.0, -100.0),
                  b"\x00" * 300, _sample(0xF0000050, 30.0, 5.0, 0.0, flags=0x07E0), b"\x00" * 1000,
                  *[_sample(0xF0000050, 0.1, 0.0, 0.0, flags=f) for f in tail_flags], b"\x00" * pad_after)


def test_a_shell_its_owner_picked_up_is_marked_and_one_that_bloomed_or_stayed_is_not():
    ops = {"Thorn_P": "THORN"}
    data, t_at = _razor_round([0x0440] * 4)
    last = t_at(data.rfind(FC))
    at_shell = _pos(Thorn_P=(30.5, 5.0))
    g = SI.decode_items(data, at_shell, t_at, ops, ids=SI.ability_ids(), rises={"Thorn_P": [last + 0.4]})[0]
    assert g["picked_up"] == round(last, 2)
    assert (g["t_end"], g["end_flags"]) == (round(last, 2), "0440-0440-0440")     # how its packets ended, stored
    # her counter didn't go back up, or she was nowhere near it: not picked up
    assert "picked_up" not in SI.decode_items(data, at_shell, t_at, ops, ids=SI.ability_ids(), rises={"Thorn_P": [20.0]})[0]
    far = _pos(Thorn_P=(60.0, 5.0))
    assert "picked_up" not in SI.decode_items(data, far, t_at, ops, ids=SI.ability_ids(), rises={"Thorn_P": [last]})[0]
    # no rises given (an old caller): nothing marked
    assert "picked_up" not in SI.decode_items(data, at_shell, t_at, ops, ids=SI.ability_ids())[0]
    # a bloom ends on its world position once more and the destroyed bit
    data, t_at = _razor_round([0x0440, 0x0440, 0x05C0, 0x0820])
    last = t_at(data.rfind(FC))
    assert "picked_up" not in SI.decode_items(data, at_shell, t_at, ops, ids=SI.ability_ids(),
                                              rises={"Thorn_P": [last]})[0]
    # still resting when the round ended
    data, t_at = _razor_round([0x0440] * 4, pad_after=0)
    last = t_at(data.rfind(FC))
    g = SI.decode_items(data, at_shell, t_at, ops, ids=SI.ability_ids(), rises={"Thorn_P": [last]})[0]
    assert "picked_up" not in g and "t_end" not in g


def test_counter_rises_are_the_ability_counter_going_up(monkeypatch):
    from integration import positions as P
    from integration import replay_utility as RU
    from integration.damage import late_clock
    ref = 0xF0005678
    monkeypatch.setattr(RU, "loadout_owners", lambda data, users: {"Thorn_P": 1})
    monkeypatch.setattr(RU, "operator_gadget_items", lambda data, owners, slot_hash=RU.OWNER_ITEM_HASH: {"Thorn_P": [ref]})
    out, sec = b"", 0
    for s, v in [(0, 0), (0, 4), (20, 3), (30, 2), (41, 3), (50, 2)]:       # set to 4, two thrown, one taken back, thrown
        while sec <= s:
            out += P.CLOCK + b"\x04" + struct.pack("<I", sec); sec += 1
        out += bytes([0x23]) + struct.pack("<I", ref) + b"\0\0\0\0" + RU.PRIMARY_GADGET_COUNT + b"\x04" + struct.pack("<I", v)
    rises = SI.counter_rises(out, ["Thorn_P"], late_clock(out)[0])["Thorn_P"]
    assert rises == [pytest.approx(0 - 0.1, abs=0.11), pytest.approx(41 - 0.1, abs=0.01)]


def test_the_stats_page_does_not_count_a_picked_up_shell_as_a_use():
    from analysis import stats_page as SP
    tid = "0x55192e34c1"
    shells = [{"who": "Thorn_P", "gadget": "Razorbloom Shell", "t": 20.0, "type_id": tid, "picked_up": 41.0},
              {"who": "Thorn_P", "gadget": "Razorbloom Shell", "t": 45.0, "type_id": tid}]
    assert SP._abilities({"enrich_version": 19, "abilities": shells}, {"thorn_p"}, "Thorn") == (("Razorbloom Shell", 45.0, 0),)


def test_a_picked_up_shell_takes_no_damage_after_it_was_taken_back():
    from integration import gadget_damage as G
    shell = {"who": "Thorn_P", "gadget": "Razorbloom Shell", "t": 20.0, "t_rest": 21.0,
             "x": 30.0, "y": 5.0, "z": 0.0, "x_rest": 30.0, "y_rest": 5.0, "z_rest": 0.0}
    ev = {"abilities": [dict(shell, picked_up=41.0)]}
    assert G._ability_cands((31.0, 5.0, 0.0), 30.0, 20, ev)            # before she took it: still a candidate
    assert not G._ability_cands((31.0, 5.0, 0.0), 60.0, 20, ev)        # after: gone
    assert G._ability_cands((31.0, 5.0, 0.0), 60.0, 20, {"abilities": [shell]})