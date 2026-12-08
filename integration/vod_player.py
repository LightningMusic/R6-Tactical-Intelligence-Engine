"""
integration/vod_player.py

Opens a game VOD at a given second, for the Film Room's "watch this moment" jump. Prefers a player that
can seek from the command line — VLC (--start-time) or mpv (--start) — so the video opens already at the
moment. If neither is found it falls back to the OS default player (no seek) and reports the timestamp so
the UI can show/copy it for a manual scrub.

Pure launcher: no Qt. The file is resolved by BASENAME inside the recordings folder, drive-letter-agnostic,
the same as analysis.vod_index (a stick's letter drifts; the OBS filename does not).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

# Where VLC / mpv usually sit on Windows, beyond whatever is on PATH.
_VLC_CANDIDATES = [
    r"C:\Program Files\VideoLAN\VLC\vlc.exe",
    r"C:\Program Files (x86)\VideoLAN\VLC\vlc.exe",
]
_MPV_CANDIDATES = [
    r"C:\Program Files\mpv\mpv.exe",
    r"C:\Program Files\mpv.net\mpvnet.exe",
]


def _first_existing(paths: list[str]) -> Optional[str]:
    for p in paths:
        if p and Path(p).exists():
            return p
    return None


def find_seekable_player() -> Optional[tuple[str, str]]:
    """(kind, exe) for a seekable player, or None. kind is 'vlc' or 'mpv'."""
    vlc = shutil.which("vlc") or _first_existing(_VLC_CANDIDATES)
    if vlc:
        return ("vlc", vlc)
    mpv = shutil.which("mpv") or shutil.which("mpvnet") or _first_existing(_MPV_CANDIDATES)
    if mpv:
        return ("mpv", mpv)
    return None


def resolve_vod(recordings_dir: Path, file_name: str) -> Optional[Path]:
    """The real VOD file for a basename inside the recordings folder (handles drive-letter drift)."""
    recordings_dir = Path(recordings_dir)
    name = Path(str(file_name).replace("\\", "/")).name
    cand = recordings_dir / name
    if cand.exists():
        return cand
    # fall back to a recursive search in case recordings are nested
    for p in recordings_dir.rglob(name):
        return p
    return None


def _hms(seconds: float) -> str:
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def open_vod_at(recordings_dir: Path, file_name: str, offset_sec: float) -> dict:
    """Open the VOD at offset_sec. Returns {opened, seeked, player, path, offset_hms, error}.
    seeked is True only when a start-time-capable player was launched at the right spot."""
    offset_sec = max(0.0, float(offset_sec or 0.0))
    result = {"opened": False, "seeked": False, "player": None, "path": None,
              "offset_hms": _hms(offset_sec), "error": None}

    path = resolve_vod(recordings_dir, file_name)
    if path is None:
        result["error"] = f"VOD '{Path(str(file_name)).name}' not found in {recordings_dir}"
        return result
    result["path"] = str(path)

    player = find_seekable_player()
    try:
        if player:
            kind, exe = player
            if kind == "vlc":
                args = [exe, "--start-time", str(int(offset_sec)), "--play-and-exit", str(path)]
            else:  # mpv / mpv.net
                args = [exe, f"--start=+{int(offset_sec)}", str(path)]
            subprocess.Popen(args, creationflags=_CREATE_NO_WINDOW,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            result.update(opened=True, seeked=True, player=kind)
            return result
        # No seekable player: open in whatever the OS uses, let the UI show the timestamp to scrub to.
        if sys.platform == "win32":
            os.startfile(str(path))  # noqa: S606 - user's own local file
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
        result.update(opened=True, seeked=False, player="default")
        return result
    except Exception as e:                                           # noqa: BLE001
        result["error"] = str(e)
        return result
