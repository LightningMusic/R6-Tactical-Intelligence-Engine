"""Tests for the comms-audio silence check (integration/whisper_transcriber).

On 2026-12-11 two whole matches of comms were pure digital silence (-91 dBFS) and nothing said
so. Whisper then produced a 59-word "transcript" of six speakers out of that nothing, which read
as real team-communication data. A hallucinated transcript is worse than an empty one, so silence
has to be measured and announced rather than inferred from a thin word count.
"""
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from integration import whisper_transcriber as WT


def _fake_ffmpeg(monkeypatch, stderr: str, fail=False):
    def run(cmd, **kw):
        if fail:
            raise OSError("ffmpeg missing")
        return NS(stderr=stderr, stdout="", returncode=0)
    monkeypatch.setattr(WT.subprocess, "run", run)


def test_peak_is_read_from_volumedetect(monkeypatch):
    _fake_ffmpeg(monkeypatch, "[Parsed_volumedetect_0 @ 0x1] max_volume: -14.1 dB\n")
    assert WT.audio_peak_db(Path("ffmpeg"), Path("clip.m4a")) == pytest.approx(-14.1)


def test_pure_digital_silence_is_detected(monkeypatch):
    """-91.0 dB is ffmpeg's floor: the exact value both silent matches reported."""
    _fake_ffmpeg(monkeypatch, "mean_volume: -91.0 dB\nmax_volume: -91.0 dB\n")
    assert WT.audio_peak_db(Path("ffmpeg"), Path("c.m4a")) == pytest.approx(-91.0)
    assert WT.is_silent(Path("ffmpeg"), Path("c.m4a")) is True


def test_real_speech_is_not_silent(monkeypatch):
    _fake_ffmpeg(monkeypatch, "mean_volume: -63.7 dB\nmax_volume: -14.1 dB\n")
    assert WT.is_silent(Path("ffmpeg"), Path("c.m4a")) is False, \
        "a quiet session with real peaks is not a dead device"


def test_a_quiet_but_audible_clip_sits_above_the_threshold(monkeypatch):
    """A faint but real peak must pass: the point is to catch dead devices, not quiet teams."""
    _fake_ffmpeg(monkeypatch, "max_volume: -45.0 dB\n")
    assert WT.is_silent(Path("ffmpeg"), Path("c.m4a")) is False
    assert -45.0 > WT.SILENT_PEAK_DB, "the threshold must sit below a faint-but-real peak"


def test_the_threshold_is_between_real_speech_and_digital_silence():
    """Both measured cases from 2026-12-11 must fall on the right side of it."""
    assert -91.0 <= WT.SILENT_PEAK_DB, "pure silence is caught"
    assert WT.SILENT_PEAK_DB < -14.1, "the one match with real sound is not flagged"


def test_the_last_max_volume_wins(monkeypatch):
    """ffmpeg prints one per input; the summary for the clip is the final line."""
    _fake_ffmpeg(monkeypatch, "max_volume: -91.0 dB\nmax_volume: -8.0 dB\n")
    assert WT.audio_peak_db(Path("ffmpeg"), Path("c.m4a")) == pytest.approx(-8.0)


def test_unmeasurable_is_none_not_false(monkeypatch):
    """None must never be reported as "fine" -- an unmeasured clip is unknown, not healthy."""
    _fake_ffmpeg(monkeypatch, "", fail=True)
    assert WT.audio_peak_db(Path("ffmpeg"), Path("c.m4a")) is None
    assert WT.is_silent(Path("ffmpeg"), Path("c.m4a")) is None


def test_garbled_output_does_not_raise(monkeypatch):
    _fake_ffmpeg(monkeypatch, "max_volume: not-a-number dB\n")
    assert WT.audio_peak_db(Path("ffmpeg"), Path("c.m4a")) is None


# ── the LMG band (scripts/fire_by_class.py) ───────────────────────────────────────────


def test_lmg_magazines_are_no_longer_thrown_away():
    """MAG_TRUST stops at 32, so a 100-round box was discarded and every LMG round vanished from
    the weapon-class table. He would run an LMG on every operator that has one, so those are
    exactly the rounds that must be measured."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "fire_by_class", Path(__file__).resolve().parent.parent / "scripts" / "fire_by_class.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    assert mod.band_of(100) == "90+   LMG (100-round box)", "the 6P41 / M249 box magazine"
    assert mod.band_of(31) == "26-32 assault rifle"
    assert mod.band_of(21) == "12-21 DMR / SMG"
    assert mod.band_of(11) == "<=11  DMR / slug shotgun"
    assert mod.band_of(200) is None, "above any real magazine"
    assert mod.band_of(0) is None
    assert mod.band_of(None) is None
    assert mod.band_of("x") is None

    from integration.shots import MAG_TRUST
    assert 100 not in MAG_TRUST, "MAG_TRUST must stay narrow: it guards the reload threshold"


def test_known_loaded_misreads_are_never_called_an_lmg():
    """THE REGRESSION. The first LMG band was "33 and up", which swallowed the 80/70/41/35 misreads
    that MAG_TRUST exists to exclude: three Frost rounds reading 35 came out labelled LMG and would
    have been reported as his best weapon class, on a gun Frost does not have."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "fire_by_class", Path(__file__).resolve().parent.parent / "scripts" / "fire_by_class.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    for junk in (35, 41, 70, 80):
        assert mod.band_of(junk) is None, f"{junk} is a `loaded` misread, not a magazine"
        assert mod.plausible_mag(junk) is None
    # 80/81-round LMGs collide with the 80 misread and are deliberately left unclassified
    assert mod.band_of(81) is None, "cannot be told from a misread by capacity alone"
