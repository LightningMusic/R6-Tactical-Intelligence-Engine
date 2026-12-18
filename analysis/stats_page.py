"""
analysis/stats_page.py

The numbers behind the Stats tab. Everything is boiled down once to one record per round and roster player
(`load_rounds`); a filter then only picks records (`select`) and adds them up (`summarize`), so every number on the page
always describes the same rounds.

What a filter picks: the rounds that fit it, and in them the roster players that fit it. An operator filter means "the
rounds where one of these players was on that operator", and then only that player counts. Random teammates in solo
games are in the round's result, never in the player numbers.

A round is told from the side of the players in it. In a custom game with the roster split over both teams it is therefore
there twice, once won and once lost, and everybody keeps their own result. A match stored twice is counted once.

Unknown is never counted as zero: a round whose kills can't be followed (analysis/round_sides.py) has no clutch or
rating, and each number says how many rounds or kills it stands on.
"""
from __future__ import annotations

import collections
import dataclasses
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Iterable, Optional

from analysis.match_type import game_kind
from analysis.rating import rate_rounds, score
from analysis.round_sides import ReadableRound, match_sides, norm, readable_rounds
from analysis.trades import stored_trades, timed

NO_SITE = "Site not recorded"
OTHER_SIDE = {"attack": "defense", "defense": "attack"}
ENOUGH_KILLS = 8            # two different games never share this many kills, by the same people, in the same rounds
FEW_ROUNDS = 20             # below this a rate is mostly luck, and the page greys it


@dataclass
class PlayerRound:
    player_id: int
    name: str
    operator: str
    kills: int
    deaths: int
    feed_kills: int = 0                     # kills the feed lists, which is where headshots are known
    headshots: int = 0
    first_kill: bool = False
    first_death: bool = False
    trades: int = 0                         # kills that avenged a teammate
    timed_death: bool = False               # died, in a round where a trade could be seen
    avenged: bool = False
    clutch: Optional[bool] = None           # left alone against at least one: won or lost the round
    points: Optional[float] = None          # rating points; None when the round can't be rated


@dataclass
class RoundFacts:
    match_id: int
    day: Optional[date]
    map: str
    site: str
    side: str
    won: Optional[bool]
    kind: Optional[str]                     # match_type.game_kind
    first_kill_ours: Optional[bool]
    players: list[PlayerRound] = field(default_factory=list)
    round_number: int = 0
    bans: Optional[list] = None             # [{operator, side, ours}] as the round has them; None: not read


@dataclass(frozen=True)
class Filters:
    player_id: Optional[int] = None
    kind: Optional[str] = None              # "Scrim", "Solo" (everything else that is known), or one game_kind
    map: Optional[str] = None
    site: Optional[tuple[str, str]] = None  # (map, site)
    side: Optional[str] = None
    operator: Optional[str] = None
    since: Optional[date] = None
    until: Optional[date] = None


# -- one record per round --------------------------------------------------------------------------------

def _opening(kills: list[dict], sides: dict[str, bool]) -> Optional[dict]:
    """The round's first kill between the two teams; None when the order or a side isn't known."""
    if not timed(kills):
        return None
    for k in sorted(kills, key=lambda k: k["t"]):
        a, b = sides.get(norm(k.get("killer"))), sides.get(norm(k.get("victim")))
        if a is None or b is None:
            return None
        if a != b:
            return {"killer": norm(k["killer"]), "victim": norm(k["victim"]), "ours": a}
    return None


def _alone(rd: ReadableRound, team: bool) -> Optional[set[str]]:
    """Who of this team (True: ours) was already dead when only one of them was left against at least one enemy;
    None if that never happened."""
    up = {True: rd.ours, False: rd.theirs}
    dead: set[str] = set()
    for k in rd.kills:
        up[k.victim_ours] -= 1
        if k.victim_ours == team:
            dead.add(k.victim)
        if up[team] == 1 and up[not team] >= 1:
            return dead
    return None


def _correct_sides(match: Any, sides: dict[str, bool], positions: Optional[dict], aliases: Optional[dict]) -> int:
    """Turns round the rounds saved as attack when we defended, or the other way, and says how many. The replay's own
    side is wrong in about 1 round in 100 (2026-12-17): where the teams swap, and in cut-off recordings. An operator can
    only be played on one side, so the ten of them know better. Changes the loaded match, never the database."""
    turned = 0
    for r in match.rounds or []:
        votes: collections.Counter = collections.Counter()
        for s in r.player_stats or []:
            shown, side = norm(s.player.name), s.operator.side
            team = next((sides[n] for n in (shown, *map(norm, (aliases or {}).get(shown) or ())) if n in sides), None)
            if team is not None and side in OTHER_SIDE:
                votes[side if team else OTHER_SIDE[side]] += 1
        other = OTHER_SIDE.get(r.side)
        if other and votes[other] >= 3 and votes[other] > 2 * votes[r.side]:
            r.side = other
            turned += 1
            pos = (positions or {}).get(r.round_number) or {}
            if pos.get("def_team") in (0, 1):
                pos["def_team"] = 1 - pos["def_team"]           # it was read from the same wrong side
    return turned


def _bans_for(listed: Optional[list], team: bool) -> Optional[list]:
    """A round's ban list told from one team (True: the recording player's team)."""
    if listed is None:
        return None
    return [{"operator": b.get("operator"), "side": b.get("side"),
             "ours": None if b.get("by_us") is None else b["by_us"] == team} for b in listed]


def match_rounds(match: Any, roster: set[int], events: Optional[dict], positions: Optional[dict],
                 aliases: Optional[dict], bans: Optional[dict] = None) -> list[RoundFacts]:
    sides = match_sides(match, events, None, positions)
    _correct_sides(match, sides, positions, aliases)
    readable = {rd.round.round_number: rd for rd in readable_rounds(match, events, None, positions)}
    points = {(n, pid): sum(parts.values())
              for n, pid, parts in rate_rounds(match, events, None, positions, aliases)}
    kind = game_kind(getattr(match, "match_type", None))
    played = getattr(match, "datetime_played", None)
    out = []
    for r in match.rounds or []:
        kills = ((events or {}).get(r.round_number) or {}).get("kills") or []
        opening = _opening(kills, sides)
        rd = readable.get(r.round_number)
        trades = stored_trades(kills)
        result = {"win": True, "loss": False}.get(r.outcome)
        played_on = {n: s.operator.side for s in r.player_stats or []
                     for n in (norm(s.player.name), *map(norm, (aliases or {}).get(norm(s.player.name)) or ()))}
        told: dict[bool, RoundFacts] = {}                       # by team: the stored round, and the other side of it
        for s in r.player_stats or []:
            if s.player_id not in roster:
                continue
            shown = norm(s.player.name)
            names = {shown} | {norm(a) for a in (aliases or {}).get(shown) or ()}
            team = next((sides[n] for n in names if n in sides), True)
            won = result if team or result is None else not result
            if team not in told:
                told[team] = RoundFacts(
                    match.match_id, played.date() if played else None, match.map or "Unknown",
                    (r.site or "").strip() or NO_SITE, r.side if team else OTHER_SIDE.get(r.side, r.side), won, kind,
                    opening["ours"] == team if opening else None, round_number=r.round_number,
                    bans=_bans_for((bans or {}).get(r.round_number), team))
            alone = _alone(rd, team) if rd else None
            mine = [k for k in kills if norm(k.get("killer")) in names and norm(k.get("victim")) not in names
                    and played_on.get(norm(k.get("victim"))) != s.operator.side]        # a team kill is not a kill
            died = any(norm(k.get("victim")) in names for k in kills)
            told[team].players.append(PlayerRound(
                s.player_id, s.player.name, s.operator.name, s.kills, s.deaths,
                feed_kills=len(mine), headshots=sum(bool(k.get("headshot")) for k in mine),
                first_kill=bool(opening and opening["killer"] in names),
                first_death=bool(opening and opening["victim"] in names),
                trades=sum(norm(kills[i].get("killer")) in names for i in trades.revenge),
                timed_death=died and timed(kills),
                avenged=any(norm(kills[i].get("victim")) in names for i in trades.avenged),
                clutch=won if alone is not None and not names & alone else None,
                points=points.get((r.round_number, s.player_id))))
        out += told.values()
    return out


def _tidy_sites(rounds: list[RoundFacts]) -> None:
    """The game lists a site's two rooms in either order. Show each site under the order seen most."""
    seen: dict[tuple, collections.Counter] = collections.defaultdict(collections.Counter)
    key = lambda r: (r.map, frozenset(p.strip().lower() for p in r.site.split(",")))
    for r in rounds:
        seen[key(r)][r.site] += 1
    best = {k: c.most_common(1)[0][0] for k, c in seen.items()}
    for r in rounds:
        r.site = best[key(r)]


def _once(matches: list, events: dict) -> list:
    """The matches without copies: the same kills in the same rounds is the same game, imported twice (an old import
    has no kill times, so those are not compared). The copy that knows its game type is kept, else the newer one."""
    best: dict[Any, Any] = {}
    for m in matches:
        kills = frozenset((n, norm(k.get("killer")), norm(k.get("victim")))
                          for n, e in (events.get(m.match_id) or {}).items() for k in e.get("kills") or [])
        key = kills if len(kills) >= ENOUGH_KILLS else m.match_id
        other = best.get(key)
        rank = lambda x: (x.match_type is not None, x.match_id)
        if other is None or rank(m) > rank(other):
            best[key] = m
    keep = {m.match_id for m in best.values()}
    return [m for m in matches if m.match_id in keep]


def load_rounds(repo) -> list[RoundFacts]:
    """Every stored round one of the roster played, oldest first. Takes a few seconds for a season, so call it off the window's thread."""
    from analysis.dashboard_stats import load_events_by_match, load_sides_by_match, team_name_aliases
    from analysis.match_builder import load_bans
    matches = repo.get_all_matches_full()
    ids = [m.match_id for m in matches]
    events, positions, aliases = load_events_by_match(repo, ids), load_sides_by_match(repo, ids), team_name_aliases(repo)
    bans = load_bans(repo.db)
    roster = {p.player_id for p in repo.get_team_players()}
    out = [r for m in _once(matches, events)
           for r in match_rounds(m, roster, events.get(m.match_id), positions.get(m.match_id), aliases,
                                 bans.get(m.match_id))]
    _tidy_sites(out)
    return out


# -- filtering and adding up -----------------------------------------------------------------------------

def select(rounds: Iterable[RoundFacts], f: Filters) -> list[RoundFacts]:
    """The rounds that fit, each holding only the players that fit. A round with none of those is left out."""
    out = []
    for r in rounds:
        if ((f.map and r.map != f.map) or (f.site and (r.map, r.site) != f.site) or (f.side and r.side != f.side)
                or (f.since and (not r.day or r.day < f.since)) or (f.until and (not r.day or r.day > f.until))):
            continue
        if f.kind == "Solo":
            if r.kind in (None, "Scrim"):
                continue
        elif f.kind and r.kind != f.kind:
            continue
        players = [p for p in r.players if (f.player_id is None or p.player_id == f.player_id)
                   and (f.operator is None or p.operator == f.operator)]
        if players:
            out.append(dataclasses.replace(r, players=players))
    return out


@dataclass
class Totals:
    """Added-up numbers for a set of rounds, or for one player in them."""
    rounds: int = 0
    decided: int = 0
    won: int = 0
    kills: int = 0
    deaths: int = 0
    feed_kills: int = 0
    headshots: int = 0
    first_kills: int = 0
    first_deaths: int = 0
    trades: int = 0
    timed_deaths: int = 0
    avenged: int = 0
    clutches: int = 0
    clutches_won: int = 0
    rated: int = 0
    points: float = 0.0

    def add_round(self, won: Optional[bool]) -> None:
        self.rounds += 1
        self.decided += won is not None
        self.won += won is True

    def add_player(self, p: PlayerRound) -> None:
        self.kills += p.kills
        self.deaths += p.deaths
        self.feed_kills += p.feed_kills
        self.headshots += p.headshots
        self.first_kills += p.first_kill
        self.first_deaths += p.first_death
        self.trades += p.trades
        self.timed_deaths += p.timed_death
        self.avenged += p.avenged
        self.clutches += p.clutch is not None
        self.clutches_won += p.clutch is True
        if p.points is not None:
            self.rated += 1
            self.points += p.points

    @property
    def win_rate(self) -> Optional[float]:
        return self.won / self.decided if self.decided else None

    @property
    def kd(self) -> Optional[float]:
        return self.kills / self.deaths if self.deaths else None

    @property
    def headshot_rate(self) -> Optional[float]:
        return self.headshots / self.feed_kills if self.feed_kills else None

    @property
    def entry_rate(self) -> Optional[float]:
        """Of the opening fights these players were in, the share they won."""
        fights = self.first_kills + self.first_deaths
        return self.first_kills / fights if fights else None

    @property
    def avenged_rate(self) -> Optional[float]:
        return self.avenged / self.timed_deaths if self.timed_deaths else None

    @property
    def clutch_rate(self) -> Optional[float]:
        return self.clutches_won / self.clutches if self.clutches else None

    @property
    def rating(self) -> Optional[float]:
        return score(self.points, self.rated)


@dataclass
class SiteRow:
    map: str
    site: str
    both: Totals = field(default_factory=Totals)
    attack: Totals = field(default_factory=Totals)
    defense: Totals = field(default_factory=Totals)


@dataclass
class BanRow:
    operator: str
    side: str                               # the banned operator's side
    games: int = 0                          # games this team banned it in
    won: int = 0                            # of those, rounds we won after it was banned
    decided: int = 0

    @property
    def win_rate(self) -> Optional[float]:
        return self.won / self.decided if self.decided else None


@dataclass
class Bans:
    games: int = 0                          # games in the chosen rounds
    read: int = 0                           # of those, games whose bans were read from the replay
    with_bans: int = 0                      # of those, games that had any
    theirs: list[BanRow] = field(default_factory=list)      # most games first
    ours: list[BanRow] = field(default_factory=list)


def tally_bans(chosen: list[RoundFacts]) -> Bans:
    """Who banned what, each ban counted once a game (a ranked ban is repeated in every round of its half). A round
    counts toward a ban's win rate from the first round it is in. Bans of an unknown team are left out."""
    games, read, with_bans = set(), set(), set()
    rows: dict[tuple[bool, str, str], BanRow] = {}
    counted: set = set()
    for r in chosen:
        games.add(r.match_id)
        if r.bans is None:
            continue
        read.add(r.match_id)
        for b in r.bans:
            if b.get("ours") is None or not b.get("operator"):
                continue
            with_bans.add(r.match_id)
            key = (bool(b["ours"]), b["operator"], b.get("side") or "")
            row = rows.setdefault(key, BanRow(b["operator"], b.get("side") or ""))
            if (key, r.match_id) not in counted:
                counted.add((key, r.match_id))
                row.games += 1
            if (key, r.match_id, r.round_number) not in counted:
                counted.add((key, r.match_id, r.round_number))
                row.decided += r.won is not None
                row.won += r.won is True
    order = lambda xs: sorted(xs, key=lambda x: (-x.games, x.operator))
    return Bans(len(games), len(read), len(with_bans),
                order(v for (ours, *_), v in rows.items() if not ours), order(v for (ours, *_), v in rows.items() if ours))


@dataclass
class Summary:
    matches: int
    total: Totals
    players: list[tuple[str, Totals]]       # most rounds first
    sites: list[SiteRow]                    # most rounds first
    bans: Bans = field(default_factory=Bans)


def summarize(chosen: list[RoundFacts]) -> Summary:
    total = Totals()
    players: dict[int, tuple[str, Totals]] = {}
    sites: dict[tuple[str, str], SiteRow] = {}
    for r in chosen:
        total.add_round(r.won)
        row = sites.setdefault((r.map, r.site), SiteRow(r.map, r.site))
        for t in (row.both, *([getattr(row, r.side)] if r.side in ("attack", "defense") else [])):
            t.add_round(r.won)
            for p in r.players:
                t.add_player(p)
        for p in r.players:
            total.add_player(p)
            t = players.setdefault(p.player_id, (p.name, Totals()))[1]
            t.add_round(r.won)
            t.add_player(p)
    return Summary(len({r.match_id for r in chosen}), total,
                   sorted(players.values(), key=lambda x: (-x[1].rounds, x[0])),
                   sorted(sites.values(), key=lambda x: (-x.both.rounds, x.map, x.site)), tally_bans(chosen))
