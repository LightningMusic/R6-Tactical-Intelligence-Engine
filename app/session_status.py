"""
What the status popup says, and when it should come up by itself.

2026-12-17: six ranked matches with the best comms of the season were played with the app open and Start Session never
pressed. Nothing on the game screen could have told anyone. The popup answers "is it recording?" on a key press, and
comes up on its own when the game is on and it isn't.

Plain Python, no Qt, so it can be tested anywhere. gui/status_popup.py draws it, gui/recording_view.py feeds it.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable, Optional

GOOD, WARN, BAD = "good", "warn", "bad"
KEPT_PROBLEMS = 3
_PROBLEM_MARKS = ("⚠", "✗", "❌", "failed", "error", "could not", "warning")


def is_problem(message: str) -> bool:
    """Whether a line of the session log is something the host needs to see."""
    return message.strip().lower().startswith(_PROBLEM_MARKS)


def clock(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


class Reminder:
    """Notices the game being played with no session running, and remembers which matches that cost."""

    def __init__(self) -> None:
        self._root: Optional[Path] = None
        self._known: set[Path] = set()
        self._game_was_on = False
        self.missed: set[Path] = set()

    def tick(self, game_on: bool, root: Optional[Path], folders: Iterable[Path], session: bool) -> Optional[str]:
        """Call every few seconds. Returns "game" (Siege is open), "match" (a match is being played) or None.
        Siege makes a match's folder when its first round ends, so "match" comes a few minutes into it."""
        folders = set(folders)
        if root != self._root:                              # first look, or the replay folder was changed
            self._root, self._known, self.missed = root, set(folders), set()
        new = folders - self._known
        self._known |= folders
        opened = game_on and not self._game_was_on
        self._game_was_on = game_on
        if session:
            return None
        if new:
            self.missed |= new
            return "match"
        return "game" if opened else None

    def take_missed(self) -> set[Path]:
        """The matches played with nothing recording since the app opened, for the session that is starting now."""
        missed, self.missed = self.missed, set()
        return missed


def describe(facts: dict) -> tuple[str, str, list[str]]:
    """(level, headline, lines). `facts`: session, starting, stopping, obs_connected, checking, recording ({"active", "seconds",
    "mb"}, None when OBS didn't answer), discord, free_gb, matches, missed, start_key, problems [(time, text)]."""
    lines: list[str] = []
    rec = facts.get("recording")
    if facts.get("starting"):
        level, headline = WARN, "Starting the recording..."
    elif facts.get("stopping"):
        level, headline = WARN, "Session stopped. Saving the matches..."
    elif not facts.get("session"):
        level, headline = BAD, "NOT RECORDING"
        if facts.get("obs_connected"):
            key = facts.get("start_key")
            lines.append(f"Press {key} to start the session." if key else "Press Start Session in R6Analyzer.")
        else:
            lines.append("OBS isn't connected, so a session can't start yet.")
        if facts.get("missed"):
            n = facts["missed"]
            lines.append(f"{n} match{'es' if n > 1 else ''} played without voice. Starting now still saves "
                         f"{'their replays' if n > 1 else 'the replay'}.")
    elif facts.get("checking"):
        level, headline = WARN, "Session running. Asking OBS..."
    elif rec is None:
        level, headline = BAD, "OBS ISN'T ANSWERING"
        lines.append("The recording can't be confirmed. Check OBS.")
    elif not rec.get("active"):
        level, headline = BAD, "NOT RECORDING: OBS STOPPED"
        lines.append("Look for an error window in OBS. The app tries again every minute.")
    else:
        level, headline = GOOD, f"RECORDING  {clock(rec.get('seconds') or 0)}"
        lines.append(f"{rec.get('mb') or 0:.0f} MB recorded, {facts.get('matches') or 0} matches saved so far.")

    if facts.get("discord") is False:
        lines.append("Discord isn't running, so your team's voice won't be recorded.")
        level = WARN if level == GOOD else level
    free = facts.get("free_gb")
    if free is not None and free < 10:
        lines.append(f"Only {free:.1f} GB left on the stick.")
        level = WARN if level == GOOD else level
    for when, text in list(facts.get("problems") or [])[-KEPT_PROBLEMS:]:
        lines.append(f"{when}  {text if len(text) <= 150 else text[:147] + '...'}")
    return level, headline, lines