"""
models/round_events.py

Structured kill feed and event data extracted from r6-dissect matchFeedback.
These are ephemeral — computed at import time, stored as JSON in derived_metrics,
and consumed by the AI engine and analysis pipeline.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


# ─────────────────────────────────────────────────────────────────────────────
# RAW EVENT TYPES (from matchFeedback)
# ─────────────────────────────────────────────────────────────────────────────

# Known r6-dissect matchFeedback type strings
KILL_TYPES = {"Kill"}
DEFUSER_TYPES = {
    "DefuserPlantStart",
    "DefuserPlantComplete",
    "DefuserDisableStart",
    "DefuserDisableComplete",
}
OPERATOR_ABILITY_TYPES = {
    "GadgetDestroyEvent",
    "OperatorActivatedAbility",
}
OTHER_TYPES = {
    "Other",
    "Unknown",
}


@dataclass
class KillEvent:
    """Represents a single kill in the round kill feed."""
    time_str:   str          # "00:02:34" — round time at moment of kill
    time_sec:   float        # seconds into the round
    killer:     str          # username of killer
    victim:     str          # username of victim
    headshot:   bool
    killer_team_index: int   # 0 or 1
    victim_team_index: int   # 0 or 1
    is_trade:   bool = False # True if killer was killed within TRADE_WINDOW_SEC after this kill
    is_opening: bool = False # True if this is the first kill of the round
    # Our-team attribution, stamped at import from raw_player_stats (None when the player isn't resolvable
    # to a side). Lets man-advantage simulate alive counts per side without re-deriving team membership.
    killer_ours: Optional[bool] = None
    victim_ours: Optional[bool] = None


@dataclass
class PlantEvent:
    """Represents a defuser plant or disable event."""
    time_str:  str
    time_sec:  float
    username:  str
    event_type: str   # "DefuserPlantStart"|"DefuserPlantComplete"|"DefuserDisableStart"|...
    team_index: int
    elapsed:   float = 0.0   # seconds since prep began (r6-dissect's elapsedSeconds); 0 if absent


@dataclass
class RoundEvents:
    """
    All structured events for a single round, derived from matchFeedback.
    Computed by EventParser and stored on Round for pipeline consumption.
    """
    kills:        list[KillEvent]  = field(default_factory=list)
    plant_events: list[PlantEvent] = field(default_factory=list)

    # ── Derived fields (computed by EventParser.compute_derived) ──
    first_blood_killer:  Optional[str]  = None   # username who got first kill
    first_blood_victim:  Optional[str]  = None   # username who was killed first
    first_blood_time:    Optional[float] = None  # seconds into round
    opening_duel_won:    Optional[bool] = None   # from our team's perspective

    # Per-player derived stats keyed by username
    # Each entry: {kills, deaths, headshots, trades, traded, first_blood}
    player_derived: dict[str, dict] = field(default_factory=dict)

    # Plant/defuse summary
    plant_attempted:   bool = False
    plant_completed:   bool = False
    defuse_attempted:  bool = False
    defuse_completed:  bool = False
    planter_username:  Optional[str] = None
    defuser_username:  Optional[str] = None

    # Objective facts that do not depend on r6-dissect naming the right player
    # (it often credits the wrong one): worked out from which side we were on.
    our_role:         Optional[str]  = None    # "attack" | "defense"
    bomb_planted:     bool           = False   # a plant was completed, by anyone
    planted_by_us:    Optional[bool] = None
    bomb_defused:     bool           = False   # a real defuse: >= MIN_DEFUSE_GAP_SEC after the plant
    plant_clock:      Optional[str]  = None    # round clock when the plant completed
    utility_tracked:  bool           = False   # gadget usage was read from the replay for this round
    secondary_tracked: bool          = False   # secondary-gadget use is in player_derived (secondary_start/_used)
    objective_tracked: bool          = False   # plant/defuse countdowns were read from the replay for this round
    # Every plant/defuse attempt, completed or not, from the replay's defuser countdowns:
    # {kind: "plant"|"defuse", completed, username, operator, confidence, ours}
    objective_attempts: list[dict]   = field(default_factory=list)

    # Clutch detection
    # A clutch = one player from our team alive, ≥1 enemy alive, round won
    clutch_player:     Optional[str]  = None
    clutch_kill_count: int            = 0
    # "elapsed" when the kill feed was put in order by elapsed time (2026-10-06 fix). Events stored
    # before then have no marker: their first kill, trades and clutch were read in the wrong order.
    kill_order:        Optional[str]  = None

    def to_dict(self) -> dict:
        """Serialise to a JSON-safe dict for storage in derived_metrics."""
        return {
            "first_blood_killer":  self.first_blood_killer,
            "first_blood_victim":  self.first_blood_victim,
            "first_blood_time":    self.first_blood_time,
            "opening_duel_won":    self.opening_duel_won,
            "plant_attempted":     self.plant_attempted,
            "plant_completed":     self.plant_completed,
            "defuse_attempted":    self.defuse_attempted,
            "defuse_completed":    self.defuse_completed,
            "planter":             self.planter_username,
            "defuser":             self.defuser_username,
            "our_role":            self.our_role,
            "bomb_planted":        self.bomb_planted,
            "planted_by_us":       self.planted_by_us,
            "bomb_defused":        self.bomb_defused,
            "plant_clock":         self.plant_clock,
            "utility_tracked":     self.utility_tracked,
            "secondary_tracked":   self.secondary_tracked,
            "objective_tracked":   self.objective_tracked,
            "objective_attempts":  self.objective_attempts,
            "clutch_player":      self.clutch_player,
            "clutch_kills":        self.clutch_kill_count,
            "kill_order":          self.kill_order,
            "kills": [
                {
                    "time":       k.time_str,
                    # seconds since prep began (None when unknown): keeps timing questions (how early do we
                    # make contact, how fast are trades) answerable without the replay
                    "t":          round(k.time_sec, 1) if k.time_sec >= 0 else None,
                    "killer":     k.killer,
                    "victim":     k.victim,
                    "headshot":   k.headshot,
                    "trade":      k.is_trade,
                    "opening":    k.is_opening,
                    "killer_ours": k.killer_ours,
                    "victim_ours": k.victim_ours,
                }
                for k in self.kills
            ],
            "player_derived": self.player_derived,
        }