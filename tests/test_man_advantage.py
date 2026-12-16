"""Man-advantage: win rate by numerical situation, walked from the attributed kill feed."""
from types import SimpleNamespace as NS

from analysis.man_advantage import man_advantage, man_advantage_lines


def _stats(our_n=5, their_n=5):
    return ([NS(player=NS(is_team_member=True)) for _ in range(our_n)]
            + [NS(player=NS(is_team_member=False)) for _ in range(their_n)])


def _round(number, outcome, kills, our_n=5, their_n=5):
    return NS(round_number=number, outcome=outcome, player_stats=_stats(our_n, their_n))


def _k(t, victim_ours):
    return {"t": t, "victim_ours": victim_ours, "killer_ours": not victim_ours,
            "victim": f"v{t}", "killer": "k"}      # nobody dies twice in a round


def test_man_advantage_tracks_states_and_conversion():
    # 5v5; we win. enemy dies (5v4, up), we lose one (4v4), enemy dies (4v3, up).
    rounds = [_round(1, "win", None)]
    events = {1: {"kills": [_k(10, False), _k(20, True), _k(30, False)]}}
    ma = man_advantage(NS(rounds=rounds), events)
    assert ma["analyzed_rounds"] == 1
    mus = {(m["our"], m["their"]): m for m in ma["matchups"]}
    assert (5, 4) in mus and (4, 4) in mus and (4, 3) in mus
    assert ma["man_up"]["rounds"] == 1 and ma["man_up"]["wins"] == 1   # we went a man up
    assert ma["man_down"]["rounds"] == 0                               # never behind


def test_man_advantage_recovery_counts_down_rounds():
    # we go DOWN first (we lose one -> 4v5), then win the round
    rounds = [_round(1, "win", None)]
    events = {1: {"kills": [_k(10, True), _k(20, False), _k(30, False)]}}
    ma = man_advantage(NS(rounds=rounds), events)
    assert ma["man_down"]["rounds"] == 1 and ma["man_down"]["wins"] == 1
    assert (4, 5) in {(m["our"], m["their"]) for m in ma["matchups"]}


def test_man_advantage_counts_rounds_whoever_is_linked():
    # only one linked player, but the replay says whose death it was: still a real 5v5
    solo = NS(rounds=[_round(1, "loss", None, our_n=1, their_n=9)])
    assert man_advantage(solo, {1: {"kills": [_k(10, False)]}})["man_up"]["rounds"] == 1


def test_man_advantage_skips_unattributed():
    # kills nobody can place on a side (older import, no stamps, no positions, no known teammate)
    kills = [{"t": 1, "victim_ours": None, "victim": "x", "killer": "y"},
             {"t": 2, "victim_ours": None, "victim": "y", "killer": "z"}]
    unattr = NS(rounds=[_round(1, "win", None)])
    assert man_advantage(unattr, {1: {"kills": kills}})["analyzed_rounds"] == 0

def test_man_advantage_lines_render_or_stay_empty():
    assert man_advantage_lines({"analyzed_rounds": 1}) == []   # too few rounds
    rounds = [_round(n, "win" if n % 2 else "loss", None) for n in range(1, 7)]
    events = {n: {"kills": [_k(10, False), _k(20, True)]} for n in range(1, 7)}
    ma = man_advantage(NS(rounds=rounds), events)
    lines = man_advantage_lines(ma)
    assert any("conversion" in ln for ln in lines)
