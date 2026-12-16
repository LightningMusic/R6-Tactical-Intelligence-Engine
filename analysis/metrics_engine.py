from typing import Dict, List, Optional
import statistics

from models.match import Match


def plants_by_player(events: Optional[dict]) -> Dict[str, bool]:
    """{player (lowercase, as the replay spells it): finished the plant?} for everyone who tried to plant in
    this round, from the replay's own plant countdowns."""
    out: Dict[str, bool] = {}
    for a in (events or {}).get("objective_attempts") or []:
        who = str(a.get("username") or "").strip().lower()
        if a.get("kind") == "plant" and who:
            out[who] = out.get(who, False) or bool(a.get("completed"))
    return out


class MetricsEngine:
    def __init__(self, match: Match, events: Optional[dict] = None, positions: Optional[dict] = None,
                 ours: Optional[set] = None, aliases: Optional[dict] = None):
        """`events` {round number: stored round events} and `positions` {round number: positions record} are
        what the replay decoded; `ours` is who is known to be on our team; `aliases` {shown name: {replay
        names}}. Without them, the metrics that need them return None instead of a guess."""
        self.match = match
        self.events = events or {}
        self.positions = positions or {}
        self.ours = ours
        self.aliases = aliases or {}

    @classmethod
    def for_stored_match(cls, repo, match: Match, ours: Optional[set] = None) -> "MetricsEngine":
        """The engine with everything the database holds for this match."""
        from analysis.dashboard_stats import load_events_by_match, team_name_aliases
        from analysis.match_builder import load_round_positions
        mid = match.match_id
        return cls(match, load_events_by_match(repo, [mid]).get(mid), load_round_positions(repo.db, mid),
                   ours, team_name_aliases(repo))

    # ============================================================
    # INTERNAL HELPERS (SCALABILITY CORE)
    # ============================================================

    @staticmethod
    def _safe_div(numerator: float, denominator: float) -> float:
        return numerator / denominator if denominator > 0 else 0.0

    def _all_player_stats(self):
        for r in self.match.rounds:
            if not r.player_stats:
                continue   # imported rounds have no stats yet
            for p in r.player_stats:
                yield r, p

    # ============================================================
    # MATCH LEVEL METRICS
    # ============================================================

    def win_rate(self) -> float:
        total = len(self.match.rounds)
        wins = sum(1 for r in self.match.rounds if r.outcome == "win")
        return self._safe_div(wins, total)

    def attack_win_rate(self) -> float:
        rounds = [r for r in self.match.rounds if r.side == "attack"]
        wins = sum(1 for r in rounds if r.outcome == "win")
        return self._safe_div(wins, len(rounds))

    def defense_win_rate(self) -> float:
        rounds = [r for r in self.match.rounds if r.side == "defense"]
        wins = sum(1 for r in rounds if r.outcome == "win")
        return self._safe_div(wins, len(rounds))

    def average_team_engagement_win_rate(self) -> float:
        rates = [
            r.team_engagement_win_rate()
            for r in self.match.rounds
            if r.player_stats  # skip rounds with no stats
        ]
        if not rates:
            return 0.0
        return self._safe_div(sum(rates), len(rates))

    # ============================================================
    # PLAYER AGGREGATION
    # ============================================================

    def player_summary(self, events: Optional[dict] = None,
                       name_aliases: Optional[dict] = None) -> Dict[int, dict]:
        """`events` {round_number: events_dict} adds the KOST Trade component (a traded death still counts):
        worked out from the round's kills (analysis/trades.py). `name_aliases` {canonical_lower: {raw_lower}}
        bridges a linked player's display name to the raw usernames the feed uses. Without events, KOST is
        the reliable K/O/S core."""
        events = events or self.events
        name_aliases = name_aliases or self.aliases
        from analysis.trades import avenged_players
        plants = {rn: plants_by_player(e) for rn, e in events.items()}
        avenged = {rn: avenged_players((e or {}).get("kills")) for rn, e in events.items()}
        summary: Dict[int, dict] = {}

        for round_obj, stats in self._all_player_stats():
            pid = stats.player_id

            if pid not in summary:
                summary[pid] = {
                    "player": stats.player,
                    "kills": 0,
                    "deaths": 0,
                    "assists": 0,
                    "engagements_taken": 0,
                    "engagements_won": 0,
                    "plants_attempted": 0,
                    "plants_successful": 0,
                    "rounds_played": 0,

                    # NEW TRACKING
                    "rounds_survived": 0,
                    "kost_rounds": 0,
                    "ability_used": 0,
                    "ability_total": 0,
                    "gadget_used": 0,
                    "gadget_total": 0,
                }

            data = summary[pid]

            data["kills"] += stats.kills
            data["deaths"] += stats.deaths
            data["assists"] += stats.assists
            data["engagements_taken"] += stats.engagements_taken
            data["engagements_won"] += stats.engagements_won
            nm = str(stats.player.name).strip().lower()
            keys = {nm} | set(name_aliases.get(nm) or ())   # the replay uses raw usernames, not the display name
            # Matches imported before 2026-12-15 saved every plant as "no"; the round's events know better.
            tries = [plants.get(round_obj.round_number, {}).get(k) for k in keys]
            planted = bool(stats.plant_successful) or any(x is True for x in tries)
            data["plants_attempted"] += int(planted or bool(stats.plant_attempted) or any(x is not None for x in tries))
            data["plants_successful"] += int(planted)
            data["rounds_played"] += 1

            # NEW
            if stats.deaths == 0:
                data["rounds_survived"] += 1

            # KOST: did this player contribute to the round — a Kill, the Objective (plant), Survived, or a
            # Traded death (teammate avenged them). K/O/S come from the stats; T comes from the kill feed
            # when `events` is supplied.
            traded = stats.deaths > 0 and bool(keys & avenged.get(round_obj.round_number, set()))
            if stats.kills > 0 or planted or stats.deaths == 0 or traded:
                data["kost_rounds"] += 1

            data["ability_used"] += stats.ability_used
            data["ability_total"] += stats.ability_start

            data["gadget_used"] += stats.secondary_used
            data["gadget_total"] += stats.secondary_start

        # ========================================================
        # DERIVED PLAYER METRICS
        # ========================================================

        for data in summary.values():
            data["kd_ratio"] = self._safe_div(data["kills"], data["deaths"])
            data["engagement_win_rate"] = self._safe_div(
                data["engagements_won"], data["engagements_taken"]
            )
            data["plant_success_rate"] = self._safe_div(
                data["plants_successful"], data["plants_attempted"]
            )

            # NEW
            data["survival_rate"] = self._safe_div(
                data["rounds_survived"], data["rounds_played"]
            )

            data["kost"] = self._safe_div(data["kost_rounds"], data["rounds_played"])

            data["ability_efficiency"] = self._safe_div(
                data["ability_used"], data["ability_total"]
            )

            data["gadget_efficiency"] = self._safe_div(
                data["gadget_used"], data["gadget_total"]
            )

            data["utility_efficiency"] = (
                data["ability_efficiency"] * 0.6 +
                data["gadget_efficiency"] * 0.4
            )

        return summary

    # ============================================================
    # TEAM RESOURCE METRICS
    # None means "not measured", never "none used".
    # ============================================================

    def _usage(self, rows: list) -> Optional[float]:
        from analysis.team_usage import total
        return total(rows)

    def drone_use_rate(self) -> Optional[float]:
        """Share of our drones sent out on attack (analysis/team_usage.py)."""
        from analysis.team_usage import drones_used
        return self._usage([drones_used(r, self.positions.get(r.round_number), self.aliases)
                            for r in self.match.rounds])

    def reinforcement_usage_rate(self) -> Optional[float]:
        """Share of our reinforcements put up on defense: from the replay's wall data, else the count saved
        with the round. A saved 0 is skipped, because older imports wrote 0 for every round."""
        from analysis.team_usage import Usage, reinforcements_used
        rows = []
        for r in self.match.rounds:
            u = reinforcements_used(r.side, self.positions.get(r.round_number))
            if u is None and r.side == "defense" and r.resources and r.resources.team_reinforcements_used:
                u = Usage(r.resources.team_reinforcements_used, r.resources.team_reinforcements_start)
            rows.append(u)
        return self._usage(rows)

    # ============================================================
    # ADVANTAGE / CLUTCH (walked from the kill feed)
    # ============================================================

    def man_advantage_conversion(self) -> Optional[float]:
        """Rounds won out of the rounds where we got a numbers lead; None when we never did."""
        from analysis.man_advantage import man_advantage
        return man_advantage(self.match, self.events, self.ours, self.positions)["man_up"]["win_rate"]

    def clutch_rate(self) -> Optional[float]:
        """Rounds won out of the rounds where one of ours was the last alive against at least one enemy;
        None when that never happened."""
        from analysis.man_advantage import clutches
        return clutches(self.match, self.events, self.ours, self.positions)["win_rate"]

    # ============================================================
    # CONSISTENCY
    # ============================================================

    def player_consistency_index(self) -> Dict[int, float]:
        history: Dict[int, List[int]] = {}

        for _, stats in self._all_player_stats():
            history.setdefault(stats.player_id, []).append(stats.kills)

        return {
            pid: (statistics.stdev(kills) if len(kills) > 1 else 0.0)
            for pid, kills in history.items()
        }

    # ============================================================
    # COMPOSITE SCORE (UPDATED)
    # ============================================================

    def ratings(self) -> Dict[int, "Rating"]:
        """{player id: Rating} for everyone with a round that can be rated (analysis/rating.py)."""
        from analysis.rating import rate_match
        return rate_match(self.match, self.events, self.ours, self.positions, self.aliases)

    def tactical_performance_score(self) -> Dict[int, float]:
        """The OLD formula, replaced by `ratings` on 2026-12-16. It is nearly a copy of K/D. Kept only so a
        coaching note written against it can still be measured; anything that shows it must say "old formula"."""
        summary = self.player_summary()
        scores: Dict[int, float] = {}

        for pid, d in summary.items():
            score = (
                d["kd_ratio"] * 0.25 +
                d["engagement_win_rate"] * 0.20 +
                d["utility_efficiency"] * 0.20 +
                d["survival_rate"] * 0.15 +
                d["plant_success_rate"] * 0.10 +
                (d["kills"] / max(d["rounds_played"], 1)) * 0.10
            )

            scores[pid] = round(score, 3)

        return scores