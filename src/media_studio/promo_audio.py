"""VO-driven per-beat audio synthesis and auto-looping ambient music beds.

Purpose:
    Synthesizes TTS per promotional beat so beat durations and caption word
    timestamps lock tightly to spoken sentences, and creates a gentle CC0
    ambient music bed when the project omits ``assets.music``.

Data & Logic Flow:
    PromoPlan beats -> per-beat TTS WAVs + word timings -> padded concat WAV
    + shifted WordTimings + effective beat durations -> optional auto ambient bed.

Key Components:
    - ``EffectiveAudioPlan``
    - ``synthesize_per_beat_vo``
    - ``build_auto_music_bed``
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from media_studio import audio, media, sfx
from media_studio.tts import TtsResult, WordTiming

BREATHING_TAIL_SECONDS = 0.28
MIN_BEAT_SECONDS = 1.2
DEFAULT_AUTO_BED_ID = "ethereal-pad-swell"


@dataclass(frozen=True)
class EffectiveAudioPlan:
    """Per-beat synthesized voiceover master with locked beat durations and captions."""

    vo_wav: Path
    words: tuple[WordTiming, ...]
    word_beat_indices: tuple[int, ...]
    effective_beats: tuple[Any, ...]
    beat_starts: tuple[float, ...]
    total_duration: float


def _pad_wav(source: Path, output: Path, *, duration: float) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    media.run_command(
        [
            media.FFMPEG,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(source),
            "-af",
            (
                "aformat=sample_rates=48000:channel_layouts=stereo,"
                f"apad=whole_dur={duration:.6f},atrim=0:{duration:.6f}"
            ),
            "-c:a",
            "pcm_s16le",
            str(output),
        ],
        label=f"pad beat audio {output.name}",
        expect_stdout=False,
    )
    return output


def _silent_wav(output: Path, *, duration: float) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    media.run_command(
        [
            media.FFMPEG,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"anullsrc=r=48000:cl=stereo:d={duration:.6f}",
            "-c:a",
            "pcm_s16le",
            str(output),
        ],
        label=f"silent beat audio {output.name}",
        expect_stdout=False,
    )
    return output


def _concat_wavs(wavs: list[Path], output: Path) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    if len(wavs) == 1:
        _pad_wav(wavs[0], output, duration=max(0.1, media.probe(wavs[0]).duration))
        return output
    concat_txt = output.with_suffix(".concat.txt")
    concat_txt.write_text("\n".join(f"file '{w}'" for w in wavs) + "\n", encoding="utf-8")
    media.run_command(
        [
            media.FFMPEG,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_txt),
            "-c:a",
            "pcm_s16le",
            str(output),
        ],
        label=f"concat beat VO {output.name}",
        expect_stdout=False,
    )
    return output


def synthesize_per_beat_vo(
    plan: Any,
    *,
    synthesize_fn: Callable[..., TtsResult],
    scratch: Path,
    voice: str,
    engine: str,
    rate: str,
    breathing_tail: float = BREATHING_TAIL_SECONDS,
) -> EffectiveAudioPlan:
    """Synthesize TTS per beat and lock beat durations & word offsets to real audio."""

    scratch.mkdir(parents=True, exist_ok=True)
    beat_wavs: list[Path] = []
    effective_beats: list[Any] = []
    beat_starts: list[float] = []
    shifted_words: list[WordTiming] = []
    word_beat_indices: list[int] = []

    cursor = 0.0
    for idx, beat in enumerate(plan.beats):
        beat_starts.append(round(cursor, 3))
        text = (beat.text or "").strip()
        if not text:
            eff_dur = round(max(MIN_BEAT_SECONDS, float(beat.duration)), 3)
            silent = scratch / f"vo-beat-{idx:02d}-silent.wav"
            _silent_wav(silent, duration=eff_dur)
            beat_wavs.append(silent)
            effective_beats.append(replace(beat, duration=eff_dur))
            cursor += eff_dur
            continue

        raw_wav = scratch / f"vo-beat-{idx:02d}-raw.wav"
        words_json = scratch / f"vo-beat-{idx:02d}-words.json"
        tts_res: TtsResult = synthesize_fn(
            text,
            output=raw_wav,
            voice=voice,
            engine=engine,
            rate=rate,
            words_out=words_json,
            target_lufs=-16.0,
            scratch=scratch,
        )
        audio.clean_voiceover(raw_wav, output=raw_wav, target_lufs=-16.0, profile="tts")

        probed_dur = 0.0
        try:
            probed_dur = float(media.probe(raw_wav).duration or 0.0)
        except Exception:
            probed_dur = 0.0
        vo_dur = max(float(tts_res.duration or 0.0), probed_dur, 0.25)
        eff_dur = round(max(MIN_BEAT_SECONDS, vo_dur + breathing_tail), 3)

        padded = scratch / f"vo-beat-{idx:02d}-padded.wav"
        _pad_wav(raw_wav, padded, duration=eff_dur)
        beat_wavs.append(padded)
        effective_beats.append(replace(beat, duration=eff_dur))

        max_end = cursor + eff_dur - 0.04
        for w in tts_res.words:
            w_start = round(cursor + max(0.0, float(w.start)), 3)
            w_end = round(min(max_end, cursor + max(float(w.start) + 0.04, float(w.end))), 3)
            if w_end > w_start:
                shifted_words.append(WordTiming(word=w.word, start=w_start, end=w_end))
                word_beat_indices.append(idx)

        cursor += eff_dur

    master_vo = scratch / "voiceover.wav"
    _concat_wavs(beat_wavs, master_vo)
    return EffectiveAudioPlan(
        vo_wav=master_vo,
        words=tuple(shifted_words),
        word_beat_indices=tuple(word_beat_indices),
        effective_beats=tuple(effective_beats),
        beat_starts=tuple(beat_starts),
        total_duration=round(cursor, 3),
    )


def build_auto_music_bed(
    scratch: Path,
    *,
    total_duration: float,
    bed_id: str = DEFAULT_AUTO_BED_ID,
    gain_db: float = -10.0,
) -> Path | None:
    """Loop a bundled CC0 ambient SFX bed smoothly to ``total_duration``."""

    if total_duration <= 0.0:
        return None
    try:
        src = sfx._resolve_cue(bed_id)
    except sfx.SfxError:
        try:
            src = sfx._resolve_cue("velvet-night-drone")
        except sfx.SfxError:
            return None

    scratch.mkdir(parents=True, exist_ok=True)
    out = scratch / "auto-music-bed.wav"
    fade_out_start = max(0.0, total_duration - 0.8)
    media.run_command(
        [
            media.FFMPEG,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-stream_loop",
            "-1",
            "-i",
            str(src),
            "-t",
            f"{total_duration:.4f}",
            "-af",
            (
                "aformat=sample_rates=48000:channel_layouts=stereo,"
                f"volume={gain_db}dB,"
                "afade=t=in:st=0:d=0.6,"
                f"afade=t=out:st={fade_out_start:.4f}:d=0.8"
            ),
            "-c:a",
            "pcm_s16le",
            str(out),
        ],
        label=f"build auto music bed {bed_id}",
        expect_stdout=False,
    )
    return out if out.is_file() else None
