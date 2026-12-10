"""FilmCraft-ready audio stems for Promo v2 (BGM bed and SFX bed).

Purpose
-------
Render the background-music bed and the layered sound-effects bed as two separate,
broadcast-normalised stems so FilmCraft can place them on distinct audio tracks
(``A2`` music, ``A3`` SFX, ``A1`` voiceover) instead of collapsing everything into a
single pre-mixed track. This keeps the exported ``.fcproj`` editable and lets the
review gates inspect each stem independently.

Data & Logic Flow
-----------------
``render_bgm_stem`` loops/trims the music source to the target duration, optionally
sidechain-ducks it under a sidecar (voiceover or SFX bed), then limits and loudness
normalises with a single ``loudnorm`` pass. ``render_sfx_stem`` delays and sums the
scheduled SFX cues, applies presence EQ and room ambience, then limits and
normalises the result. Both return the written WAV path.

Key Components
--------------
- ``render_bgm_stem``: background-music stem with optional sidechain ducking.
- ``render_sfx_stem``: mixed layered SFX stem.
"""

from __future__ import annotations

import logging
import re
import subprocess
from pathlib import Path

from media_studio import soundcraft
from media_studio.craft_adapter import CraftError
from media_studio.library import LIBRARY_ROOT
from media_studio.promo_music_sfx import PromoMusicSfxError, _resolve_cue_file
from media_studio.sfx import SfxCue

logger = logging.getLogger(__name__)

__all__ = ["bounce_soundcraft_master", "render_bgm_stem", "render_sfx_stem"]


def _run(cmd: list[str]) -> None:
    completed = subprocess.run(cmd, capture_output=True, text=True)
    if completed.returncode != 0:
        raise PromoMusicSfxError(
            f"ffmpeg stem render failed with exit {completed.returncode}:\n"
            f"{completed.stderr[-1500:]}"
        )


def render_bgm_stem(
    music_path: Path,
    output: Path,
    *,
    total_duration: float,
    target_lufs: float = -14.0,
    target_lra: float = 11.0,
    sidechain_path: Path | None = None,
) -> Path:
    """Render the background-music bed to a normalised WAV stem.

    When ``sidechain_path`` is given the music is ducked under it (voiceover or the
    SFX bed) using a sidechain compressor before limiting and normalisation.
    """

    if total_duration <= 0.0:
        raise PromoMusicSfxError(f"total_duration must be positive, got {total_duration}")
    music_path = Path(music_path)
    if not music_path.is_file():
        raise PromoMusicSfxError(f"music file not found: {music_path}")

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    lra = max(3.0, float(target_lra))

    fade_dur = min(0.35, max(0.05, total_duration * 0.05))
    fade_start = max(0.0, total_duration - fade_dur)
    inputs = ["-stream_loop", "-1", "-i", str(music_path)]
    parts = [
        f"[0:a]aformat=sample_rates=48000:channel_layouts=stereo,"
        f"atrim=0:{total_duration:.6f},asetpts=PTS-STARTPTS,"
        f"afade=t=out:st={fade_start:.3f}:d={fade_dur:.3f}[bgm]"
    ]

    if sidechain_path is not None and Path(sidechain_path).is_file():
        inputs.extend(["-i", str(sidechain_path)])
        parts.append(
            "[bgm][1:a]sidechaincompress="
            "threshold=0.08:ratio=2.5:attack=15:release=250:makeup=1[ducked]"
        )
        bed = "ducked"
    else:
        bed = "bgm"

    parts.append(
        f"[{bed}]alimiter=limit=0.84:level=disabled[limited];"
        f"[limited]loudnorm=I={target_lufs}:TP=-1.5:LRA={lra:.1f}:linear=true:"
        "print_format=none[out]"
    )

    _run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostats",
            "-y",
            *inputs,
            "-filter_complex",
            ";".join(parts),
            "-map",
            "[out]",
            "-t",
            f"{total_duration:.6f}",
            "-c:a",
            "pcm_s16le",
            "-ar",
            "48000",
            "-ac",
            "2",
            str(output),
        ]
    )
    return output


def render_sfx_stem(
    cues: list[SfxCue],
    output: Path,
    *,
    total_duration: float,
    target_lufs: float = -14.0,
    target_lra: float = 11.0,
    library_root: Path = LIBRARY_ROOT,
) -> Path | None:
    """Render the scheduled SFX cues into a single normalised WAV stem.

    Returns ``None`` when there are no cues (no A3 stem is produced).
    """

    if not cues:
        return None
    if total_duration <= 0.0:
        raise PromoMusicSfxError(f"total_duration must be positive, got {total_duration}")

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    lra = max(3.0, float(target_lra))

    resolved = [_resolve_cue_file(cue.path_or_id, library_root) for cue in cues]
    inputs: list[str] = []
    parts: list[str] = []
    for idx, (cue, cue_path) in enumerate(zip(cues, resolved, strict=True)):
        inputs.extend(["-i", str(cue_path)])
        effective_at = max(0.0, float(cue.at) - max(0.0, float(cue.lead_in_sec)))
        at_ms = max(0, round(effective_at * 1000.0))
        chain = (
            f"[{idx}:a]aformat=sample_rates=48000:channel_layouts=stereo"
            f",adelay={at_ms}ms:all=1,volume={cue.gain_db}dB"
        )
        if cue.trail_out_sec > 0:
            chain += f",afade=t=out:st={effective_at:.3f}:d={cue.trail_out_sec:.3f}"
        parts.append(f"{chain}[s{idx}]")

    if len(cues) == 1:
        parts.append("[s0]anull[sfx_all]")
    else:
        amix_inputs = "".join(f"[s{i}]" for i in range(len(cues)))
        parts.append(
            f"{amix_inputs}amix=inputs={len(cues)}:duration=longest:dropout_transition=0[sfx_all]"
        )

    parts.append(
        "[sfx_all]highshelf=f=3500:gain=2.5:width_type=q:width=0.7,"
        "aecho=in_gain=0.85:out_gain=0.7:delays=30|50:decays=0.2|0.15[shaped]"
    )
    parts.append(
        f"[shaped]alimiter=limit=0.84:level=disabled[limited];"
        f"[limited]loudnorm=I={target_lufs}:TP=-1.5:LRA={lra:.1f}:linear=true:"
        "print_format=none[out]"
    )

    _run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostats",
            "-y",
            *inputs,
            "-filter_complex",
            ";".join(parts),
            "-map",
            "[out]",
            "-t",
            f"{total_duration:.6f}",
            "-c:a",
            "pcm_s16le",
            "-ar",
            "48000",
            "-ac",
            "2",
            str(output),
        ]
    )
    return output


def _is_non_silent_wav(path: Path) -> bool:
    """Return True when ``path`` is a non-silent WAV.

    Uses ``ffmpeg -af volumedetect`` and treats the file as non-silent when
    ``max_volume > -60.0 dB``; falls back to a wave RMS > 1e-4 check when the
    volumedetect parse fails.
    """

    try:
        proc = subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-nostats",
                "-i",
                str(path),
                "-af",
                "volumedetect",
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
        )
        text = proc.stdout + proc.stderr
        m = re.search(r"max_volume:\s*([-\d.]+)\s*dB", text)
        if m:
            return float(m.group(1)) > -60.0
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    try:
        import wave

        with wave.open(str(path), "rb") as w:
            frames = w.readframes(min(w.getnframes(), 48000))
        if not frames:
            return False
        sample_width = w.getsampwidth()
        if sample_width == 2:
            import struct

            count = len(frames) // 2
            samples = struct.unpack(f"<{count}h", frames) if count else ()
            rms = (sum(s * s for s in samples) / len(samples)) ** 0.5 / 32768.0 if samples else 0.0
            return rms > 1e-4
    except (OSError, EOFError, struct.error, ImportError):
        pass
    return False


def _wav_valid(path: Path | None) -> bool:
    """Return True when ``path`` exists, is larger than 1000 bytes, and is non-silent."""

    if path is None:
        return False
    p = Path(path)
    try:
        if not p.is_file() or p.stat().st_size <= 1000:
            return False
    except OSError:
        return False
    return _is_non_silent_wav(p)


def bounce_soundcraft_master(
    spec: soundcraft.SoundCraftMixSpec,
    *,
    session_path: Path | None = None,
    master_wav_path: Path | None = None,
    stems_dir: Path | None = None,
    adapter=None,
    fallback_master: Path | None = None,
) -> tuple[Path, str]:
    """Bounce a SoundCraft master mix, falling back to the ffmpeg master on failure.

    Calls ``soundcraft.build_and_bounce_mix`` with ``session_path``,
    ``master_wav_path``, ``stems_dir`` and ``adapter``. When SoundCraft is
    available and produces a valid, non-silent master WAV larger than 1000 bytes,
    returns ``(master_wav_path, "soundcraft")``. On any ``CraftError``/exception,
    missing file, or silent WAV, falls back cleanly to ``(fallback_master, "ffmpeg")``.
    """

    active = adapter or soundcraft.CraftAppAdapter("soundcraft")
    if master_wav_path is not None:
        master_wav_path = Path(master_wav_path)
    if fallback_master is not None:
        fallback_master = Path(fallback_master)

    if active.is_available():
        try:
            soundcraft.build_and_bounce_mix(
                spec,
                session_path=session_path,
                master_wav_path=master_wav_path,
                stems_dir=stems_dir,
                adapter=active,
            )
            if _wav_valid(master_wav_path):
                return master_wav_path, "soundcraft"
        except (soundcraft.SoundCraftError, CraftError, Exception):
            logger.warning("SoundCraft bounce failed; falling back to ffmpeg master", exc_info=True)

    if _wav_valid(fallback_master):
        return fallback_master, "ffmpeg"
    if master_wav_path is not None:
        return master_wav_path, "ffmpeg"
    raise PromoMusicSfxError("no valid master WAV available from SoundCraft or ffmpeg fallback")
