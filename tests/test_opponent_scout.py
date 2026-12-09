"""Opponent scouting sheet: aggregates our matches vs one opponent into a prep sheet."""
from types import SimpleNamespace as NS

from analysis.opponent_scout import scout_opponent


def _ps(name, is_ours, op, side, k=0, d=0):
    return NS(player=NS(name=name, is_team_member=is_ours),
              operator=NS(name=op, side=side), kills=k, deaths=d)


def _round(side, outcome, site, stats):
    return NS(side=side, outcome=outcome, site=site, player_stats=stats)


def _match(result, mp, opp, rounds):
    return NS(result=result, map=mp, opponent_name=opp, rounds=rounds)


def test_scout_record_sides_maps_ops_sites_and_fraggers():
    # Match 1 on Clubhouse, we WIN. One attack round (we attack site "CCTV/Cash"), one defense round
    # (they attack "Church/Arsenal"). Enemy "AceMain" plays Ace on attack and frags; our Elijah plays Kaid.
    m1 = _match("win", "Clubhouse", "Imported", [
        _round("attack", "win", "CCTV/Cash", [
            _ps("Elijah", True, "Thatcher", "attack", k=2, d=1),
            _ps("AceMain", False, "Jager", "defense", k=1, d=1),     # they defend on our attack round
            _ps("SupportGuy", False, "Bandit", "defense", k=0, d=1),
        ]),
        _round("defense", "loss", "Church/Arsenal", [
            _ps("Elijah", True, "Kaid", "defense", k=0, d=1),
            _ps("AceMain", False, "Ace", "attack", k=3, d=0),        # they attack on our defense round
            _ps("SupportGuy", False, "Thermite", "attack", k=1, d=0),
        ]),
    ])
    # Match 2 on Clubhouse, we LOSE. AceMain on Ace again (attack), big frags.
    m2 = _match("loss", "Clubhouse", "Imported", [
        _round("defense", "loss", "Church/Arsenal", [
            _ps("Elijah", True, "Bandit", "defense", k=1, d=1),
            _ps("AceMain", False, "Ace", "attack", k=4, d=1),
            _ps("SupportGuy", False, "Sledge", "attack", k=2, d=1),
        ]),
    ])

    s = scout_opponent([m1, m2])

    assert s["opponent"] == "Imported"
    assert s["played"] == 2 and s["wins"] == 1 and s["losses"] == 1
    assert s["rounds_won"] == 1 and s["rounds_lost"] == 2

    # our side rates: attack 1/1 = 1.0; defense 0/2 = 0.0
    assert s["our_atk_rate"] == 1.0 and s["our_def_rate"] == 0.0

    # per-map
    assert s["maps"][0]["map"] == "Clubhouse" and s["maps"][0]["played"] == 2

    # their operators: Ace twice (attack), Thermite/Sledge once each (attack); Jager/Bandit on defense
    atk_ops = {o["operator"]: o["rounds"] for o in s["their_attack_ops"]}
    assert atk_ops.get("Ace") == 2
    def_ops = {o["operator"]: o["rounds"] for o in s["their_defense_ops"]}
    assert def_ops.get("Jager") == 1 and def_ops.get("Bandit") == 1

    # sites they ATTACK = our defense rounds -> Church/Arsenal x2 (we lost both)
    atk_sites = {r["site"]: r for r in s["sites_they_attack"]}
    assert atk_sites["Church/Arsenal"]["rounds"] == 2
    assert atk_sites["Church/Arsenal"]["our_round_rate"] == 0.0
    # sites they DEFEND = our attack rounds -> CCTV/Cash x1 (we won)
    def_sites = {r["site"]: r for r in s["sites_they_defend"]}
    assert def_sites["CCTV/Cash"]["rounds"] == 1 and def_sites["CCTV/Cash"]["our_round_rate"] == 1.0

    # fraggers: only ENEMIES, AceMain top (8 kills across 3 rounds), top operator Ace; Elijah excluded
    handles = [f["handle"] for f in s["fraggers"]]
    assert "Elijah" not in handles
    top = s["fraggers"][0]
    assert top["handle"] == "AceMain" and top["kills"] == 8 and top["top_operator"] == "Ace"


def test_scout_handles_empty_and_missing_fields():
    s = scout_opponent([])
    assert s["played"] == 0 and s["fraggers"] == [] and s["maps"] == []
    # a round with no stats / unknown site shouldn't crash
    m = _match(None, None, "Ghost", [_round("attack", "win", "", [])])
    s2 = scout_opponent([m])
    assert s2["opponent"] == "Ghost" and s2["rounds_won"] == 1
    assert s2["sites_they_defend"][0]["site"] == "—"
