"""Step 2 of docs/ROADMAP.md: what checking two matches against the stats.cc overlay turned up (2026-12-15).

The made-up cases run anywhere. The real ones read the replays and the overlay's saved files from the
D: archive (they hold other players' names, so they stay out of the public repo) and skip without them.
"""
import collections
import json
from pathlib import Path

import pytest

from integration import damage as DM
from integration import fire_enrich
from integration.rec_importer import RecImporter

ARCHIVE = Path(r"D:\R6_Archive\replays\2026-12-15_statscc_check")
MATCHES = {"Match-2026-12-15_19-43-33-38440": "8fb455b3", "Match-2026-12-15_20-16-41-38440": "006ba256"}


# -- damage ------------------------------------------------------------------------------------------

def _ev(health, bursts, feed, team=None):
    team = team or {"Me": 0, "Mate": 0, "Foe": 1, "Foe2": 1}
    return {"users": list(team), "team": team, "feed": feed, "bursts": sorted(bursts), "health": health,
            "clock_ticks": 200}


def test_a_death_in_one_round_names_the_player_in_every_round():
    r1 = _ev({1: [(0, 110), (50, 0)]}, [], [(50, "Me", "Foe")])
    # Foe survives round 2, hurt by Me while Foe's own teammate fires far more
    r2 = _ev({1: [(0, 110), (30, 60)]}, [(30, "Foe2", 20, 9), (30, "Me", 3, 5)], [])
    slots = DM.name_slots([r1, r2])
    assert slots == {1: "Foe"}
    assert DM.attribute_evidence(r2, slots)["players"]["Me"]["damage"] == 50
    assert DM.attribute_evidence(r2)["players"]["Me"]["damage"] == 0      # what one round alone gets wrong


def test_two_deaths_in_the_same_second_are_settled_by_other_rounds():
    both = _ev({1: [(0, 110), (50, 0)], 2: [(0, 125), (50, 0)]}, [], [(50, "Me", "Foe"), (50, "Me", "Foe2")])
    only = _ev({1: [(0, 110), (20, 0)], 2: [(0, 125)]}, [], [(20, "Me", "Foe2")])
    assert DM.name_slots([both, only]) == {1: "Foe2", 2: "Foe"}


def test_the_last_hit_goes_to_the_feeds_killer():
    ev = _ev({1: [(0, 110), (50, 0)]}, [(50, "Mate", 15, 7), (50, "Me", 2, 5)], [(50, "Me", "Foe")])
    out = DM.attribute_evidence(ev)
    assert out["players"]["Me"]["damage"] == 110 and out["players"]["Mate"]["damage"] == 0
    assert (out["checked"], out["correct"]) == (1, 0)          # the shot vote alone is still graded


def test_a_last_hit_the_replay_never_wrote_is_credited():
    slots = {1: "Foe"}
    ev = _ev({1: [(0, 110), (48, 82)]}, [(48, "Me", 1, 5), (50, "Me", 3, 5)], [(50, "Me", "Foe")])
    out = DM.attribute_evidence(ev, slots)
    assert out["players"]["Me"]["damage"] == 110 and out["damage_total"] == 110


def test_an_explosive_kill_does_not_count_as_shooting():
    ev = _ev({1: [(0, 110), (50, 0)]}, [(10, "Me", 5, 5)], [(50, "Me", "Foe")])
    me = DM.attribute_evidence(ev)["players"]["Me"]
    assert me["other_damage"] == 110 and me["damage"] == 0 and me["damage_per_shot"] == 0.0


def test_a_team_kill_is_credited_to_nobody():
    ev = _ev({1: [(0, 110), (50, 0)]}, [(50, "Foe2", 4, 9), (50, "Me", 4, 5)], [(50, "Foe2", "Foe")])
    out = DM.attribute_evidence(ev)
    assert out["damage_attributed"] == 0 and out["damage_total"] == 110


def test_the_match_pass_replaces_the_one_round_numbers():
    ev = _ev({1: [(0, 110), (50, 0)]}, [(50, "Me", 2, 5)], [(50, "Me", "Foe")])
    shots = {"players": {"Me": {"shots": 2, "damage": 7, "other_damage": 9,
                                "weapons": [{"eid": 5, "shots": 2, "damage": 7}]}}}
    fire_enrich.refine_match([(shots, ev)])
    me = shots["players"]["Me"]
    assert me["damage"] == 110 and "other_damage" not in me and me["weapons"][0]["damage"] == 110
    json.dumps(shots)


# -- operators ---------------------------------------------------------------------------------------

SWAPPED = {"username": "Me", "roleName": "BRAVA", "operator": {"name": "Fuze", "id": 92270642032}}


def test_a_swapped_attacker_gets_the_operator_they_played():
    from integration.walls import _operator
    assert RecImporter._extract_operator_name(SWAPPED) == "Brava"
    assert _operator(SWAPPED) == "Brava"
    assert RecImporter._extract_operator_name({"operator": {"name": "Fuze"}}) == "Fuze"


def test_the_solo_page_shows_the_operator_they_played():
    from server.services.solo import _op
    p = {"role_name": "NØKK", "operator": "Lion", "operator_game_id": 1}
    assert _op(p, {1: "Lion", 2: "Nøkk"}) == "Nøkk"
    assert _op({"role_name": "", "operator": "Lion", "operator_game_id": None}, {}) == "Lion"


def test_the_new_yacht_is_known():
    from database.seed_operators import MAP_GAME_IDS
    assert MAP_GAME_IDS[408127340483] == "Yacht"


# -- the two real matches ----------------------------------------------------------------------------

@pytest.fixture(scope="module")
def real():
    if not ARCHIVE.exists():
        pytest.skip("the 2026-12-15 replays are only on Elijah's archive drive")
    out = []
    for folder, mid in MATCHES.items():
        overlay = json.loads(next(ARCHIVE.glob(f"*{mid}*.json")).read_text(encoding="utf-8"))
        out.append((RecImporter(log_callback=lambda _m: None).import_match_folder(ARCHIVE / folder), overlay))
    return out


def _rounds(real):
    for result, overlay in real:
        names = {p["playerId"]: p["username"] for p in overlay["players"]}
        match = overlay["match"]
        assert len(result.rounds) == len(match["rounds_end"])
        for rnd, end, start in zip(result.rounds, match["rounds_end"], match["rounds"]):
            yield rnd, end, start["events"], names


def test_every_kill_names_the_same_killer_and_victim(real):
    checked = 0
    for rnd, _end, events, names in _rounds(real):
        theirs = {(names[d["content"]["instigatorPlayerId"]], names[d["content"]["playerId"]])
                  for d in events["playerDeaths"]}
        ours = {(k.killer, k.victim) for k in rnd.round_events.kills}
        assert ours == {(k, v) for k, v in theirs if k != v}        # a self-kill is not a kill
        checked += len(ours)
    assert checked == 78


def test_every_operator_matches(real):
    from database.game_catalog import fold
    checked = 0
    for rnd, end, _events, names in _rounds(real):
        ours = {p["username"]: p["operator"] for p in rnd.raw_player_stats}
        for p in end["players"]:
            if p["operatorName"]:
                assert fold(ours[names[p["playerId"]]]) == fold(p["operatorName"]["value"])
                checked += 1
    assert checked == 106


def test_damage_is_credited_to_the_right_player(real):
    wrong = truth_total = 0
    for rnd, end, _events, names in _rounds(real):
        truth = collections.Counter()
        for d in end["damageEvents"]:
            if d["damageTeamType"] == "enemy":
                left = d["remainingHealth"]              # the overlay counts the 20 health of the downed state
                truth[names[d["instigatorPlayerId"]]] += (max(left + d["damageAmount"] - 20, 0)
                                                          - max(left - 20, 0))
        fire = rnd.shots["players"]
        for who in {p["username"] for p in rnd.raw_player_stats}:
            p = fire.get(who) or {}
            wrong += abs(truth[who] - (p.get("damage") or 0) - (p.get("other_damage") or 0))
        truth_total += sum(truth.values())
    assert wrong / 2 / truth_total < 0.14                # 26% before the fix
