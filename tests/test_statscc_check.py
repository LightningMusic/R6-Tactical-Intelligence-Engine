"""Step 2 of docs/ROADMAP.md: what checking real matches against the stats.cc overlay turned up (2026-12-15 and 17).

The made-up cases run anywhere. The real ones read the replays and the overlay's saved files from the
D: archive (they hold other players' names, so they stay out of the public repo) and skip without them.
Four matches are read by default; set R6_ALL_STATSCC=1 for all eleven (about three minutes).
"""
import collections
import json
import os
from pathlib import Path

import pytest

from integration import damage as DM
from integration import fire_enrich
from integration.rec_importer import RecImporter

ARCHIVE = Path(r"D:\R6_Archive\replays")
MATCHES = {"2026-12-15_statscc_check/Match-2026-12-15_19-43-33-38440": "8fb455b3",
           "2026-12-15_statscc_check/Match-2026-12-15_20-16-41-38440": "006ba256",
           "2026-12-16_two_matches/Match-2026-12-16_20-53-54-72864": "bbd6579c",        # a player with two names
           "2026-12-17_unranked_with_tanner/Match-2026-12-17_00-10-11-70548": "30224aa7"}   # last deaths differ
if os.environ.get("R6_ALL_STATSCC"):
    MATCHES |= {"2026-12-16_two_matches/Match-2026-12-16_19-32-25-35340": "efee455d",
                "2026-12-16_two_matches/Match-2026-12-16_19-58-44-35340": "f8c1daf0",
                "2026-12-17_unranked_with_tanner/Match-2026-12-16_22-27-30-70548": "ccccf2c0",
                "2026-12-17_unranked_with_tanner/Match-2026-12-16_22-45-42-70548": "ed58351f",
                "2026-12-17_unranked_with_tanner/Match-2026-12-16_23-26-47-70548": "635ced12",
                "2026-12-17_unranked_with_tanner/Match-2026-12-17_00-43-40-70548": "b5dae190",
                "2026-12-17_unranked_with_tanner/Match-2026-12-17_01-13-15-70548": "b36cc0ae"}


# -- damage ------------------------------------------------------------------------------------------

def _ev(health, bursts, feed, team=None):
    """Times double as the place in the stream, unless a burst gives its own."""
    team = team or {"Me": 0, "Mate": 0, "Foe": 1, "Foe2": 1}
    health = {ref: [(*p, p[0]) for p in pts] for ref, pts in health.items()}
    bursts = [b if len(b) == 5 else (*b, b[0]) for b in bursts]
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


def test_two_shooters_in_the_same_second_are_told_apart_by_the_stream():
    """Mate fires far more that second, but Me's one shot is the one right before the hit."""
    ev = _ev({1: [(0, 110), (50, 60)]}, [(50, "Mate", 15, 7, 49.2), (50, "Me", 1, 5, 49.9)], [])
    out = DM.attribute_evidence(ev, {1: "Foe"})["players"]
    assert (out["Me"]["damage"], out["Mate"]["damage"]) == (50, 0)


def test_the_last_hit_goes_to_the_feeds_killer():
    ev = _ev({1: [(0, 110), (50, 0)]}, [(50, "Mate", 15, 7), (50, "Me", 2, 5, 49)], [(50, "Me", "Foe")])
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


# -- one player, two names ---------------------------------------------------------------------------

def _round(teams, kills):
    """(r6-dissect's round, its feed) from {name: side} and [(killer, victim)]."""
    feed = [{"type": {"name": "Kill"}, "username": k, "target": v, "headshot": True} for k, v in kills]
    stats = [{"username": n, "kills": sum(k == n for k, _v in kills), "died": any(v == n for _k, v in kills),
              "headshots": 0, "assists": 0} for n in teams]
    return {"players": [{"username": n, "teamIndex": s} for n, s in teams.items()], "stats": stats}, feed


def test_the_player_the_feed_calls_something_else_gets_their_kills_back():
    from integration.feed_names import repair
    teams = {"Me": 0, "Quiet": 0, "Header": 0, "Foe": 1, "Foe2": 1}
    rounds = [_round(teams, [("Quiet", "Foe"), ("Me", "Foe2")]),                    # so those names are their own
              _round(teams, [("Feed", "Foe"), ("Foe2", "Feed")])]
    assert repair(rounds) == {"Feed": "Header"}
    raw, feed = rounds[1]
    assert [(m["username"], m["target"]) for m in feed] == [("Header", "Foe"), ("Foe2", "Header")]
    row = next(s for s in raw["stats"] if s["username"] == "Header")
    assert (row["kills"], row["headshots"], row["died"]) == (1, 1, True)
    assert [p.get("feedName") for p in raw["players"]] == [None, None, "Feed", None, None]
    assert rounds[0][0]["stats"][1]["kills"] == 1                                   # nobody else is touched


@pytest.mark.parametrize("teams, kills", [
    ({"Me": 0, "A": 0, "B": 0, "Foe": 1}, [("Me", "Foe"), ("Feed", "Foe")]),        # A or B: can't tell
    ({"Me": 0, "Foe": 1}, [("Me", "Foe"), ("Feed", "Foe")]),                        # left before the line-up was written
    ({"Me": 0, "A": 0, "Foe": 1}, [("Me", "Foe"), ("X", "Foe"), ("Y", "Foe")]),     # two strangers, one place
])
def test_a_name_that_could_be_several_people_is_left_alone(teams, kills):
    from integration.feed_names import repair
    rounds = [_round(teams, kills)]
    assert repair(rounds) == {}
    assert [(m["username"], m["target"]) for m in rounds[0][1]] == kills


# -- the real matches --------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def real():
    if not ARCHIVE.exists():
        pytest.skip("the overlay's matches are only on Elijah's archive drive")
    out = []
    for folder, mid in MATCHES.items():
        path = ARCHIVE / folder
        overlay = json.loads(next(path.parent.glob(f"*__{mid}*.json")).read_text(encoding="utf-8"))
        out.append((RecImporter(log_callback=lambda _m: None).import_match_folder(path), overlay))
    return out


def _rounds(real):
    for result, overlay in real:
        names = {p["playerId"]: p["username"] for p in overlay["players"]}
        match = overlay["match"]
        assert len(result.rounds) == len(match["rounds_end"])
        for rnd, end, start in zip(result.rounds, match["rounds_end"], match["rounds"]):
            yield rnd, end, start["events"], names


def test_every_kill_names_the_same_killer_and_victim(real):
    """All but a round's very last death: either side can stop writing just before it."""
    agreed = last = 0
    for rnd, _end, events, names in _rounds(real):
        theirs = [(names[d["content"]["instigatorPlayerId"]], names[d["content"]["playerId"]])
                  for d in events.get("playerDeaths", [])]
        theirs = [(k, v) for k, v in theirs if k != v]              # a self-kill is not a kill
        ours = [(k.killer, k.victim) for k in rnd.round_events.kills]
        for mine, other in ((ours, theirs), (theirs, ours)):
            extra = [k for k in mine if k not in other]
            assert extra in ([], mine[-1:]), extra
            last += len(extra)
        agreed += len(set(ours) & set(theirs))
    assert (agreed, last) == ((457, 3) if len(MATCHES) == 11 else (145, 2))


def test_every_operator_matches(real):
    """For everyone in the replay's round; the overlay keeps listing players who have left the match."""
    from database.game_catalog import fold
    checked = 0
    for rnd, end, _events, names in _rounds(real):
        ours = {p["username"]: p["operator"] for p in rnd.raw_player_stats}
        for p in end["players"]:
            if p["operatorName"] and names[p["playerId"]] in ours:
                assert fold(ours[names[p["playerId"]]]) == fold(p["operatorName"]["value"])
                checked += 1
    assert checked == (648 if len(MATCHES) == 11 else 206)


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
            wrong += abs(truth[who] - (p.get("damage") or 0) - (p.get("other_damage") or 0)
                         - (p.get("gadget_damage") or 0))           # gadget hits count since step 9
        truth_total += sum(truth.values())
    share = wrong / 2 / truth_total
    print(f"damage credited to the wrong player: {share:.1%} of {truth_total}")
    assert share < 0.08                                  # 26% at first, 10% until the closest shot decided
