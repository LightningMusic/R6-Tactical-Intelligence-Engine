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


def test_other_side_aggregates_the_unnamed_weapons():
    """Attacker weapons carry no owner link, so they can only be reported as a team total. That
    total must be complete -- every shot we can't name has to land here."""
    data = _stream()
    stray = 0xF00FB2A5
    for mag in (25, 23, 20):
        data += _ammo_event(stray, mag, loaded=26) + b"\x00" * 8
    res = SO.player_fire(data, [NAME], cross_check=False)
    assert res["other_side"]["shots"] == res["unattributed_shots"]
    assert res["other_side"]["shots"] == 5, "25->23->20 is five shots"
    assert res["other_side"]["weapons"] >= 1
    assert res["players_resolved"] == 1


def test_totals_always_reconcile():
    data = _stream()
    res = SO.player_fire(data, [NAME], cross_check=False)
    named = sum(p["shots"] for p in res["players"].values())
    assert named == res["attributed_shots"]
    assert res["attributed_shots"] + res["unattributed_shots"] == res["total_shots"]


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


def test_mag_runs_splits_on_reloads_not_on_reserve_leaks():
    """A jump up ends a magazine with a reload; a huge drop (the reserve pool landing in the
    current-mag field) ends it WITHOUT counting as one. Real series from the replay:
    22..12 then the reserve values 165/143 then 22.. -- that is ONE reload after 10 shots."""
    seq = [22, 21, 19, 17, 16, 15, 14, 12, 165, 143, 22, 20]
    runs = S.mag_runs(seq)
    reloads = [n for n, reloaded in runs if reloaded]
    assert reloads == [10], "10 shots came out of the first magazine before the reload"


def test_reload_discipline_flags_topping_off():
    # three magazines, each reloaded after only a few shots
    seq = [30, 28, 27, 30, 29, 27, 30, 28, 26, 30]
    d = S.reload_discipline(seq)
    assert d["reload_after"] == [3, 3, 4]
    assert d["short_reloads"] == 3
    assert d["shots_per_reload"] == pytest.approx(3.3, abs=0.05)


def test_reload_discipline_dry_magazine_is_not_topping_off():
    seq = list(range(30, -1, -1)) + [30, 29]      # fired 30, reloaded dry, fired 1 more
    d = S.reload_discipline(seq)
    assert d["reload_after"] == [30]
    assert d["short_reloads"] == 0
    assert d["longest_mag"] == 30


def test_zero_shot_magazine_is_not_a_reload():
    """The mag field can climb in two updates (0 -> 2 -> 20). That is ONE reload, not a reload
    plus a phantom magazine nobody fired from -- which would otherwise read as topping off.
    Pattern taken from Huntindeer's real series."""
    seq = [3, 2, 1, 0, 2, 20, 19, 18]
    d = S.reload_discipline(seq)
    assert d["reload_after"] == [3], "one reload, after the 3 shots actually fired"
    assert 0 not in d["reload_after"]
    assert d["short_reloads"] == 1


def test_reload_discipline_no_reload_gives_none():
    d = S.reload_discipline([30, 29, 28])
    assert d["reload_after"] == []
    assert d["shots_per_reload"] is None, "no reloads is no sample, not zero"


def test_tops_off_needs_enough_reloads():
    assert SO.tops_off({"reload_after": [2, 3]}) is None, "two reloads can't establish a habit"
    assert SO.tops_off({"reload_after": [2, 3, 4]}) is True
    assert SO.tops_off({"reload_after": [28, 30, 25]}) is False
    assert SO.tops_off({}) is None


def test_player_fire_reports_reload_discipline():
    data = _stream()
    res = SO.player_fire(data, [NAME], cross_check=False)
    me = res["players"][NAME]
    for key in ("short_reloads", "reload_after", "longest_mag", "shots_per_reload"):
        assert key in me


def test_recorder_recovery_needs_exactly_four_resolved():
    """Elimination is only safe when the keyframe's five defenders are four-resolved and the
    recorder is the missing one. With one resolved player we must refuse."""
    data = _stream()
    weapons = set(S.weapon_fire(data))
    owners = {PRIMARY: NAME, SECONDARY: NAME}
    assert SO.recorder_weapons(data, owners, weapons, "Recorder",
                               teams={NAME: 0, "Recorder": 0}) == set(), \
        "only one player resolved -- not a four-of-five keyframe"


def test_recorder_recovery_refuses_when_recorder_already_resolved():
    data = _stream()
    weapons = set(S.weapon_fire(data))
    owners = {PRIMARY: "a", SECONDARY: "b", 1: "c", 2: "d"}
    teams = {"a": 0, "b": 0, "c": 0, "d": 0}
    assert SO.recorder_weapons(data, owners, weapons, "a", teams=teams) == set()


def test_recorder_recovery_refuses_without_a_recorder():
    data = _stream()
    weapons = set(S.weapon_fire(data))
    assert SO.recorder_weapons(data, {PRIMARY: "x"}, weapons, "", teams={"x": 0}) == set()
    res = SO.player_fire(data, [NAME], cross_check=False, recorder=None)
    assert all(not p["by_elimination"] for p in res["players"].values())


def _four_of_five(recorder_team):
    """A four-resolved keyframe with one pair left unclaimed -- the shape elimination accepts.
    `recorder_team` decides whether the recorder defended (same side as the owners) or attacked."""
    data = _stream()
    spare = 0xF00FC200
    for mag in (30, 25):
        data += _ammo_event(spare, mag, loaded=31) + b"\x00" * 8
    data += _loadout_block(0xF00FDEAD, spare)
    weapons = set(S.weapon_fire(data))
    owners = {PRIMARY: "d1", SECONDARY: "d1", 0xF00FC110: "d2",
              0xF00FC120: "d3", 0xF00FC130: "d4"}
    teams = {"d1": 0, "d2": 0, "d3": 0, "d4": 0, "Rec": recorder_team}
    return data, owners, weapons, teams


def test_recorder_recovery_refuses_when_the_recorder_was_attacking():
    """THE REGRESSION. "Four resolved, recorder missing" also happens when he ATTACKED and one of
    the five opposing defenders failed to resolve -- the leftover is then that defender's weapon.
    Real case: Match-2026-09-23_15-17-49-31128 R07 credited him 46 of an opponent's shots."""
    data, owners, weapons, teams = _four_of_five(recorder_team=1)   # owners are team 0
    assert SO.recorder_weapons(data, owners, weapons, "Rec", teams=teams) == set()


def test_recorder_recovery_refuses_without_team_information():
    """No `teams` means the attack/defence case can't be told apart, so we must not guess."""
    data, owners, weapons, _ = _four_of_five(recorder_team=0)
    assert SO.recorder_weapons(data, owners, weapons, "Rec") == set()
    assert SO.recorder_weapons(data, owners, weapons, "Rec", teams={}) == set()


def test_recorder_recovery_refuses_when_the_recorder_has_no_team_listed():
    data, owners, weapons, teams = _four_of_five(recorder_team=0)
    teams.pop("Rec")
    assert SO.recorder_weapons(data, owners, weapons, "Rec", teams=teams) == set()


def test_recorder_recovery_still_works_when_he_defended():
    """The side check must not cost us the real case: same team as the resolved owners, one pair
    unclaimed in the keyframe, so the leftover can only be his."""
    data, owners, weapons, teams = _four_of_five(recorder_team=0)
    assert SO.recorder_weapons(data, owners, weapons, "Rec", teams=teams) == {0xF00FC200}


def test_directly_linked_players_are_not_marked_by_elimination():
    data = _stream()
    res = SO.player_fire(data, [NAME], cross_check=False)
    assert res["players"][NAME]["by_elimination"] is False


def test_shots_per_kill():
    assert SO.shots_per_kill({"shots": 30}, 3) == 10.0
    assert SO.shots_per_kill({"shots": 30}, 0) is None, "no kills is no sample, not infinity"
    assert SO.shots_per_kill({}, 2) is None


def test_init_geometry_constants():
    """Guard the reverse-engineered offsets: the weapon id is 9 bytes into the init block."""
    assert SO.EID_AT == SO.INIT_AT + 9
    assert SO.INIT_MARK == bytes([0x5F, 0x85, 0xCC, 0x85])
