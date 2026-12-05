"""Audio asset staging/registration for media_studio.library_bootstrap.

Purpose:
  Synthesize multi-layer 120-128 BPM CC0 BGM tracks (and, when online, download verified
  CC0/Public-Domain tracks from open music sources), synthesize 40+ distinct luxury UI /
  cinema SFX WAVs, register existing bundled ``data/sfx/*.wav``, validate all audio as
  PCM-16 48 kHz WAV, tag BGM with detected BPM, and register everything into the library
  catalog tagged ``bgm``/``audio`` and ``sfx``/``audio``.

Data & Logic Flow:
  1. ``_synth_bgm`` builds one stereo ambient/tech-pulse track (chord pad + sub-bass +
     kick/hat groove + shimmer), normalized, 32s-45s.
  2. ``_download_bgm`` (online only) queries ``search.run_search(kind="music")`` for CC0 /
     public-domain tracks, keeps those >= 30s, converts each to 48 kHz stereo PCM-16 WAV
     via ffmpeg loudnorm (-16 LUFS), up to 8 tracks.
  3. ``_stage_bgm`` stages downloaded tracks when online and always supplements with the
     5 synthesized tracks so ``bgm_count >= 5`` in both modes.
  4. ``_register_bgm`` validates each WAV, detects BPM via ``audio.analyze_rhythm``,
     registers type ``audio`` tagged ``bgm``/``cc0``/``bpm:<int>``.
  5. ``_synth_sfx`` builds one stereo SFX clip per kind (click, ping, latch, shimmer,
     riser, drop, whoosh, hud, swish, boom, chime) with a deterministic per-name seed.
  6. ``_SFX_SPECS`` lists 40+ distinct synthesized SFX; ``_stage_sfx`` writes them as
     PCM-16 stereo 48 kHz WAVs.
  7. ``_register_sfx`` registers staged SFX plus existing bundled ``data/sfx/*.wav``,
     total library SFX >= 65.
  8. ``_run_bootstrap`` orchestrates SVG, BGM, SFX, and LUT registration under a
     ``tempfile.TemporaryDirectory`` staging area, then removes it.

Key Components:
  - ``_synth_bgm``, ``_download_bgm``, ``_stage_bgm``, ``_register_bgm``: BGM pipeline.
  - ``_synth_sfx``, ``_SFX_SPECS``, ``_stage_sfx``, ``_register_sfx``: SFX pipeline.
  - ``_run_bootstrap``: category orchestration and staging cleanup.

"""

from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import urllib.request
from pathlib import Path

import numpy as np

from media_studio import library
from media_studio.audio import analyze_rhythm
from media_studio.library_bootstrap_core import (
    AUDIO,
    SAMPLE_RATE,
    _register,
    _validate_wav,
    _write_wav_pc16_stereo,
)

ONLINE_BGM_LIMIT = 8
ONLINE_BGM_MIN_DURATION = 30.0
OFFLINE_BGM_COUNT = 5


def _synth_bgm(bpm: int, duration: float, key_root: float, style: str) -> np.ndarray:
    sr = SAMPLE_RATE
    frames = int(duration * sr)
    t = np.arange(frames) / sr
    beat = 60.0 / bpm
    mix = np.zeros((frames, 2), dtype=np.float64)

    if style == "ambient":
        chords = [
            (key_root, key_root * 1.25, key_root * 1.5),
            (key_root * 1.25, key_root * 1.5, key_root * 1.75),
            (key_root * 1.5, key_root * 1.75, key_root * 2.0),
            (key_root, key_root * 1.25, key_root * 1.5),
        ]
    else:
        chords = [
            (key_root, key_root * 1.2, key_root * 1.5),
            (key_root * 1.2, key_root * 1.5, key_root * 1.875),
            (key_root * 1.5, key_root * 1.875, key_root * 2.25),
            (key_root * 1.2, key_root * 1.5, key_root * 1.875),
        ]

    for chord_index, chord in enumerate(chords):
        start = int(chord_index * (frames / len(chords)))
        end = int((chord_index + 1) * (frames / len(chords)))
        seg_t = t[start:end] - start / sr
        chord_env = np.minimum(seg_t * 2, 1.0) * np.exp(-seg_t / (beat * 2))
        chord_sig = sum(
            0.14 * np.sin(2 * np.pi * f * seg_t + (i * 0.3)) for i, f in enumerate(chord)
        )
        pad = (chord_sig * chord_env)[:, None]
        pad *= 0.5 + 0.5 * np.sin(2 * np.pi * 0.05 * seg_t)[:, None]
        mix[start:end] += pad

    bass = 0.18 * np.sin(2 * np.pi * key_root * t)
    bass *= 0.4 + 0.6 * np.sin(2 * np.pi * (bpm / 60.0 / 4) * t)
    mix += bass[:, None]

    kick_env = np.exp(-(t % beat) * 40)
    kick = 0.35 * np.sin(2 * np.pi * 60 * t) * kick_env
    hat_env = np.exp(-(t % (beat / 2)) * 120)
    hat = 0.05 * np.random.default_rng(7).normal(0, 1, frames) * hat_env
    mix[:, 0] += (kick + hat) * 0.5
    mix[:, 1] += (kick + hat) * 0.5

    shimmer = 0.04 * np.sin(2 * np.pi * 8000 * t) * np.exp(-(t % 8) * 0.8)
    mix += shimmer[:, None]

    fade = int(0.25 * sr)
    mix[:fade] *= np.linspace(0, 1, fade)[:, None]
    mix[-fade:] *= np.linspace(1, 0, fade)[:, None]

    peak = np.max(np.abs(mix))
    if peak > 0:
        mix /= peak
        mix *= 0.85
    return mix


def _download_bgm(staging: Path) -> list[Path]:
    """Download up to ONLINE_BGM_LIMIT CC0/PD music tracks >= 30s, converted to 48k WAV."""

    out_dir = staging / "bgm"
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    tried: set[str] = set()

    def _fast_fetch(url: str) -> bytes:
        req = urllib.request.Request(url, headers={"User-Agent": "media-studio/0.1"})
        with urllib.request.urlopen(req, timeout=8) as response:
            return response.read()

    try:
        from media_studio.search import run_search
    except Exception:
        return written

    for query in (
        "synthwave",
        "cyberpunk",
        "upbeat",
        "ambient",
        "cinematic",
        "electronic",
        "groove",
    ):
        if len(written) >= ONLINE_BGM_LIMIT:
            break
        try:
            outcome = run_search(
                query, kind="music", limit=15, include_unlicensed=False, fetch=_fast_fetch
            )
        except Exception:
            continue
        for cand in outcome.candidates:
            if len(written) >= ONLINE_BGM_LIMIT:
                break
            url = cand.download_url
            if not url or url in tried:
                continue
            title_low = (cand.title or "").lower()
            if any(bad in title_low for bad in ("fx sound", "sound effect", "sfx", "foley")):
                continue
            lic = (cand.license_text or "").upper()
            if not ("CC0" in lic or "PUBLIC DOMAIN" in lic or "PDM" in lic or "UNLICENSE" in lic):
                continue
            tried.add(url)
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "media-studio/0.1"})
                raw = urllib.request.urlopen(req, timeout=8).read()
            except Exception:
                continue
            raw_path = out_dir / f"bgm-raw-{len(written)}"
            raw_path.write_bytes(raw)
            wav_path = out_dir / f"bgm-online-{len(written)}.wav"
            completed = subprocess.run(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-nostats",
                    "-y",
                    "-i",
                    str(raw_path),
                    "-af",
                    "loudnorm=I=-16:TP=-1.5:LRA=11:linear=true",
                    "-ar",
                    str(SAMPLE_RATE),
                    "-ac",
                    "2",
                    "-c:a",
                    "pcm_s16le",
                    str(wav_path),
                ],
                capture_output=True,
                text=True,
            )
            raw_path.unlink(missing_ok=True)
            if completed.returncode != 0 or not wav_path.is_file():
                continue
            try:
                probe = subprocess.run(
                    [
                        "ffprobe",
                        "-v",
                        "error",
                        "-print_format",
                        "json",
                        "-show_entries",
                        "format=duration",
                        str(wav_path),
                    ],
                    capture_output=True,
                    text=True,
                )
                dur = float(json.loads(probe.stdout or "{}").get("format", {}).get("duration", 0))
            except Exception:
                dur = 0.0
            if dur < ONLINE_BGM_MIN_DURATION:
                wav_path.unlink(missing_ok=True)
                continue
            written.append(wav_path)

    return written


def _stage_bgm(staging: Path, *, online: bool) -> list[Path]:
    """Stage BGM WAVs: downloaded CC0 tracks online, always + 5 synthesized."""

    styles = ["ambient", "tech-pulse"]
    roots = [110.0, 130.81, 146.83, 164.81, 196.0]
    bpms = [120, 124, 128, 126, 122]

    written: list[Path] = []
    if online:
        written.extend(_download_bgm(staging))

    for index in range(OFFLINE_BGM_COUNT):
        style = styles[index % len(styles)]
        root = roots[index % len(roots)]
        bpm = bpms[index % len(bpms)]
        duration = 32.0 + (index % 6) * 2.5
        samples = _synth_bgm(bpm, duration, root, style)
        target = staging / "bgm" / f"bgm-{index:02d}-{style}-{bpm}bpm.wav"
        target.parent.mkdir(parents=True, exist_ok=True)
        raw_target = staging / "bgm" / f"_raw-{index:02d}.wav"
        _write_wav_pc16_stereo(raw_target, samples)
        norm = subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-nostats",
                "-y",
                "-i",
                str(raw_target),
                "-af",
                "loudnorm=I=-16:TP=-1.5:LRA=11:linear=true",
                "-ar",
                str(SAMPLE_RATE),
                "-ac",
                "2",
                "-c:a",
                "pcm_s16le",
                str(target),
            ],
            capture_output=True,
            text=True,
        )
        raw_target.unlink(missing_ok=True)
        if norm.returncode != 0 or not target.is_file():
            _write_wav_pc16_stereo(target, samples)
        written.append(target)

    return written


def _register_bgm(root, staging, signatures, report, online: bool) -> None:
    for path in _stage_bgm(staging, online=online):
        if not _validate_wav(path):
            report.errors.append(f"{path.name}: invalid WAV")
            continue
        try:
            bpm = round(float(analyze_rhythm(path).get("bpm", 124)))
        except Exception:
            bpm = 124
        tags = ["audio", "bgm", "cc0", f"bpm:{bpm}"]
        for mood in ("ambient", "tech-pulse"):
            if mood in path.stem:
                tags.extend([mood, f"mood:{mood}"])
        if path.stem.startswith("bgm-online-"):
            tags.extend(["real", "upbeat", "mood:upbeat"])
        _register(
            root,
            path,
            name=path.stem,
            type=AUDIO,
            tags=tags,
            signatures=signatures,
            report=report,
        )
    report.bgm_count = len(
        [e for e in library.load_catalog(root) if e.type == AUDIO and "bgm" in e.tags]
    )


# SFX


def _synth_sfx(name: str, duration: float, kind: str) -> np.ndarray:
    sr = SAMPLE_RATE
    frames = int(duration * sr)
    t = np.arange(frames) / sr
    rng = np.random.default_rng(
        int.from_bytes(hashlib.sha256(name.encode()).digest()[:4], "little")
    )
    sig = np.zeros(frames, dtype=np.float64)

    if kind == "click":
        env = np.exp(-t * 60)
        sig = 0.5 * np.sin(2 * np.pi * 1200 * t) * env
        sig += 0.25 * np.sin(2 * np.pi * 3500 * t) * np.exp(-t * 120)
    elif kind == "ping":
        sig = 0.45 * np.sin(2 * np.pi * 2600 * t) * np.exp(-t * 4)
        sig += 0.2 * np.sin(2 * np.pi * 5200 * t) * np.exp(-t * 8)
        sig += 0.1 * np.sin(2 * np.pi * 7800 * t) * np.exp(-t * 15)
    elif kind == "latch":
        env = np.exp(-t * 90)
        sig = 0.5 * np.sin(2 * np.pi * 900 * t) * env
        sig += 0.3 * np.sin(2 * np.pi * 2600 * t) * np.exp(-t * 200)
    elif kind == "shimmer":
        freq = 2000 + 6000 * t
        sig = 0.25 * np.sin(2 * np.pi * freq * t) * np.exp(-t * 2)
        sig += 0.15 * rng.normal(0, 1, frames) * np.exp(-t * 3)
    elif kind == "riser":
        freq = 150 * np.exp(3 * t)
        sig = 0.3 * np.sin(2 * np.pi * freq * t) * (1 - np.exp(-t * 2))
        sig += 0.1 * rng.normal(0, 1, frames) * np.exp(-t * 1)
    elif kind == "drop":
        freq = 80 * np.exp(-2 * t) + 40
        sig = 0.5 * np.sin(2 * np.pi * freq * t) * np.exp(-t * 1.5)
    elif kind == "whoosh":
        noise = rng.normal(0, 1, frames)
        env = np.sin(np.pi * t / duration) ** 2
        sig = 0.3 * noise * env * np.exp(-t * 1.5)
        sig += 0.1 * np.sin(2 * np.pi * 400 * t) * env
    elif kind == "hud":
        env = np.exp(-t * 200)
        sig = 0.4 * np.sin(2 * np.pi * 5500 * t) * env
    elif kind == "swish":
        noise = rng.normal(0, 1, frames)
        env = np.sin(np.pi * t / duration) ** 1.5
        sig = 0.2 * noise * env * np.exp(-t * 2)
    elif kind == "boom":
        freq = 120 * np.exp(-1.5 * t) + 60
        sig = 0.55 * np.sin(2 * np.pi * freq * t) * np.exp(-t * 1.2)
        sig += 0.25 * rng.normal(0, 1, frames) * np.exp(-t * 30)
    elif kind == "chime":
        for mult, amp in [(1.0, 0.4), (1.5, 0.25), (2.0, 0.15), (3.0, 0.1)]:
            sig += amp * np.sin(2 * np.pi * 1100 * mult * t) * np.exp(-t * 3 * mult)
    elif kind == "switch":
        env = np.exp(-t * 80)
        sig = 0.45 * np.sin(2 * np.pi * 1800 * t) * env
        sig += 0.2 * np.sin(2 * np.pi * 4200 * t) * np.exp(-t * 150)
    elif kind == "snap":
        env = np.exp(-t * 70)
        sig = 0.4 * np.sin(2 * np.pi * 2200 * t) * env
        sig += 0.15 * rng.normal(0, 1, frames) * np.exp(-t * 60)
    elif kind == "metallic":
        sig = 0.3 * np.sin(2 * np.pi * 3100 * t) * np.exp(-t * 3)
        sig += 0.2 * np.sin(2 * np.pi * 6200 * t) * np.exp(-t * 6)
    elif kind == "reverse":
        freq = 120 * np.exp(2.5 * t)
        sig = 0.28 * np.sin(2 * np.pi * freq * t) * (1 - np.exp(-t * 2))
    elif kind == "sweep":
        noise = rng.normal(0, 1, frames)
        env = np.sin(np.pi * t / duration) ** 2
        sig = 0.28 * noise * env * np.exp(-t * 1.2)
    elif kind == "tick":
        env = np.exp(-t * 300)
        sig = 0.35 * np.sin(2 * np.pi * 7000 * t) * env
    else:
        sig = 0.3 * np.sin(2 * np.pi * 880 * t) * np.exp(-t * 5)

    left = sig
    right = sig * 0.85 + 0.05 * rng.normal(0, 1, frames) * np.exp(-t * 3)
    stereo = np.stack([left, right], axis=1)

    peak = np.max(np.abs(stereo))
    if peak > 0:
        stereo /= peak
        stereo *= 0.9
    return stereo


_SFX_SPECS: list[tuple[str, str, float, list[str]]] = [
    ("sfx-tactile-click", "click", 0.25, ["sfx", "ui", "click", "tactile"]),
    ("sfx-glass-ping", "ping", 0.9, ["sfx", "ui", "ping", "glass", "shimmer"]),
    ("sfx-magnetic-latch", "latch", 0.28, ["sfx", "ui", "latch", "snap", "magnetic"]),
    ("sfx-shimmer-sweep", "shimmer", 1.6, ["sfx", "ui", "shimmer", "sweep"]),
    ("sfx-suction-riser", "riser", 1.5, ["sfx", "riser", "suction", "reverse"]),
    ("sfx-sub-drop", "drop", 1.0, ["sfx", "impact", "sub", "drop", "bass"]),
    ("sfx-kinetic-whoosh", "whoosh", 1.1, ["sfx", "whoosh", "kinetic"]),
    ("sfx-hud-tick", "hud", 0.12, ["sfx", "ui", "hud", "tick"]),
    ("sfx-silk-swish", "swish", 0.8, ["sfx", "foley", "swish", "cloth"]),
    ("sfx-cinema-boom", "boom", 1.4, ["sfx", "impact", "boom", "cinema"]),
    ("sfx-crystal-chime", "chime", 1.6, ["sfx", "ui", "chime", "crystal"]),
    ("sfx-interface-pop", "click", 0.18, ["sfx", "ui", "pop", "click"]),
    ("sfx-soft-riser", "riser", 1.2, ["sfx", "riser", "soft", "build"]),
    ("sfx-metallic-ping", "ping", 0.7, ["sfx", "ui", "metallic", "ping"]),
    ("sfx-air-whip", "whoosh", 0.45, ["sfx", "transition", "whip", "fast"]),
    ("sfx-mechanical-switch", "switch", 0.22, ["sfx", "ui", "switch", "mechanical"]),
    ("sfx-magnetic-snap", "snap", 0.2, ["sfx", "ui", "snap", "magnetic"]),
    ("sfx-metallic-shimmer", "metallic", 1.2, ["sfx", "ui", "metallic", "shimmer"]),
    ("sfx-reverse-riser", "reverse", 1.4, ["sfx", "riser", "reverse"]),
    ("sfx-kinetic-sweep", "sweep", 0.9, ["sfx", "whoosh", "sweep", "kinetic"]),
    ("sfx-hud-tick-bright", "tick", 0.1, ["sfx", "ui", "hud", "tick"]),
    ("sfx-impact-crisp", "click", 0.35, ["sfx", "impact", "crisp", "hit"]),
    ("sfx-glass-shimmer", "shimmer", 1.0, ["sfx", "ui", "glass", "shimmer"]),
    ("sfx-sub-pulse", "drop", 0.8, ["sfx", "sub", "bass", "pulse"]),
    ("sfx-hud-bright", "chime", 0.5, ["sfx", "ui", "hud", "bright"]),
    ("sfx-build-riser", "riser", 1.6, ["sfx", "riser", "build"]),
    ("sfx-sub-thump", "drop", 0.9, ["sfx", "sub", "thump", "bass"]),
    ("sfx-ui-toggle", "click", 0.13, ["sfx", "ui", "toggle", "click"]),
    ("sfx-shimmer-flare", "shimmer", 1.2, ["sfx", "ui", "shimmer", "flare"]),
    ("sfx-fast-whip", "whoosh", 0.4, ["sfx", "transition", "whip", "fast"]),
    ("sfx-reverse-suction", "reverse", 1.3, ["sfx", "riser", "reverse", "suction"]),
    ("sfx-crisp-transient", "click", 0.3, ["sfx", "ui", "transient", "crisp"]),
    ("sfx-ambient-drone-hit", "boom", 1.8, ["sfx", "ambience", "drone", "hit"]),
    ("sfx-metallic-shimmer-2", "metallic", 1.1, ["sfx", "ui", "metallic", "shimmer"]),
    ("sfx-soft-pop", "click", 0.2, ["sfx", "ui", "pop", "soft"]),
    ("sfx-crystal-ring", "chime", 1.3, ["sfx", "ui", "crystal", "ring"]),
    ("sfx-air-hiss", "swish", 0.6, ["sfx", "foley", "air", "hiss"]),
    ("sfx-clock-tick", "tick", 0.08, ["sfx", "ui", "clock", "tick"]),
    ("sfx-door-latch", "latch", 0.26, ["sfx", "ui", "door", "latch"]),
    ("sfx-glass-crack", "ping", 0.5, ["sfx", "ui", "glass", "crack"]),
]


def _stage_sfx(staging: Path, data_sfx_dir: Path) -> list[Path]:
    """Synthesize 40+ SFX WAVs into ``staging / sfx``."""

    out_dir = staging / "sfx"
    out_dir.mkdir(parents=True, exist_ok=True)

    written: list[Path] = []
    for name, kind, duration, tags in _SFX_SPECS:
        samples = _synth_sfx(name, duration, kind)
        target = out_dir / f"{name}.wav"
        _write_wav_pc16_stereo(target, samples)
        written.append((target, tags))

    return written


def _register_sfx(root, staging, data_sfx_dir, signatures, report) -> None:
    for path, tags in _stage_sfx(staging, data_sfx_dir):
        if not _validate_wav(path):
            report.errors.append(f"{path.name}: invalid WAV")
            continue
        _register(
            root,
            path,
            name=path.stem,
            type=AUDIO,
            tags=["audio", "sfx", "cc0", *tags],
            signatures=signatures,
            report=report,
        )
    if data_sfx_dir.is_dir():
        for wav in sorted(data_sfx_dir.glob("*.wav")):
            if not _validate_wav(wav):
                continue
            _register(
                root,
                wav,
                name=wav.stem,
                type=AUDIO,
                tags=["audio", "sfx", "bundled", "cc0"],
                signatures=signatures,
                report=report,
            )
    report.sfx_count = len(
        [e for e in library.load_catalog(root) if e.type == AUDIO and "sfx" in e.tags]
    )


def _run_bootstrap(root: Path, *, offline: bool, include_categories: tuple[str, ...]):
    from media_studio.library_bootstrap_assets import _register_lut, _register_svg
    from media_studio.library_bootstrap_core import BootstrapReport, _existing_signatures

    root = Path(root)
    report = BootstrapReport()
    signatures = _existing_signatures(root)
    here = Path(__file__).resolve().parent
    data_sfx_dir = here / "data" / "sfx"

    with tempfile.TemporaryDirectory(prefix="_bootstrap_tmp_") as tmp:
        staging = Path(tmp)
        if "svg" in include_categories:
            try:
                _register_svg(root, staging, signatures, report, online=not offline)
            except Exception as error:
                report.errors.append(f"svg: {error}")
        if "bgm" in include_categories:
            try:
                _register_bgm(root, staging, signatures, report, online=not offline)
            except Exception as error:
                report.errors.append(f"bgm: {error}")
        if "sfx" in include_categories:
            try:
                _register_sfx(root, staging, data_sfx_dir, signatures, report)
            except Exception as error:
                report.errors.append(f"sfx: {error}")
        if "lut" in include_categories:
            try:
                _register_lut(root, staging, signatures, report)
            except Exception as error:
                report.errors.append(f"lut: {error}")

    staging_check = root / "_bootstrap_tmp"
    if staging_check.exists():
        import shutil

        shutil.rmtree(staging_check, ignore_errors=True)

    return report
