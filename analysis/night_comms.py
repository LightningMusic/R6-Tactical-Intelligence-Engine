"""
The night report's comms (roadmap step 12): transcribe a night's OBS recording track by track and put each line on
the PC clock, so it can sit next to the stats.cc deaths and rounds.

Track layout of the recordings (integration/obs_controller.py, since 030aeac): track 1 a full mix, 2 his mic, 3
Discord, 4 the game. Track 4 is really desktop audio: it also carries Discord and his monitored mic (measured on
2026-12-21: 744 of 922 lines were copies), so its lines are kept only where their words are mostly absent from tracks
2 and 3 nearby: what is left is the randoms' in-game voice and the game's own voice lines. A recording with one
track is transcribed as the mix.

Transcription is heavy (large-v3 on the CPU, about 13 times faster than real time with VAD, so roughly 90 minutes for
a 3.5-hour night's three tracks): the tool runs it only when asked. This PC's PyAV can't open files for
faster-whisper 1.2.1, so each track goes through ffmpeg to a 16 kHz mono wav and in as a numpy array.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional

TRACKS = {1: "self", 2: "team", 3: "game"}          # audio stream index (0-based) -> role, in a four-track recording
WHO = {"self": "ELIJAH", "team": "discord", "game": "in-game", "mix": "mix"}
RAW = {"self": "self.json", "team": "team.json", "game": "game_full.json", "mix": "mix.json"}
PROMPT = ("Rainbow Six Siege comms. Callouts: drone, droning, flank, rotate, plant, defuser, site, hatch, stairs, "
          "window, roof, Thatcher, Twitch, Kaid, Flores, Brava, Lesion, Frost, Bandit, Mute, Maverick, Ash, Zofia, Ela, "
          "Valkyrie, Mira, Jager, Smoke, Thermite, Hibana, Nomad, Iana, Thorn, Azami, Solis, Sentry, Fenrir, Deimos.")
SILENT_DB = -60.0       # a track whose loudest sample is under this is silence; Whisper invents text from silence
DUP_WINDOW = 6.0        # seconds around a game-track line to look for the same words on the mic or Discord
DUP_SHARE = 0.6         # share of a game-track line's words found there that makes it a copy


@dataclass
class Line:
    t: float            # epoch seconds, PC clock
    end: float
    who: str            # self / team / game / mix
    text: str


def keep(s: dict) -> bool:
    """Drop what Whisper invents over game noise: very unsure lines, near-certain non-speech, loops."""
    return bool(s.get("text")) and s["avg_logprob"] > -1.0 and s["no_speech_prob"] < 0.6 and s["compression_ratio"] < 2.4


_words = lambda t: re.findall(r"[a-z0-9']+", t.lower())


def drop_copies(game: list[dict], others: Iterable[dict]) -> tuple[list[dict], int]:
    """Game-track segments whose words are mostly NOT on the mic or Discord track within DUP_WINDOW seconds."""
    other = [(s["start"], s["end"], set(_words(s["text"]))) for s in others]
    kept, dropped = [], 0
    for s in game:
        w = _words(s["text"])
        if not w:
            continue
        near: set[str] = set()
        for a, b, ws in other:
            if a <= s["end"] + DUP_WINDOW and b >= s["start"] - DUP_WINDOW:
                near |= ws
        if sum(x in near for x in w) / len(w) >= DUP_SHARE:
            dropped += 1
        else:
            kept.append(s)
    return kept, dropped


# ------------------------------------------------------------------------------------------------ audio and Whisper

def audio_streams(video: Path) -> int:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                          "-of", "csv=p=0", str(video)], capture_output=True, text=True, timeout=120).stdout
    return len(out.split())


def roles(video: Path) -> dict[int, str]:
    """{audio stream index: role} for this recording."""
    n = audio_streams(video)
    return dict(TRACKS) if n >= 4 else ({0: "mix"} if n else {})


def extract_wav(video: Path, stream: int, wav: Path) -> Path:
    wav.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-map", f"0:a:{stream}", "-ac", "1", "-ar",
                    "16000", "-c:a", "pcm_s16le", str(wav)], check=True, timeout=3600)
    return wav


def read_wav(wav: Path):
    import numpy as np
    with wave.open(str(wav)) as f:
        assert f.getframerate() == 16000 and f.getnchannels() == 1 and f.getsampwidth() == 2, wav
        return np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0


def peak_db(audio) -> float:
    import numpy as np
    peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
    return 20 * np.log10(peak) if peak > 0 else -120.0


def transcribe(model, audio, log: Callable[[str], None] = print) -> list[dict]:
    segs, _info = model.transcribe(audio, language="en", beam_size=5, vad_filter=True,
                                   condition_on_previous_text=False, initial_prompt=PROMPT, temperature=0.0)
    rows = []
    for s in segs:
        rows.append({"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip(),
                     "avg_logprob": round(s.avg_logprob, 3), "no_speech_prob": round(s.no_speech_prob, 3),
                     "compression_ratio": round(s.compression_ratio, 2)})
        if len(rows) % 100 == 0:
            log(f"    {len(rows)} lines, at {s.end / 60:.0f} min")
    return rows


def transcribe_recording(video: Path, start: float, out_dir: Path, model_dir: Path,
                         log: Callable[[str], None] = print) -> Path:
    """Transcribe every voice track of one recording into out_dir/<recording name>/<role>.json. A track already
    transcribed is skipped, so a stopped run picks up where it was."""
    from faster_whisper import WhisperModel
    dest = out_dir / video.stem
    dest.mkdir(parents=True, exist_ok=True)
    model = None
    for stream, role in roles(video).items():
        target = dest / RAW[role]
        if target.exists():
            log(f"  {video.name} {role}: already transcribed")
            continue
        wav = extract_wav(video, stream, dest / "audio" / f"{role}.wav")
        audio = read_wav(wav)
        db = peak_db(audio)
        if db < SILENT_DB:
            log(f"  {video.name} {role}: NO SOUND (peak {db:.0f} dBFS), not transcribed")
            target.write_text(json.dumps({"recording": str(video), "recording_start": start, "role": role,
                                          "silent": True, "peak_db": db, "segments": []}, indent=1))
            continue
        model = model or WhisperModel(str(model_dir), device="cpu", compute_type="int8")
        t0 = time.time()
        log(f"  {video.name} {role}: transcribing {len(audio) / 16000 / 60:.0f} min")
        rows = transcribe(model, audio, log)
        target.write_text(json.dumps({"recording": str(video), "recording_start": start, "role": role,
                                      "peak_db": round(db, 1), "segments": rows}, indent=1))
        log(f"  {video.name} {role}: {len(rows)} lines in {time.time() - t0:.0f} s")
    return dest


# --------------------------------------------------------------------------------------------- reading it back

def load_lines(comms_dir: Path, starts: dict[str, float]) -> tuple[list[Line], dict]:
    """Every kept line of every recording folder under comms_dir, on the PC clock, game-track copies removed.
    `starts` gives each recording's start epoch by file stem, for transcripts that don't carry one."""
    lines: list[Line] = []
    info: dict = {}
    for folder in sorted(p for p in Path(comms_dir).iterdir() if p.is_dir()):
        tracks = {}
        for role, fname in RAW.items():
            f = folder / fname
            if f.exists():
                tracks[role] = json.loads(f.read_text(encoding="utf-8"))
        if not tracks:
            continue
        start = next((t.get("recording_start") for t in tracks.values() if t.get("recording_start")), None)
        start = start if start is not None else starts.get(folder.name)
        if start is None:
            info[folder.name] = "no recording start known: skipped"
            continue
        segs = {role: [s for s in t["segments"] if keep(s)] for role, t in tracks.items()}
        if "game" in segs:
            segs["game"], dropped = drop_copies(segs["game"], segs.get("self", []) + segs.get("team", []))
            info[folder.name + " game copies dropped"] = dropped
        for role, ss in segs.items():
            info[f"{folder.name} {role}"] = len(ss)
            lines += [Line(start + s["start"], start + s["end"], role, s["text"]) for s in ss]
    lines.sort(key=lambda x: x.t)
    return lines, info


def said_between(lines: list[Line], a: float, b: float, who: Optional[set[str]] = None) -> list[Line]:
    return [x for x in lines if a <= x.t < b and (who is None or x.who in who)]
