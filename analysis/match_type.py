"""Is a replay one of our competition games?

r6-dissect reports a ``matchType`` per replay, e.g. ``{"name": "CustomGameOnline", "id": 4}``,
telling a user-made custom lobby apart from Ranked / Standard / Quick matchmaking. The team
only ever plays customs for its competitions (scrims and matches), so a custom lobby is exactly
the signal that an upload is worth the full, expensive debrief; a ranked/standard pug is not.

This keeps that one judgement in a single tested place, used by both the client (to tag a
package it uploads) and the server (to gate the heavy transcription + AI analysis on it).
"""
from __future__ import annotations

from typing import Any, Optional

# r6-dissect matchType.name values for a user-made lobby. Compared case-insensitively, and the
# plain "custom" substring is accepted too, so a future "CustomGame…" variant still counts.
CUSTOM_MATCH_TYPES = {"customgameonline", "customgamelocal"}


def match_type_name(match_type: Any) -> Optional[str]:
    """The matchType name out of a replay/metadata value, which may be a dict
    ({"name", "id"}), a bare string, or None."""
    if isinstance(match_type, dict):
        name = match_type.get("name")
        return str(name).strip() or None if name is not None else None
    if isinstance(match_type, str):
        return match_type.strip() or None
    return None


def is_custom(match_type: Any) -> Optional[bool]:
    """True/False when the match type is known; None when it can't be read — an old replay
    with no matchType, or a package made before this field existed. The caller decides what
    'unknown' should mean."""
    name = match_type_name(match_type)
    if name is None:
        return None
    n = name.lower()
    return n in CUSTOM_MATCH_TYPES or "custom" in n


def is_solo_custom(match_type: Any, players: Optional[int]) -> bool:
    """A custom game with exactly one player in it: a map walk or practice alone, not a scrim. (2026-12-30: his
    gas-pipe walk on Bank was stored as a one-round scrim win.) `players` None or 0 means nothing was stored to count,
    which never makes a game solo."""
    return bool(is_custom(match_type)) and players == 1


def players_in(match: Any) -> Optional[int]:
    """How many different players a match's rounds name (stored player_stats, or an import's raw_player_stats);
    None when they name nobody."""
    names: set[str] = set()
    for r in getattr(match, "rounds", None) or []:
        for s in getattr(r, "player_stats", None) or []:
            p = getattr(s, "player", None)
            n = getattr(p, "name", None) if p is not None else None
            if n is None:
                n = getattr(s, "player_id", None)
                n = None if n is None else f"#{n}"
            if n is not None:
                names.add(str(n).strip().lower())
        for d in getattr(r, "raw_player_stats", None) or []:
            n = d.get("username") if isinstance(d, dict) else None
            if n:
                names.add(str(n).strip().lower())
    return len(names) or None


def is_competition(match_type: Any, *, unknown: bool = True, players: Optional[int] = None) -> bool:
    """Whether to treat this upload as one of our competition games. An unknown match type
    falls back to ``unknown`` (default True: never silently drop a real debrief just because
    a replay failed to label itself — current r6-dissect always does). A custom game with one
    player (is_solo_custom) is not one."""
    if is_solo_custom(match_type, players):
        return False
    known = is_custom(match_type)
    return unknown if known is None else known


# What the replay calls a playlist, and what players call it. 7 is Unranked (the host's own unranked games of
# 2026-12-17). The other numbers seen so far (13, 22, 23) are limited-time playlists nobody has named.
_KINDS = {"ranked": "Ranked", "matchtype(7)": "Unranked", "quickmatch": "Quick match"}


def game_kind(match_type: Any, players: Optional[int] = None) -> Optional[str]:
    """"Scrim", "Practice" (a custom game with one player), "Ranked", "Unranked", "Quick match" or "Other"; None when
    the match has no type saved."""
    if is_custom(match_type):
        return "Practice" if is_solo_custom(match_type, players) else "Scrim"
    name = match_type_name(match_type)
    return _KINDS.get(name.lower(), "Other") if name else None


def label(match_type: Any) -> str:
    """A short human label for logs and the dashboard, e.g. 'CustomGameOnline' or 'Ranked'."""
    return match_type_name(match_type) or "unknown"
