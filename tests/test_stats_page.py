"""The Stats tab's numbers (analysis/stats_page.py), and roadmap step 4's condition: one page with all of them, where
every filter changes every number."""
import collections
import json
import sqlite3
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from analysis import stats_page as SP
from analysis.match_type import game_kind
from analysis.stats_page import Filters, PlayerRound, RoundFacts

CLIENT = Path(r"D:\R6_Archive\client_matches_2026-12-12.db")


# -- reading one round ------------------------------------------------------------------------------------

US, THEM = ["me", "mate", "r1", "r2", "r3"], ["e1", "e2", "e3", "e4", "e5"]


def _match(kills, outcome="win", side="attack", match_type="Ranked"):
    """kills: (second, killer, victim, headshot). "me" and "mate" are on the roster, r1-r3 are random teammates."""
    feed = [{"t": t, "killer": k, "victim": v, "headshot": h, "killer_ours": k in US, "victim_ours": v in US}
            for t, k, v, h in kills]
    stats = [NS(player_id=i, player=NS(name=n, player_id=i), assists=0,
                operator=NS(name="Ace", side=side if n in US else SP.OTHER_SIDE[side]),
                kills=sum(k == n for _t, k, _v, _h in kills), deaths=sum(v == n for _t, _k, v, _h in kills),
                plant_successful=False, ability_start=0, ability_used=0, secondary_start=0, secondary_used=0)
             for i, n in enumerate(US + THEM, 1)]
    rnd = NS(round_number=1, side=side, site="2F Office, 2F Bedroom", outcome=outcome, player_stats=stats)
    return NS(match_id=1, map="Chalet", match_type=match_type, datetime_played=datetime(2026, 12, 1), rounds=[rnd]), \
        {1: {"kills": feed}}


def _facts(kills, **kw):
    match, events = _match(kills, **kw)
    (r,) = SP.match_rounds(match, {1, 2}, events, None, {})
    return r, {p.name: p for p in r.players}


def test_one_round_is_read_the_way_players_would_tell_it():
    r, p = _facts([(10, "e1", "mate", False), (12, "me", "e1", True),                    # me avenges mate
                   (30, "e2", "r1", False), (31, "e2", "r2", False), (40, "e2", "r3", False),
                   (50, "me", "e2", False), (51, "me", "e3", True), (52, "me", "e4", False), (53, "me", "e5", False)])
    assert (r.first_kill_ours, r.won, r.kind, r.side) == (False, True, "Ranked", "attack")
    assert set(p) == {"me", "mate"}                                                      # randoms are not ours to rate
    me, mate = p["me"], p["mate"]
    assert (me.kills, me.headshots, me.feed_kills, me.trades, me.clutch) == (5, 2, 5, 1, True)
    assert (mate.first_death, mate.avenged, mate.timed_death, mate.clutch) == (True, True, True, None)
    assert not me.first_kill and me.points > 0 > mate.points


def test_a_lost_clutch_counts_for_the_one_who_was_left_and_nobody_else():
    _r, p = _facts([(10, "e1", "me", False), (20, "e1", "r1", False), (21, "e1", "r2", False), (22, "e1", "r3", False),
                    (40, "e1", "mate", False)], outcome="loss")
    assert (p["mate"].clutch, p["me"].clutch) == (False, None)


def test_a_team_kill_is_no_opening_no_trade_and_no_headshot():
    r, p = _facts([(5, "me", "r1", True), (9, "me", "e1", False)])
    assert (p["me"].feed_kills, p["me"].headshots, p["me"].first_kill, p["me"].trades) == (1, 0, True, 0)
    assert r.first_kill_ours is True


def test_a_round_without_times_is_unknown_not_zero():
    r, p = _facts([(None, "e1", "mate", False), (None, "me", "e1", True)])
    assert r.first_kill_ours is None and p["me"].points is None and p["me"].clutch is None
    assert not p["mate"].timed_death and p["me"].headshots == 1                          # headshots need no clock


def test_one_of_us_on_the_other_team_keeps_their_own_result():
    """The customs of 2026-11-10: James and Zander against Elijah, Hector and Carter."""
    match, events = _match([(10, "e1", "me", True), (20, "e1", "r1", False), (30, "r2", "e2", False)], outcome="loss")
    ours, other = SP.match_rounds(match, {1, 6}, events, None, {})
    assert (ours.side, ours.won, ours.first_kill_ours, ours.players[0].name) == ("attack", False, False, "me")
    assert (other.side, other.won, other.first_kill_ours, other.players[0].name) == ("defense", True, True, "e1")
    assert (other.players[0].first_kill, other.players[0].feed_kills, other.players[0].headshots) == (True, 2, 1)


def test_a_round_saved_on_the_wrong_side_is_turned_round():
    """Kanal, 2026-10-20: ten operators said we attacked in round 3, the replay said we defended."""
    match, events = _match([(10, "me", "e1", False), (20, "e2", "r1", False), (30, "r2", "e3", False)], side="attack")
    match.rounds[0].side = "defense"
    (r,) = SP.match_rounds(match, {1, 2}, events, {1: {"def_team": 0, "players": {}}}, {})
    assert (r.side, r.won) == ("attack", True)
    match, events = _match([(10, "me", "e1", False), (20, "e2", "r1", False), (30, "r2", "e3", False)], side="attack")
    # one odd operator proves nothing
    match.rounds[0].player_stats[0].operator.side = "defense"
    assert SP.match_rounds(match, {1, 2}, events, None, {})[0].side == "attack"


def test_a_game_imported_twice_counts_once():
    feed = {n: {"kills": [{"t": 5, "killer": "A", "victim": v} for v in "BCDEF"]} for n in (1, 2)}
    untimed = {n: {"kills": [{**k, "t": None} for k in e["kills"]]} for n, e in feed.items()}
    old, new, empty, empty2 = (NS(match_id=i, match_type=t) for i, t in ((26, None), (211, "Ranked"), (3, None), (4, None)))
    kept = SP._once([old, new, empty, empty2], {26: untimed, 211: feed})
    assert [m.match_id for m in kept] == [211, 3, 4]


def test_game_kinds():
    assert [game_kind(x) for x in ("CustomGameOnline", "Ranked", "MatchType(7)", "QuickMatch", "MatchType(22)", None)] \
        == ["Scrim", "Ranked", "Unranked", "Quick match", "Other", None]


def test_practice_rounds_show_only_when_practice_is_chosen():
    """A custom game alone (his 2026-12-30 map walk) must not add a round to All games, Scrims or Solo."""
    rounds = [_round(1), _round(2, kind="Practice"), _round(3, kind="Ranked")]
    shown = {k: [r.match_id for r in SP.select(rounds, Filters(kind=k))] for k in (None, "Scrim", "Solo", "Practice")}
    assert shown == {None: [1, 3], "Scrim": [1], "Solo": [3], "Practice": [2]}


# -- filters ----------------------------------------------------------------------------------------------

def _round(n, **kw):
    """Round n of a made-up history in which every round has different numbers."""
    base = dict(match_id=n, day=date(2026, 12, 1), map="Chalet", site="Office", side="attack", won=True, kind="Scrim",
                first_kill_ours=True)
    one = PlayerRound(1, "Me", "Ace", kills=3, deaths=1, feed_kills=3, headshots=2, first_kill=True, trades=1,
                      timed_death=True, avenged=True, clutch=True, points=0.2)
    return RoundFacts(**{**base, "players": [one], **kw})


def _numbers(s):
    t = s.total
    return {"rounds won": t.win_rate, "first kills": t.entry_rate, "trades": t.trades, "deaths avenged": t.avenged_rate,
            "clutches": t.clutch_rate, "headshots": t.headshot_rate, "rating": t.rating, "kills": t.kills,
            "deaths": t.deaths, "win rate per site": [(x.map, x.site, x.both.win_rate) for x in s.sites],
            "players": [(n, p.rounds, p.kills) for n, p in s.players]}


OTHER = [PlayerRound(2, "Mate", "Doc", kills=1, deaths=2, feed_kills=1, headshots=0, first_death=True, timed_death=True,
                     trades=2, clutch=False, points=-0.1)]


@pytest.mark.parametrize("chosen, different", [
    (Filters(player_id=1), {}),
    (Filters(operator="Ace"), {}),
    (Filters(map="Chalet"), {"map": "Bank"}),
    (Filters(site=("Chalet", "Office")), {"site": "Cellar"}),
    (Filters(side="attack"), {"side": "defense"}),
    (Filters(kind="Scrim"), {"kind": "Ranked"}),
    (Filters(kind="Solo"), None),
    (Filters(since=date(2026, 11, 30)), {"day": date(2026, 10, 1)}),
    (Filters(until=date(2026, 12, 2)), {"day": date(2026, 12, 9)}),
])
def test_every_filter_changes_every_number(chosen, different):
    rounds = [_round(1, kind="Ranked"), _round(2, kind="Scrim", won=False, players=OTHER)] if different is None else \
        [_round(1), _round(2, won=False, players=OTHER, **different)]
    everything, filtered = _numbers(SP.summarize(SP.select(rounds, Filters()))), \
        _numbers(SP.summarize(SP.select(rounds, chosen)))
    assert [k for k in everything if everything[k] == filtered[k]] == []
    assert filtered["kills"] == 3 and filtered["rounds won"] == 1.0


def test_an_operator_filter_counts_only_the_player_on_it():
    both = _round(1).players + OTHER
    s = SP.summarize(SP.select([_round(1, players=both)], Filters(operator="Doc")))
    assert [(n, t.kills) for n, t in s.players] == [("Mate", 1)] and s.total.kills == 1 and s.total.rounds == 1


def test_a_match_without_a_type_is_only_in_all_games():
    r = [_round(1, kind=None)]
    assert len(SP.select(r, Filters())) == 1 and not SP.select(r, Filters(kind="Scrim")) \
        and not SP.select(r, Filters(kind="Solo"))


def test_a_site_listed_in_either_order_is_one_site():
    r = [_round(1, site="A, B"), _round(2, site="A, B"), _round(3, site="B, A"), _round(4, site="B, A", map="Bank")]
    SP._tidy_sites(r)
    assert [x.site for x in r] == ["A, B", "A, B", "A, B", "B, A"]


def test_nothing_chosen_is_empty_not_a_crash():
    s = SP.summarize(SP.select([_round(1)], Filters(map="Nowhere")))
    assert (s.matches, s.total.rounds, s.total.win_rate, s.total.rating, s.players, s.sites) == (0, 0, None, None, [], [])


# -- the real matches, counted again straight from the database ------------------------------------------

@pytest.fixture(scope="module")
def real(tmp_path_factory):
    if not CLIENT.exists():
        pytest.skip("the December 12 backup is not on this PC")
    import shutil
    from database.db_manager import DatabaseManager
    from database.repositories import Repository
    copy = tmp_path_factory.mktemp("stats") / "m.db"
    shutil.copyfile(CLIENT, copy)
    repo = Repository(DatabaseManager(copy))
    return NS(rounds=SP.load_rounds(repo), repo=repo, conn=sqlite3.connect(copy))


@pytest.mark.parametrize("side", [None, "attack", "defense"])
def test_the_page_agrees_with_a_separate_count(real, side):
    """Here a player's side is their operator's, and their team is ours when that fits most of the match's rounds."""
    found = real.conn.execute(
        "SELECT r.match_id, r.round_number, r.side, r.outcome, s.player_id, s.kills, s.deaths, o.side "
        "FROM player_round_stats s JOIN rounds r USING (round_id) JOIN players p USING (player_id) "
        "JOIN operators o USING (operator_id) WHERE p.is_team_member = 1 AND r.match_id != 26").fetchall()   # 26 is 211 again
    fits = collections.Counter()
    for m, _n, saved, _o, pid, _k, _d, played in found:
        fits[m, pid] += 1 if played == saved else -1
    rows = [(m, n, played, (o == "win") == (fits[m, pid] > 0), pid, k, d) for m, n, _s, o, pid, k, d, played in found]
    rows = [r for r in rows if side in (None, r[2])]
    s = SP.summarize(SP.select(real.rounds, Filters(side=side)))
    played = {r[:3]: r[3] for r in rows}
    assert (s.total.rounds, s.total.won) == (len(played), sum(played.values()))
    assert (s.total.kills, s.total.deaths) == (sum(r[5] for r in rows), sum(r[6] for r in rows))

    names, on = collections.defaultdict(set), {}
    for pid, n in real.conn.execute("SELECT player_id, name FROM players UNION SELECT player_id, alias FROM player_aliases"):
        names[pid].add(n.strip().lower())
    for m, n, pid, played in real.conn.execute(
            "SELECT r.match_id, r.round_number, s.player_id, o.side FROM player_round_stats s "
            "JOIN rounds r USING (round_id) JOIN operators o USING (operator_id)"):
        on.update({(m, n, who): played for who in names[pid]})
    feeds = {(m, int(n.split("_")[1])): json.loads(x).get("kills") or [] for m, n, x in real.conn.execute(
        "SELECT match_id, metric_name, metric_text FROM derived_metrics WHERE metric_name LIKE 'round_%_events'")}
    # In a respawn mode both teams pick from every operator, so an operator's side doesn't tell the teams apart there
    # (Lair, 2026-11-09). Those rounds are left out of this count: more than five played one side's operators.
    per_side = collections.Counter((m, n, played) for m, n, _pid, played in real.conn.execute(
        "SELECT r.match_id, r.round_number, s.player_id, o.side FROM player_round_stats s "
        "JOIN rounds r USING (round_id) JOIN operators o USING (operator_id)"))
    mixed = {(m, n) for (m, n, _side), c in per_side.items() if c > 5}
    mine = [k for m, n, played, _w, pid, *_ in rows if (m, n) not in mixed for k in feeds.get((m, n), [])
            if k["killer"].strip().lower() in names[pid]
            and on.get((m, n, k["victim"].strip().lower())) != played]                      # a team kill is not a kill
    counted = [p for r in SP.select(real.rounds, Filters(side=side)) if (r.match_id, r.round_number) not in mixed
               for p in r.players]
    assert mixed and (sum(p.feed_kills for p in counted), sum(p.headshots for p in counted)) == (
        len(mine), sum(bool(k.get("headshot")) for k in mine))


def test_ratings_and_clutches_match_the_code_the_debrief_uses(real):
    from analysis.dashboard_stats import load_events_by_match, load_sides_by_match, team_name_aliases
    from analysis.man_advantage import clutches
    from analysis.rating import rate_match
    from analysis.round_sides import match_sides
    matches = [m for m in real.repo.get_all_matches_full() if m.match_id != 26]                # 26 is 211 again
    ids = [m.match_id for m in matches]
    ev, po, al = load_events_by_match(real.repo, ids), load_sides_by_match(real.repo, ids), team_name_aliases(real.repo)
    roster = {p.player_id for p in real.repo.get_team_players()}
    points = rated = 0
    team = collections.Counter()
    for m in matches:
        SP._correct_sides(m, match_sides(m, ev.get(m.match_id), None, po.get(m.match_id)), po.get(m.match_id), al)
        for pid, r in rate_match(m, ev.get(m.match_id), None, po.get(m.match_id), al).items():
            if pid in roster:
                points, rated = points + r.points, rated + r.rounds
        team[m.match_id] = clutches(m, ev.get(m.match_id) or {}, None, po.get(m.match_id))["attempts"]
    t = SP.summarize(SP.select(real.rounds, Filters())).total
    assert t.rated == rated and t.points == pytest.approx(points)
    ours = collections.Counter(r.match_id for r in real.rounds for p in r.players if p.clutch is not None)
    assert all(ours[m] <= team[m] for m in ours) and t.clutches == sum(ours.values()) > 100     # randoms clutch too
    full = {m.match_id for m in matches if m.rounds and all(sum(
        s.player_id in roster and s.operator.side == r.side for s in r.player_stats) == 5 for r in m.rounds)}
    assert full and all(ours[m] == team[m] for m in full)                                       # no randoms: every one


# -- the page itself --------------------------------------------------------------------------------------

def test_the_page_shows_what_the_filters_pick():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from gui.stats_view import StatsView
    v = StatsView()
    v._on_loaded(("x",), [_round(1), _round(2, map="Bank", site="Vault", won=False, players=OTHER, kind=None)])
    assert "2 rounds in 2 matches" in v.status.text() and v.site_table.rowCount() == 2
    v.map_box.setCurrentIndex(v.map_box.findData("Chalet"))
    assert [v.site_box.itemText(i) for i in range(v.site_box.count())] == ["All sites", "Office"]
    assert v._tiles[0][0].text() == "100%" and v.player_table.item(0, 0).text() == "Me"
    v.reset()
    v.kind_box.setCurrentIndex(v.kind_box.findData("Scrim"))
    assert "1 match has no game type" in v.status.text() and "mostly luck" in v.status.text()
    v.operator_box.setCurrentIndex(v.operator_box.findData("Doc"))
    assert "No rounds fit" in v.status.text() and v._tiles[0][0].text() == "–"
    v.deleteLater()
    app.processEvents()
