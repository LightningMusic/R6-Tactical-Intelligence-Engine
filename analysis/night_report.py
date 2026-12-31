"""
The night report (roadmap step 12): what Elijah's games of one night looked like, from the stats.cc overlay's saved
database, with our own database for map and operator names.

stats.cc saves every player's damage, downs and deaths with whole-second times on this PC's clock (the same clock as
the OBS recording's file name). Only the file it saves (`%APPDATA%\\stats.cc\\siege.db`) is read, always from a copy,
never how it hooks into the game.

The rules here are the ones of the hand-made report for 2026-12-21 (D:\\R6_Archive\\reports\\night_2026-12-21):

* a fight is the bullets two opponents trade with no gap over GAP seconds; whoever downs or kills the other between
  the first bullet (minus a second) and AFTER seconds past the last one won it;
* "hit first" is who landed the fight's first bullet;
* a death's context counts the players alive on each side just before it;
* a re-peek is a death to someone he had already traded bullets with earlier in that round, in a separate fight.

The comms that go with each death are in `analysis.night_comms`; `tools/night_report.py` puts it all together.
"""
from __future__ import annotations

import collections
import datetime as dt
import sqlite3
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

GAP = 3                 # seconds between bullets that still count as one fight
AFTER = 2               # seconds after a fight's last bullet in which a down or kill still decides it
BULLET = 1              # damage_types.id of a bullet
DAY_STARTS = 6          # a night runs from 06:00 to 06:00 local time
NOT_REAL = {"VERSUS AI", "FREE FOR ALL"}
LEAD = 5                # seconds before a moment that a recording pointer starts


def ro(path: Path | str) -> sqlite3.Connection:
    """A read-only connection; the URI form keeps sqlite from creating or writing anything."""
    return sqlite3.connect("file:" + urllib.request.pathname2url(str(Path(path).resolve())) + "?mode=ro", uri=True)


def copy_db(src: Path | str, dest: Path | str) -> Path:
    """A consistent copy of a live sqlite file (stats.cc may be writing to it), made with sqlite's backup."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with ro(src) as a, sqlite3.connect(dest) as b:
        a.backup(b)
    return dest


def night_window(day: dt.date) -> tuple[float, float]:
    """Epoch seconds from DAY_STARTS on `day` to DAY_STARTS the next morning, local time."""
    a = dt.datetime.combine(day, dt.time(DAY_STARTS))
    return a.timestamp(), (a + dt.timedelta(days=1)).timestamp()


# ----------------------------------------------------------------------------------------------------- the data

@dataclass
class P:
    """One player in one round."""
    rpid: int
    name: str
    team: int           # round_team_id: the same number for everyone on one side of this round
    side: str           # attacker / defender
    op: str = "?"


@dataclass
class Rnd:
    rid: int
    n: int              # 1-based
    start: int
    end: int
    players: dict[int, P]
    me: Optional[int]
    won: bool
    damage: list[tuple] = field(default_factory=list)   # (t, instigator, victim, amount, type id, hit zone), in order
    downs: list[tuple] = field(default_factory=list)    # (t, instigator, victim)
    deaths: list[tuple] = field(default_factory=list)   # (t, instigator, victim), in order

    @property
    def myteam(self) -> Optional[int]:
        return self.players[self.me].team if self.me in self.players else None

    def enemy(self, rpid) -> bool:
        return rpid in self.players and self.players[rpid].team != self.myteam

    def alive_before(self, t: float, upto: Optional[int] = None) -> tuple[int, int]:
        """(ours, theirs) alive before time t, or before the death at index `upto` of `deaths`."""
        alive = collections.Counter(p.team for p in self.players.values())
        for i, (c, _ins, vic) in enumerate(self.deaths):
            if (upto is not None and i >= upto) or (upto is None and c >= t):
                break
            if vic in self.players:
                alive[self.players[vic].team] -= 1
        mine = alive[self.myteam]
        return mine, sum(v for k, v in alive.items() if k != self.myteam)


@dataclass
class Game:
    sid: int                    # stats.cc matches.id
    start: int
    end: int
    mode: str                   # stats.cc's mode name (BOMB, HOSTAGE...)
    map_id: int                 # stats.cc's map name id, for when ours has no name
    rounds: list[Rnd]
    us: int
    them: int
    board: list[dict]           # per player: name, ours, kills, deaths, assists, damage
    me_name: str = ""
    squad: list[str] = field(default_factory=list)
    ours: Optional[int] = None  # our matches.match_id
    map_name: str = ""
    kind: str = ""              # Ranked / Unranked / Scrim / Other, from our match type
    display: dict[str, str] = field(default_factory=dict)  # account name -> the name our database gives them

    @property
    def won(self) -> bool:
        return self.us > self.them


def _games(conn: sqlite3.Connection, a: float, b: float) -> list[Game]:
    """Every round-based, real (not AI, not free-for-all) game of the local user that started in [a, b)."""
    modes = dict(conn.execute("SELECT id, name FROM modes"))
    sides = dict(conn.execute("SELECT id, name FROM sides"))
    out = []
    for sid, mode, map_id, local, t0, t1, round_based in conn.execute(
            "SELECT m.id, m.mode_id, mp.name_id, m.local_profile_id, m.started_at, m.ended_at, m.is_round_based "
            "FROM matches m JOIN maps mp ON mp.id = m.map_id WHERE m.started_at >= ? AND m.started_at < ? "
            "ORDER BY m.started_at", (int(a), int(b))):
        if not round_based or modes.get(mode) in NOT_REAL:
            continue
        players = {pid: (u, team, prof, sq) for pid, u, team, prof, sq in conn.execute(
            "SELECT id, username, team_id, profile_id, is_squad_member FROM players WHERE match_id=?", (sid,))}
        me_pid = next((pid for pid, v in players.items() if v[2] == local), None)
        if me_pid is None:
            continue
        me_name, my_team = players[me_pid][0], players[me_pid][1]
        scores = dict(conn.execute("SELECT id, score FROM teams WHERE match_id=?", (sid,)))
        rounds = []
        for rid, idx, rs, re_ in conn.execute(
                'SELECT id, "index", started_at, ended_at FROM rounds WHERE match_id=? ORDER BY "index"', (sid,)):
            rp = {}
            me = None
            for rpid, pid, rteam, side_id in conn.execute(
                    "SELECT rp.id, rp.player_id, rp.round_team_id, rt.side_id FROM round_players rp "
                    "JOIN round_teams rt ON rt.id = rp.round_team_id WHERE rp.round_id=?", (rid,)):
                u = players.get(pid, ("?",))[0]
                rp[rpid] = P(rpid, u, rteam, sides.get(side_id, "?"))
                if pid == me_pid:
                    me = rpid
            won = me is not None and conn.execute(
                "SELECT 1 FROM round_winners WHERE round_id=? AND round_team_id=?", (rid, rp[me].team)).fetchone() is not None
            r = Rnd(rid, idx + 1, rs, re_, rp, me, won)
            r.damage = conn.execute(
                "SELECT created_at, instigator_round_player_id, round_player_id, damage_amount, damage_type_id, hit_zone "
                "FROM damage_events WHERE round_id=? ORDER BY created_at, id", (rid,)).fetchall()
            r.downs = conn.execute("SELECT created_at, instigator_round_player_id, round_player_id FROM down_events "
                                   "WHERE round_id=? ORDER BY created_at, id", (rid,)).fetchall()
            r.deaths = conn.execute("SELECT created_at, instigator_round_player_id, round_player_id FROM death_events "
                                    "WHERE round_id=? ORDER BY created_at, id", (rid,)).fetchall()
            rounds.append(r)
        damage = collections.Counter()
        for r in rounds:
            for _t, ins, vic, amt, _typ, _z in r.damage:
                if ins in r.players and vic in r.players and r.players[ins].team != r.players[vic].team:
                    damage[r.players[ins].name] += amt
        board = []
        for pid, (u, team, _prof, sq) in players.items():
            k, d, ast = conn.execute("SELECT kills, deaths, assists FROM players WHERE id=?", (pid,)).fetchone()
            board.append(dict(name=u, ours=team == my_team, me=pid == me_pid, squad=bool(sq), kills=k, deaths=d,
                              assists=ast, damage=damage[u]))
        out.append(Game(sid, t0, t1, modes.get(mode, "?"), map_id, rounds, scores.get(my_team, 0),
                        sum(v for k, v in scores.items() if k != my_team), board, me_name,
                        [x["name"] for x in board if x["ours"] and x["squad"] and not x["me"]]))
    return out


def load_night(conn: sqlite3.Connection, day: dt.date) -> list[Game]:
    return _games(conn, *night_window(day))


def load_before(conn: sqlite3.Connection, day: dt.date) -> list[Game]:
    """Every earlier real game: the comparison for the night."""
    return _games(conn, 0, night_window(day)[0])


def pair_with_ours(games: Iterable[Game], conn: sqlite3.Connection) -> None:
    """Find each game in our database (by roster, see match_identity) and take its map name, game type and every
    player's operator from it. A game we don't hold keeps '?' operators and stats.cc's map number."""
    from analysis.match_identity import Index
    from analysis.match_type import game_kind
    idx = Index(conn)
    names: dict[int, set[str]] = collections.defaultdict(set)
    for pid, n in conn.execute("SELECT player_id, name FROM players"):
        if n:
            names[pid].add(str(n).lower())
    display: dict[str, str] = {}
    for pid, n, a in conn.execute("SELECT p.player_id, p.name, a.alias FROM player_aliases a "
                                  "JOIN players p USING(player_id)"):
        if a:
            names[pid].add(str(a).lower())
            if n and str(n).lower() != str(a).lower():
                display[str(a).lower()] = str(n)        # our roster's names ("Elijah") for their accounts
    for g in games:
        g.display = {p.name: display[p.name.lower()] for r in g.rounds for p in r.players.values()
                     if p.name.lower() in display}
        g.squad = [g.display.get(n, n) for n in g.squad]
        users = {p.name for r in g.rounds for p in r.players.values()}
        mid = idx.find(dt.datetime.fromtimestamp(g.start), users, n_rounds=len(g.rounds))
        if mid is None:
            g.map_name = f"map {g.map_id}"
            continue
        g.ours = mid
        m = conn.execute("SELECT map, match_type FROM matches WHERE match_id=?", (mid,)).fetchone()
        g.map_name = (m[0] if m and m[0] else f"map {g.map_id}")
        g.kind = game_kind(m[1], len(users) or None) or "" if m else ""
        ops: dict[tuple[int, str], str] = {}
        for rn, pid, op in conn.execute(
                "SELECT r.round_number, s.player_id, o.name FROM player_round_stats s JOIN rounds r USING(round_id) "
                "JOIN operators o USING(operator_id) WHERE r.match_id=?", (mid,)):
            for n in names.get(pid, ()):
                ops[(rn, n)] = op
        for r in g.rounds:
            for p in r.players.values():
                p.op = ops.get((r.n, p.name.lower()), "?")


# --------------------------------------------------------------------------------------------------- the fights

@dataclass
class Fight:
    game: Game
    rnd: Rnd
    a: int                      # who hit first
    b: int
    hits: list[tuple]           # (t, instigator, victim, amount, zone)
    winner: Optional[int]

    @property
    def t0(self) -> int:
        return self.hits[0][0]

    @property
    def t1(self) -> int:
        return self.hits[-1][0]


def fights(g: Game, r: Rnd) -> list[Fight]:
    """Every bullet exchange between two opponents in the round."""
    fall: dict[int, tuple] = {}
    for c, ins, vic in sorted(list(r.downs) + list(r.deaths)):
        fall.setdefault(vic, (c, ins))              # first time each player went down or died, and by whom
    ex: dict[frozenset, list] = collections.defaultdict(list)
    for c, ins, vic, amt, typ, zone in r.damage:
        if typ != BULLET or ins not in r.players or vic not in r.players:
            continue
        if r.players[ins].team == r.players[vic].team:
            continue
        ex[frozenset((ins, vic))].append((c, ins, vic, amt, zone))
    out = []
    for pair, evs in ex.items():
        chunks, cur = [], [evs[0]]
        for e in evs[1:]:
            if e[0] - cur[-1][0] <= GAP:
                cur.append(e)
            else:
                chunks.append(cur)
                cur = [e]
        chunks.append(cur)
        for ch in chunks:
            first = ch[0][1]
            other = next(iter(pair - {first}))
            res = None
            for who, opp in ((first, other), (other, first)):
                f = fall.get(opp)
                if f and ch[0][0] - 1 <= f[0] <= ch[-1][0] + AFTER and f[1] == who and res is None:
                    res = who
            out.append(Fight(g, r, first, other, ch, res))
    out.sort(key=lambda f: f.t0)
    return out


@dataclass
class Death:
    game: Game
    rnd: Rnd
    t: int                      # epoch seconds
    killer: Optional[int]
    ours: int                   # alive just before
    theirs: int
    first_of_round: bool
    hit_killer: bool
    after_own_kill: bool        # within 25 s of one of his own kills
    traded: bool                # his killer killed by a teammate within 5 s
    earlier_fights: int         # separate earlier fights with his killer this round
    fatal: Optional[Fight] = None

    @property
    def into_round(self) -> int:
        return self.t - self.rnd.start

    @property
    def ahead(self) -> bool:
        return self.ours > self.theirs

    @property
    def ahead2(self) -> bool:
        return self.ours - self.theirs >= 2


@dataclass
class Summary:
    games: int = 0
    rounds: int = 0
    kills: int = 0
    deaths: int = 0
    survived: int = 0
    damage: int = 0
    bullets_hit: int = 0
    opening_kills: int = 0
    me: collections.Counter = field(default_factory=collections.Counter)        # first_n, first_won, ...
    others: collections.Counter = field(default_factory=collections.Counter)    # everyone else in the same lobbies
    death_list: list[Death] = field(default_factory=list)
    fight_list: list[Fight] = field(default_factory=list)                        # his fights only

    def rate(self, key: str) -> tuple[int, int]:
        return sum(getattr(d, key) for d in self.death_list), len(self.death_list)


def summarise(games: Iterable[Game]) -> Summary:
    s = Summary()
    for g in games:
        s.games += 1
        for r in g.rounds:
            me = r.me
            if me is None:
                continue
            fl = fights(g, r)
            for f in fl:
                for p, hit_first in ((f.a, True), (f.b, False)):
                    c = s.me if p == me else s.others
                    tag = "first" if hit_first else "second"
                    c[f"{tag}_n"] += 1
                    c[f"{tag}_won"] += f.winner == p
                    c[f"{tag}_lost"] += f.winner is not None and f.winner != p
                if me in (f.a, f.b):
                    s.fight_list.append(f)
            team = r.myteam
            my_kills = [c for c, ins, vic in list(r.downs) + list(r.deaths) if ins == me and r.enemy(vic)]
            for i, (c, ins, vic) in enumerate(r.deaths):
                if vic != me:
                    continue
                ours, theirs = r.alive_before(c, upto=i)
                with_killer = [f for f in fl if {f.a, f.b} == {me, ins}]
                fatal = next((f for f in with_killer if f.winner == ins), None)
                earlier = [f for f in with_killer if f is not fatal and f.t1 < (fatal.t0 if fatal else c)]
                s.death_list.append(Death(
                    g, r, c, ins, ours, theirs, first_of_round=i == 0,
                    hit_killer=any(e[1] == me and e[2] == ins for e in r.damage),
                    after_own_kill=any(0 <= c - k <= 25 for k in my_kills),
                    traded=any(d[2] == ins and d[1] in r.players and r.players[d[1]].team == team and 0 <= d[0] - c <= 5
                               for d in r.deaths),
                    earlier_fights=len(earlier), fatal=fatal))
            s.rounds += 1
            s.kills += sum(1 for _c, ins, vic in r.deaths if ins == me and r.enemy(vic))
            s.deaths += sum(1 for _c, _i, vic in r.deaths if vic == me)
            s.survived += not any(v == me for _c, _i, v in r.deaths)
            s.bullets_hit += sum(1 for e in r.damage if e[1] == me and e[4] == BULLET and r.enemy(e[2]))
            s.damage += sum(e[3] for e in r.damage if e[1] == me and r.enemy(e[2]))
            if r.deaths and r.deaths[0][1] == me:
                s.opening_kills += 1
    return s


def hit_first_and_lost(s: Summary) -> list[Fight]:
    return [f for f in s.fight_list if f.a == f.rnd.me and f.winner == f.b]


def deaths_while_ahead(s: Summary) -> list[Death]:
    return [d for d in s.death_list if d.ahead]


def repeeks(s: Summary) -> list[Death]:
    return [d for d in s.death_list if d.earlier_fights >= 1]


# --------------------------------------------------------------------------------------------------- recordings

def recording_at(epoch: float, segments) -> Optional[tuple[Path, float]]:
    """(recording, seconds into it) for an epoch, LEAD seconds early, from analysis.vod_index.recordings_in."""
    for a, b, path in segments:
        if a <= epoch - LEAD <= b or a <= epoch <= b:
            return Path(path), max(0.0, epoch - LEAD - a)
    return None


def hms(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"
