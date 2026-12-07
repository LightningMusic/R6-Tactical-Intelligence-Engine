"""Movement profile: how much of the action phase a body is still, attack vs defense (team_facts)."""
from types import SimpleNamespace as NS

from analysis import team_facts as tf


def dense(z=0.0):
    """Moving the whole action phase: a sample every 0.25 s from 45 s to 200 s."""
    n = int((200 - 45) / 0.25)
    return [[round(45 + 0.25 * k, 2), 0.1 * k, 0.0, z, None] for k in range(n + 1)]


def held(z=0.0):
    """Moved to a spot in the first few seconds, then held it (a still body stops emitting position)."""
    return [[45.0, 0, 0, z, None], [46.0, 1, 0, z, None], [47.0, 2, 0, z, None], [48.0, 2, 0, z, None], [200.0, 2, 0, z, None]]


def _match(sides):
    return NS(rounds=[NS(round_number=i + 1, side=s, outcome="loss", site="", player_stats=[])
                      for i, s in enumerate(sides)])


def _pos(sides):
    out = {}
    for i in range(len(sides)):
        out[i + 1] = {"hz": 4.0, "died": {}, "players": {
            "Me":  {"team": 0, "pts": held()},      # an anchor: barely moves, both sides
            "Run": {"team": 0, "pts": dense()},     # mobile, both sides
        }}
    return out


OURS = {"me", "run"}


def test_movement_profile_measures_stationary_share_each_side():
    sides = ["attack", "attack", "attack", "defense", "defense"]
    acc = tf.movement_profile(_match(sides), OURS, _pos(sides))
    assert len(acc["Me"]["attack"]) == 3 and len(acc["Me"]["defense"]) == 2
    assert all(f > 0.9 for f in acc["Me"]["attack"])        # held position -> nearly all still
    assert all(f < 0.1 for f in acc["Run"]["attack"])       # moving -> nearly none still


def test_movement_profile_flags_the_anchor_on_attack_only():
    sides = ["attack", "attack", "attack", "defense", "defense"]
    lines = tf.movement_profile_lines(tf.movement_profile(_match(sides), OURS, _pos(sides)))
    assert len(lines) == 1
    assert lines[0].startswith("- Me's body was still")
    assert "on attack (3 rounds)" in lines[0] and "an anchor's movement on attack" in lines[0]
    assert "Run" not in lines[0]                            # mobile player is not flagged


def test_movement_profile_needs_both_sides_and_enough_rounds():
    sides = ["attack", "attack", "defense", "defense"]     # only 2 attack rounds (< MOVE_MIN_ATT_ROUNDS)
    assert tf.movement_profile_lines(tf.movement_profile(_match(sides), OURS, _pos(sides))) == []


def test_movement_profile_wording_when_more_still_on_attack_than_defense():
    sides = ["attack", "attack", "attack", "defense", "defense"]
    pos = {}
    for i, s in enumerate(sides):
        me = held() if s == "attack" else dense()          # still attacking, mobile on defense
        pos[i + 1] = {"hz": 4.0, "died": {}, "players": {"Me": {"team": 0, "pts": me}}}
    lines = tf.movement_profile_lines(tf.movement_profile(_match(sides), {"me"}, pos))
    assert len(lines) == 1 and "even more than on defense" in lines[0]
