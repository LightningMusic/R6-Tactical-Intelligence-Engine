"""Tests for the FIRE DISCIPLINE debrief fact (analysis/team_facts.py).

The decoder's asymmetry has to survive into the report: our players by name on defence, the attack
side only as a team total, and a player we couldn't measure must never read as "didn't shoot".
"""
import pytest

from analysis.team_facts import (FIRE_MIN_KILLS, FIRE_MIN_RELOADS, fire_discipline,
                                 fire_discipline_lines, assemble_report, norm)

OURS = {norm("Elijah"), norm("James"), norm("Hector")}
DISPLAY = {norm("Elijah"): "Elijah", norm("James"): "James", norm("Hector"): "Hector"}


def _defence_round(players, resolved=5):
    """One round's shot blob, as the round_<n>_shots metric stores it."""
    return {"players": players, "players_resolved": resolved,
            "other_side": {"shots": 0, "reloads": 0, "reload_after": []}}


def _attack_round(shots, reloads=4, resolved=5):
    """A round THEY defended: the named players are theirs, so other_side is us."""
    return {"players": {"EnemyGuy": {"shots": 10, "reloads": 1, "reload_after": [10]}},
            "players_resolved": resolved,
            "other_side": {"shots": shots, "reloads": reloads, "reload_after": [20, 18]}}


def test_our_defence_rounds_give_per_player_numbers():
    shots_by_round = {1: _defence_round({
        "Elijah": {"shots": 40, "reloads": 2, "reload_after": [20, 18]},
        "James": {"shots": 10, "reloads": 1, "reload_after": [10]}})}
    fd = fire_discipline(shots_by_round, OURS)
    assert fd["players"][norm("Elijah")]["shots"] == 40
    assert fd["players"][norm("James")]["rounds"] == 1
    assert fd["attack"]["rounds"] == 0


def test_rounds_we_attacked_become_a_team_total_only():
    shots_by_round = {1: _attack_round(shots=200, reloads=11)}
    fd = fire_discipline(shots_by_round, OURS)
    assert fd["players"] == {}, "no attacker is ever named"
    assert fd["attack"] == {"rounds": 1, "shots": 200, "reloads": 11, "reload_after": [20, 18]}
    body = "\n".join(fire_discipline_lines(fd, DISPLAY))
    assert "200 shots" in body and "team total" in body


def test_attack_total_ignored_when_defenders_unresolved():
    """With fewer than five defenders named, the unattributed side also contains a defender, so it
    is not our attack total and must not be reported as one."""
    shots_by_round = {1: _attack_round(shots=200, resolved=3)}
    fd = fire_discipline(shots_by_round, OURS)
    assert fd["attack"]["rounds"] == 0


def test_shots_per_kill_uses_only_the_measured_rounds():
    """Shots come from defence rounds only, so kills must be counted from those same rounds --
    otherwise attack kills would deflate the ratio."""
    shots_by_round = {1: _defence_round({"Elijah": {"shots": 30, "reloads": 1, "reload_after": [30]}})}
    events = {1: {"kills": [{"killer": "Elijah"}] * 3},
              2: {"kills": [{"killer": "Elijah"}] * 5}}               # an attack round
    fd = fire_discipline(shots_by_round, OURS, events)
    assert fd["players"][norm("Elijah")]["kills"] == 3, "only round 1 counts"
    body = "\n".join(fire_discipline_lines(fd, DISPLAY))
    assert "10.0 shots per kill" in body


def test_shots_per_kill_hidden_on_a_tiny_denominator():
    """One kill makes '153 shots per kill' arithmetically true and completely meaningless -- seen on
    real data, so the ratio stays hidden until there are enough kills to divide by."""
    shots_by_round = {1: _defence_round({"Elijah": {"shots": 153, "reloads": 10, "reload_after": [20]}})}
    events = {1: {"kills": [{"killer": "Elijah"}]}}
    body = "\n".join(fire_discipline_lines(fire_discipline(shots_by_round, OURS, events), DISPLAY))
    assert "153 shots" in body
    assert "per kill" not in body
    assert FIRE_MIN_KILLS > 1


def test_whole_defending_side_is_listed():
    """Five players a side; truncating the list dropped the reader's own line on real data."""
    five = {f"P{i}": {"shots": 100 - i, "reloads": 1, "reload_after": [10]} for i in range(5)}
    ours = {norm(n) for n in five}
    body = fire_discipline_lines(fire_discipline({1: _defence_round(five)}, ours), {})
    for n in five:
        assert any(n in line for line in body), f"{n} missing from the section"


def test_habit_claim_needs_a_real_sample():
    """A topping-off verdict off a couple of reloads is noise; it flipped on real data when one
    round was added, so the section must stay silent until there are enough magazines."""
    thin = {1: _defence_round({"Elijah": {"shots": 9, "reloads": 3, "reload_after": [3, 3, 3]}})}
    body = "\n".join(fire_discipline_lines(fire_discipline(thin, OURS), DISPLAY))
    assert "topping up" not in body

    after = [3] * FIRE_MIN_RELOADS
    thick = {1: _defence_round({"Elijah": {"shots": 3 * len(after), "reloads": len(after),
                                           "reload_after": after}})}
    body = "\n".join(fire_discipline_lines(fire_discipline(thick, OURS), DISPLAY))
    assert "topping up" in body and "Elijah" in body


def test_unmeasured_player_is_not_reported_as_zero():
    shots_by_round = {1: _defence_round({"Elijah": {"shots": 20, "reloads": 1, "reload_after": [20]}})}
    body = "\n".join(fire_discipline_lines(fire_discipline(shots_by_round, OURS), DISPLAY))
    assert "Hector" not in body, "unmeasured players are absent, not listed with 0"
    assert "wasn't measured" in body


def test_no_shot_data_yields_no_section():
    assert fire_discipline_lines(fire_discipline({1: {}}, OURS), DISPLAY) == []
    assert fire_discipline_lines(fire_discipline({}, OURS), DISPLAY) == []
    out = assemble_report("", {"round_patterns": "x", "fire_discipline_lines": []}, "")
    assert "FIRE DISCIPLINE" not in out, "an empty section is dropped, not left as a bare header"


def test_section_lands_in_the_report():
    shots_by_round = {1: _defence_round({"Elijah": {"shots": 40, "reloads": 2, "reload_after": [20, 18]}})}
    lines = fire_discipline_lines(fire_discipline(shots_by_round, OURS), DISPLAY)
    out = assemble_report("", {"round_patterns": "x", "fire_discipline_lines": lines}, "")
    assert "## FIRE DISCIPLINE" in out
    assert "Elijah: 40 shots" in out


def test_enemies_are_never_named():
    """Naming convention: opponents appear by operator only, so the enemy defenders named in a
    round we attacked must not leak into our section."""
    shots_by_round = {1: _attack_round(shots=150)}
    body = "\n".join(fire_discipline_lines(fire_discipline(shots_by_round, OURS), DISPLAY))
    assert "EnemyGuy" not in body
