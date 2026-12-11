from dataclasses import dataclass, field
from typing import List, Optional, TYPE_CHECKING

from models.round_resources import RoundResources
from models.player_round_stats import PlayerRoundStats

if TYPE_CHECKING:
    from models.round_events import RoundEvents


@dataclass
class Round:
    """
    Represents a single round within a match.

    raw_player_stats: populated by RecImporter from replay player data.
    round_events: populated by RecImporter from matchFeedback kill feed.
    Both are import-pipeline only — not stored in DB directly.
    """

    round_id: Optional[int]
    match_id: Optional[int]
    round_number: int
    side: str  # "attack" or "defense"
    site: str
    outcome: str  # "win" or "loss"

    resources: Optional[RoundResources]
    player_stats: List[PlayerRoundStats] = field(default_factory=list)

    # ── Import pipeline only ──────────────────────────────────────────────
    # Raw dicts: {username, kills, deaths, assists, operator, is_our_team}
    raw_player_stats: List[dict] = field(default_factory=list)

    # Structured kill feed events parsed from matchFeedback
    round_events: Optional["RoundEvents"] = field(default=None)

    # Every player's path through the round (integration.positions.decode_round), when the replay has it
    positions: Optional[dict] = field(default=None)

    # Shots, reloads and reload habit from the replay's ammo stream (integration.shot_owners).
    # Deliberately NOT inside `positions`: the ammo stream decodes on essentially every round, while
    # positions only decode on some, so riding along would throw the rest away. Import pipeline only
    # -- persisted as the round_<n>_shots derived metric.
    shots: Optional[dict] = field(default=None)

    # This round's own wall-clock start (replay 'timestamp', local-time ISO), used to place the
    # round inside the game VOD. Import pipeline only — persisted as the round_times derived metric.
    timestamp: Optional[str] = field(default=None)

    # ----------------------------------
    # Validation Layer
    # ----------------------------------

    def validate(self) -> None:
        if self.side not in ("attack", "defense"):
            raise ValueError("Round side must be 'attack' or 'defense'.")
        if self.outcome not in ("win", "loss"):
            raise ValueError("Outcome must be 'win' or 'loss'.")
        if self.resources is None:
            raise ValueError("Round resources must be set before validation.")
        if self.resources.side != self.side:
            raise ValueError("Resource side must match round side.")
        self.resources.validate()
        if len(self.player_stats) == 0:
            raise ValueError("Round must contain player stats.")
        for stats in self.player_stats:
            stats.validate()
        self._validate_kill_consistency()

    def _validate_kill_consistency(self) -> None:
        total_kills = sum(p.kills for p in self.player_stats)
        if total_kills > 5:
            raise ValueError("Total team kills cannot exceed 5 in a round.")

    # ----------------------------------
    # Derived Helpers
    # ----------------------------------

    def total_kills(self) -> int:
        return sum(p.kills for p in self.player_stats)

    def total_deaths(self) -> int:
        return sum(p.deaths for p in self.player_stats)

    def team_engagement_win_rate(self) -> float:
        total = sum(p.engagements_taken for p in self.player_stats)
        won   = sum(p.engagements_won   for p in self.player_stats)
        return won / total if total > 0 else 0.0

    def plant_attempted(self) -> bool:
        return any(p.plant_attempted for p in self.player_stats)

    def plant_successful(self) -> bool:
        return any(p.plant_successful for p in self.player_stats)