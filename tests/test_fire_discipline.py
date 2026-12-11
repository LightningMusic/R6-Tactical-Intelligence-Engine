"""Tests for the FIRE DISCIPLINE debrief fact (analysis/team_facts.py).

Both teams resolve per player since the slot-item chain (2026-12-10), so the section reports each
player's attack and defence fire separately -- the two differ by 20-30% in practice, and one
combined number hides it. A player we couldn't measure must still never read as "didn't shoot".

The `attack` team total is now a LEGACY path, kept only for rounds stored before the chain landed.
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


# ── the side split (both teams resolve since 2026-12-10) ───────────────────────────────


def _sided_round(players, sides):
    return {"players": players, "players_resolved": len(players), "sides": sides,
            "other_side": {"shots": 0, "reloads": 0, "reload_after": []}}


def test_a_players_attack_and_defence_fire_are_kept_apart():
    """The whole point of storing the side: his attack and defence shots-per-kill differ by about
    20%, and a single combined figure hides which one is the problem."""
    rounds = {
        1: _sided_round({"Elijah": {"shots": 60, "reloads": 3, "reload_after": [20, 20]}},
                        {"Elijah": "Attack"}),
        2: _sided_round({"Elijah": {"shots": 30, "reloads": 1, "reload_after": [30]}},
                        {"Elijah": "Defence"}),
    }
    fd = fire_discipline(rounds, OURS)
    p = fd["players"][norm("Elijah")]
    assert p["shots"] == 90, "the combined total still covers both sides"
    assert p["sides"]["Attack"]["shots"] == 60
    assert p["sides"]["Attack"]["rounds"] == 1
    assert p["sides"]["Defence"]["shots"] == 30


def test_the_section_no_longer_calls_every_round_a_defence_round():
    """It used to print "N defence rounds" for every row. Once attack rounds resolved too, that
    label silently filed attack fire under a defence heading."""
    rounds = {
        1: _sided_round({"Elijah": {"shots": 60, "reloads": 3, "reload_after": [20, 20]}},
                        {"Elijah": "Attack"}),
        2: _sided_round({"Elijah": {"shots": 30, "reloads": 1, "reload_after": [30]}},
                        {"Elijah": "Defence"}),
    }
    body = "\n".join(fire_discipline_lines(fire_discipline(rounds, OURS), DISPLAY))
    assert "90 shots over 2 rounds" in body
    assert "defence round" not in body
    assert "attack 60 over 1" in body and "defence 30 over 1" in body


def test_per_side_shots_per_kill_counts_only_that_sides_kills():
    """Each side's ratio must divide that side's shots by that side's kills -- mixing them was the
    error that made the first cross-player comparison unfair."""
    rounds = {
        1: _sided_round({"Elijah": {"shots": 100, "reloads": 2, "reload_after": [50, 50]}},
                        {"Elijah": "Attack"}),
        2: _sided_round({"Elijah": {"shots": 20, "reloads": 1, "reload_after": [20]}},
                        {"Elijah": "Defence"}),
    }
    events = {1: {"kills": [{"killer": "Elijah"}] * 4},
              2: {"kills": [{"killer": "Elijah"}] * 4}}
    fd = fire_discipline(rounds, OURS, events)
    p = fd["players"][norm("Elijah")]
    assert p["sides"]["Attack"]["kills"] == 4
    assert p["sides"]["Defence"]["kills"] == 4
    body = "\n".join(fire_discipline_lines(fd, DISPLAY))
    assert "attack 100 over 1 at 25.0 per kill" in body
    assert "defence 20 over 1 at 5.0 per kill" in body


def test_a_thin_per_side_denominator_hides_only_that_sides_ratio():
    """FIRE_MIN_KILLS applies per side as well. One kill on attack makes "100 shots per kill"
    arithmetically true and meaningless, while the defence side may still have enough."""
    rounds = {
        1: _sided_round({"Elijah": {"shots": 100, "reloads": 2, "reload_after": [50, 50]}},
                        {"Elijah": "Attack"}),
        2: _sided_round({"Elijah": {"shots": 20, "reloads": 1, "reload_after": [20]}},
                        {"Elijah": "Defence"}),
    }
    events = {1: {"kills": [{"killer": "Elijah"}]},
              2: {"kills": [{"killer": "Elijah"}] * 4}}
    body = "\n".join(fire_discipline_lines(fire_discipline(rounds, OURS, events), DISPLAY))
    assert "attack 100 over 1;" in body, "shots still reported, ratio withheld"
    assert "100.0 per kill" not in body
    assert "defence 20 over 1 at 5.0 per kill" in body


def test_one_side_only_adds_no_parenthetical():
    """A player who only ever defended in this match: the split would just repeat the total."""
    rounds = {1: _sided_round({"Elijah": {"shots": 30, "reloads": 1, "reload_after": [30]}},
                              {"Elijah": "Defence"})}
    body = "\n".join(fire_discipline_lines(fire_discipline(rounds, OURS), DISPLAY))
    assert "30 shots over 1 round" in body
    assert "(defence" not in body


def test_a_round_with_no_recorded_side_still_counts_in_the_total():
    """Rounds stored before the side was recorded must not vanish from the per-player totals."""
    rounds = {1: _defence_round({"Elijah": {"shots": 40, "reloads": 2, "reload_after": [20, 18]}})}
    fd = fire_discipline(rounds, OURS)
    p = fd["players"][norm("Elijah")]
    assert p["shots"] == 40
    assert p["sides"] == {}, "no side claimed when the blob never said"


def test_kills_come_from_the_stat_rows_not_the_kill_feed():
    """MEASURED BUG (2026-12-11): over 117 backfilled rounds the kill feed held 22 kills for Elijah
    where player_round_stats held 67 -- and the shortfall differed per player (Hector 18 vs 24), so
    dividing by the feed reordered the table rather than just inflating it."""
    from analysis.team_facts import round_kills_from_match

    rounds = {1: _defence_round({"Elijah": {"shots": 90, "reloads": 3, "reload_after": [30, 30]}})}
    feed = {1: {"kills": [{"killer": "Elijah"}]}}                     # the feed saw one kill
    stats = {1: {norm("Elijah"): 6}}                                  # the stat rows say six

    from_feed = fire_discipline(rounds, OURS, feed)
    assert from_feed["players"][norm("Elijah")]["kills"] == 1

    from_stats = fire_discipline(rounds, OURS, feed, stats)
    assert from_stats["players"][norm("Elijah")]["kills"] == 6, "the stat rows win"
    body = "\n".join(fire_discipline_lines(from_stats, DISPLAY))
    assert "15.0 shots per kill" in body, "90/6, not 90/1"


def test_round_kills_reads_the_stored_stat_rows():
    from types import SimpleNamespace as NS

    from analysis.team_facts import round_kills_from_match
    match = NS(rounds=[
        NS(round_number=1, player_stats=[
            NS(player=NS(name="Elijah"), kills=3),
            NS(player=NS(name="randomPug"), kills=2)]),
        NS(round_number=2, player_stats=[NS(player=NS(name="Elijah"), kills=1)]),
    ])
    out = round_kills_from_match(match, DISPLAY)
    assert out[1][norm("Elijah")] == 3
    assert out[2][norm("Elijah")] == 1
    assert out[1][norm("randomPug")] == 2, "unlinked players are kept under their raw username"


def test_the_feed_is_still_the_fallback_when_no_stat_rows_exist():
    """A match whose rounds were never persisted must still produce a ratio rather than zero."""
    rounds = {1: _defence_round({"Elijah": {"shots": 60, "reloads": 2, "reload_after": [30, 30]}})}
    feed = {1: {"kills": [{"killer": "Elijah"}] * 4}}
    fd = fire_discipline(rounds, OURS, feed, {})
    assert fd["players"][norm("Elijah")]["kills"] == 4


def test_the_habit_sentence_grades_each_magazine_against_its_own_weapon():
    """Elijah mostly carries DMRs and an 11-round slug shotgun, not 31-round rifles. The sentence
    used to quote a flat "five shots or fewer" while tops_off had already switched to a per-weapon
    threshold, so the two disagreed about the very reloads being described."""
    after = [2] * FIRE_MIN_RELOADS
    rounds = {1: _defence_round({"Elijah": {
        "shots": 2 * len(after), "reloads": len(after), "reload_after": after,
        "weapons": [{"mag_size": 11, "reload_after": after, "shots": 2 * len(after)}]}})}
    body = "\n".join(fire_discipline_lines(fire_discipline(rounds, OURS), DISPLAY))
    assert "topping up" in body
    assert "five shots or fewer" not in body, "a rifle's threshold, quoted at an 11-round magazine"
    assert f"{len(after)} of {len(after)} reloads" in body
