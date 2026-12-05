from __future__ import annotations

import importlib.util
import json
import math
import sys
import wave
from pathlib import Path

import numpy as np
import pytest

from media_studio.audio import AudioError, analyze_rhythm
from media_studio.cli import main

NEEDS_LIBROSA = pytest.mark.skipif(
    importlib.util.find_spec("librosa") is None, reason="librosa not installed"
)

CLICK_BPM = 120.0
CLICK_INTERVAL = 0.5  # seconds between clicks (120 BPM)
CLICK_DURATION = 4.0
SAMPLE_RATE = 44100


def _write_click_wav(path: Path) -> None:
    """Write a 4 s 120 BPM click track: 30 ms 1000 Hz burst every 0.5 s over a
    quiet 440 Hz sine bed, 44100 Hz mono 16-bit."""
    n = int(CLICK_DURATION * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    signal = 0.05 * np.sin(2 * np.pi * 440.0 * t)  # quiet bed
    click_n = int(0.030 * SAMPLE_RATE)
    click_t = np.arange(click_n) / SAMPLE_RATE
    click = np.sin(2 * np.pi * 1000.0 * click_t) * np.hanning(click_n)
    start = 0.0
    while start < CLICK_DURATION:
        i = int(start * SAMPLE_RATE)
        end = min(i + click_n, n)
        signal[i:end] += click[: end - i]
        start += CLICK_INTERVAL
    peak = float(np.max(np.abs(signal)))
    if peak > 0:
        signal = signal / peak * 0.9
    pcm = (signal * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm.tobytes())


@NEEDS_LIBROSA
def test_analyze_rhythm_requires_librosa(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setitem(sys.modules, "librosa", None)
    audio_file = tmp_path / "x.wav"
    audio_file.write_bytes(b"RIFF....WAVE")
    with pytest.raises(AudioError, match=r"librosa"):
        analyze_rhythm(audio_file)


@NEEDS_LIBROSA
def test_analyze_rhythm_click_track(tmp_path: Path):
    wav = tmp_path / "click.wav"
    _write_click_wav(wav)
    result = analyze_rhythm(wav)
    assert 0.9 <= result["bpm"] / CLICK_BPM <= 1.1 or 3.5 <= len(result["beats"]) <= 9
    assert len(result["downbeats"]) <= len(result["beats"])
    assert len(result["downbeats"]) == math.ceil(len(result["beats"]) / 4)
    assert set(result["downbeats"]) <= set(result["beats"])
    assert abs(result["duration"] - CLICK_DURATION) < 0.2
    assert len(result["sections"]) >= 1
    for value in result["beats"] + result["energy"] + result["downbeats"]:
        assert type(value) is float
    assert len(result["beat_details"]) == len(result["beats"])
    assert all(d["character"] in ("heavy", "mid", "light") for d in result["beat_details"])
    assert isinstance(result["phrase_boundaries"], list)


@NEEDS_LIBROSA
def test_beats_json_roundtrip(tmp_path: Path):
    wav = tmp_path / "click.wav"
    _write_click_wav(wav)
    result = analyze_rhythm(wav)
    json.dumps(json.loads(json.dumps(result)))


@NEEDS_LIBROSA
def test_cli_beats_writes_json(tmp_path: Path):
    wav = tmp_path / "click.wav"
    _write_click_wav(wav)
    out = tmp_path / "out" / "beats.json"
    code = main(["video", "beats", str(wav), "--out", str(out)])
    assert code == 0
    assert out.is_file()
    data = json.loads(out.read_text())
    assert {"bpm", "beats", "downbeats", "energy", "sections"} <= set(data.keys())


def _write_double_time_48khz_wav(path: Path, bpm: float = 161.5, duration: float = 10.0) -> None:
    """Write a 48 kHz accented double-time click track (every 2nd beat accented)."""
    sr = 48000
    n = int(duration * sr)
    t = np.arange(n) / sr
    signal = 0.02 * np.sin(2 * np.pi * 220.0 * t)
    click_n = int(0.025 * sr)
    click_t = np.arange(click_n) / sr
    click = np.sin(2 * np.pi * 1000.0 * click_t) * np.hanning(click_n)
    interval = 60.0 / bpm
    pos = 0.0
    idx = 0
    while pos < duration:
        i = int(pos * sr)
        end = min(i + click_n, n)
        amp = 1.0 if (idx % 2 == 0) else 0.55
        signal[i:end] += amp * click[: end - i]
        pos += interval
        idx += 1
    peak = float(np.max(np.abs(signal)))
    if peak > 0:
        signal = signal / peak * 0.9
    pcm = (signal * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sr)
        wav.writeframes(pcm.tobytes())


@NEEDS_LIBROSA
def test_analyze_rhythm_matches_media_mcp_on_double_time_track(tmp_path: Path):
    import librosa

    wav = tmp_path / "double-time-161.5.wav"
    _write_double_time_48khz_wav(wav, bpm=161.5, duration=10.0)

    result = analyze_rhythm(wav)

    y_ref, sr_ref = librosa.load(str(wav), sr=22050, mono=True)
    onset_env = librosa.onset.onset_strength(y=y_ref, sr=sr_ref)
    ref_tempo, _ = librosa.beat.beat_track(onset_envelope=onset_env, sr=sr_ref)
    expected_bpm = round(float(np.ravel(ref_tempo)[0]), 2)

    assert 150.0 <= result["bpm"] <= 172.0
    assert result["bpm"] == pytest.approx(expected_bpm, abs=0.5)
