"""Roadmap step 1, checked on the real matches in the December 12 2026 database backups.

The backups hold private match data, so they stay on Elijah's D: drive and these tests skip anywhere else.
Each test works on a temporary copy; the backups themselves are never opened for writing."""
import collections
import json
import shutil
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

SERVER = Path(r"D:\R6_Archive\server_db_backup_2026-12-12\matches.db")
CLIENT = Path(r"D:\R6_Archive\client_matches_2026-12-12.db")
pytestmark = pytest.mark.skipif(not (SERVER.exists() and CLIENT.exists()),
                                reason="the December 12 backups are not on this PC")


def _load(src: Path, folder: Path):
    from analysis.dashboard_stats import load_events_by_match, team_name_aliases
    from analysis.match_builder import load_round_positions
    from database.db_manager import DatabaseManager
    from database.repositories import Repository
    copy = folder / src.name
    shutil.copyfile(src, copy)
    repo = Repository(DatabaseManager(copy))
    matches = repo.get_all_matches_full()
    with repo.db.get_connection() as conn:
        ours = {r[0]: set(json.loads(r[1])) for r in conn.execute(
            "SELECT match_id, metric_text FROM derived_metrics WHERE metric_name = 'our_players' "
            "AND metric_text IS NOT NULL")}
    return NS(repo=repo, matches=matches, ours=ours, aliases=team_name_aliases(repo),
              events=load_events_by_match(repo, [m.match_id for m in matches]),
              positions={m.match_id: load_round_positions(repo.db, m.match_id) for m in matches})


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    return _load(SERVER, tmp_path_factory.mktemp("server"))


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    return _load(CLIENT, tmp_path_factory.mktemp("client"))


def _engine(db, m):
    from analysis.metrics_engine import MetricsEngine
    return MetricsEngine(m, db.events.get(m.match_id), db.positions[m.match_id], db.ours.get(m.match_id), db.aliases)


def _mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values)


def test_man_advantage_conversion(server):
    """Showed about 5% a match; the real figure is about 71%."""
    from analysis.man_advantage import man_advantage
    per_match, five_four = [], [0, 0]
    for m in server.matches:
        ma = man_advantage(m, server.events.get(m.match_id), server.ours.get(m.match_id), server.positions[m.match_id])
        assert _engine(server, m).man_advantage_conversion() == ma["man_up"]["win_rate"]
        if ma["man_up"]["rounds"] >= 3:
            per_match.append(ma["man_up"]["win_rate"])
        for x in ma["matchups"]:
            if (x["our"], x["their"]) == (5, 4):
                five_four[0] += x["wins"]
                five_four[1] += x["rounds"]
    assert len(per_match) >= 50
    assert _mean(per_match) == pytest.approx(0.71, abs=0.03)
    assert five_four[0] / five_four[1] == pytest.approx(0.68, abs=0.02)      # counted separately by hand


def test_clutch_rate(server):
    """Showed about 45% a match; the real figure is about 20%."""
    rates = [_engine(server, m).clutch_rate() for m in server.matches]
    assert sum(r is not None for r in rates) >= 55
    assert _mean(rates) == pytest.approx(0.20, abs=0.03)


def test_clutch_wins_agree_with_the_import(client):
    """The importer names the winner of each clutch on its own; on rounds both can read they must agree."""
    from analysis.man_advantage import clutches
    both = disagree = 0
    for m in client.matches:
        for r in m.rounds:
            e = client.events.get(m.match_id, {}).get(r.round_number) or {}
            if e.get("kill_order") != "elapsed" or len(r.player_stats) != 10:
                continue
            c = clutches(NS(rounds=[r]), {r.round_number: e}, None, client.positions[m.match_id])
            if c["analyzed_rounds"]:
                both += 1
                disagree += bool(c["wins"]) != bool(e.get("clutch_player"))
    assert both >= 500 and disagree <= both * 0.01


def test_debrief_reads_the_rounds_it_can(server):
    """The debrief's man-advantage section used 38 of the server's rounds."""
    from analysis.man_advantage import man_advantage
    from analysis.team_facts import _man_adv_lines
    used = sections = 0
    for m in server.matches:
        args = (m, server.events.get(m.match_id), server.ours.get(m.match_id))
        used += man_advantage(*args, server.positions[m.match_id])["analyzed_rounds"]
        sections += bool(_man_adv_lines(*args, server.positions[m.match_id]))
    assert used >= 425          # of 463; the rest are 2v2/3v3 customs, cut-off replays or unclear line-ups
    assert sections >= 70


def test_a_roster_gives_the_same_answer_as_the_full_team(server):
    """Debriefs trim `ours` to the saved roster; the numbers must not move when they do."""
    from analysis.man_advantage import man_advantage
    for m in server.matches:
        full = sorted(server.ours.get(m.match_id) or ())
        e, p = server.events.get(m.match_id), server.positions[m.match_id]
        assert man_advantage(m, e, set(full), p) == man_advantage(m, e, set(full[:2]), p)


def test_importer_saves_plants(server):
    """Every plant was saved as "no". Save the real plant rounds again and read them back."""
    from analysis.match_builder import save_raw_player_stats
    planted = 0
    for m in server.matches:
        for r in m.rounds:
            tries = (server.events.get(m.match_id, {}).get(r.round_number) or {}).get("objective_attempts") or []
            done = {a["username"].lower() for a in tries if a["kind"] == "plant" and a["completed"] and a["username"]}
            names = {s.player.name.lower() for s in r.player_stats}
            if not done or not done <= names:
                continue
            with server.repo.db.get_connection() as conn:
                conn.execute("DELETE FROM player_round_stats WHERE round_id = ?", (r.round_id,))
                conn.commit()
            save_raw_player_stats(server.repo, r.round_id, NS(
                raw_player_stats=[{"username": s.player.name, "operator": s.operator.name, "kills": s.kills,
                                   "deaths": s.deaths, "assists": s.assists} for s in r.player_stats],
                round_events=NS(objective_attempts=tries)))
            with server.repo.db.get_connection() as conn:
                rows = {x[0].lower() for x in conn.execute(
                    "SELECT p.name FROM player_round_stats s JOIN players p ON p.player_id = s.player_id "
                    "WHERE s.round_id = ? AND s.plant_successful = 1", (r.round_id,))}
            assert rows == done
            planted += 1
    assert planted >= 90


def test_old_matches_count_their_plants(client):
    """Matches stored before the fix still say "no"; the stats read the round's events instead."""
    assert not any(s.plant_successful for m in client.matches for r in m.rounds for s in r.player_stats)
    plants = sum(d["plants_successful"] for m in client.matches for d in _engine(client, m).player_summary().values())
    assert plants >= 180


def test_drone_and_reinforcement_use_are_filled_in(server):
    """Both were 0% for every match."""
    drones = [_engine(server, m).drone_use_rate() for m in server.matches]
    reinforcements = [_engine(server, m).reinforcement_usage_rate() for m in server.matches]
    for rates, low, high in ((drones, 0.5, 0.8), (reinforcements, 0.55, 0.8)):
        assert sum(r is not None for r in rates) >= 65
        assert all(0 <= r <= 1 for r in rates if r is not None)
        assert low < _mean(rates) < high


def test_reinforcements_match_the_walls_seen_going_up(server):
    """The pool we count from, against the separate record of each wall being started. A cancelled wall is
    in that record but goes back into the pool (checked on 24 replays: 118 started, 9 cancelled, 109 used),
    so the pool can be lower, by a few at most, and never higher."""
    from analysis.team_usage import reinforcements_used
    gap = collections.Counter()
    for m in server.matches:
        for r in m.rounds:
            pos = server.positions[m.match_id].get(r.round_number)
            used = reinforcements_used(r.side, pos)
            if used:
                gap[used.used - len(pos["walls"]["reinforcements"])] += 1
    assert sum(gap.values()) >= 200
    assert max(gap) == 0 and min(gap) >= -4
    assert gap[0] >= 0.7 * sum(gap.values())
