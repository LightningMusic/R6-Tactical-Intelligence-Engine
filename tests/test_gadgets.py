"""
Placed gadgets (roadmap step 8): the type comes from the object's own resource id, a named type belongs to the player
on the operator who carries it, objects that appear at a death are left out, and an unnamed object is never typed from
whoever stood nearest. The raw-byte scans are stubbed so the attribution and typing logic is what's under test.
"""
import struct

from integration import gadgets as G
from integration.gadget_types import DEATH_DROPS, TYPES

RAZORBLOOM = 0x55192E34C1
SURYA = 0x467E412A05
DEATH = next(iter(DEATH_DROPS))
UNKNOWN = 0x5A23121FFD                      # seen in most rounds, not named (yet)


def _positions():
    # Thorn_Guy at (0,0), Aruni-Guy 20 m away at (20,0), both on the floor at z 5
    return {"players": {
        "Thorn_Guy": {"pts": [[8.0, 0.0, 0.0, 5.0, 0.0], [40.0, 0.0, 0.0, 5.0, 0.0]]},
        "Aruni-Guy": {"pts": [[8.0, 20.0, 0.0, 5.0, 0.0], [40.0, 20.0, 0.0, 5.0, 0.0]]},
    }}


OPS = {"thorn_guy": "Thorn", "ARUNI-GUY": "Aruni"}


def _stub(monkeypatch, objects, kinds):
    monkeypatch.setattr(G, "placed_entities", lambda data, t_at: objects)
    monkeypatch.setattr(G, "object_types", lambda data: kinds)


def test_the_table_names_what_the_research_found():
    assert TYPES[RAZORBLOOM] == ("Razorbloom Shell", "Thorn")
    assert TYPES[SURYA] == ("Surya Gate", "Aruni")


def test_a_named_type_belongs_to_its_operator_even_when_someone_else_stands_closer(monkeypatch):
    # a Surya gate appears right next to Thorn_Guy: it is still Aruni's (the old decoder gave one to Thorn on Kanal)
    _stub(monkeypatch, [(0xF0001234, 10.0, 1.0, 0.0, 5.0)], {0xF0001234: SURYA})
    out = G.decode_gadgets(b"", _positions(), (lambda off: 0.0), OPS)
    assert len(out) == 1
    g = out[0]
    assert (g["who"], g["op"], g["type"], g["owner_by"]) == ("Aruni-Guy", "Aruni", "Surya Gate", "operator")
    assert g["type_id"] == hex(SURYA)


def test_objects_that_appear_at_a_death_are_left_out(monkeypatch):
    _stub(monkeypatch, [(0xF0005678, 10.0, 1.0, 0.0, 5.0)], {0xF0005678: DEATH})
    assert G.decode_gadgets(b"", _positions(), (lambda off: 0.0), OPS) == []


def test_an_unnamed_type_is_never_typed_from_the_nearest_operator(monkeypatch):
    _stub(monkeypatch, [(0xF0009999, 10.0, 1.0, 0.0, 5.0)], {0xF0009999: UNKNOWN})
    out = G.decode_gadgets(b"", _positions(), (lambda off: 0.0), OPS)
    assert len(out) == 1
    assert (out[0]["who"], out[0]["op"], out[0]["type"], out[0]["owner_by"]) == ("Thorn_Guy", "Thorn", "unidentified", "nearest")


def test_an_unnamed_object_with_nobody_close_is_left_out(monkeypatch):
    _stub(monkeypatch, [(0xF000aaaa, 10.0, 50.0, 50.0, 5.0)], {0xF000aaaa: UNKNOWN})
    assert G.decode_gadgets(b"", _positions(), (lambda off: 0.0), OPS) == []


def test_an_unnamed_object_on_another_floor_does_not_attribute(monkeypatch):
    _stub(monkeypatch, [(0xF000bbbb, 10.0, 0.5, 0.0, 9.0)], {0xF000bbbb: UNKNOWN})
    assert G.decode_gadgets(b"", _positions(), (lambda off: 0.0), OPS) == []


def test_usernames_with_punctuation_and_operators_with_accents_still_match(monkeypatch):
    # the old lookup stripped "_" and "-" on one side only, so these players got no operator at all
    _stub(monkeypatch, [(0xF0001234, 10.0, 1.0, 0.0, 5.0)], {0xF0001234: RAZORBLOOM})
    out = G.decode_gadgets(b"", _positions(), (lambda off: 0.0), {"Thorn_Guy": {"name": "THORN"}})
    assert out[0]["who"] == "Thorn_Guy" and out[0]["type"] == "Razorbloom Shell"
    assert G._norm("Jäger") == G._norm("jager") and G._norm("Nøkk") == G._norm("NOKK")


def test_a_named_type_whose_operator_is_not_in_the_round_keeps_its_name_without_an_owner(monkeypatch):
    _stub(monkeypatch, [(0xF0001234, 10.0, 1.0, 0.0, 5.0)], {0xF0001234: RAZORBLOOM})
    out = G.decode_gadgets(b"", _positions(), (lambda off: 0.0), {"aruni-guy": "Aruni"})
    assert out[0]["type"] == "Razorbloom Shell" and out[0]["who"] is None


def test_object_types_reads_the_resource_id_from_an_introduction_packet():
    ref = 0xF0181A36
    # as in a real round: 61 73 85 FE, the object's own ref, a transform block ending in float 1.0, the parent, ...
    body = (struct.pack("<I", ref) + b"\x00" * 30 + b"\x00\x00\x80\x3f\x00"
            + struct.pack("<I", 0xF0181A30) + b"\x00" * 4 + b"\x00" * 6 + struct.pack("<Q", SURYA) + b"\x00" * 20)
    pkt = G.INTRO + body
    data = b"\x11" * 13 + struct.pack("<I", len(pkt)) + pkt + b"\x22" * 8
    assert G.object_types(data) == {ref: SURYA}


def test_none_positions_returns_none():
    assert G.decode_gadgets(b"", None, (lambda off: 0.0), {}) is None
