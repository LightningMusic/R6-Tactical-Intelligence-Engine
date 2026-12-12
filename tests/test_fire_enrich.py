"""Gun identity + damage on the stored fire record, and how the debrief/dashboard read it."""
import json

import pytest

from integration import fire_enrich


def _shots():
    return {"total_shots": 60, "players": {
        "Eli": {"shots": 50, "reloads": 2, "reload_after": [20, 25], "weapons": [
            {"eid": 0xF0000010, "shots": 40, "reloads": 2, "mag_size": 21, "reload_after": [20, 25]},
            {"eid": 0xF0000013, "shots": 10, "reloads": 0, "mag_size": 17, "reload_after": []}]},
        "Opp": {"shots": 10, "reloads": 0, "reload_after": [], "weapons": [
            {"eid": 0xF0000020, "shots": 10, "reloads": 0, "mag_size": 31, "reload_after": []}]}}}


def _fake_weapons(data, raw, owners=None):
    return {0xF0000010: {"user": "Eli", "operator": "Twitch", "slot": "primary", "loaded": 21,
                         "reserve": 140, "magazine": 20, "name": "417"},
            0xF0000013: {"user": "Eli", "operator": "Twitch", "slot": "secondary", "loaded": 17,
                         "reserve": 96, "magazine": 16, "name": "P9"},
            # owned by someone else in the weapons decode: must NOT be written onto Opp's row
            0xF0000020: {"user": "Someone", "operator": "Ace", "slot": "primary", "loaded": 31,
                         "reserve": 150, "magazine": 30, "name": "AK-12"}}


def _fake_attr(data, raw):
    return {"players": {"Eli": {"damage": 120, "shots": 48, "hits": 3, "damage_per_shot": 2.5,
                                "weapons": {0xF0000010: {"damage": 120, "shots": 38, "hits": 3},
                                            0xF0000013: {"damage": 0, "shots": 10, "hits": 0}}}},
            "damage_total": 150, "damage_attributed": 120, "shots_total": 58,
            "victims_identified": 2, "checked": 1, "correct": 1}


def test_enrich_names_guns_and_adds_damage(monkeypatch):
    import integration.damage as D
    import integration.weapons as W
    monkeypatch.setattr(W, "round_weapons", _fake_weapons)
    monkeypatch.setattr(D, "attribute", _fake_attr)
    out = fire_enrich.enrich(_shots(), b"", {})
    eli = out["players"]["Eli"]
    assert eli["operator"] == "Twitch"
    assert [w["name"] for w in eli["weapons"]] == ["417", "P9"]
    assert eli["weapons"][0]["damage"] == 120 and eli["weapons"][0]["damage_shots"] == 38
    assert eli["damage"] == 120 and eli["damage_shots"] == 48 and eli["damage_per_shot"] == 2.5
    assert "name" not in out["players"]["Opp"]["weapons"][0]      # owner disagreed: left alone
    assert "damage" not in out["players"]["Opp"]                  # not measured, not zero
    assert out["damage"]["damage_attributed"] == 120
    assert out["enrich_version"] == fire_enrich.ENRICH_VERSION
    json.dumps(out)                                               # stored as JSON


def test_enrich_failure_keeps_shot_data(monkeypatch):
    import integration.damage as D
    import integration.weapons as W

    def boom(*a, **k):
        raise RuntimeError("decode failed")
    monkeypatch.setattr(W, "round_weapons", boom)
    monkeypatch.setattr(D, "attribute", boom)
    before = _shots()
    out = fire_enrich.enrich(_shots(), b"", {})
    assert out["players"]["Eli"]["shots"] == before["players"]["Eli"]["shots"]
    assert "damage" not in out


def test_recorder_of():
    raw = {"recordingProfileID": "abc", "players": [{"username": "A", "profileID": "x"},
                                                    {"username": "B", "profileID": "abc"}]}
    assert fire_enrich.recorder_of(raw) == "B"
    assert fire_enrich.recorder_of({"players": raw["players"]}) is None


def _enriched_round(dmg, dshots, gun_shots=60):
    return {"players": {"Eli": {"shots": dshots, "reloads": 1, "reload_after": [10],
                                "damage": dmg, "damage_shots": dshots, "hits": 2,
                                "weapons": [{"eid": 1, "shots": gun_shots, "mag_size": 21,
                                             "reload_after": [10], "name": "417",
                                             "damage": dmg, "damage_shots": gun_shots}]}}}


def test_debrief_line_carries_damage_and_guns():
    from analysis.team_facts import fire_discipline, fire_discipline_lines
    fd = fire_discipline({1: _enriched_round(70, 30, 30), 2: _enriched_round(80, 30, 30)},
                         {"eli"})
    p = fd["players"]["eli"]
    assert p["damage"] == 150 and p["damage_shots"] == 60
    assert p["guns"]["417"] == {"shots": 60, "damage": 150, "damage_shots": 60}
    text = "\n".join(fire_discipline_lines(fd))
    assert "2.50 damage per shot" in text
    assert "Guns: 417 60 shots at 2.50 dmg/shot" in text
    assert "how often shots land" in text


def test_debrief_hides_damage_on_thin_sample():
    from analysis.team_facts import fire_discipline, fire_discipline_lines
    fd = fire_discipline({1: _enriched_round(90, 19, 19)}, {"eli"})   # under both thresholds
    text = "\n".join(fire_discipline_lines(fd))
    assert "damage per shot" not in text and "Guns:" not in text


def test_old_rounds_without_damage_add_nothing():
    from analysis.team_facts import fire_discipline
    old = {"players": {"Eli": {"shots": 40, "reloads": 1, "reload_after": [20], "weapons": []}}}
    fd = fire_discipline({1: old, 2: _enriched_round(100, 50, 50)}, {"eli"})
    p = fd["players"]["eli"]
    assert p["shots"] == 90 and p["damage_shots"] == 50 and p["damage"] == 100


@pytest.mark.parametrize("dmg,shots,want", [(100, 49, None), (100, 50, 2.0), (0, 0, None)])
def test_dashboard_damage_per_shot(dmg, shots, want):
    from analysis.dashboard_stats import damage_per_shot
    assert damage_per_shot(dmg, shots) == want
