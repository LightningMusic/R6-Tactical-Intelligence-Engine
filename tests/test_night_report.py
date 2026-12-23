"""The night report (roadmap step 12): its rules on made-up rounds, and on the real night of 2026-12-21 it has to give
the numbers and quotes of the report made by hand that day (D:\\R6_Archive\\reports\\night_2026-12-21; skips without it).
"""
import datetime as dt
import json
from pathlib import Path

import pytest

from analysis import night_comms as nc
from analysis import night_report as nr

ME, MATE, E1, E2 = 1, 2, 11, 12


def rnd(damage=(), deaths=(), downs=(), won=False):
    players = {ME: nr.P(ME, "me", 100, "attacker", "Twitch"), MATE: nr.P(MATE, "mate", 100, "attacker", "Ash"),
               E1: nr.P(E1, "e1", 200, "defender", "Mute"), E2: nr.P(E2, "e2", 200, "defender", "Smoke")}
    r = nr.Rnd(1, 1, 1000, 1200, players, ME, won)
    r.damage = [(t, a, b, amt, typ, zone) for t, a, b, amt, typ, zone in damage]
    r.deaths, r.downs = list(deaths), list(downs)
    return r


def game(*rounds):
    return nr.Game(1, 1000, 2000, "BOMB", 0, list(rounds), 0, 4, [], "me")


def test_hit_first_and_lost():
    r = rnd(damage=[(1010, ME, E1, 30, 1, "upper_torso"), (1010, E1, ME, 100, 1, "head")], deaths=[(1010, E1, ME)])
    s = nr.summarise([game(r)])
    assert s.me["first_n"] == 1 and s.me["first_lost"] == 1 and s.me["first_won"] == 0
    assert len(nr.hit_first_and_lost(s)) == 1
    assert s.others["second_won"] == 1


def test_a_gap_over_three_seconds_is_a_new_fight_and_dying_to_the_same_player_is_a_repeek():
    r = rnd(damage=[(1010, ME, E1, 20, 1, "upper_torso"), (1011, E1, ME, 20, 1, "upper_torso"),
                    (1030, E1, ME, 80, 1, "head")], deaths=[(1030, E1, ME)])
    s = nr.summarise([game(r)])
    assert len(s.fight_list) == 2
    d, = s.death_list
    assert d.earlier_fights == 1 and nr.repeeks(s) == [d]


def test_gadget_damage_makes_no_fight_but_counts_as_hitting_the_killer():
    r = rnd(damage=[(1010, ME, E1, 40, 2, None), (1020, E1, ME, 100, 1, "head")], deaths=[(1020, E1, ME)])
    s = nr.summarise([game(r)])
    assert s.me["first_n"] == 0 and s.me["second_n"] == 1
    assert s.death_list[0].hit_killer


def test_alive_counts_are_taken_just_before_the_death():
    r = rnd(deaths=[(1010, ME, E2), (1050, E1, ME)], won=True)
    s = nr.summarise([game(r)])
    d, = s.death_list
    assert (d.ours, d.theirs) == (2, 1) and d.ahead and not d.ahead2
    assert d.after_own_kill is False             # 40 s after his kill: outside 25 s
    assert s.kills == 1 and s.opening_kills == 1 and s.survived == 0


def test_traded_when_a_teammate_kills_the_killer_within_five_seconds():
    r = rnd(deaths=[(1050, E1, ME), (1054, MATE, E1)])
    assert nr.summarise([game(r)]).death_list[0].traded
    r = rnd(deaths=[(1050, E1, ME), (1056, MATE, E1)])
    assert not nr.summarise([game(r)]).death_list[0].traded


def test_the_night_runs_six_to_six():
    a, b = nr.night_window(dt.date(2026, 12, 21))
    assert dt.datetime.fromtimestamp(a) == dt.datetime(2026, 12, 21, 6)
    assert dt.datetime.fromtimestamp(b) == dt.datetime(2026, 12, 22, 6)


def test_game_track_copies_of_the_mic_are_dropped():
    mine = [{"start": 10.0, "end": 12.0, "text": "Azami coming up through metal detectors"}]
    game_track = [{"start": 11.0, "end": 13.0, "text": "Azami's coming up through metal detectors"},
                  {"start": 11.0, "end": 13.0, "text": "Ram upstairs, Maverick moving towards B"},
                  {"start": 40.0, "end": 42.0, "text": "Azami coming up through metal detectors"}]
    kept, dropped = nc.drop_copies(game_track, mine)
    assert dropped == 1 and [s["start"] for s in kept] == [11.0, 40.0]


def test_unsure_whisper_lines_are_not_kept():
    ok = {"text": "plant", "avg_logprob": -0.3, "no_speech_prob": 0.1, "compression_ratio": 1.2}
    assert nc.keep(ok)
    assert not nc.keep({**ok, "avg_logprob": -1.2})
    assert not nc.keep({**ok, "no_speech_prob": 0.7})
    assert not nc.keep({**ok, "compression_ratio": 2.6})
    assert not nc.keep({**ok, "text": ""})


def test_transcripts_are_put_on_the_pc_clock(tmp_path):
    folder = tmp_path / "2026-12-21 20-46-26"
    folder.mkdir()
    seg = {"start": 5.0, "end": 6.0, "text": "drone", "avg_logprob": -0.2, "no_speech_prob": 0.1,
           "compression_ratio": 1.0}
    (folder / "self.json").write_text(json.dumps({"segments": [seg]}))
    lines, _ = nc.load_lines(tmp_path, {"2026-12-21 20-46-26": 1000.0})
    assert [(x.t, x.who) for x in lines] == [(1005.0, "self")]
    assert nc.said_between(lines, 1000, 1005) == [] and len(nc.said_between(lines, 1005, 1010, {"self"})) == 1


# ---------------------------------------------------------------------------- the real night, against the hand report

NIGHT = Path(r"D:\R6_Archive\reports\night_2026-12-21")
SIEGE = NIGHT / "siege_2026-12-22.db"
REC_START = {"2026-12-21 20-46-26": 1797907586}       # analysis.vod_index.recordings_in on the stick, 2026-12-22


@pytest.fixture(scope="module")
def night():
    if not SIEGE.exists():
        pytest.skip("the 2026-12-21 night archive is not on this PC")
    c = nr.ro(SIEGE)
    day = dt.date(2026, 12, 21)
    return nr.load_night(c, day), nr.load_before(c, day)


def test_the_real_night_has_its_eight_games(night):
    games, before = night
    assert [g.sid for g in games] == list(range(13, 21))
    assert [g.sid for g in before] == list(range(3, 13))                  # the AI game and free-for-all left out
    assert [(g.us, g.them) for g in games] == [(4, 0), (3, 5), (1, 4), (4, 2), (2, 4), (4, 0), (2, 4), (1, 4)]
    me = [next(x for x in g.board if x["me"]) for g in games]
    assert [(x["kills"], x["deaths"]) for x in me] == [(0, 4), (8, 7), (0, 5), (2, 2), (1, 5), (0, 1), (0, 6), (4, 5)]
    assert me[0]["damage"] == 232 and me[1]["damage"] == 1163 and me[4]["damage"] == 150 and me[7]["damage"] == 609


def test_the_real_night_gives_the_hand_reports_fight_numbers(night):
    """D:\\R6_Archive\\reports\\night_2026-12-21\\fights.txt, made by hand with scc_duels.py."""
    games, before = night
    s, b = nr.summarise(games), nr.summarise(before)
    assert (s.rounds, s.kills, s.deaths, s.survived, s.damage // s.rounds) == (44, 15, 35, 9, 65)
    assert dict(s.me) == {"first_n": 25, "first_won": 12, "first_lost": 6, "second_n": 37, "second_won": 1,
                          "second_lost": 27}
    assert (s.others["first_n"], s.others["first_won"], s.others["first_lost"]) == (347, 225, 32)
    assert [s.rate(k) for k in ("first_of_round", "hit_killer", "after_own_kill", "ahead2", "traded")] == \
        [(2, 35), (11, 35), (7, 35), (3, 35), (3, 35)]
    assert (b.rounds, b.kills, b.deaths, b.me["first_won"], b.me["first_lost"], b.me["first_n"]) == \
        (62, 43, 36, 34, 3, 50)
    hfl = nr.hit_first_and_lost(s)
    assert [(games.index(f.game) + 1, f.rnd.n) for f in hfl] == [(2, 5), (3, 5), (4, 1), (5, 4), (7, 6), (8, 4)]
    # the hand report's four "body shot, then their headshot in the same second"
    headshot_back = [(games.index(f.game) + 1, f.rnd.n) for f in hfl
                     if [h for h in f.hits if h[1] == f.b][-1][4] == "head" and f.t1 == f.t0]
    assert {(4, 1), (5, 4), (7, 6), (8, 4)} <= set(headshot_back)


def test_the_real_night_finds_the_hand_reports_late_deaths_and_repeeks(night):
    games, _ = night
    s = nr.summarise(games)
    tag = lambda d: (games.index(d.game) + 1, d.rnd.n)
    late = [d for d in s.death_list if d.ahead and d.theirs == 1]
    assert {(3, 4), (5, 3), (7, 4), (8, 2)} <= {tag(d) for d in late if d.rnd.won}
    assert {(1, 3), (2, 5), (3, 4), (4, 2)} <= {tag(d) for d in nr.repeeks(s)}
    assert next(d for d in s.death_list if tag(d) == (1, 3)).earlier_fights == 2   # Nomad, three times


QUOTES = [(2, 1, "didn't know he was in sight"), (3, 1, "so much cameras"), (3, 3, "angles they have in lobby"),
          (4, 2, "next shot wasn't a headshot"), (5, 5, "didn't realize there was another"),
          (5, 6, "when did lion"), (7, 3, "zero was in basement"), (7, 4, "broken that mirror"),
          (8, 4, "it's a dmr")]


def test_the_real_night_puts_his_words_with_his_deaths(night):
    comms = NIGHT / "comms"
    if not comms.exists():
        pytest.skip("no transcripts for 2026-12-21 on this PC")
    from tools.night_report import QUOTE_AFTER, QUOTE_BEFORE
    games, _ = night
    lines, _info = nc.load_lines(comms, REC_START)
    s = nr.summarise(games)
    for gi, rn, words in QUOTES:
        d = next(d for d in s.death_list if games.index(d.game) + 1 == gi and d.rnd.n == rn)
        said = " ".join(x.text for x in nc.said_between(lines, d.t - QUOTE_BEFORE, d.t + QUOTE_AFTER, {"self"}))
        assert words in said.lower(), (gi, rn, said)
