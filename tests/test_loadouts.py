"""The secondary each player took, from the replay's own loadout values (integration/loadouts.py)."""
from integration import loadouts as LO


def test_an_items_own_value_names_it():
    assert LO.by_elimination("Barbed Wire", ["Barbed Wire", "Bulletproof Camera"]) == ("Barbed Wire", "item")


def test_the_one_option_without_a_known_value_is_named_by_elimination():
    assert LO.by_elimination(None, ["Claymore", "Breach Charge"]) == ("Breach Charge", "elimination")


def test_two_options_without_a_value_leave_it_unknown():
    assert LO.by_elimination(None, ["Smoke Grenade", "Breach Charge", "Hard Breach Charge"]) == (None, "unknown")


def test_every_gadget_without_a_value_yet_is_listed_and_none_has_an_id():
    assert LO.NO_ID_YET.isdisjoint(LO.SECONDARY_IDS.values())
    assert LO.WEAK <= set(LO.SECONDARY_IDS.values())
