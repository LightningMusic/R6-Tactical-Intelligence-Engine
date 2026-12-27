"""Secondary gadgets from the round's own item entities (integration/secondary_items.py)."""
import struct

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


def test_a_secondary_id_comes_before_the_ability_table():
    from integration import gadgets as G
    from integration.item_ids import ITEM_IDS
    clash = [rid for rid in ITEM_IDS if rid in G.TYPES]
    assert clash, "the test needs an id both tables name"
    rid = clash[0]
    assert (G.ITEM_IDS.get(rid) or G.TYPES.get(rid)) == ITEM_IDS[rid]
