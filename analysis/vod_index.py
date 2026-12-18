"""
analysis/vod_index.py

Places a decoded match inside the game VOD (the host's own POV recording), so the Film Room can cue the
video to a round or a death. One clock throughout: POSIX epoch seconds, local wall-clock — the same
convention TimelineAligner uses to read OBS filenames (each OBS file is named for the local time it was
opened) and the same the replay round timestamps carry. So a round's position in a VOD is just
    round_start_epoch - video_segment_start_epoch.

Two inputs decide a round's start epoch:
  * round_times {round_number: local-ISO} — the exact per-round replay timestamps (persisted since
    2026-12-08 as the `round_times` derived metric). When present, placement is exact.
  * otherwise a fallback: round 1 is anchored at the match's datetime (its earliest round), and later
    rounds are estimated from each round's measured content length plus a fixed inter-round gap. These
    moments are flagged approx=True so the UI can mark them — the in-game clock shown next to each still
    lets the host scrub the last few seconds to the exact frame.

The VOD file is found by BASENAME inside the recordings folder, never by the stored recording_path's drive
letter: a USB stick's letter drifts (a match imported on E: is watched on G:), but the OBS filename does
not. A session that hit OBS's split size is several files; recording_segments() stitches them, so a match
that straddles a split still resolves.

Pure and Qt-free: hand it a loaded match, its round_times and round events, and the recordings folder.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from analysis.timeline_aligner import TimelineAligner
from analysis.trades import stored_trades

# Fallback round-length model (only used when exact round_times are missing), in seconds.
_PREP_SEC = 45.0            # both teams' prep phase before action
_INTER_ROUND_SEC = 40.0     # end-of-round + scoreboard + operator/spawn select + load into next prep
_DEFAULT_ACTION_SEC = 115.0  # a round with no readable kills: assume a middling action phase
_PLANT_TAIL_SEC = 45.0      # bomb timer after a plant, if the round ran to it


def _local_epoch(iso: Optional[str]) -> Optional[float]:
    """Local-time ISO (the replay's 'Z' is not UTC — see TimelineAligner) -> epoch seconds."""
    if not iso:
        return None
    try:
        return datetime.fromisoformat(str(iso).rstrip("Z")).timestamp()
    except (ValueError, TypeError):
        return None


def _clock(t: Optional[float]) -> str:
    if t is None or t < 0:
        return "—"
    t = int(t)
    return f"{t // 60}:{t % 60:02d}"


def _hms(seconds: float) -> str:
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _round_content_sec(ev: dict) -> float:
    """How long a round's action ran, for the estimate fallback. Kills carry 't' = seconds since prep
    began, so the last kill already includes prep; a plant with no later kill gets a bomb-timer tail."""
    kills = (ev or {}).get("kills") or []
    last_t = max((k.get("t") or 0.0) for k in kills) if kills else 0.0
    base = last_t if last_t > 0 else (_PREP_SEC + _DEFAULT_ACTION_SEC)
    if (ev or {}).get("plant_completed") and last_t < _PREP_SEC + _DEFAULT_ACTION_SEC:
        base = max(base, _PREP_SEC + _DEFAULT_ACTION_SEC) + _PLANT_TAIL_SEC
    return base


def round_start_epochs(match: Any, round_times: Optional[dict],
                       events: Optional[dict] = None) -> dict[int, tuple[float, bool]]:
    """{round_number: (start_epoch, approx)}. Exact from round_times where available; otherwise anchored
    at the match datetime and estimated forward with the round-length model."""
    events = events or {}
    out: dict[int, tuple[float, bool]] = {}

    exact: dict[int, float] = {}
    for k, v in (round_times or {}).items():
        e = _local_epoch(v)
        if e is not None:
            exact[int(k)] = e

    numbers = sorted(int(getattr(r, "round_number", 0)) for r in getattr(match, "rounds", []) or [])
    if not numbers:
        numbers = sorted(exact)
    if not numbers:
        return out

    # match.datetime_played is the earliest round's own timestamp, so anchoring the first round on it is
    # exact; every round reached only by stepping the cursor forward is an estimate.
    anchor = _local_epoch(getattr(match, "datetime_played", None))
    cursor = exact.get(numbers[0], anchor)
    estimated = False
    for rn in numbers:
        if rn in exact:
            out[rn] = (exact[rn], False)
            cursor, estimated = exact[rn], False
        elif cursor is not None:
            out[rn] = (cursor, estimated)
        # Advance the estimate cursor to the next round's start. The content length already counts prep
        # (kill 't' is measured from prep begin), so only the inter-round gap is added on top.
        if cursor is not None:
            cursor = cursor + _round_content_sec(events.get(rn, {})) + _INTER_ROUND_SEC
            estimated = True
    return out


def _resolve_segments(recordings_dir: Path, recording_path: Optional[str]):
    """OBS video segments in the recordings folder, drive-letter-agnostic. If the match stored a
    recording_path, prefer the real file of that BASENAME in the folder so its splits are stitched."""
    recordings_dir = Path(recordings_dir)
    anchor_file: Optional[Path] = None
    if recording_path:
        name = Path(str(recording_path).replace("\\", "/")).name
        cand = recordings_dir / name
        if cand.exists():
            anchor_file = cand
    if anchor_file is None:
        # Any video in the folder is enough for recording_segments to scan the whole folder.
        anchor_file = recordings_dir / "scan.mp4"
    try:
        return TimelineAligner.recording_segments(anchor_file)
    except Exception:
        return []


def _locate(epoch: float, segments) -> Optional[tuple[Path, float]]:
    for seg_start, seg_end, path in segments:
        if seg_start <= epoch <= seg_end:
            return path, epoch - seg_start
    return None


def recordings_in(recordings_dir: Path):
    """Every recording in the folder as (start epoch, end epoch, file), for placing moments with spot()."""
    return _resolve_segments(Path(recordings_dir), None)


def round_start(iso: Optional[str]) -> Optional[float]:
    """A stored round time (local ISO, see TimelineAligner) as epoch seconds."""
    return _local_epoch(iso)


def spot(started: Optional[float], t: float, segments, lead: float = 5.0) -> Optional[tuple[Path, float]]:
    """(recording, seconds into it) for a moment `t` seconds into a round that started at `started`, `lead` seconds
    early so the lead-up is in view. None when the round's start isn't known exactly or no recording covers it."""
    if started is None:
        return None
    at = _locate(started + max(0.0, t - lead), segments)
    return at if at is not None else _locate(started + t, segments)


def build_vod_index(match: Any, round_times: Optional[dict], recordings_dir: Path,
                    events: Optional[dict] = None, ours: Optional[set[str]] = None,
                    display: Optional[dict[str, str]] = None, name_of=None,
                    all_kills: bool = False) -> dict[str, Any]:
    """Jump points into the VOD for a match. Returns:
        {found, reason, video, approx_any, moments:[...]}
    where each moment is {round, side, outcome, kind, label, clock, file, offset_sec, offset_hms, approx}.
    kinds: 'round' (round start), 'your_death', 'your_kill', 'plant', 'defuse'. `ours`/`display` name which
    usernames are the host's team and how to show them; with no `ours`, every death/kill is listed.
    `name_of(round_number, raw_username) -> str`, when given, decides how a player is shown (so the caller can
    render enemies by operator and teammates as 'operator - username'); otherwise `display` / the raw name is
    used."""
    events = events or {}
    display = display or {}
    norm_ours = {str(n).strip().lower() for n in ours} if ours else None

    segments = _resolve_segments(recordings_dir, getattr(match, "recording_path", None))
    if not segments:
        return {"found": False, "reason": "no recordings found in the folder", "moments": [],
                "video": None, "approx_any": False}

    starts = round_start_epochs(match, round_times, events)
    if not starts:
        return {"found": False, "reason": "no round timestamps for this match", "moments": [],
                "video": None, "approx_any": False}

    meta = {int(getattr(r, "round_number", 0)):
            {"side": getattr(r, "side", None), "outcome": getattr(r, "outcome", None),
             "site": getattr(r, "site", "") or ""}
            for r in getattr(match, "rounds", []) or []}

    def shown(rn: int, name: str) -> str:
        if name_of is not None:
            try:
                out = name_of(rn, name)
                if out:
                    return out
            except Exception:
                pass
        return display.get(str(name).strip().lower(), name)

    moments: list[dict] = []
    files_used: set[str] = set()
    approx_any = False

    for rn in sorted(starts):
        start_epoch, approx = starts[rn]
        m = meta.get(rn, {})
        loc = _locate(start_epoch, segments)
        if loc is None:
            continue  # round falls outside any recording (e.g. recording started late)
        file, off = loc
        files_used.add(file.name)
        approx_any = approx_any or approx

        def add(kind: str, t: Optional[float], label: str, is_approx: bool):
            pos_epoch = start_epoch + (t or 0.0)
            l2 = _locate(pos_epoch, segments)
            if l2 is None:
                return
            f2, o2 = l2
            files_used.add(f2.name)
            moments.append({
                "round": rn, "side": m.get("side"), "outcome": m.get("outcome"), "site": m.get("site"),
                "kind": kind, "label": label, "clock": _clock(t) if t is not None else "",
                "file": f2.name, "offset_sec": round(o2, 1), "offset_hms": _hms(o2),
                "approx": is_approx,
            })

        add("round", 0.0, f"Round {rn} start", approx)

        ev = events.get(rn, {})
        revenge = stored_trades(ev.get("kills")).revenge
        for i, k in enumerate(ev.get("kills") or []):
            killer, victim = k.get("killer"), k.get("victim")
            t = k.get("t")
            k_is_ours = norm_ours is None or (str(killer).strip().lower() in norm_ours)
            v_is_ours = norm_ours is None or (str(victim).strip().lower() in norm_ours)
            tags = []
            if k.get("opening"):
                tags.append("opening")
            if k.get("headshot"):
                tags.append("HS")
            if i in revenge:
                tags.append("trade")
            suffix = (" · " + ", ".join(tags)) if tags else ""
            if all_kills:
                # The full kill feed, from the replay: every kill, chronological, both teams.
                kind = "your_kill" if k_is_ours and norm_ours is not None else \
                       "your_death" if v_is_ours and norm_ours is not None else "kill"
                add(kind, t, f"{shown(rn, killer)} killed {shown(rn, victim)}{suffix}", approx)
            elif v_is_ours and (norm_ours is None or not k_is_ours):
                add("your_death", t, f"{shown(rn, victim)} died — {shown(rn, killer)}{suffix}", approx)
            elif k_is_ours:
                add("your_kill", t, f"{shown(rn, killer)} killed {shown(rn, victim)}{suffix}", approx)

        if ev.get("plant_completed"):
            pc = ev.get("plant_clock")
            add("plant", _plant_t(ev), f"Plant{(' ' + pc) if pc else ''}", approx)
        if ev.get("bomb_defused"):
            add("defuse", None, "Defuse", approx)

    video = sorted(files_used)
    return {"found": True, "reason": "", "video": video, "approx_any": approx_any, "moments": moments}


def _plant_t(ev: dict) -> Optional[float]:
    """Best seconds-since-prep for a completed plant: the planter's last-known action time if the kills
    don't pin it. plant_clock is a round-clock string, so we only have it as a label, not an offset —
    fall back to the last kill time so the jump lands in the right neighbourhood."""
    kills = ev.get("kills") or []
    return max((k.get("t") or 0.0) for k in kills) if kills else None
