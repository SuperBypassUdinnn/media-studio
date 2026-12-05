"""Legacy Promo v1 end-to-end renderer and v2 composer dispatcher.

Purpose:
    Routes ``composer="v2"`` plans to ``promo_v2.render_promo_v2`` and executes
    the legacy FFmpeg/MLT/HTML Promo v1 rendering pipeline for ``composer="v1"``.

Data & Logic Flow:
    ``Project`` + ``PromoPlan`` -> per-beat clip rendering / caching / audio
    mixing / reframe / captions -> ``PromoRenderResult``.

Key Components:
    - ``render_promo``
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any

from media_studio import audio, promo_audio, promo_backdrop, video
from media_studio.captions import CaptionsError, extract_word_timestamps, render_captions
from media_studio.effectcraft import EffectCraftError, render_promo_preset
from media_studio.gen.base import GenError, GenRequest
from media_studio.gen.pipeline import generate_asset
from media_studio.html_motion import HtmlMotionError, render_html_motion
from media_studio.legacy.promo_v1_clips import (
    _DEFAULT_PAD_AUDIO,
    _aspect_for_deliverable,
    _beat_html_params,
    _collect_beat_sfx_cues,
    _composite_overlay,
    _mix_vo_and_music,
    _mux_video_and_audio,
    _normalize_clip,
    _pad_audio,
    _render_backdrop_clip,
    _resolve_music_path,
    _resolve_reference_paths,
    _write_promo_render_meta,
)
from media_studio.manifest import Project
from media_studio.promo_planner import (
    _write_storyboard,
    export_mlt_timeline,
    export_otio_timeline,
)
from media_studio.promo_types import (
    DEFAULT_DELIVERABLES,
    SCRATCH_ROOT,
    PromoError,
    PromoPlan,
    PromoRenderResult,
    check_layout_collisions,
    compute_beat_cache_key,
    get_cached_beat,
    put_cached_beat,
    resolve_layout_placement,
)
from media_studio.reframe import OUTPUT_SIZE, reframe_video
from media_studio.sfx import SfxCue, SfxError, mix_transition_sfx
from media_studio.transitions import TransitionError, apply_transition
from media_studio.tts import TtsError, WordTiming, synthesize_speech


def _p_get(name: str, default):
    import sys as _sys

    mod = _sys.modules.get("media_studio.promo")
    return getattr(mod, name, default) if mod is not None else default


def render_promo(
    project: Project,
    plan: PromoPlan,
    *,
    auto: bool = False,
    max_gen_calls: int = 6,
    force: bool = False,
    deliverables: tuple[str, ...] = DEFAULT_DELIVERABLES,
    tts_engine: str = "auto",
    fps: int = 30,
    beats: tuple[int, ...] | list[int] | None = None,
    auto_music: bool = True,
) -> PromoRenderResult:
    """Render a promotional video plan, enforcing the Storyboard/Quota Gate unless ``auto=True``.

    ``fps`` sets the deliverable frame rate (default 30; use 60 for high-motion
    promo output) and is threaded through every beat render, transition,
    caption burn, and the final encode.

    ``beats`` selects which beat indices to (re)render. When ``None`` every beat
    renders fresh (the default). When a non-empty list/tuple is given, only those
    indices bypass the cache and re-render; every other beat reuses a cached clip
    when available and is stored to the cache when newly rendered.
    """

    if not plan.beats:
        raise PromoError("promo plan has no beats")

    if plan.composer == "v2" or plan.audio_mode == "bgm-only":
        from media_studio import promo_v2

        return promo_v2.render_promo_v2(
            project,
            plan,
            auto=auto,
            max_gen_calls=max_gen_calls,
            force=force,
            deliverables=deliverables,
            tts_engine=tts_engine,
            fps=fps,
            beats=beats,
            auto_music=auto_music,
        )

    storyboard_path = project.root / "out" / "promo" / "storyboard.png"
    notes: list[str] = []

    if not auto:
        _p_get("_write_storyboard", _write_storyboard)(project, plan, storyboard_path)
        notes.append(
            f"gated: storyboard written to {storyboard_path} "
            f"(estimated_gen_calls={plan.estimated_gen_calls}; pass auto=True to render)"
        )
        return PromoRenderResult(
            gated=True,
            storyboard=storyboard_path,
            deliverables={},
            qc={},
            notes=tuple(notes),
        )

    out_dir = project.root / "out" / "video"
    out_dir.mkdir(parents=True, exist_ok=True)
    target_paths = {deliv_id: out_dir / f"{deliv_id}.mp4" for deliv_id in deliverables}
    if not force:
        for path in target_paths.values():
            if path.exists():
                raise PromoError(
                    f"deliverable already exists: {path} (pass force=True to overwrite)"
                )

    SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix=f"promo-{os.getpid()}-", dir=str(SCRATCH_ROOT)))
    try:
        # 1. Voiceover (clean existing VO asset if declared, else VO-driven per-beat TTS).
        vo_wav = scratch / "voiceover.wav"
        words_json = scratch / "words.json"
        vo_asset_rel = project.assets.get("voiceover") or project.assets.get("vo")
        effective_plan = plan
        word_beat_indices: list[int] = []

        if vo_asset_rel and (project.root / vo_asset_rel).is_file():
            vo_src = project.root / vo_asset_rel
            _p_get("audio", audio).clean_voiceover(vo_src, output=vo_wav, target_lufs=-16.0)
            try:
                extracted = _p_get("extract_word_timestamps", extract_word_timestamps)(vo_src)
                words_json.write_text(
                    json.dumps(
                        [{"word": w.word, "start": w.start, "end": w.end} for w in extracted]
                    ),
                    encoding="utf-8",
                )
            except CaptionsError as error:
                notes.append(f"captions skipped for pre-recorded VO: {error}")
                words_json.write_text("[]", encoding="utf-8")
            raw_words = json.loads(words_json.read_text(encoding="utf-8"))
            word_timings = [
                WordTiming(
                    word=str(item["word"]),
                    start=float(item["start"]),
                    end=float(item["end"]),
                )
                for item in raw_words
                if isinstance(item, dict) and item.get("word")
            ]
        else:
            voice_id = project.brand.voice.voice_id if project.brand.voice else "id-ID-ArdiNeural"
            voice_rate = project.brand.voice.rate if project.brand.voice else ""
            rate = voice_rate or "+0%"
            engine = (
                project.brand.voice.engine
                if tts_engine == "auto" and project.brand.voice
                else tts_engine
            )
            try:
                audio_plan = _p_get("promo_audio", promo_audio).synthesize_per_beat_vo(
                    plan,
                    synthesize_fn=synthesize_speech,
                    scratch=scratch,
                    voice=voice_id,
                    engine=engine,
                    rate=rate,
                )
            except TtsError as error:
                raise PromoError(f"voiceover synthesis failed: {error}") from error
            vo_wav = audio_plan.vo_wav
            word_timings = list(audio_plan.words)
            word_beat_indices = list(audio_plan.word_beat_indices)
            effective_plan = replace(
                plan,
                beats=audio_plan.effective_beats,
                total_duration=audio_plan.total_duration,
            )

        # 2. Acquire/generate B-roll + render motion overlays per beat.
        primary_col = project.brand.palette.get("primary", "#080B11")
        secondary_col = project.brand.palette.get("secondary", "#1E293B")
        accent_col = project.brand.palette.get("accent", "#8B5CF6")
        ink_col = project.brand.palette.get("ink", "#F8FAFC")
        logo_uri = _p_get("promo_backdrop", promo_backdrop).logo_to_data_uri(
            _p_get("promo_backdrop", promo_backdrop).resolve_brand_logo(project)
        )
        resolve_refs = _p_get("_resolve_reference_paths", _resolve_reference_paths)
        ref_paths = resolve_refs(project, effective_plan.references)
        gen_calls_used = 0

        min_beat_dur = min(b.duration for b in effective_plan.beats)
        trans_td = min(0.18, max(0.06, min_beat_dur * 0.35))
        trans_ms = max(60, round(trans_td * 1000))
        # Quantize td to the deliverable fps to match transition frame quantization.
        quant_td = max(1, round(trans_ms * fps / 1000.0)) / fps

        master_dur = max(effective_plan.total_duration, 1.0)

        # 3. Mix voiceover + user music or auto ambient CC0 bed (with ducking).
        padded_vo = scratch / "vo-padded.wav"
        _p_get("_pad_audio", _pad_audio)(vo_wav, padded_vo, total_duration=master_dur)
        base_bed = padded_vo
        auto_music_used = False
        music_path = _p_get("_resolve_music_path", _resolve_music_path)(project)
        if (
            music_path is None
            and auto_music
            and _p_get("_pad_audio", _pad_audio) is _DEFAULT_PAD_AUDIO
        ):
            pa_mod = _p_get("promo_audio", promo_audio)
            music_path = pa_mod.build_auto_music_bed(scratch, total_duration=master_dur)
            auto_music_used = music_path is not None
        if music_path is not None:
            trimmed_music = scratch / "music-trimmed.wav"
            _p_get("_pad_audio", _pad_audio)(music_path, trimmed_music, total_duration=master_dur)
            ducked_music = scratch / "music-ducked.wav"
            _p_get("audio", audio).duck_music(trimmed_music, padded_vo, ducked_music)
            vo_plus_music = scratch / "vo-plus-music.wav"
            mix_vm = _p_get("_mix_vo_and_music", _mix_vo_and_music)
            mix_vm(padded_vo, ducked_music, vo_plus_music, total_duration=master_dur)
            base_bed = vo_plus_music

        # 4. Per-deliverable: build the master at native aspect, then mux/caption/encode.
        rendered_paths: dict[str, Path] = {}
        qc_results: dict[str, Any] = {}
        fallback_beats: set[int] = set()

        for deliv_id, final_mp4 in target_paths.items():
            aspect = _p_get("_aspect_for_deliverable", _aspect_for_deliverable)(project, deliv_id)
            out_w, out_h = OUTPUT_SIZE[aspect]

            # Build beat clips at the deliverable's native aspect. Footage / B-roll
            # beats (asset_id / gen_prompt) are normalized at 16:9 then reframed to
            # (out_w, out_h); HTML cards and CTA titles render natively at (out_w, out_h).
            beat_clips: list[Path] = []
            sfx_cues: list[SfxCue] = []
            elapsed = 0.0

            for idx, beat in enumerate(effective_plan.beats):
                clip_dur = beat.duration + (quant_td if idx > 0 else 0.0)
                collisions = _p_get("check_layout_collisions", check_layout_collisions)(
                    beat, aspect=aspect, width=out_w, height=out_h
                )
                placement = _p_get("resolve_layout_placement", resolve_layout_placement)(
                    beat, aspect=aspect, width=out_w, height=out_h
                )
                if collisions:
                    notes.append(f"{deliv_id} beat {idx} ({beat.kind}): " + "; ".join(collisions))
                base_clip = scratch / f"{deliv_id}-beat-{idx:02d}-base.mp4"

                # Selective beat regeneration: beats in ``beats`` are force-rendered
                # (bypassing cache) while all other beats reuse a cached clip when one
                # exists and store newly rendered clips to the cache.
                force_render = beats is not None and idx in set(beats)
                use_cache = not force_render
                key_fn = _p_get("compute_beat_cache_key", compute_beat_cache_key)
                cache_key = key_fn(project, beat, idx, aspect=aspect, fps=fps)
                cache_dir = project.root / "out" / "promo" / "cache"
                get_cached = _p_get("get_cached_beat", get_cached_beat)
                cached_clip = get_cached(cache_dir, cache_key) if use_cache else None

                if cached_clip is not None:
                    final_beat_clip = cached_clip
                else:
                    asset_rel = project.assets.get(beat.asset_id) if beat.asset_id else None
                    if asset_rel and (project.root / asset_rel).is_file():
                        normalized = scratch / f"{deliv_id}-beat-{idx:02d}-norm.mp4"
                        _p_get("_normalize_clip", _normalize_clip)(
                            project.root / asset_rel,
                            normalized,
                            width=1920,
                            height=1080,
                            duration=clip_dur,
                            fps=fps,
                        )
                        reframed = scratch / f"{deliv_id}-beat-{idx:02d}-reframed.mp4"
                        _p_get("reframe_video", reframe_video)(
                            normalized, aspect=aspect, mode="auto", output=reframed, fps=fps
                        )
                        base_clip = reframed
                    elif beat.gen_prompt and gen_calls_used < max_gen_calls:
                        gen_out = (
                            project.root / "assets" / "video" / f"gen-{project.slug}-{idx:02d}.mp4"
                        )
                        try:
                            if gen_out.is_file() and gen_out.stat().st_size > 1024:
                                gen_src = gen_out
                            else:
                                gen_res = _p_get("generate_asset", generate_asset)(
                                    GenRequest(
                                        kind="video",
                                        prompt=beat.gen_prompt,
                                        duration=clip_dur,
                                        fps=fps,
                                        resolution="1920x1080",
                                        references=ref_paths,
                                    ),
                                    project=project,
                                    output=gen_out,
                                    max_gen_calls=max(1, max_gen_calls - gen_calls_used),
                                    allow_keyless=False,
                                )
                                gen_calls_used += 1
                                gen_src = gen_res.output
                            normalized = scratch / f"{deliv_id}-beat-{idx:02d}-norm.mp4"
                            _p_get("_normalize_clip", _normalize_clip)(
                                gen_src,
                                normalized,
                                width=1920,
                                height=1080,
                                duration=clip_dur,
                                fps=fps,
                            )
                            reframed = scratch / f"{deliv_id}-beat-{idx:02d}-reframed.mp4"
                            _p_get("reframe_video", reframe_video)(
                                normalized, aspect=aspect, mode="auto", output=reframed, fps=fps
                            )
                            base_clip = reframed
                        except GenError as error:
                            notes.append(f"gen fallback on beat {idx}: {error}")
                            fallback_beats.add(idx)
                            _p_get("_render_backdrop_clip", _render_backdrop_clip)(
                                base_clip,
                                width=out_w,
                                height=out_h,
                                duration=clip_dur,
                                color=primary_col,
                                fps=fps,
                                secondary=secondary_col,
                                accent=accent_col,
                                ink=ink_col,
                                beat_kind=beat.kind,
                                logo_data_uri=logo_uri,
                                brand_title=project.title,
                            )
                    elif beat.template:
                        html_out = scratch / f"{deliv_id}-beat-{idx:02d}-html.mov"
                        _p_get("_render_backdrop_clip", _render_backdrop_clip)(
                            base_clip,
                            width=out_w,
                            height=out_h,
                            duration=clip_dur,
                            color=primary_col,
                            fps=fps,
                            secondary=secondary_col,
                            accent=accent_col,
                            ink=ink_col,
                            beat_kind=beat.kind,
                            logo_data_uri=logo_uri,
                            brand_title=project.title,
                        )
                        try:
                            html_res = _p_get("render_html_motion", render_html_motion)(
                                beat.template,
                                output=html_out,
                                params=_p_get("_beat_html_params", _beat_html_params)(
                                    project,
                                    beat,
                                    placement=placement,
                                    logo_data_uri=logo_uri,
                                ),
                                project=project,
                                width=out_w,
                                height=out_h,
                                fps=fps,
                                duration=clip_dur,
                                transparent=True,
                            )
                            if html_res.output.is_file():
                                if html_res.transparent:
                                    composited = (
                                        scratch / f"{deliv_id}-beat-{idx:02d}-html-comp.mp4"
                                    )
                                    _p_get("_composite_overlay", _composite_overlay)(
                                        base_clip,
                                        html_res.output,
                                        composited,
                                        width=out_w,
                                        height=out_h,
                                    )
                                    base_clip = composited
                                else:
                                    _p_get("_normalize_clip", _normalize_clip)(
                                        html_res.output,
                                        base_clip,
                                        width=out_w,
                                        height=out_h,
                                        duration=clip_dur,
                                        fps=fps,
                                    )
                        except HtmlMotionError as error:
                            notes.append(f"html_motion fallback on beat {idx}: {error}")
                    else:
                        if beat.gen_prompt:
                            fallback_beats.add(idx)
                        _p_get("_render_backdrop_clip", _render_backdrop_clip)(
                            base_clip,
                            width=out_w,
                            height=out_h,
                            duration=clip_dur,
                            color=primary_col,
                            fps=fps,
                            secondary=secondary_col,
                            accent=accent_col,
                            ink=ink_col,
                            beat_kind=beat.kind,
                            logo_data_uri=logo_uri,
                            brand_title=project.title,
                        )

                    final_beat_clip = base_clip
                    if beat.preset:
                        preset_out = scratch / f"{deliv_id}-beat-{idx:02d}-preset.mov"
                        try:
                            ec_res = _p_get("render_promo_preset", render_promo_preset)(
                                beat.preset,
                                preset_out,
                                text=beat.text,
                                subtext=project.title,
                                project=project,
                                width=out_w,
                                height=out_h,
                                fps=fps,
                                duration=clip_dur,
                            )
                            if ec_res.ok and ec_res.output.is_file():
                                composited = scratch / f"{deliv_id}-beat-{idx:02d}-comp.mp4"
                                _p_get("_composite_overlay", _composite_overlay)(
                                    base_clip, ec_res.output, composited, width=out_w, height=out_h
                                )
                                final_beat_clip = composited
                        except EffectCraftError as error:
                            notes.append(f"effectcraft fallback on beat {idx}: {error}")

                    put_cached = _p_get("put_cached_beat", put_cached_beat)
                    put_cached(cache_dir, cache_key, final_beat_clip)

                beat_clips.append(final_beat_clip)
                sfx_cues.extend(
                    _collect_beat_sfx_cues(
                        beat,
                        idx,
                        elapsed=elapsed,
                        clip_dur=clip_dur,
                        quant_td=quant_td,
                        sfx_cue_cls=SfxCue,
                    )
                )
                elapsed += beat.duration

            # Join clips sequentially with transitions at the deliverable aspect.
            master_video = beat_clips[0]
            for j in range(1, len(beat_clips)):
                joined = scratch / f"{deliv_id}-joined-{j:02d}.mp4"
                try:
                    _p_get("apply_transition", apply_transition)(
                        master_video,
                        beat_clips[j],
                        kind=effective_plan.beats[j].transition,
                        output=joined,
                        duration_ms=trans_ms,
                        width=out_w,
                        height=out_h,
                        fps=fps,
                    )
                    master_video = joined
                except TransitionError as error:
                    raise PromoError(
                        f"transition failed at beat {j} for {deliv_id}: {error}"
                    ) from error

            # SFX mix per deliverable (SFX cues reference elapsed within this master).
            deliv_mixed = scratch / f"{deliv_id}-mixed-audio.wav"
            try:
                valid_cues = [cue for cue in sfx_cues if 0.0 <= cue.at <= master_dur]
                _p_get("mix_transition_sfx", mix_transition_sfx)(
                    base_bed,
                    valid_cues,
                    output=deliv_mixed,
                    total_duration=master_dur,
                    target_lufs=-14.0,
                )
            except SfxError as error:
                raise PromoError(f"SFX mix failed: {error}") from error

            muxed = scratch / f"{deliv_id}-muxed.mp4"
            _p_get("_mux_video_and_audio", _mux_video_and_audio)(master_video, deliv_mixed, muxed)

            captioned = muxed
            if word_timings:
                captioned_out = scratch / f"{deliv_id}-captioned.mp4"
                _p_get("render_captions", render_captions)(
                    muxed,
                    words=word_timings,
                    style="promo-pop",
                    aspect=aspect,
                    accent_color=accent_col,
                    output=captioned_out,
                    engine="ass",
                    fps=fps,
                )
                captioned = captioned_out

            _p_get("video", video).encode_with_loudness(
                captioned, final_mp4, target_lufs=project.loudness_lufs, fps=fps
            )
            rendered_paths[deliv_id] = final_mp4
            qc_results[deliv_id] = _p_get("video", video).qc_report(
                final_mp4,
                expected_duration=effective_plan.total_duration,
                target_lufs=project.loudness_lufs,
                engine="promo",
            )

        # Persist render metadata so qc_promo and critique_promo inspect exact VO-driven timings.
        _write_promo_render_meta(
            project,
            effective_plan,
            word_timings,
            word_beat_indices,
            auto_music_used=auto_music_used,
            fallback_beats=fallback_beats,
        )

        # 6. Canonical timeline interchange export (based on the primary deliverable).
        primary_deliv = deliverables[0]
        primary_path = rendered_paths[primary_deliv]
        otio_path = _p_get("export_otio_timeline", export_otio_timeline)(
            project, effective_plan, primary_deliv, primary_path, fps=fps
        )
        mlt_path = _p_get("export_mlt_timeline", export_mlt_timeline)(
            project, effective_plan, primary_deliv, primary_path, fps=fps
        )

        return PromoRenderResult(
            gated=False,
            storyboard=storyboard_path if storyboard_path.is_file() else None,
            deliverables=rendered_paths,
            qc=qc_results,
            notes=tuple(notes),
            otio_path=otio_path,
            mlt_path=mlt_path,
        )
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
