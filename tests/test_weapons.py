"""Tests for integration/weapons.py -- naming every gun from its init record.

The point of the module is that NO weapon is dropped for its capacity. shots.MAG_TRUST treated
`loaded` readings of 35/41/70/80 as "not magazines" and excluded them; they are real guns. 41 is
Ela's Scorpion EVO 3 A1 (40 + 1), 35 is Frost's 9mm C1 (34 + 1), and the larger values are drum
and box LMGs. These tests pin that every capacity reads.
"""
import struct

import pytest

from integration import shot_owners as SO
from integration import shots as S
from integration import weapons as W


def _init_record(eid: int, loaded: int, reserve: int, kind: str = "A") -> bytes:
    """A weapon init record in the shape measured on 2026-12-11."""
    prefix = SO.TYPE_A if kind == "A" else SO.TYPE_B
    ref = struct.pack("<I", eid)
    return (SO.INIT_MARK + prefix + ref + b"\x00" * 4
            + bytes([0xAF, 0x99, 0xE1, 0x0B, 0x23]) + ref + b"\x00" * 4
            + S.AMMO_MARK
            + b"\x04" + struct.pack("<I", loaded) + b"\x22" + struct.pack("<I", S.H_LOADED)
            + b"\x04" + struct.pack("<I", reserve) + b"\x22" + struct.pack("<I", S.H_RESERVE)
            + b"\x00" * 40)


def test_reads_loaded_and_reserve_from_the_init_record():
    data = _init_record(0xF0112A45, loaded=31, reserve=150)
    fp = W.init_fingerprints(data)
    assert fp[0xF0112A45] == {"loaded": 31, "reserve": 150, "type": "A"}


def test_type_b_records_read_too():
    data = _init_record(0xF0112A46, loaded=21, reserve=140, kind="B")
    assert W.init_fingerprints(data)[0xF0112A46]["type"] == "B"
    assert W.init_fingerprints(data)[0xF0112A46]["loaded"] == 21


@pytest.mark.parametrize("loaded, gun", [
    (41, "Ela's Scorpion EVO 3 A1 -- 40 + chambered"),
    (35, "Frost's 9mm C1 -- 34 + chambered"),
    (51, "Lion's V308 -- 50 + chambered"),
    (81, "an 80-round drum LMG"),
    (101, "a 100-round box LMG"),
    (11, "Kaid's TCSG12 -- 10 + chambered"),
    (5, "a small-tube shotgun"),
])
def test_no_capacity_is_thrown_away(loaded, gun):
    """THE POINT. MAG_TRUST stops at 32 and rejected 35/41/70/80 as misreads. Every one of these is
    a real gun and must read."""
    data = _init_record(0xF0000001, loaded=loaded, reserve=100)
    fp = W.init_fingerprints(data)
    assert 0xF0000001 in fp, f"{gun} must not be dropped"
    assert fp[0xF0000001]["loaded"] == loaded


def test_first_declaration_wins():
    """A weapon re-declared later in the stream keeps its starting values."""
    data = _init_record(0xF0000002, 31, 150) + _init_record(0xF0000002, 7, 2)
    assert W.init_fingerprints(data)[0xF0000002]["loaded"] == 31


def test_a_record_without_an_ammo_block_is_skipped_not_guessed():
    prefix = SO.TYPE_A
    data = SO.INIT_MARK + prefix + struct.pack("<I", 0xF0000003) + b"\x00" * 200
    assert W.init_fingerprints(data) == {}


def test_a_non_entity_id_is_ignored():
    data = _init_record(0x00001234, 31, 150)
    assert W.init_fingerprints(data) == {}, "an id without the 0xF0 entity prefix is not a weapon"


def test_several_weapons_in_one_stream():
    data = (_init_record(0xF0000010, 31, 150) + _init_record(0xF0000011, 9, 72)
            + _init_record(0xF0000012, 41, 160))
    fp = W.init_fingerprints(data)
    assert {k: v["loaded"] for k, v in fp.items()} == {0xF0000010: 31, 0xF0000011: 9, 0xF0000012: 41}


# ── naming ─────────────────────────────────────────────────────────────────────────────


def test_an_uncatalogued_gun_still_gets_a_distinct_name():
    """Unknown is never dropped: it gets a stable label that still tells two guns apart.

    Uses an operator no catalogue entry can match, so adding real names can never turn this test's
    premise false -- the first version used Fuze 31/150, which then got catalogued as the AK-12."""
    from integration.weapon_catalog import lookup
    a, slot_a = lookup("NoSuchOperator", 31, 150)
    b, slot_b = lookup("NoSuchOperator", 101, 300)
    assert a != b, "two different guns must not share a label"
    assert "30-round" in a and "100-round" in b
    assert slot_a is None and slot_b is None, "an unknown gun's slot is not guessed"


def test_catalogued_guns_resolve_by_their_raw_loaded():
    """Keyed on raw `loaded`. The open-bolt DP27 holds 70 and has no chambered round, so it is
    looked up at 70 -- not 71, which the 'magazine + 1' rule would wrongly predict."""
    from integration.weapon_catalog import lookup
    assert lookup("Fuze", 31, 150) == ("AK-12", "primary")
    assert lookup("Fuze", 100, 201) == ("6P41", "primary"), "100-round box, open-bolt"
    assert lookup("Tachanka", 70, 211) == ("DP27", "primary"), "70-round drum, open-bolt"
    assert lookup("Ela", 41, 160) == ("Scorpion EVO 3 A1", "primary"), "the 41 MAG_TRUST rejected"
    assert lookup("Frost", 35, 136) == ("9mm C1", "primary"), "the 35 MAG_TRUST rejected"


def test_round_weapons_joins_owner_and_fingerprint(monkeypatch):
    data = _init_record(0xF0000020, 31, 150) + _init_record(0xF0000021, 9, 72)
    dissect = {"players": [{"username": "LightningMusic6", "operator": {"name": "Fuze"}}]}
    owners = {0xF0000020: "LightningMusic6", 0xF0000021: "LightningMusic6"}
    out = W.round_weapons(data, dissect, owners=owners)
    assert out[0xF0000020]["operator"] == "Fuze"
    assert out[0xF0000020]["magazine"] == 30
    assert out[0xF0000021]["magazine"] == 8
    assert out[0xF0000020]["name"] != out[0xF0000021]["name"]


@pytest.mark.parametrize("player, want", [
    # roleName wins: dissect's operator field is the pick BEFORE a prep-phase swap
    ({"roleName": "FUZE", "operator": {"name": "Flores"}}, "Fuze"),
    ({"roleName": "IANA", "operator": {"name": "Amaru"}}, "Iana"),   # the 2026-12-11 rage-quitter
    ({"roleName": "SOLID SNAKE", "operator": {"name": "SolidSnake"}}, "Solid Snake"),
    ({"roleName": "JÄGER"}, "Jager"),
    ({"roleName": "CAPITÃO"}, "Capitao"),
    ({"roleName": "NØKK"}, "Nokk"),                        # Ø does not decompose under NFKD
    ({"roleName": "TUBARÃƒO"}, "Tubarao"),       # cp1252-garbled form
    ({"roleName": "", "operator": {"name": "SolidSnake"}}, "Solid Snake"),
    ({"roleName": "", "operator": {"name": "Kaid"}}, "Kaid"),
    ({}, None),
])
def test_operator_of_prefers_what_was_locked_in(player, want):
    """dissect's `operator` field disagreed with roleName for 9.7% of players over 30 rounds, and
    beyond spelling the disagreements were real -- guns were being filed under the wrong
    operator in the weapon catalogue."""
    assert W.operator_of(player) == want


def test_operator_of_matches_the_loadout_file_keys():
    """Every key in the loadout table must be reachable through operator_of, or that operator's
    guns can never be matched."""
    import json
    from pathlib import Path
    loadouts = json.loads((Path(W.__file__).parent / "operator_loadouts.json").read_text(encoding="utf-8"))
    loadouts.pop("_source")
    for key in loadouts:
        assert W.operator_of({"roleName": key.upper()}) == key, key


def test_a_weapon_with_no_owner_is_not_invented():
    data = _init_record(0xF0000030, 31, 150)
    dissect = {"players": [{"username": "X", "operator": {"name": "Ash"}}]}
    assert W.round_weapons(data, dissect, owners={}) == {}
