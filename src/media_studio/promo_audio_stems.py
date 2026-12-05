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

import subprocess
from pathlib import Path

from media_studio.library import LIBRARY_ROOT
from media_studio.promo_music_sfx import PromoMusicSfxError, _resolve_cue_file
from media_studio.sfx import SfxCue

__all__ = ["render_bgm_stem", "render_sfx_stem"]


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
