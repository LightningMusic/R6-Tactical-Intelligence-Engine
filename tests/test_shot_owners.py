"""Tests for integration/shot_owners.py -- tying decoded weapon shots to players.

Built on synthetic byte streams shaped like the real replay, so the geometry the decoder relies on
(controller record -> loadout entity, init marker at +38, weapon id at +47) is pinned down.
"""
import struct

import pytest

from integration import shot_owners as SO
from integration import shots as S
from integration.replay_utility import CONTROLLER_INDICATOR, ID_INDICATOR


def _ammo_event(eid, mag, loaded=None):
    """<eid><0000> 77CA96DE  then value-first TLVs for current-mag (and optionally loaded)."""
    out = struct.pack("<I", eid) + b"\0\0\0\0" + S.AMMO_MARK
    out += b"\x04" + struct.pack("<I", mag) + b"\x22" + struct.pack("<I", S.H_CURRENT_MAG)
    if loaded is not None:
        out += b"\x04" + struct.pack("<I", loaded) + b"\x22" + struct.pack("<I", S.H_LOADED)
    return out


def _controller_handle(name, controller):
    """The head layout find_controllers reads: [CONTROLLER_INDICATOR][id] ... <name> ... <ID_INDICATOR>."""
    raw = name.encode()
    return (CONTROLLER_INDICATOR + struct.pack("<I", controller)
            + b"\x00" * 8
            + bytes([len(raw)]) + raw
            + b"\x00" * 4 + ID_INDICATOR)


def _controller_record(controller, loadout_entity):
    """[marker][controller][0000 0000] then the 0xC4DC5441 property -> loadout entity."""
    return (b"\x1b" + struct.pack("<I", controller) + b"\0\0\0\0"
            + struct.pack("<I", SO.LOADOUT_ENTITY) + struct.pack("<I", loadout_entity))


def _loadout_block(loadout_entity, weapon):
    """A loadout entity reference with the weapon's init marker at +38 and its id at +47."""
    block = struct.pack("<I", loadout_entity)      # offset 0..3
    block += b"\x00" * 34                          # 4..37
    block += SO.INIT_MARK                          # 38..41
    block += b"\x00" * 5                           # 42..46
    block += struct.pack("<I", weapon)             # 47..50
    return block


def _slot_record(controller, slot):
    """[marker][controller][0000 0000] then the 0xCA8DC027 property -> slot (the cross-check link)."""
    return (b"\x1b" + struct.pack("<I", controller) + b"\0\0\0\0"
            + struct.pack("<I", SO.LOADOUT_SLOT) + struct.pack("<I", slot))


PRIMARY = 0xF00FC107
SECONDARY = PRIMARY - SO.PAIR_STEP          # the pair sits three ids apart
CONTROLLER = 0xF00AE76D
LOADOUT = 0xF00AE756
NAME = "X4ktrey69"


def _stream():
    """A minimal round: one named controller owning a primary+secondary that both fired."""
    data = b"\x00" * 64
    data += _controller_handle(NAME, CONTROLLER)
    data += b"\x00" * 32
    data += _controller_record(CONTROLLER, LOADOUT)
    data += b"\x00" * 16
    data += _loadout_block(LOADOUT, PRIMARY)
    data += b"\x00" * 16
    # primary fired 2, secondary fired 1
    for mag in (30, 29, 28):
        data += _ammo_event(PRIMARY, mag, loaded=31) + b"\x00" * 8
    for mag in (20, 19):
        data += _ammo_event(SECONDARY, mag, loaded=21) + b"\x00" * 8
    return data


def test_weapon_owners_resolves_primary_and_secondary():
    data = _stream()
    owners = SO.weapon_owners(data, [NAME])
    assert owners.get(PRIMARY) == NAME
    assert owners.get(SECONDARY) == NAME, "secondary (primary - 3) should come along"


def test_player_fire_aggregates_shots_and_reloads():
    data = _stream()
    res = SO.player_fire(data, [NAME], cross_check=False)
    me = res["players"][NAME]
    assert me["shots"] == 3, "2 from the primary + 1 from the secondary"
    assert res["attributed_shots"] == 3
    assert res["unattributed_shots"] == res["total_shots"] - 3
    assert {w["eid"] for w in me["weapons"]} == {PRIMARY, SECONDARY}


def test_unattributed_shots_are_reported_not_dropped():
    """A weapon with no loadout link is still counted in the round total -- that is how attacker
    fire stays visible as a team number instead of silently vanishing."""
    data = _stream()
    stray = 0xF00FB2A5
    for mag in (25, 20):
        data += _ammo_event(stray, mag, loaded=26) + b"\x00" * 8
    res = SO.player_fire(data, [NAME], cross_check=False)
    assert stray not in {w["eid"] for w in res["players"][NAME]["weapons"]}
    assert res["total_shots"] == res["attributed_shots"] + res["unattributed_shots"]
    assert res["unattributed_shots"] >= 5


def test_no_controllers_means_no_guesses():
    """With no readable roster we emit nothing rather than attributing by position."""
    data = _stream()
    assert SO.weapon_owners(data, []) == {}
    assert SO.player_fire(data, [])["players"] == {}


def test_missing_player_is_absent_not_zero():
    """A player we could not measure must not appear with 0 shots -- "not measured" and "didn't
    shoot" have to stay distinguishable."""
    data = _stream()
    res = SO.player_fire(data, [NAME, "SomeoneElse"], cross_check=False)
    assert "SomeoneElse" not in res["players"]


def test_conflicting_links_are_dropped():
    """When the two independent links disagree about a weapon we drop it instead of picking one."""
    data = _stream()
    # a slot record for a DIFFERENT player placed just after the weapon's init block makes the
    # cross-check claim the primary for them
    other_ctrl = 0xF00AE76C
    data = data.replace(_loadout_block(LOADOUT, PRIMARY),
                        _loadout_block(LOADOUT, PRIMARY) + b"\x00" * 8
                        + _slot_record(other_ctrl, 0xF00FDEAF))
    head = _controller_handle("Mars5639", other_ctrl)
    data = data[:64] + head + data[64:]
    res = SO.player_fire(data, [NAME, "Mars5639"], cross_check=True)
    assert PRIMARY in res["conflicts"] or PRIMARY not in {
        w["eid"] for p in res["players"].values() for w in p["weapons"]}


def test_shots_per_kill():
    assert SO.shots_per_kill({"shots": 30}, 3) == 10.0
    assert SO.shots_per_kill({"shots": 30}, 0) is None, "no kills is no sample, not infinity"
    assert SO.shots_per_kill({}, 2) is None


def test_init_geometry_constants():
    """Guard the reverse-engineered offsets: the weapon id is 9 bytes into the init block."""
    assert SO.EID_AT == SO.INIT_AT + 9
    assert SO.INIT_MARK == bytes([0x5F, 0x85, 0xCC, 0x85])
