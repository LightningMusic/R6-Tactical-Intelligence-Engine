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

from analysis.match_type import game_kind, players_in
from analysis.rating import rate_rounds, score
from analysis.replay_fights import KEYS as FIGHT_KEYS, round_fights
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
    fire: Optional[tuple] = None            # (shots, hits, damage, damage shots) from the fire record; None: not read
    guns: tuple = ()                        # ((gun, shots, hits, damage, damage shots), ...), each gun fired
    comms: Optional[tuple] = None           # (lines, words, seconds talking, enemy callouts); None: no comms for the round
    moments: tuple = ()                     # ((kind, seconds into the round, what happened), ...)
    fired_as: Optional[str] = None          # the name the round's fire record files this player under
    team_kills: int = 0                     # teammates the feed shows this player killing
    friendly_damage: int = 0                # damage to their own side, from the fire record (integration/damage.py)
    fights: Optional[Any] = None            # replay_fights.PlayerFights; None: the round's fire record has no hit log
    fought_as: Optional[str] = None         # the name the round's fights file this player under
    carried: Optional[bool] = None          # carried the defuser first this round (integration/defuser_carrier.py);
                                            # None: not an attack round, or the replay can't say who
    utility: Optional[tuple] = None         # ((gadget, seconds into the round), ...) secondaries thrown or set down
                                            # (integration/secondary_items.py); None: not read for their operator
    utility_effect: Optional[tuple] = None  # (damage, kills, walls/floors/barricades opened) by those secondaries
                                            # (fire record version 13); None when utility is None
    abilities: Optional[tuple] = None       # ((ability, seconds into the round, surfaces opened), ...) their operator's
                                            # ability items set down, thrown or launched (fire record version 14,
                                            # integration/ability_ids.py); None: not read for their operator
    ability_effect: Optional[tuple] = None  # (damage, kills) by their ability (fire record version 17's crediting);
                                            # None when abilities is None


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
    gun_rows: tuple = ()                    # ((player, gun, damage shots, hits, damage), ...) for all ten players
    opening_called: Optional[bool] = None   # the enemy's opening pick was called out before it; None: not checked
    team_moments: tuple = ()                # moments that belong to the team, not one player
    started: Optional[float] = None         # epoch the round's recording began (exact, from the replay); None: unknown
    fight_rows: tuple = ()                  # ((player, fight counts in replay_fights.KEYS order), ...) for all ten


# What the moments list offers, in its order. A player's moments and the team's ("an opening pick nobody called").
MOMENT_KINDS = ["Kills", "Deaths", "Opening kills", "Opening deaths", "Trades", "Clutches", "Enemy callouts",
                "Opening picks not called", "Team kills", "Hit first and lost", "Re-peeks",
                "Died to the last enemy, team ahead", "Defuser drops", "Secondary gadgets", "Abilities"]
PREP_SECONDS = 45.0                         # the preparation phase, on the replay's movement clock (positions.PREP_SEC)
THROWN = {"Frag Grenade", "Impact Grenade", "Nitro Cell", "Stun Grenade", "Smoke Grenade", "Impact EMP Grenade"}


@dataclass(frozen=True)
class Filters:
    player_id: Optional[int] = None
    kind: Optional[str] = None              # "Scrim", "Solo" (everything else that is known), or one game_kind;
                                            # "Practice" rounds show only when it is chosen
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
            return {"killer": norm(k["killer"]), "victim": norm(k["victim"]), "ours": a, "t": k["t"]}
    return None


def _alone(rd: ReadableRound, team: bool) -> Optional[tuple[set[str], float]]:
    """Who of this team (True: ours) was already dead when only one of them was left against at least one enemy, and
    when that happened; None if it never did."""
    up = {True: rd.ours, False: rd.theirs}
    dead: set[str] = set()
    for k in rd.kills:
        up[k.victim_ours] -= 1
        if k.victim_ours == team:
            dead.add(k.victim)
        if up[team] == 1 and up[not team] >= 1:
            return dead, k.t
    return None


def _fire(record: Optional[dict], names: set[str]) -> tuple[Optional[tuple], tuple, Optional[str], int]:
    """One player's (shots, hits, damage, damage shots), guns, the name they are filed under and the damage they did to
    their own side, from a round's fire record (integration/fire_enrich.py). Hits and damage are only known for the
    shots the damage was matched against ("damage_shots"), so every rate uses that count. A round with a record that
    doesn't name the player was not measured for them, not a round without shots."""
    players = {norm(k): v for k, v in ((record or {}).get("players") or {}).items()}
    filed = next((n for n in sorted(names) if n in players), None)
    if filed is None:
        return None, (), None, 0
    p = players[filed]
    guns = tuple((w.get("name") or "Unknown gun", int(w.get("shots") or 0), int(w.get("hits") or 0),
                  int(w.get("damage") or 0), int(w.get("damage_shots") or 0))
                 for w in p.get("weapons") or [] if w.get("shots"))
    return (int(p.get("shots") or 0), int(p.get("hits") or 0), int(p.get("damage") or 0),
            int(p.get("damage_shots") or 0)), guns, filed, int(p.get("friendly_damage") or 0)


def _carried(record: Optional[dict], names: set[str], side: Optional[str], read: bool) -> tuple[Optional[bool], list]:
    """(carried the defuser first, [(t, name) for each drop of theirs]) from a round's fire record (version 9). carried
    is None unless it is an attack round whose record names the first carrier."""
    dz = (record or {}).get("defuser") or {}
    drops = [(float(t), w) for t, w in dz.get("drops") or [] if w and norm(w) in names and t is not None]
    if not read or side != "attack" or not dz.get("first"):
        return None, drops
    return norm(dz["first"]) in names, drops


def _utility(record: Optional[dict], names: set[str], operator: Optional[str]) -> Optional[tuple]:
    """((gadget, t), ...) the secondaries this player threw or set down, from a round's fire record (version 11). None
    when the round can't show their uses: the record has no item list, or the id of the gadget they took isn't known
    yet (integration/item_ids.py) -- a round that wasn't read, not a round they used nothing. Readable: every secondary
    their operator can take has a known id, or the replay's own loadout (the record's "secondaries") names the one they
    took and its id is known."""
    items = (record or {}).get("items")
    if items is None:
        return None
    took = next((v for k, v in ((record or {}).get("secondaries") or {}).items() if norm(k) in names), None)
    if not _readable(operator, took):
        return None
    return tuple((g.get("gadget"), float(g["t"])) for g in items
                 if g.get("who") and norm(g["who"]) in names and g.get("t") is not None)


CONFIRMED_IN_15 = {"lesion", "kali", "fenrir"}    # ability ids confirmed with fire record version 15 (_norm'd operators)
CONFIRMED_IN_17 = {"flores", "zero"}              # ...and with version 17 (Flores's drone, Zero's Argus camera)


def _abilities(record: Optional[dict], names: set[str], operator: Optional[str]) -> Optional[tuple]:
    """((ability, t, surfaces opened), ...) this player's own ability items, from a round's fire record (version 14's
    "abilities"). None when the round can't show them: the record predates version 14, or their operator has no
    confirmed ability id (integration/ability_ids.py) -- not read, which is not the same as used none. An operator whose
    ability leaves no item (secondary_items.COUNTER_ABILITIES) is read from the record's "ability_charges" (version 15)
    instead: one use per charge their counter lost, with no surfaces opened. An object its owner picked up again
    (version 19's "picked_up": Thorn taking a shell back to throw it elsewhere) is not a use; the re-throw is."""
    got = (record or {}).get("abilities")
    if got is None:
        return None
    from integration.gadgets import _norm
    from integration.secondary_items import COUNTER_ABILITIES, METER_ABILITIES, ability_ids, merge_twins
    metered = {_norm(op): a for op, a in METER_ABILITIES.items()}
    if _norm(operator) in metered:                    # switched on, read from the meter (version 16's "ability_meters")
        meters = (record or {}).get("ability_meters")
        if meters is None:
            return None
        mine = [spans for user, spans in meters.items() if norm(user) in names]
        if not mine:
            return None                               # their ability item wasn't found: not read
        return tuple((metered[_norm(operator)], float(on), 0) for spans in mine for on, _off in spans)
    counted = {_norm(op): a for op, a in COUNTER_ABILITIES.items()}
    if _norm(operator) in counted:
        charges = (record or {}).get("ability_charges")
        if charges is None:
            return None
        return tuple((counted[_norm(operator)], float(t), 0) for user, ts in charges.items() if norm(user) in names
                     for t in ts)
    confirmed = ability_ids()
    if _norm(operator) not in {_norm(op) for _a, op in confirmed.values()}:
        return None
    version = int((record or {}).get("enrich_version") or 0)
    if _norm(operator) in CONFIRMED_IN_15 and version < 15 or _norm(operator) in CONFIRMED_IN_17 and version < 17:
        return None                                   # their ids weren't read into records before that version
    ids = {f"{rid:#x}" for rid in confirmed}
    return tuple((g.get("gadget"), float(g["t"]), int(g.get("opened") or 0))
                 for g in merge_twins([g for g in got if g.get("t") is not None])
                 if g.get("who") and norm(g["who"]) in names
                 and not g.get("picked_up")                           # taken back by its owner (version 19): not a use
                 and (g.get("type_id") is None or g["type_id"] in ids))   # an id withdrawn since it was stored


def _utility_effect(record: Optional[dict], names: set[str], used: Optional[tuple]) -> Optional[tuple]:
    """(damage, kills, surfaces opened) by this player's secondary gadgets in a round whose uses can be read (`used`
    from _utility): their record's by_gadget and gadget_kills for secondary kinds (integration/damage.py), and the
    walls, floors and barricades their items broke (the items' "opened", integration/secondary_items.py)."""
    if used is None:
        return None
    from integration.item_ids import ITEM_IDS
    kinds = {g for g, _op in ITEM_IDS.values()}
    players = {norm(k): v for k, v in ((record or {}).get("players") or {}).items()}
    p = next((players[n] for n in sorted(names) if n in players), {}) or {}
    damage = sum(int(v or 0) for g, v in (p.get("by_gadget") or {}).items() if g in kinds)
    kills = sum(int(v or 0) for g, v in (p.get("gadget_kills") or {}).items() if g in kinds)
    opened = sum(int(g.get("opened") or 0) for g in (record or {}).get("items") or []
                 if g.get("who") and norm(g["who"]) in names)
    return damage, kills, opened


def _ability_effect(record: Optional[dict], names: set[str], abil: Optional[tuple]) -> Optional[tuple]:
    """(damage, kills) by this player's ability in a round whose ability can be read (`abil` from _abilities): their
    record's by_gadget and gadget_kills for every gadget that is not a secondary ("Claymore or Frag Grenade" counts as
    secondary). Ability damage is credited to the ability's own object from fire record version 17 on
    (gadget_damage.ABILITY_REACH); older records hold only what the charge-counter timing credited."""
    if abil is None:
        return None
    from integration.item_ids import ITEM_IDS
    kinds = {g for g, _op in ITEM_IDS.values()}

    def ability(g: str) -> bool:
        return not all(part in kinds for part in str(g).split(" or "))

    players = {norm(k): v for k, v in ((record or {}).get("players") or {}).items()}
    p = next((players[n] for n in sorted(names) if n in players), {}) or {}
    return (sum(int(v or 0) for g, v in (p.get("by_gadget") or {}).items() if ability(g)),
            sum(int(v or 0) for g, v in (p.get("gadget_kills") or {}).items() if ability(g)))


def _readable(operator: Optional[str], took: Optional[str]) -> bool:
    from integration.gadgets import _norm
    from integration.item_ids import ITEM_IDS
    pairs = {(_norm(op), _norm(g)) for g, op in ITEM_IDS.values()}
    op = _norm(operator)
    return op in _FULL_OPS or bool(took and (op, _norm(took)) in pairs)


# Operators every one of whose secondary options has a known item id: set by load_rounds from the database's
# operator_gadget_options (synced from Ubisoft's operator pages).
_FULL_OPS: set = set()


def set_operator_options(options: dict[str, Iterable[str]]) -> None:
    """{operator: its secondary options} -> which operators' uses can always be read."""
    from integration.gadgets import _norm
    from integration.item_ids import ITEM_IDS
    pairs = {(_norm(op), _norm(g)) for g, op in ITEM_IDS.values()}
    _FULL_OPS.clear()
    _FULL_OPS.update(_norm(op) for op, gs in options.items()
                     if gs and all((_norm(op), _norm(g)) in pairs for g in gs))


def _gun_rows(record: Optional[dict]) -> tuple:
    """Every player's guns in a round, for comparing a player with everyone else who fired the same gun."""
    return tuple((norm(name), w.get("name") or "Unknown gun", int(w.get("damage_shots") or 0), int(w.get("hits") or 0),
                  int(w.get("damage") or 0))
                 for name, p in ((record or {}).get("players") or {}).items()
                 for w in p.get("weapons") or [] if w.get("damage_shots"))


def _talk(heard: Optional[dict], names: set[str]) -> Optional[tuple]:
    """A player's (lines, words, seconds talking, enemy callouts) in a round's comms; None when the round has no comms, or
    the player wasn't on the side whose comms they are (the other team in a split custom game)."""
    if heard is None or (heard["ours"] and not names & heard["ours"]):
        return None
    said = [ln for ln in heard["lines"] if norm(ln.get("speaker")) in names]
    return (len(said), sum(len(str(ln.get("text") or "").split()) for ln in said),
            round(sum(max(0.0, float(ln.get("end") or ln.get("t") or 0) - float(ln.get("t") or 0)) for ln in said), 1),
            sum(bool(ln.get("alert")) for ln in said))


def _comms_rounds(comms: Optional[dict]) -> dict[int, dict]:
    """{round number: {"lines": spoken lines, "ours": who was on the comms' side}} from a match's comms
    (integration/server_comms.py)."""
    out: dict[int, dict] = {}
    for r in (comms or {}).get("rounds") or []:
        if r.get("round_number") is not None:
            out[int(r["round_number"])] = {"lines": r.get("lines") or [], "ours": {norm(u) for u in r.get("ours") or []}}
    return out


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
                 aliases: Optional[dict], bans: Optional[dict] = None, shots: Optional[dict] = None,
                 comms: Optional[dict] = None) -> list[RoundFacts]:
    """`shots` {round number: fire record} and `comms` (one match's, from the server) are optional: a round without
    them simply has no shot or comms numbers."""
    sides = match_sides(match, events, None, positions)
    _correct_sides(match, sides, positions, aliases)
    readable = {rd.round.round_number: rd for rd in readable_rounds(match, events, None, positions)}
    points = {(n, pid): sum(parts.values())
              for n, pid, parts in rate_rounds(match, events, None, positions, aliases)}
    kind = game_kind(getattr(match, "match_type", None), players_in(match))
    played = getattr(match, "datetime_played", None)
    spoken = _comms_rounds(comms)
    openings = {int(f["round"]): f for f in (comms or {}).get("openings") or [] if f.get("round") is not None}
    out = []
    for r in match.rounds or []:
        kills = ((events or {}).get(r.round_number) or {}).get("kills") or []
        opening = _opening(kills, sides)
        rd = readable.get(r.round_number)
        trades = stored_trades(kills)
        result = {"win": True, "loss": False}.get(r.outcome)
        played_on = {n: s.operator.side for s in r.player_stats or []
                     for n in (norm(s.player.name), *map(norm, (aliases or {}).get(norm(s.player.name)) or ()))}
        op_of = {n: s.operator.name for s in r.player_stats or []
                 for n in (norm(s.player.name), *map(norm, (aliases or {}).get(norm(s.player.name)) or ()))}
        shown_as = {n: s.player.name for s in r.player_stats or [] if s.player_id in roster
                    for n in (norm(s.player.name), *map(norm, (aliases or {}).get(norm(s.player.name)) or ()))}

        def who(name) -> str:
            """Us by name and operator, the enemy (whose names we don't know) by operator."""
            n = norm(name)
            if n in shown_as:
                return f"{shown_as[n]} ({op_of.get(n, '?')})"
            return op_of.get(n) or "someone"

        record = (shots or {}).get(r.round_number)
        fought = round_fights(record, kills)                    # {} when the record has no hit log
        fight_rows = tuple((n, pf.counts) for n, pf in fought.items())
        heard = spoken.get(r.round_number)
        lines = heard["lines"] if heard else None
        called = openings.get(r.round_number)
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
                    bans=_bans_for((bans or {}).get(r.round_number), team), gun_rows=_gun_rows(record),
                    fight_rows=fight_rows)
                if (team and called is not None and called.get("called") is not None and opening
                        and opening["ours"] != team
                        and norm(shown_as.get(opening["victim"], "")) == norm(called.get("victim"))):
                    # The comms are the host's team's, and the server checked the enemy's opening pick on that team.
                    # It is only used when this copy of the match agrees which pick that was.
                    told[team].opening_called = bool(called["called"])
                    if not called["called"] and opening.get("t") is not None:
                        told[team].team_moments += (("Opening picks not called", opening["t"],
                                                     f"{who(opening['killer'])} opened on {who(opening['victim'])}"),)
            alone = _alone(rd, team) if rd else None

            def teammate(victim) -> bool:
                """The victim was on this player's team. The teams come first: in respawn modes either team can pick
                any operator, so an attacker killing an attacker there is usually an enemy (Lair, 2026-11-09). The
                operators' side is only used when a team isn't known."""
                other = sides.get(norm(victim))
                if other is not None and any(n in sides for n in names):
                    return other == team
                return played_on.get(norm(victim)) == s.operator.side

            mine = [k for k in kills if norm(k.get("killer")) in names and norm(k.get("victim")) not in names
                    and not teammate(k.get("victim"))]                                    # a team kill is not a kill
            team_kills = [k for k in kills if norm(k.get("killer")) in names and norm(k.get("victim")) not in names
                          and teammate(k.get("victim"))]
            died = any(norm(k.get("victim")) in names for k in kills)
            fire, guns, fired_as, friendly = _fire(record, names)
            carried, dropped = _carried(record, names, told[team].side, fire is not None)
            clutch = won if alone is not None and not names & alone[0] else None
            moments = [("Kills", k["t"], f"{who(k.get('killer'))} killed {who(k.get('victim'))}"
                        + (" · headshot" if k.get("headshot") else "")) for k in mine if k.get("t") is not None]
            moments += [("Deaths", k["t"], f"{who(k.get('victim'))} died to {who(k.get('killer'))}")
                        for k in kills if norm(k.get("victim")) in names and k.get("t") is not None]
            if opening and opening.get("t") is not None:
                if opening["killer"] in names:
                    moments.append(("Opening kills", opening["t"], f"{who(opening['killer'])} opened on "
                                                                   f"{who(opening['victim'])}"))
                if opening["victim"] in names:
                    moments.append(("Opening deaths", opening["t"], f"{who(opening['victim'])} was opened on by "
                                                                    f"{who(opening['killer'])}"))
            moments += [("Trades", kills[i]["t"], f"{who(kills[i].get('killer'))} traded {who(kills[i].get('victim'))}")
                        for i in trades.revenge if norm(kills[i].get("killer")) in names and kills[i].get("t") is not None]
            if clutch is not None:
                moments.append(("Clutches", alone[1], f"{s.player.name} ({s.operator.name}) alone, "
                                                      f"{'won' if clutch else 'lost'} the round"))
            moments += [("Enemy callouts", float(ln["t"]), f"{s.player.name}: \"{str(ln.get('text') or '').strip()}\"")
                        for ln in lines or [] if ln.get("alert") and norm(ln.get("speaker")) in names
                        and ln.get("t") is not None]
            moments += [("Team kills", k["t"], f"{who(k.get('killer'))} killed teammate {who(k.get('victim'))}")
                        for k in team_kills if k.get("t") is not None]
            moments += [("Defuser drops", t, f"{who(w)} dropped the defuser") for t, w in dropped]
            used = _utility(record, names, s.operator.name) if fire is not None else None
            moments += [("Secondary gadgets", t, f"{who(s.player.name)} {'threw' if g in THROWN else 'set down'} "
                                                 f"{'a ' if g in THROWN else ''}{g}" + (" (prep)" if t < PREP_SECONDS else ""))
                        for g, t in used or ()]
            abil = _abilities(record, names, s.operator.name) if fire is not None else None
            moments += [("Abilities", t, f"{who(s.player.name)} used {g}" + (" (prep)" if t < PREP_SECONDS else ""))
                        for g, t, _o in abil or ()]
            fought_as = next((n for n in sorted(names) if n in fought), None)
            pf = fought.get(fought_as) if fought_as else None
            if pf is not None:
                me = who(s.player.name)
                moments += [("Hit first and lost", f.t0, f"{me} hit {who(f.opponent)} first and lost the fight")
                            for f in pf.fights if f.hit_first and f.won is False]
                moments += [("Re-peeks", d.t, f"{me} fought {who(d.killer)} again and died")
                            for d in pf.deaths if d.repeek]
                moments += [("Died to the last enemy, team ahead", d.t, f"{me} died to {who(d.killer)}, the last enemy "
                                                                         "alive, with the team ahead")
                            for d in pf.deaths if d.last_enemy]
            told[team].players.append(PlayerRound(
                s.player_id, s.player.name, s.operator.name, s.kills, s.deaths,
                feed_kills=len(mine), headshots=sum(bool(k.get("headshot")) for k in mine),
                first_kill=bool(opening and opening["killer"] in names),
                first_death=bool(opening and opening["victim"] in names),
                trades=sum(norm(kills[i].get("killer")) in names for i in trades.revenge),
                timed_death=died and timed(kills),
                avenged=any(norm(kills[i].get("victim")) in names for i in trades.avenged),
                clutch=clutch,
                points=points.get((r.round_number, s.player_id)),
                fire=fire, guns=guns, comms=_talk(heard, names), moments=tuple(moments), fired_as=fired_as,
                team_kills=len(team_kills), friendly_damage=friendly, fights=pf, fought_as=fought_as, carried=carried,
                utility=used, utility_effect=_utility_effect(record, names, used), abilities=abil,
                ability_effect=_ability_effect(record, names, abil)))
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
    from analysis.match_builder import load_all_shots, load_bans
    from integration.server_comms import load_comms
    matches = repo.get_all_matches_full()
    ids = [m.match_id for m in matches]
    events, positions, aliases = load_events_by_match(repo, ids), load_sides_by_match(repo, ids), team_name_aliases(repo)
    from analysis.match_builder import load_round_times
    from analysis.vod_index import round_start
    bans, shots, comms = load_bans(repo.db), load_all_shots(repo.db), load_comms(repo.db)
    times = load_round_times(repo.db)
    try:
        opts: dict[str, list[str]] = collections.defaultdict(list)
        with repo.db.get_connection() as conn:
            for op, g in conn.execute("SELECT o.name, g.name FROM operator_gadget_options x JOIN operators o ON "
                                      "o.operator_id = x.operator_id JOIN gadgets g ON g.gadget_id = x.gadget_id"):
                opts[op].append(g)
        set_operator_options(opts)
    except Exception:                                        # noqa: BLE001 - an older database: loadouts decide
        set_operator_options({})
    roster = {p.player_id for p in repo.get_team_players()}
    out = [r for m in _once(matches, events)
           for r in match_rounds(m, roster, events.get(m.match_id), positions.get(m.match_id), aliases,
                                 bans.get(m.match_id), shots.get(m.match_id), comms.get(m.match_id))]
    for r in out:
        r.started = round_start((times.get(r.match_id) or {}).get(r.round_number))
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
        if r.kind == "Practice" and f.kind != "Practice":
            continue                                    # a custom game alone (a map walk) counts only when asked for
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
    fire_rounds: int = 0                    # player rounds with a fire record
    shots: int = 0
    damage: int = 0
    hits: int = 0
    damage_shots: int = 0                   # the shots hits and damage were matched against
    friendly_damage: int = 0                # damage to their own side, in the rounds with a fire record
    team_kills: int = 0
    comms_rounds: int = 0                  # player rounds with comms
    lines: int = 0
    words: int = 0
    talk_seconds: float = 0.0
    callouts: int = 0                       # lines with enemy information (analysis/comms_timeline.is_alert)
    openings_checked: int = 0               # rounds whose enemy opening pick was checked against the comms
    openings_called: int = 0
    # Fights (analysis/replay_fights.py), in the player rounds whose fire record has a hit log
    fight_rounds: int = 0
    fights: dict = field(default_factory=lambda: dict.fromkeys(FIGHT_KEYS, 0))
    fight_deaths: int = 0                   # deaths in those rounds
    died_no_hit: int = 0                    # without having damaged the killer that round
    died_after_kill: int = 0                # within 25 s of one of their own kills
    died_ahead2: int = 0                    # with the team two or more up
    died_last_enemy: int = 0                # to the last enemy alive, with the team ahead
    died_traded: int = 0                    # and a teammate killed the killer within 5 s
    repeeks: int = 0                        # to someone they had already fought that round
    carry_rounds: int = 0                   # attack rounds where the replay says who carried the defuser first
    carried: int = 0                        # ...and it was them
    utility_rounds: int = 0                 # player rounds whose secondaries could be read (integration/item_ids.py)
    utility_used: int = 0                   # secondaries thrown or set down in them
    utility_prep: int = 0                   # ...of those, in the preparation phase
    utility_any: int = 0                    # rounds they used at least one
    utility_by: dict = field(default_factory=dict)      # gadget -> times used
    utility_damage: int = 0                 # damage those secondaries did to the other side (fire record version 13)
    utility_kills: int = 0                  # kills they made
    utility_opened: int = 0                 # walls, floors and barricades they broke
    ability_rounds: int = 0                 # player rounds whose ability could be read (integration/ability_ids.py)
    ability_used: int = 0                   # ability items set down, thrown or launched in them
    ability_prep: int = 0                   # ...of those, in the preparation phase
    ability_any: int = 0                    # rounds they used at least one
    ability_by: dict = field(default_factory=dict)      # ability -> times used
    ability_opened: int = 0                 # walls, floors and barricades their ability broke
    ability_damage: int = 0                 # damage their ability did (fire record version 17 credits its own object)
    ability_kills: int = 0                  # kills it made

    def add_round(self, won: Optional[bool], opening_called: Optional[bool] = None) -> None:
        self.rounds += 1
        self.decided += won is not None
        self.won += won is True
        self.openings_checked += opening_called is not None
        self.openings_called += opening_called is True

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
        self.team_kills += p.team_kills
        if p.carried is not None:
            self.carry_rounds += 1
            self.carried += p.carried
        if p.utility is not None:
            self.utility_rounds += 1
            self.utility_used += len(p.utility)
            self.utility_prep += sum(t < PREP_SECONDS for _g, t in p.utility)
            self.utility_any += bool(p.utility)
            for g, _t in p.utility:
                self.utility_by[g] = self.utility_by.get(g, 0) + 1
        if p.utility_effect is not None:
            self.utility_damage += p.utility_effect[0]
            self.utility_kills += p.utility_effect[1]
            self.utility_opened += p.utility_effect[2]
        if p.abilities is not None:
            self.ability_rounds += 1
            self.ability_used += len(p.abilities)
            self.ability_prep += sum(t < PREP_SECONDS for _g, t, _o in p.abilities)
            self.ability_any += bool(p.abilities)
            self.ability_opened += sum(o for _g, _t, o in p.abilities)
            for g, _t, _o in p.abilities:
                self.ability_by[g] = self.ability_by.get(g, 0) + 1
        if p.ability_effect is not None:
            self.ability_damage += p.ability_effect[0]
            self.ability_kills += p.ability_effect[1]
        if p.points is not None:
            self.rated += 1
            self.points += p.points
        if p.fire is not None:
            self.fire_rounds += 1
            self.shots += p.fire[0]
            self.hits += p.fire[1]
            self.damage += p.fire[2]
            self.damage_shots += p.fire[3]
            self.friendly_damage += p.friendly_damage
        if p.comms is not None:
            self.comms_rounds += 1
            self.lines += p.comms[0]
            self.words += p.comms[1]
            self.talk_seconds += p.comms[2]
            self.callouts += p.comms[3]
        if p.fights is not None:
            self.fight_rounds += 1
            self.add_fights(p.fights.counts)
            for d in p.fights.deaths:
                self.fight_deaths += 1
                self.died_no_hit += not d.hit_killer
                self.died_after_kill += d.after_own_kill
                self.died_ahead2 += d.ahead2
                self.died_last_enemy += d.last_enemy
                self.died_traded += d.traded
                self.repeeks += d.repeek

    def add_fights(self, counts: Iterable[int]) -> None:
        for k, v in zip(FIGHT_KEYS, counts):
            self.fights[k] += v

    @property
    def fights_per_round(self) -> Optional[float]:
        n = self.fights["first_n"] + self.fights["second_n"]
        return n / self.fight_rounds if self.fight_rounds else None

    def fight_rate(self, key: str) -> Optional[float]:
        """first_won, first_lost, second_won or second_lost, out of the fights where they hit first (or second)."""
        whole = self.fights[key.split("_")[0] + "_n"]
        return self.fights[key] / whole if whole else None

    @property
    def hit_rate(self) -> Optional[float]:
        """Of the shots the damage was matched against, the share that hurt someone."""
        return self.hits / self.damage_shots if self.damage_shots else None

    @property
    def damage_per_shot(self) -> Optional[float]:
        return self.damage / self.damage_shots if self.damage_shots else None

    @property
    def damage_per_round(self) -> Optional[float]:
        return self.damage / self.fire_rounds if self.fire_rounds else None

    @property
    def shots_per_round(self) -> Optional[float]:
        return self.shots / self.fire_rounds if self.fire_rounds else None

    @property
    def lines_per_round(self) -> Optional[float]:
        return self.lines / self.comms_rounds if self.comms_rounds else None

    @property
    def words_per_round(self) -> Optional[float]:
        return self.words / self.comms_rounds if self.comms_rounds else None

    @property
    def called_rate(self) -> Optional[float]:
        return self.openings_called / self.openings_checked if self.openings_checked else None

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
class GunRow:
    """One player's numbers with one gun, next to everyone else who fired that gun in the same rounds. Compare a
    player with the same gun, never one gun with another: a slug hits harder and less often than an SMG round."""
    player: str
    gun: str
    rounds: int = 0
    shots: int = 0
    hits: int = 0
    damage: int = 0
    damage_shots: int = 0
    others_hits: int = 0
    others_shots: int = 0                   # everyone else's damage shots with this gun

    @property
    def hit_rate(self) -> Optional[float]:
        return self.hits / self.damage_shots if self.damage_shots else None

    @property
    def damage_per_shot(self) -> Optional[float]:
        return self.damage / self.damage_shots if self.damage_shots else None

    @property
    def others_hit_rate(self) -> Optional[float]:
        return self.others_hits / self.others_shots if self.others_shots else None


def tally_guns(chosen: list[RoundFacts]) -> list[GunRow]:
    """Every gun the chosen players fired, per player, most shots first. "Everyone else" is every other player, on
    either team, who fired the same gun in the same rounds."""
    rows: dict[tuple[str, str], GunRow] = {}
    filed: dict[str, set[str]] = collections.defaultdict(set)             # player -> names their fire is filed under
    for r in chosen:
        for p in r.players:
            if p.fired_as:
                filed[p.name].add(p.fired_as)
            for gun, shots, hits, damage, dshots in p.guns:
                row = rows.setdefault((p.name, gun), GunRow(p.name, gun))
                row.rounds += 1
                row.shots += shots
                row.hits += hits
                row.damage += damage
                row.damage_shots += dshots
    by_gun: dict[str, list[GunRow]] = collections.defaultdict(list)
    for row in rows.values():
        by_gun[row.gun].append(row)
    seen = set()
    for r in chosen:
        if (r.match_id, r.round_number) in seen:            # a split custom game is in the list once for each team
            continue
        seen.add((r.match_id, r.round_number))
        for name, gun, dshots, hits, _damage in r.gun_rows:
            for row in by_gun.get(gun, ()):
                if name not in filed[row.player]:
                    row.others_hits += hits
                    row.others_shots += dshots
    return sorted(rows.values(), key=lambda x: (-x.shots, x.player, x.gun))


@dataclass
class Moment:
    match_id: int
    round_number: int
    day: Optional[date]
    map: str
    kind: str
    t: float                                # seconds since the round's prep began, the kill feed's clock
    what: str
    started: Optional[float] = None         # when the round began (epoch), which places it in a recording


def moments(chosen: list[RoundFacts], kind: str) -> list[Moment]:
    """Every moment of one kind in the chosen rounds, newest first."""
    out = []
    seen = set()
    for r in chosen:
        for k, t, what in (*r.team_moments, *(m for p in r.players for m in p.moments)):
            if k == kind and t is not None and (r.match_id, r.round_number, k, t, what) not in seen:
                seen.add((r.match_id, r.round_number, k, t, what))
                out.append(Moment(r.match_id, r.round_number, r.day, r.map, k, float(t), what, r.started))
    out.sort(key=lambda m: (m.day or date.min, m.match_id, m.round_number, m.t), reverse=True)
    return out


def fight_others(chosen: list[RoundFacts]) -> Totals:
    """The fights of everyone else in the same rounds, both teams, each round once: what the chosen players' fight
    numbers compare with. Its fight_rounds counts player rounds."""
    chosen_names: dict[tuple[int, int], set[str]] = collections.defaultdict(set)
    rows: dict[tuple[int, int], tuple] = {}
    for r in chosen:
        key = (r.match_id, r.round_number)
        rows[key] = r.fight_rows
        chosen_names[key] |= {p.fought_as for p in r.players if p.fought_as}
    t = Totals()
    for key, fight_rows in rows.items():
        for name, counts in fight_rows:
            if name not in chosen_names[key]:
                t.fight_rounds += 1
                t.add_fights(counts)
    return t


@dataclass
class Summary:
    matches: int
    total: Totals
    players: list[tuple[str, Totals]]       # most rounds first
    sites: list[SiteRow]                    # most rounds first
    bans: Bans = field(default_factory=Bans)
    guns: list[GunRow] = field(default_factory=list)
    fight_others: Totals = field(default_factory=Totals)


def summarize(chosen: list[RoundFacts]) -> Summary:
    total = Totals()
    players: dict[int, tuple[str, Totals]] = {}
    sites: dict[tuple[str, str], SiteRow] = {}
    for r in chosen:
        total.add_round(r.won, r.opening_called)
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
                   sorted(sites.values(), key=lambda x: (-x.both.rounds, x.map, x.site)), tally_bans(chosen),
                   tally_guns(chosen), fight_others(chosen))
