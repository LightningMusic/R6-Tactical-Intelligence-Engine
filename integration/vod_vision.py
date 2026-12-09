"""
integration/vod_vision.py

Replay-wipe resilience: reconstruct a match's stats from the game VOD when the .rec replay is gone (Ubisoft
wipes replays every season/patch). The host already records their POV (R6_Game scene), so the data is on
disk as video — this reads the END-OF-ROUND SCOREBOARD out of that video with a LOCAL vision model (a VLM
served by the host's own Ollama), so nothing leaves the machine and there's no per-match cost.

Pipeline:
  1. grab candidate frames from the VOD with ffmpeg (every N seconds, or near known round-ends);
  2. ask the local VLM, per frame, "is this the scoreboard? if so read it" -> JSON;
  3. keep the frames it recognised, merge them into one match record (the latest/highest-scored scoreboard
     is the match's final state), with a confidence from how many frames agreed.

Only the VLM read itself needs a downloaded model and tuning against real frames; everything here — frame
extraction, the Ollama call, JSON parsing, and the merge — is deterministic and unit-tested. `reconstruct_
from_vod` takes an injectable `read_fn` so the orchestration is testable without a model.

This is a FALLBACK. A real .rec parse is always richer (positions, gadgets, per-event timing); this recovers
the scoreboard-level record (per-player kills/deaths/operator and the round score) so a wiped replay no
longer means a lost match.
"""
from __future__ import annotations

import base64
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Optional

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
# What the VLM is asked to return. Kept small and strict so a weak local model has the best chance.
_PROMPT = (
    "This is a frame from a Rainbow Six Siege match (a player's POV recording). "
    "If it shows the round scoreboard (the list of all players with their kills/deaths and operators), "
    "respond with ONLY a JSON object:\n"
    '{"scoreboard": true, "our_score": <int>, "their_score": <int>, '
    '"players": [{"name": "<text>", "kills": <int>, "deaths": <int>, "assists": <int>, '
    '"operator": "<text>", "team": "<blue|orange|unknown>"}]}\n'
    'If this frame is NOT a scoreboard, respond with ONLY: {"scoreboard": false}\n'
    "Do not add any text outside the JSON."
)


# A richer read than the scoreboard alone: the always-on HUD (score, round, our operators) + the kill feed
# (bottom-right, lingers a few seconds per kill). The kill feed is what lets a match be rebuilt even when the
# full Tab scoreboard never shows — which in a POV recording is most of the time.
_FRAME_PROMPT = (
    "This is a frame from a Rainbow Six Siege match (a player's POV recording). Return ONLY a JSON object of "
    "what is visible, nothing else:\n"
    "{\n"
    '  "scoreboard": true|false,   // true ONLY if the full player list with kills/deaths is on screen\n'
    '  "our_score": <int|null>,    // left/blue team score in the top bar\n'
    '  "their_score": <int|null>,  // right/red team score in the top bar\n'
    '  "round": <int|null>,\n'
    '  "players": [{"name":"<text>","kills":<int>,"deaths":<int>,"operator":"<text>","team":"blue|orange"}],'
    "  // only when scoreboard is true, else []\n"
    '  "killfeed": [{"killer":"<text>","victim":"<text>","headshot":true|false,"killer_team":"blue|orange"}]'
    "  // kill-feed lines currently shown (bottom-right), newest first; [] if none\n"
    "}\n"
    "Read names and numbers exactly. No text outside the JSON."
)


def _find_ffmpeg() -> Optional[Path]:
    from integration.whisper_transcriber import _find_ffmpeg as f
    return f()


def video_duration_sec(vod_path: Path) -> Optional[float]:
    """Length of the VOD in seconds via ffprobe/ffmpeg, or None."""
    import shutil
    ffprobe = shutil.which("ffprobe")
    try:
        if ffprobe:
            out = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration",
                                  "-of", "default=nokey=1:noprint_wrappers=1", str(vod_path)],
                                 capture_output=True, text=True, timeout=30, creationflags=_CREATE_NO_WINDOW)
            return float(out.stdout.strip())
    except Exception:
        pass
    return None


def grab_frame(vod_path: Path, at_sec: float, out_path: Path) -> Optional[Path]:
    """One frame at `at_sec` seconds into the VOD, written as PNG. ffmpeg `-ss` before `-i` is the fast seek."""
    ff = _find_ffmpeg()
    if ff is None:
        return None
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run([str(ff), "-nostdin", "-y", "-ss", f"{max(0.0, at_sec):.3f}", "-i", str(vod_path),
                        "-frames:v", "1", "-q:v", "3", str(out_path)],
                       check=True, capture_output=True, timeout=60, creationflags=_CREATE_NO_WINDOW)
        return out_path if out_path.exists() else None
    except Exception:
        return None


def grab_frames(vod_path: Path, out_dir: Path, interval_sec: float = 20.0,
                at_seconds: Optional[list[float]] = None) -> list[tuple[float, Path]]:
    """(timestamp, frame_path) for sampled frames. Uses explicit `at_seconds` when given (e.g. a few seconds
    after each known round end from a partial replay), else samples every `interval_sec` across the VOD."""
    out_dir = Path(out_dir)
    if at_seconds is None:
        dur = video_duration_sec(vod_path) or 0.0
        if dur <= 0:
            return []
        at_seconds = [t for t in _frange(interval_sec, dur, interval_sec)]
    frames: list[tuple[float, Path]] = []
    for i, t in enumerate(at_seconds):
        p = grab_frame(vod_path, t, out_dir / f"frame_{i:04d}_{int(t)}.png")
        if p is not None:
            frames.append((float(t), p))
    return frames


def _frange(start: float, stop: float, step: float):
    t = start
    while t < stop:
        yield t
        t += step


def parse_scoreboard_json(text: str) -> Optional[dict]:
    """Pull a scoreboard dict out of a VLM's reply, tolerating markdown fences and stray prose. Returns the
    parsed dict only when it's a scoreboard with at least one player; None for 'not a scoreboard' or junk."""
    if not text:
        return None
    s = text.strip()
    # strip ```json ... ``` fences
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s, flags=re.IGNORECASE | re.MULTILINE).strip()
    obj = None
    try:
        obj = json.loads(s)
    except Exception:
        m = re.search(r"\{.*\}", s, flags=re.DOTALL)   # first {...} block
        if m:
            try:
                obj = json.loads(m.group(0))
            except Exception:
                return None
    if not isinstance(obj, dict) or not obj.get("scoreboard"):
        return None
    players = []
    for p in obj.get("players") or []:
        if not isinstance(p, dict):
            continue
        name = str(p.get("name") or "").strip()
        if not name:
            continue
        players.append({
            "name": name,
            "kills": _int(p.get("kills")), "deaths": _int(p.get("deaths")),
            "assists": _int(p.get("assists")), "operator": str(p.get("operator") or "").strip(),
            "team": str(p.get("team") or "unknown").strip().lower(),
        })
    if not players:
        return None
    return {"our_score": _int(obj.get("our_score")), "their_score": _int(obj.get("their_score")),
            "players": players}


def _int(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def read_scoreboard(image_path: Path, model: str, ollama_url: str = DEFAULT_OLLAMA_URL,
                    timeout: float = 120.0) -> Optional[dict]:
    """Ask a local Ollama VLM to read one frame. Returns the parsed scoreboard dict, or None (not a
    scoreboard / model unreachable). Never raises."""
    if not model:
        return None
    try:
        import requests
        b64 = base64.b64encode(Path(image_path).read_bytes()).decode("ascii")
        r = requests.post(f"{ollama_url.rstrip('/')}/api/generate",
                          json={"model": model, "prompt": _PROMPT, "images": [b64],
                                "stream": False, "options": {"temperature": 0.0}},
                          timeout=timeout)
        r.raise_for_status()
        return parse_scoreboard_json(r.json().get("response", ""))
    except Exception as e:                                           # noqa: BLE001
        print(f"[VODVision] scoreboard read failed for {Path(image_path).name}: {e}")
        return None


def _extract_json(text: str) -> Optional[dict]:
    if not text:
        return None
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE | re.MULTILINE).strip()
    try:
        obj = json.loads(s)
    except Exception:
        m = re.search(r"\{.*\}", s, flags=re.DOTALL)
        if not m:
            return None
        try:
            obj = json.loads(m.group(0))
        except Exception:
            return None
    return obj if isinstance(obj, dict) else None


def parse_frame_json(text: str) -> Optional[dict]:
    """A full frame read: the HUD (score/round), the scoreboard (if shown), and the kill feed. Returns a
    normalised dict, or None if nothing usable parsed."""
    obj = _extract_json(text)
    if obj is None:
        return None
    players = []
    for p in obj.get("players") or []:
        if isinstance(p, dict) and str(p.get("name") or "").strip():
            players.append({"name": str(p["name"]).strip(), "kills": _int(p.get("kills")),
                            "deaths": _int(p.get("deaths")), "assists": _int(p.get("assists")),
                            "operator": str(p.get("operator") or "").strip(),
                            "team": str(p.get("team") or "unknown").strip().lower()})
    feed = []
    for f in obj.get("killfeed") or []:
        if isinstance(f, dict) and str(f.get("killer") or "").strip() and str(f.get("victim") or "").strip():
            feed.append({"killer": str(f["killer"]).strip(), "victim": str(f["victim"]).strip(),
                         "headshot": bool(f.get("headshot")),
                         "killer_team": str(f.get("killer_team") or "").strip().lower()})
    out = {
        "scoreboard": bool(obj.get("scoreboard")) and bool(players),
        "our_score": _int_or_none(obj.get("our_score")), "their_score": _int_or_none(obj.get("their_score")),
        "round": _int_or_none(obj.get("round")), "players": players, "killfeed": feed,
    }
    # nothing usable at all?
    if not (out["scoreboard"] or out["killfeed"] or out["our_score"] is not None):
        return None
    return out


def _int_or_none(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def read_frame(image_path: Path, model: str, ollama_url: str = DEFAULT_OLLAMA_URL,
               timeout: float = 120.0) -> Optional[dict]:
    """Full read of one frame (HUD + scoreboard + kill feed) via the local VLM. None on failure."""
    if not model:
        return None
    try:
        import requests
        b64 = base64.b64encode(Path(image_path).read_bytes()).decode("ascii")
        r = requests.post(f"{ollama_url.rstrip('/')}/api/generate",
                          json={"model": model, "prompt": _FRAME_PROMPT, "images": [b64],
                                "stream": False, "options": {"temperature": 0.0}},
                          timeout=timeout)
        r.raise_for_status()
        return parse_frame_json(r.json().get("response", ""))
    except Exception as e:                                           # noqa: BLE001
        print(f"[VODVision] frame read failed for {Path(image_path).name}: {e}")
        return None


def merge_killfeed(frames: list[dict]) -> list[dict]:
    """Dedupe kill-feed lines seen across sampled frames (the same kill lingers on screen for a few seconds,
    so it shows up in neighbouring frames). Keeps first-seen order. Returns [{killer, victim, headshot}]."""
    seen: set = set()
    out: list[dict] = []
    for fr in frames:
        for k in (fr or {}).get("killfeed") or []:
            key = (str(k.get("killer", "")).strip().lower(), str(k.get("victim", "")).strip().lower())
            if key == ("", "") or key in seen:
                continue
            seen.add(key)
            out.append({"killer": k.get("killer"), "victim": k.get("victim"),
                        "headshot": bool(k.get("headshot")), "killer_team": k.get("killer_team")})
    return out


def merge_scoreboards(boards: list[dict]) -> Optional[dict]:
    """The match's final scoreboard, assembled from the frames that show it. The final board is the highest
    total score (the last round). A single frame can clip a row off the top/bottom, so players are UNIONED by
    name across every frame that shows that final score — reading all 10 even when no one frame had them all."""
    if not boards:
        return None

    def total(b):
        return _int(b.get("our_score")) + _int(b.get("their_score"))

    best = max(boards, key=total)
    final_total = total(best)
    seen: dict[str, dict] = {}
    for b in sorted((x for x in boards if total(x) == final_total), key=total, reverse=True):
        for p in b.get("players") or []:
            key = str(p.get("name", "")).strip().lower()
            if key and key not in seen:
                seen[key] = p
    out = dict(best)
    out["players"] = list(seen.values()) or (best.get("players") or [])
    out["frames_read"] = len(boards)
    out["confidence"] = "high" if len(boards) >= 3 else "medium" if len(boards) == 2 else "low"
    return out


def reconstruct_from_vod(vod_path: Path, model: str, out_dir: Path,
                         ollama_url: str = DEFAULT_OLLAMA_URL, interval_sec: float = 20.0,
                         at_seconds: Optional[list[float]] = None,
                         read_fn: Optional[Callable[[Path], Optional[dict]]] = None,
                         max_frames: int = 60) -> dict:
    """Reconstruct a match's scoreboard-level record from the VOD. `read_fn(frame_path) -> dict|None` is
    injectable for testing; by default it calls the local VLM. Returns
    {found, reason, frames_tried, frames_recognised, record}."""
    vod_path = Path(vod_path)
    if not vod_path.exists():
        return {"found": False, "reason": f"VOD not found: {vod_path}", "frames_tried": 0,
                "frames_recognised": 0, "record": None}
    if read_fn is None:
        if not model:
            return {"found": False, "reason": "no local vision model configured (set vod_vision_model)",
                    "frames_tried": 0, "frames_recognised": 0, "record": None}
        read_fn = lambda p: read_scoreboard(p, model, ollama_url)

    # Spread the frame budget across the WHOLE VOD (the scoreboard only shows for a few seconds per round,
    # so we'd rather sample thinly over the whole match than densely over just the start).
    if at_seconds is None:
        dur = video_duration_sec(vod_path) or 0.0
        if dur > 0:
            step = max(interval_sec, dur / max_frames)
            at_seconds = list(_frange(step, dur, step))

    frames = grab_frames(vod_path, out_dir, interval_sec=interval_sec, at_seconds=at_seconds)
    if not frames:
        return {"found": False, "reason": "could not grab frames from the VOD (ffmpeg?)",
                "frames_tried": 0, "frames_recognised": 0, "record": None}
    frames = frames[:max_frames]

    boards = []
    for _t, path in frames:
        board = read_fn(path)
        if board:
            boards.append(board)
    record = merge_scoreboards(boards)
    return {"found": record is not None,
            "reason": "" if record else "no scoreboard frames recognised in the VOD",
            "frames_tried": len(frames), "frames_recognised": len(boards), "record": record}


def _sample_biased_to_end(start: float, end: float, n: int) -> list[float]:
    """n timestamps across [start, end], heavily weighted to the very end — the match-end summary board (the
    one place the full 10-player board reliably shows) lives in the last few seconds, and it shows for several
    seconds, so clustering frames there catches it in 2-3 frames for merge_scoreboards to union into all 10."""
    if end <= start or n <= 0:
        return [start]
    n = max(3, int(n))
    span = end - start
    across_n = max(2, n * 2 // 5)          # ~40% spread across the match (catches round-end boards)
    tail_n = n - across_n                  # ~60% packed into the last stretch (the match-end summary)
    across = [start + span * i / (across_n - 1) for i in range(across_n)]
    tail0 = end - min(60.0, span * 0.1)    # last ~60s (or 10% of a short match)
    tail = [tail0 + (end - tail0) * i / (tail_n - 1 if tail_n > 1 else 1) for i in range(tail_n)]
    return sorted(set(round(t, 1) for t in across + tail))


def recover_match_from_vod(match: Any, round_times: Optional[dict], recordings_dir: Path, model: str,
                           ollama_url: str = DEFAULT_OLLAMA_URL, events: Optional[dict] = None,
                           read_fn: Optional[Callable[[Path], Optional[dict]]] = None,
                           out_dir: Optional[Path] = None, max_frames: int = 24) -> dict:
    """Reconstruct a match's scoreboard from its own VOD, using analysis.vod_index to find the VOD file and
    the match's time window, then sampling that window (weighted to the end) rather than the whole recording.
    `read_fn` is injectable for tests; otherwise the local VLM reads each frame."""
    from analysis.vod_index import build_vod_index
    import tempfile

    recordings_dir = Path(recordings_dir)
    idx = build_vod_index(match, round_times, recordings_dir, events=events)
    if not idx.get("found"):
        return {"found": False, "reason": idx.get("reason") or "no VOD for this match",
                "frames_tried": 0, "frames_recognised": 0, "record": None}
    rounds = [m for m in idx["moments"] if m["kind"] == "round"]
    if not rounds:
        return {"found": False, "reason": "could not place this match in the VOD",
                "frames_tried": 0, "frames_recognised": 0, "record": None}

    vod_file = rounds[0]["file"]
    start = float(rounds[0]["offset_sec"])
    # last round start + a full round, so the last round's end + the match-end summary are inside the window
    end = float(rounds[-1]["offset_sec"]) + 230.0
    at_seconds = _sample_biased_to_end(start, end, max_frames)

    vod_path = recordings_dir / vod_file
    out_dir = Path(out_dir) if out_dir else Path(tempfile.mkdtemp(prefix="r6vodvision_"))
    res = reconstruct_from_vod(vod_path, model, out_dir, ollama_url=ollama_url,
                               at_seconds=at_seconds, read_fn=read_fn, max_frames=max_frames)
    res["vod"] = vod_file
    res["window"] = [round(start, 1), round(end, 1)]
    return res


def reconstruct_settings():
    """(model, ollama_url) for the VOD-vision fallback, from the app settings. model is '' when off."""
    try:
        from app.config import settings
        return settings.VOD_VISION_MODEL, settings.VOD_VISION_OLLAMA_URL
    except Exception:
        return "", DEFAULT_OLLAMA_URL


def model_available(url: str, model: str, timeout: float = 20.0) -> bool:
    """Is `model` served at this Ollama URL right now?"""
    if not model:
        return False
    try:
        import requests
        data = requests.get(url.rstrip("/") + "/api/tags", timeout=timeout).json()
        return model in {m.get("name", "") for m in (data.get("models") or [])}
    except Exception:
        return False


def _find_ollama_exe() -> Optional[Path]:
    """A modern Ollama binary able to RUN a current VLM. The app's configured exe may be an older bundled
    one, so prefer PATH / the standard Windows install, then fall back to the configured path."""
    import os
    import shutil
    found = shutil.which("ollama")
    if found:
        return Path(found)
    cands = [Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe",
             Path(r"C:\Program Files\Ollama\ollama.exe")]
    try:
        from app.config import OLLAMA_EXE
        cands.append(Path(OLLAMA_EXE))
    except Exception:
        pass
    for c in cands:
        try:
            if c and c.exists():
                return c
        except Exception:
            pass
    return None


def ensure_vision_ollama(model: str, url: str = DEFAULT_OLLAMA_URL, models_dir: Optional[Path] = None,
                         port: int = 11435, wait_sec: int = 30) -> tuple[Optional[str], str]:
    """Make sure an Ollama serving `model` is reachable, and return (url, ''). Tries the configured url first;
    otherwise starts a modern Ollama against the R6Analyzer models dir (where the model lives) on a side port,
    so it coexists with any system Ollama already on 11434. Returns (None, reason) if it can't."""
    import os
    import time
    if not model:
        return None, "no vision model configured (set it in Settings → AI/Models)"
    if model_available(url, model, timeout=5):
        return url, ""

    if models_dir is None:
        try:
            from app.config import OLLAMA_MODELS
            models_dir = OLLAMA_MODELS
        except Exception:
            return None, "could not locate the Ollama models directory"

    side = f"http://127.0.0.1:{port}"
    if model_available(side, model, timeout=3):
        return side, ""

    exe = _find_ollama_exe()
    if exe is None:
        return None, "no Ollama program found to serve the vision model"
    try:
        env = os.environ.copy()
        env["OLLAMA_MODELS"] = str(models_dir)
        env["OLLAMA_HOST"] = f"127.0.0.1:{port}"
        subprocess.Popen([str(exe), "serve"], env=env, creationflags=_CREATE_NO_WINDOW,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        return None, f"could not start the vision Ollama: {e}"
    for _ in range(wait_sec):
        if model_available(side, model, timeout=3):
            return side, ""
        time.sleep(1)
    return None, f"the vision model '{model}' is not available (is it in {models_dir}?)"
