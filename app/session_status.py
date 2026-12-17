"""
What the status popup says, and when it should come up by itself.

2026-12-17: six ranked matches with the best comms of the season were played with the app open and Start Session never
pressed. Nothing on the game screen could have told anyone. The popup answers "is it recording?" on a key press, and
comes up on its own when the game is on and it isn't.

Plain Python, no Qt, so it can be tested anywhere. gui/status_popup.py draws it, gui/recording_view.py feeds it.
"""
from __future__ import annotations

import sys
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


def idle_seconds() -> float:
    """Seconds since the mouse or keyboard was last used on this PC. 0 when Windows can't say."""
    if sys.platform != "win32":
        return 0.0
    import ctypes

    class LastInput(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

    info = LastInput(ctypes.sizeof(LastInput), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return 0.0
    return ((ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000


class AutoRecord:
    """Starts a session when Siege is being played and ends the ones it started. It goes by the game's process, never
    its window, so fullscreen, borderless and windowed are all the same to it."""

    AWAY = 30 * 60          # nobody at the PC: 2026-12-17 Siege sat open for six hours after the last match
    STOP_AFTER = 10 * 60    # long enough to restart a crashed game without splitting the session

    def __init__(self) -> None:
        self.started_it = False         # the running session is ours to stop
        self._held = False              # the host pressed Stop: leave it until Siege is closed
        self._last_played = 0.0
        self._next_try = 0.0
        self._tries = 0

    def tick(self, now: float, game_on: bool, idle: float, session: bool, ready: bool) -> Optional[str]:
        """Call every few seconds. Returns "start", "connect" (OBS or the replay folder isn't there yet), "stop" or
        None. `session` includes one that is still starting or saving."""
        playing = game_on and idle < self.AWAY
        if playing:
            self._last_played = now
        if not game_on:
            self._held = False
        if session:
            self._tries, self._next_try = 0, 0.0
            if self.started_it and now - self._last_played >= self.STOP_AFTER:
                self.started_it = False
                return "stop"
            return None
        self.started_it = False
        if not playing:
            self._tries, self._next_try = 0, 0.0
            return None
        if self._held or now < self._next_try:
            return None
        self._tries += 1
        self._next_try = now + (60 if self._tries < 4 else 300)
        return "start" if ready else "connect"

    def stopped_by_host(self) -> None:
        self._held, self.started_it = True, False


def describe(facts: dict) -> tuple[str, str, list[str]]:
    """(level, headline, lines). `facts`: session, starting, stopping, obs_connected, checking, recording ({"active", "seconds",
    "mb"}, None when OBS didn't answer), discord, free_gb, matches, missed, start_key, team (False: teammates' recorders
    were not started), problems [(time, text)]."""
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
        if facts.get("team") is False:
            key = facts.get("start_key")
            lines.append("Teammates' recorders are off. " + (f"{key} starts them too." if key else
                                                             "The Start button in R6Analyzer starts them too."))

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