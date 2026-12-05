"""
Purpose:
    Beat-locked background music rhythm synchronization and layered luxury sound
    effects (SFX) engine for media-studio promotional videos. Snaps visual narrative
    beats to musical downbeats, choreographs multi-layered cinematic transitions and
    diegetic foley, and masters high-fidelity stereo audio beds with transient sidechain
    ducking and EBU R128 loudness normalization.

Data & Logic Flow:
    1. Beat Snapping:
       PromoBeat sequence + music audio -> audio.analyze_rhythm -> musical downbeats & beats
       -> frame quantization (1/fps) with minimum duration enforcement (>= 0.8s) -> BeatSyncPlan.
    2. Luxury SFX Choreography:
       BeatSyncPlan + narrative beats -> transition risers (reverse-vacuum-riser with lead-in),
       downbeat impact hits (crystalline-impact-hit + sub-drop-40hz), and intra-beat micro-foley
       (magnetic-cap-click, metallic-gleam-shimmer, silk-cloth-sweep, glass-crystal-resonance)
       aligned to visual spring peaks and motion pulses -> list[SfxCue].
    3. Audio Mastering:
       Background music + SFX cues -> seamless looping/trimming of BGM to total duration,
       SFX stem shaping (high-shelf clarity EQ + stereo room ambience aecho), transient-triggered
       sidechain ducking of BGM under heavy impact hits, peak limiting (alimiter=0.84), and
       EBU R128 loudness normalization (target -14.0 LUFS / -1.5 dBTP) -> mastered 48kHz stereo WAV.

Key Components:
    - BeatSyncPlan: Dataclass recording musical tempo, beat grid, snapped cut points,
      effective beats with updated durations, and total duration.
    - snap_beats_to_music: Aligns narrative beat boundaries to musical downbeats/beats.
    - resolve_sfx_path_or_id: Dispatches SFX identifier resolution between core bundled
      assets and expanded media library catalog items.
    - build_luxury_sfx_cues: Choreographs layered transition and intra-beat foley cues.
    - master_bgm_with_sfx: Executes FFmpeg filtergraph pipeline for sidechain ducking,
      EQ/ambience stem shaping, limiting, and loudness normalization.
"""

from __future__ import annotations

import dataclasses
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from media_studio import audio, library, sfx
from media_studio.library import LIBRARY_ROOT
from media_studio.promo import PromoBeat
from media_studio.sfx import SfxCue


class PromoMusicSfxError(RuntimeError):
    """Raised when beat snapping, luxury SFX scheduling, or audio mastering fails."""


@dataclass(frozen=True)
class BeatSyncPlan:
    """Rhythm-synchronized narrative plan aligned to audio downbeats and frame boundaries."""

    bpm: float
    beats: tuple[float, ...]
    downbeats: tuple[float, ...]
    beat_starts: tuple[float, ...]
    effective_beats: tuple[PromoBeat, ...]
    total_duration: float
    beat_details: tuple[dict[str, Any], ...] = ()
    phrase_boundaries: tuple[float, ...] = ()


def resolve_sfx_path_or_id(path_or_id: str, *, library_root: Path = LIBRARY_ROOT) -> str:
    """Resolve an SFX reference to a bundled asset id or filesystem path.

    If ``path_or_id`` points to an existing file or a bundled pack asset, it is
    returned directly. If it matches an expanded audio asset in the media library,
    the absolute path to the library asset file is returned.
    """
    candidate = Path(path_or_id)
    if candidate.is_file():
        return str(candidate.resolve())

    # Check bundled pack files and manifest IDs.
    bundled_wav = sfx.PACK_DIR / f"{path_or_id}.wav"
    if bundled_wav.is_file():
        return path_or_id

    try:
        bundled_entries = sfx.list_bundled_sfx()
        if any(entry.id == path_or_id for entry in bundled_entries):
            return path_or_id
    except Exception:
        pass

    # Check media library for registered SFX assets.
    try:
        matches = library.search_assets(
            query=path_or_id,
            type="audio",
            tags=["sfx"],
            root=library_root,
        )
        if matches:
            return str(matches[0].file_path.resolve())

        all_audio_sfx = library.search_assets(type="audio", tags=["sfx"], root=library_root)
        for entry in all_audio_sfx:
            if entry.id == path_or_id or entry.name.lower() == path_or_id.lower():
                return str(entry.file_path.resolve())
    except Exception:
        pass

    return path_or_id


def snap_beats_to_music(
    beats: tuple[PromoBeat, ...] | list[PromoBeat],
    music_path: Path,
    *,
    fps: int = 60,
    min_beat_duration: float = 0.8,
) -> BeatSyncPlan:
    """Snap beat boundaries cleanly to musical downbeats or beats quantized to frame boundaries.

    Runs ``audio.analyze_rhythm`` against ``music_path`` and iteratively aligns each
    cut point to the nearest musical downbeat (or beat) that preserves at least
    ``min_beat_duration`` per beat. Every cut boundary is quantized to ``1 / fps``.
    """
    music_path = Path(music_path)
    if not music_path.exists():
        raise PromoMusicSfxError(f"Audio file not found: {music_path}")

    rhythm = audio.analyze_rhythm(music_path)
    bpm = float(rhythm.get("bpm") or 120.0)
    rhythm_beats = tuple(float(t) for t in (rhythm.get("beats") or ()))
    downbeats = tuple(float(t) for t in (rhythm.get("downbeats") or ()))
    beat_details = tuple(rhythm.get("beat_details") or ())
    phrase_boundaries = tuple(float(t) for t in (rhythm.get("phrase_boundaries") or ()))

    if not beats:
        return BeatSyncPlan(
            bpm=round(bpm, 2),
            beats=rhythm_beats,
            downbeats=downbeats,
            beat_starts=(),
            effective_beats=(),
            total_duration=0.0,
            beat_details=beat_details,
            phrase_boundaries=phrase_boundaries,
        )

    nominal_total = sum(b.duration for b in beats)

    # Prepare candidate downbeats and beats, extending periodically if needed.
    cand_downbeats = list(downbeats)
    if cand_downbeats:
        bar_interval = 240.0 / bpm if bpm > 0 else 2.0
        if len(cand_downbeats) > 1:
            bar_interval = max(0.5, cand_downbeats[1] - cand_downbeats[0])
        last_db = cand_downbeats[-1]
        while last_db < nominal_total + 10.0:
            last_db = round(last_db + bar_interval, 4)
            cand_downbeats.append(last_db)

    cand_beats = list(rhythm_beats)
    if cand_beats:
        beat_interval = 60.0 / bpm if bpm > 0 else 0.5
        if len(cand_beats) > 1:
            beat_interval = max(0.2, cand_beats[1] - cand_beats[0])
        last_b = cand_beats[-1]
        while last_b < nominal_total + 10.0:
            last_b = round(last_b + beat_interval, 4)
            cand_beats.append(last_b)

    def _frame_quantize(t: float) -> float:
        return round(t * fps) / fps

    num_beats = len(beats)
    current_t = 0.0
    starts: list[float] = [0.0]
    effective: list[PromoBeat] = []

    bar_len = (240.0 / bpm) if bpm > 0 else 2.0
    half_bar = bar_len * 0.5

    for i, beat in enumerate(beats):
        nominal_end = current_t + beat.duration
        min_end = current_t + max(min_beat_duration, beat.duration * 0.65)

        target: float | None = None

        if cand_downbeats:
            valid_db = [d for d in cand_downbeats if d >= min_end]
            if valid_db:
                nearest_db = min(valid_db, key=lambda d: abs(d - nominal_end))
                if abs(nearest_db - nominal_end) <= min(0.85, max(0.45, half_bar)):
                    target = nearest_db

        if target is None and cand_beats:
            valid_b = [b_time for b_time in cand_beats if b_time >= min_end]
            if valid_b:
                target = min(valid_b, key=lambda bt: abs(bt - nominal_end))

        if target is None:
            target = max(nominal_end, min_end)

        snapped_end = _frame_quantize(target)
        min_frame_end = _frame_quantize(min_end)
        if snapped_end < min_frame_end:
            snapped_end = min_frame_end

        dur = round(snapped_end - current_t, 4)
        effective.append(dataclasses.replace(beat, duration=dur))
        current_t = snapped_end
        if i < num_beats - 1:
            starts.append(round(current_t, 4))

    total_duration = round(current_t, 4)
    return BeatSyncPlan(
        bpm=round(bpm, 2),
        beats=rhythm_beats,
        downbeats=downbeats,
        beat_starts=tuple(starts),
        effective_beats=tuple(effective),
        total_duration=total_duration,
        beat_details=beat_details,
        phrase_boundaries=phrase_boundaries,
    )


def _beat_character_at(sync_plan: BeatSyncPlan, t: float) -> str:
    if not sync_plan.beat_details:
        return "heavy"
    nearest = min(sync_plan.beat_details, key=lambda d: abs(float(d.get("t", 0.0)) - t))
    if abs(float(nearest.get("t", 0.0)) - t) <= 0.2:
        return str(nearest.get("character", "mid"))
    return "mid"


def _snap_intra_beat(
    sync_plan: BeatSyncPlan, t_nominal: float, t_start: float, dur: float
) -> float:
    lo, hi = t_start + 0.15, t_start + max(0.2, dur - 0.15)
    cands = [b for b in sync_plan.beats if lo <= b <= hi]
    if cands:
        return round(min(cands, key=lambda b: abs(b - t_nominal)), 3)
    return round(t_nominal, 3)


def build_luxury_sfx_cues(
    sync_plan: BeatSyncPlan,
    beats: tuple[PromoBeat, ...],
    *,
    library_root: Path = LIBRARY_ROOT,
) -> list[SfxCue]:
    """Choreograph multi-layered transition and intra-beat luxury SFX cues.

    Schedules pre-transition vacuum risers (with lead-in landing on the cut),
    downbeat impact pairs (crystalline transient + 40Hz sub drop), and diegetic
    intra-beat foley (magnetic cap click, metallic gleam shimmer, silk cloth sweep,
    and crystal resonance) matched to visual motion peaks.
    """
    cues: list[SfxCue] = []
    effective_beats = sync_plan.effective_beats or beats
    beat_starts = sync_plan.beat_starts
    total_duration = sync_plan.total_duration

    # 1. Transition boundaries between narrative beats
    for i in range(1, len(effective_beats)):
        if i >= len(beat_starts):
            break
        t_cut = beat_starts[i]
        if t_cut <= 0.0 or t_cut > total_duration:
            continue
        prev_dur = effective_beats[i - 1].duration
        lead_in = min(0.85, max(0.2, prev_dur * 0.4))

        riser_id = resolve_sfx_path_or_id("reverse-vacuum-riser", library_root=library_root)
        impact_id = resolve_sfx_path_or_id("crystalline-impact-hit", library_root=library_root)
        sub_id = resolve_sfx_path_or_id("sub-drop-40hz", library_root=library_root)

        # Reverse vacuum suction riser leading into an in-motion transition.
        # Hard cuts and in-scene zoom-throughs carry their own momentum: no riser.
        if effective_beats[i - 1].transition not in ("cut", "zoom_through"):
            cues.append(
                SfxCue(
                    path_or_id=riser_id,
                    at=t_cut,
                    lead_in_sec=round(lead_in, 3),
                    gain_db=-2.0,
                    layer="transition",
                )
            )

        # Downbeat impact stack scaled by beat character at the cut point
        cut_char = _beat_character_at(sync_plan, t_cut)
        if cut_char == "light":
            sweep_id = resolve_sfx_path_or_id("silk-cloth-sweep", library_root=library_root)
            cues.append(SfxCue(path_or_id=sweep_id, at=t_cut, gain_db=-4.5, layer="transition"))
            cues.append(
                SfxCue(
                    path_or_id=resolve_sfx_path_or_id(
                        "magnetic-cap-click", library_root=library_root
                    ),
                    at=t_cut,
                    gain_db=-3.5,
                    layer="impact",
                )
            )
        else:
            cues.append(
                SfxCue(
                    path_or_id=impact_id,
                    at=t_cut,
                    gain_db=-1.5 if cut_char == "heavy" else -3.5,
                    layer="impact",
                )
            )
            cues.append(
                SfxCue(
                    path_or_id=sub_id,
                    at=t_cut,
                    gain_db=-3.0 if cut_char == "heavy" else -6.0,
                    layer="impact",
                )
            )

    # 2. Intra-beat motion foley and diegetic accents
    for i, beat in enumerate(effective_beats):
        if i >= len(beat_starts):
            break
        t_start = beat_starts[i]
        dur = beat.duration
        if dur <= 0.0:
            continue

        # Opening intro impact at start of video
        if i == 0:
            intro_hit = resolve_sfx_path_or_id("crystalline-impact-hit", library_root=library_root)
            intro_sub = resolve_sfx_path_or_id("sub-drop-40hz", library_root=library_root)
            cues.append(
                SfxCue(
                    path_or_id=intro_hit,
                    at=0.0,
                    gain_db=-2.0,
                    layer="impact",
                )
            )
            cues.append(
                SfxCue(
                    path_or_id=intro_sub,
                    at=0.0,
                    gain_db=-3.5,
                    layer="impact",
                )
            )

        has_visual = bool(beat.card_3d or beat.template or getattr(beat, "scene", None))
        # Tactile click snapped to intra-beat musical onset (cards, templates, demo, custom scene)
        if has_visual or beat.kind in ("demo", "feature"):
            click_id = resolve_sfx_path_or_id("magnetic-cap-click", library_root=library_root)
            t_click = _snap_intra_beat(sync_plan, t_start + min(0.45, dur * 0.28), t_start, dur)
            if t_click <= total_duration:
                cues.append(
                    SfxCue(
                        path_or_id=click_id,
                        at=t_click,
                        gain_db=-4.0,
                        layer="foley",
                    )
                )

        # Silk cloth sweep on visual entries and hook/demo text
        if beat.svg_queries or beat.kind in ("hook", "demo"):
            sweep_id = resolve_sfx_path_or_id("silk-cloth-sweep", library_root=library_root)
            t_sweep = round(t_start + min(0.3, dur * 0.15), 3)
            if t_sweep <= total_duration:
                cues.append(
                    SfxCue(
                        path_or_id=sweep_id,
                        at=t_sweep,
                        gain_db=-6.0,
                        layer="foley",
                    )
                )

        # Shimmer and crystal-glass accents are opt-in via beat.sfx_layers only;
        # auto-stacking them on every card scene buried the music bed (43-cue mix).

        # Explicit extra sfx_layers specified on beat
        for idx, extra_sfx in enumerate(beat.sfx_layers):
            if not extra_sfx:
                continue
            extra_id = resolve_sfx_path_or_id(extra_sfx, library_root=library_root)
            t_extra = round(t_start + min(dur - 0.2, (idx + 1) * 0.5), 3)
            if t_extra <= total_duration:
                cues.append(
                    SfxCue(
                        path_or_id=extra_id,
                        at=t_extra,
                        gain_db=-3.0,
                        layer="foley",
                    )
                )

    cues.sort(key=lambda c: (c.at, c.layer))
    return cues


def _resolve_cue_file(path_or_id: str, library_root: Path) -> Path:
    """Resolve a cue identifier to an on-disk Path, checking filesystem, pack, and library."""
    candidate = Path(path_or_id)
    if candidate.is_file():
        return candidate

    bundled = sfx.PACK_DIR / f"{path_or_id}.wav"
    if bundled.is_file():
        return bundled

    try:
        for entry in sfx.list_bundled_sfx():
            if entry.id == path_or_id:
                return entry.path
    except Exception:
        pass

    try:
        matches = library.search_assets(
            query=path_or_id,
            type="audio",
            tags=["sfx"],
            root=library_root,
        )
        if matches:
            return matches[0].file_path
    except Exception:
        pass

    raise PromoMusicSfxError(f"SFX asset not found: {path_or_id}")


def master_bgm_with_sfx(
    music_path: Path,
    cues: list[SfxCue],
    output: Path,
    *,
    total_duration: float,
    target_lufs: float = -14.0,
    library_root: Path = LIBRARY_ROOT,
) -> Path:
    """Master background music and SFX cues into a finished, broadcast-ready audio stem.

    Seamlessly loops/trims ``music_path`` to ``total_duration``, shapes the SFX stem
    with high-shelf presence EQ and stereo room ambience, applies transient sidechain
    ducking to the BGM bed under heavy impact hits, limits peaks to -1.5 dBTP, and
    normalizes loudness to ``target_lufs``.
    """
    if total_duration <= 0.0:
        raise PromoMusicSfxError(f"total_duration must be positive, got {total_duration}")

    music_path = Path(music_path)
    if not music_path.is_file():
        raise PromoMusicSfxError(f"music file not found: {music_path}")

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)

    for cue in cues:
        if cue.at < 0.0:
            raise PromoMusicSfxError(f"cue.at must be >= 0, got {cue.at}")
        if cue.at > total_duration:
            raise PromoMusicSfxError(f"cue.at={cue.at} exceeds total_duration={total_duration}")

    inputs: list[str] = ["-stream_loop", "-1", "-i", str(music_path)]
    parts: list[str] = []

    fade_dur = min(0.35, max(0.05, total_duration * 0.05))
    fade_start = max(0.0, total_duration - fade_dur)
    parts.append(
        f"[0:a]aformat=sample_rates=48000:channel_layouts=stereo,"
        f"atrim=0:{total_duration:.6f},asetpts=PTS-STARTPTS,"
        f"afade=t=out:st={fade_start:.3f}:d={fade_dur:.3f}[bgm]"
    )

    if not cues:
        parts.append("[bgm]alimiter=limit=0.84[limited]")
        parts.append(
            f"[limited]loudnorm=I={target_lufs}:TP=-1.5:LRA=11:linear=true:print_format=none[out]"
        )
    else:
        resolved_paths = [_resolve_cue_file(c.path_or_id, library_root) for c in cues]
        for idx, (cue, cue_path) in enumerate(zip(cues, resolved_paths, strict=True)):
            input_idx = idx + 1
            inputs.extend(["-i", str(cue_path)])
            effective_at = max(0.0, float(cue.at) - max(0.0, float(cue.lead_in_sec)))
            at_ms = max(0, round(effective_at * 1000.0))
            chain = (
                f"[{input_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo"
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
                f"{amix_inputs}amix=inputs={len(cues)}:duration=longest:dropout_transition=0"
                "[sfx_all]"
            )

        parts.append("[sfx_all]asplit=2[sfx_dry][sfx_sc_raw]")
        parts.append(f"[sfx_sc_raw]apad=whole_dur={total_duration:.6f}[sfx_sc_pad]")

        # High-shelf clarity EQ and subtle stereo room ambience
        parts.append(
            "[sfx_dry]highshelf=f=3500:gain=2.5:width_type=q:width=0.7,"
            "aecho=in_gain=0.85:out_gain=0.7:delays=30|50:decays=0.2|0.15[sfx_shaped]"
        )

        # Sidechain compressor ducks music under heavy impact/SFX transients
        parts.append(
            "[bgm][sfx_sc_pad]sidechaincompress="
            "threshold=0.08:ratio=3.0:attack=15:release=250:makeup=1[ducked_bgm]"
        )

        parts.append(
            "[ducked_bgm][sfx_shaped]amix=inputs=2:duration=first:dropout_transition=0[mix]"
        )
        parts.append("[mix]alimiter=limit=0.84[limited]")
        parts.append(
            f"[limited]loudnorm=I={target_lufs}:TP=-1.5:LRA=11:linear=true:print_format=none[out]"
        )

    cmd: list[str] = [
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

    completed = subprocess.run(cmd, capture_output=True, text=True)
    if completed.returncode != 0:
        err_msg = completed.stderr[-1500:]
        raise PromoMusicSfxError(
            f"ffmpeg audio mastering failed with exit {completed.returncode}:\n{err_msg}"
        )
    if not output.is_file():
        raise PromoMusicSfxError(f"ffmpeg did not write expected output: {output}")

    return output
