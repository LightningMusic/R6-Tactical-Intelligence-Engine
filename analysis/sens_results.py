"""
How one player did on each sensitivity they have played on. Matches from before settings were tracked are one row,
"not tracked", limited to the most recent ones so it compares with how they play now.

A difference between two rows is not proof the sensitivity caused it: maps, opponents and guns change too. Rows with
fewer than MIN_ROUNDS rounds are marked as too early to compare.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from analysis.team_facts import norm

MIN_ROUNDS = 60        # about ten matches; fewer than this mostly measures who they played against
MIN_SHOTS = 300        # shots fired toward an enemy, for a hit rate
UNTRACKED_MATCHES = 30


@dataclass
class SensRow:
    setup: Optional[dict]          # None: settings not tracked
    matches: int = 0
    rounds: int = 0
    kills: int = 0
    deaths: int = 0
    feed_kills: int = 0            # kills the kill feed says were or weren't headshots
    headshots: int = 0
    aimed_shots: int = 0
    hits: int = 0
    rated_rounds: int = 0
    points: float = 0.0

    @property
    def rating(self) -> Optional[float]:
        from analysis.rating import score
        return score(self.points, self.rated_rounds) if self.rated_rounds else None

    @property
    def hit_rate(self) -> Optional[float]:
        return self.hits / self.aimed_shots if self.aimed_shots >= MIN_SHOTS else None

    @property
    def headshot_rate(self) -> Optional[float]:
        return self.headshots / self.feed_kills if self.feed_kills else None

    @property
    def enough(self) -> bool:
        return self.rounds >= MIN_ROUNDS


def _key(setup: Optional[dict]) -> Optional[tuple]:
    if setup is None:
        return None
    from integration.sensitivity import acceleration_risk, ads_value
    s = setup["siege"]
    return (s.get("MouseYawSensitivity"), s.get("MousePitchSensitivity"), s.get("MouseSensitivityMultiplierUnit"),
            ads_value(s), setup.get("dpi"), acceleration_risk(setup))


def by_setup(repo, player_id: int) -> list[SensRow]:
    """One row per sensitivity, newest first, the untracked matches last."""
    from analysis.dashboard_stats import load_events_by_match, load_shots_by_match, load_sides_by_match, \
        team_name_aliases
    from analysis.rating import rate_match
    from integration.sensitivity import stamps

    aliases = team_name_aliases(repo)
    player = next((p for p in repo.get_team_players() if p.player_id == player_id), None)
    if player is None:
        return []
    names = {norm(player.name)} | {norm(a) for a in aliases.get(norm(player.name), ())}
    stamped = {mid: s for mid, s in stamps(repo.db).items() if norm(s.get("player")) in names}

    played = [m for m in repo.get_all_matches_full()
              if any(s.player_id == player_id for r in m.rounds for s in r.player_stats or [])]
    untracked = {m.match_id for m in [m for m in played if m.match_id not in stamped][-UNTRACKED_MATCHES:]}
    played = [m for m in played if m.match_id in stamped or m.match_id in untracked]
    ids = [m.match_id for m in played]
    events, shots, sides = load_events_by_match(repo, ids), load_shots_by_match(repo, ids), load_sides_by_match(repo, ids)

    rows: dict[Optional[tuple], SensRow] = {}
    for m in reversed(played):
        setup = stamped.get(m.match_id)
        row = rows.setdefault(_key(setup), SensRow(setup))
        mine = [s for r in m.rounds for s in r.player_stats or [] if s.player_id == player_id]
        row.matches += 1
        row.rounds += len(mine)
        row.kills += sum(s.kills or 0 for s in mine)
        row.deaths += sum(s.deaths or 0 for s in mine)
        for ev in (events.get(m.match_id) or {}).values():
            for k in ev.get("kills") or []:
                if norm(k.get("killer")) in names and k.get("headshot") is not None:
                    row.feed_kills += 1
                    row.headshots += bool(k["headshot"])
        for blob in (shots.get(m.match_id) or {}).values():
            for name, p in (blob.get("players") or {}).items():
                if norm(name) in names and p.get("hits") is not None and p.get("shots_toward_enemy"):
                    row.hits += p["hits"]
                    row.aimed_shots += p["shots_toward_enemy"]
        rating = rate_match(m, events.get(m.match_id), None, sides.get(m.match_id), aliases).get(player_id)
        if rating:
            row.rated_rounds += rating.rounds
            row.points += rating.points
    last = rows.pop(None, None)
    return list(rows.values()) + ([last] if last else [])
