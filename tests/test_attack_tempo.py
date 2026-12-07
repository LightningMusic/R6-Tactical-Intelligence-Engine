"""Attack site-commitment tempo: did a body actually get INTO the objective (team_facts.attack_tempo)."""
from types import SimpleNamespace as NS

from analysis import team_facts as tf

SITE = "2F Site, 2F"
MODEL = {SITE: {"x": 0.0, "y": 0.0, "z": 4.0, "r": 12.0}}
FL = [(0.0, "1F"), (4.0, "2F")]


def _att_match(n):
    return NS(rounds=[NS(round_number=i + 1, side="attack", outcome="loss", site=SITE, player_stats=[])
                      for i in range(n)])


def _round():
    # Me walks into the plant spot by t=10; Mate only by t=60 (so Mate is last in); Edge never gets within 5 m.
    return {"died": {}, "players": {
        "Me":   {"team": 0, "pts": [[0, 20, 0, 4, None], [10, 0, 0, 4, None], [200, 0, 0, 4, None]]},
        "Mate": {"team": 0, "pts": [[0, 20, 0, 4, None], [60, 1, 0, 4, None], [200, 1, 0, 4, None]]},
        "Edge": {"team": 0, "pts": [[0, 20, 0, 4, None], [200, 20, 0, 4, None]]},
    }}


OURS = {"me", "mate", "edge"}


def test_attack_tempo_counts_who_got_into_the_objective_and_who_was_last():
    positions = {1: _round(), 2: _round(), 3: _round()}
    d = tf.attack_tempo(_att_match(3), OURS, positions, MODEL, FL)
    assert d["att_rounds"] == 3 and d["committed"] == 3
    assert d["per"]["Me"] == {"att": 3, "in": 3, "last": 0}
    assert d["per"]["Mate"] == {"att": 3, "in": 3, "last": 3}      # arrives after Me every round
    assert d["per"]["Edge"] == {"att": 3, "in": 0, "last": 0}      # never reaches the plant spot


def test_attack_tempo_lines_flag_the_rare_committer_and_the_last_man():
    d = tf.attack_tempo(_att_match(3), OURS, {1: _round(), 2: _round(), 3: _round()}, MODEL, FL)
    lines = tf.attack_tempo_lines(d)
    assert "in 3 of 3 attack round(s)." in lines[0]
    assert any("Edge got into the objective in only 0 of 3" in ln for ln in lines)
    assert any("Last of the group into the objective most often: Mate (3 rounds)." in ln for ln in lines)


def test_attack_tempo_silent_on_too_few_attack_rounds():
    assert tf.attack_tempo_lines(tf.attack_tempo(_att_match(2), OURS, {1: _round(), 2: _round()}, MODEL, FL)) == []


def test_attack_tempo_flags_reaching_the_objective_without_converting_to_a_plant():
    positions = {1: _round(), 2: _round(), 3: _round()}
    events = {1: {"bomb_planted": True, "planted_by_us": True}, 2: {}, 3: {}}   # got in all 3, planted only R1
    d = tf.attack_tempo(_att_match(3), OURS, positions, MODEL, FL, events)
    assert d["committed"] == 3 and d["committed_planted"] == 1 and d["plant_known"] is True
    lines = tf.attack_tempo_lines(d)
    assert any("Of those 3, it became a plant in 1" in ln for ln in lines)
    # without events the conversion line is not shown
    assert not any("became a plant" in ln for ln in tf.attack_tempo_lines(tf.attack_tempo(_att_match(3), OURS, positions, MODEL, FL)))


def test_attack_tempo_lands_in_the_objective_play_section():
    facts = {"round_patterns": "", "attack_tempo_lines": ["- A body reached the objective itself in 1 of 3 attack round(s)."]}
    rep = tf.assemble_report("## MATCH SUMMARY\nx", facts, "- y")
    assert "## OBJECTIVE PLAY" in rep and "A body reached the objective itself" in rep
