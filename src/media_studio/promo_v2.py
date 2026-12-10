"""Promo v2 Master Composer orchestrating EffectCraft and FilmCraft.

Purpose:
    Composes high-motion promotional videos using the Promo v2 architecture:
    beat-locked background music rhythm synchronization, luxury sound effect
    cues, Playwright transparent UI cards, EffectCraft 3D tilt/lighting/motion blur,
    EffectCraft SVG vector assemblies, aurora backdrops, and native multi-track
    FilmCraft .fcproj assembly and export.

Data & Logic Flow:
    Project + PromoPlan -> Storyboard Gate (if not auto) ->
    BGM resolution & rhythm beat-sync (snap_beats_to_music + master_bgm_with_sfx) ->
    Per-beat visual assets (SVG acquire, HTML motion cards, 3D card scene, backdrop) ->
    Native FilmCraft multi-track timeline (.fcproj) ->
    FilmCraft headless export -> BT.709 color conformance ->
    QC report + promo-render-meta.json + OpenTimelineIO export.

Key Components:
    - ``render_promo_v2``
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

from media_studio import (
    audio,
    promo_audio,
    promo_audio_stems,
    promo_backdrop,
    promo_music_sfx,
    promo_storyboard,
    soundcraft,
    video,
)
from media_studio.craft_adapter import CraftAppAdapter
from media_studio.effectcraft_scene_helpers import enrich_scene_craft_layers
from media_studio.library import LIBRARY_ROOT
from media_studio.manifest import Project
from media_studio.promo import (
    DEFAULT_DELIVERABLES,
    OUTPUT_SIZE,
    PromoError,
    PromoPlan,
    PromoRenderResult,
    _aspect_for_deliverable,
    _pad_audio,
    compute_beat_cache_key,
    export_otio_timeline,
    get_cached_beat,
    put_cached_beat,
)
from media_studio.promo_gen_policy import validate_video_gen_request
from media_studio.promo_v2_filmcraft import (
    PromoBeatMedia,
    build_promo_v2_fcproj,
    export_promo_v2_fcproj,
)
from media_studio.promo_v2_helpers import (
    _direct_sync_plan,
    _gpu_render_workers,
    _needs_bt709_reencode,
    _persist_ecproj,
    _render_beat_layers,
    _resolve_bgm_track,
)
from media_studio.sfx import SfxCue
from media_studio.tts import WordTiming, synthesize_speech

logger = logging.getLogger(__name__)

SCRATCH_ROOT = Path(tempfile.gettempdir()) / "media-studio" / "promo-v2"


def render_promo_v2(
    project: Project,
    plan: PromoPlan,
    *,
    auto: bool = False,
    force: bool = False,
    deliverables: tuple[str, ...] = DEFAULT_DELIVERABLES,
    fps: int = 30,
    max_gen_calls: int = 6,
    tts_engine: str = "auto",
    beats: tuple[int, ...] | list[int] | None = None,
    auto_music: bool = True,
    library_root: Path = LIBRARY_ROOT,
    **kwargs: Any,
) -> PromoRenderResult:
    """Render a promotional video using the Promo v2 EffectCraft/FilmCraft pipeline."""

    if not plan.beats:
        raise PromoError("promo plan has no beats")

    # Defense in depth: re-run the generation guardrail at render time. Planning
    # already filters requests, but a hand-edited plan must not bypass policy or
    # the operator's generation budget.
    generation_beats = [beat for beat in plan.beats if getattr(beat, "gen_prompt", None)]
    if len(generation_beats) > max_gen_calls:
        raise PromoError(
            f"plan requests {len(generation_beats)} generative video calls, "
            f"exceeding max_gen_calls={max_gen_calls}"
        )
    for beat in generation_beats:
        verdict = validate_video_gen_request(
            promo_style=plan.promo_style,
            audio_mode=plan.audio_mode,
            gen_mode=getattr(beat, "gen_mode", None),
            has_local_or_stock=bool(getattr(beat, "asset_id", None)),
        )
        if not verdict.allowed:
            raise PromoError(
                f"beat {beat.kind!r} generative request denied by policy: {verdict.reason}"
            )

    storyboard_path = project.root / "out" / "promo" / "storyboard.png"
    notes: list[str] = []

    # Gate 1: Storyboard approval gate
    if not auto:
        promo_storyboard.render_real_storyboard(project, plan, storyboard_path)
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
    scratch = Path(tempfile.mkdtemp(prefix=f"promo-v2-{os.getpid()}-", dir=str(SCRATCH_ROOT)))

    # Durable per-deliverable media directory. Beat clips and audio stems live
    # here (not in scratch) because the saved .fcproj references them after the
    # render completes.
    media_dir = project.root / "out" / "promo" / "media"
    media_dir.mkdir(parents=True, exist_ok=True)

    try:
        effective_plan = plan
        word_timings: list[WordTiming] = []
        word_beat_indices: list[int] = []
        bpm = 120.0
        sfx_cues: list[SfxCue] = []

        # 1. Audio pipeline: bgm-only vs vo+bgm. Audio is rendered as discrete
        # stems into a durable media directory so a saved .fcproj keeps valid
        # media references after scratch cleanup.
        auto_music_used = False
        vo_audio: Path | None = None
        sfx_audio: Path | None = None

        sfx_profile = str(getattr(effective_plan, "sfx_profile", "minimal-saas") or "minimal-saas")
        if plan.audio_mode == "bgm-only":
            bgm_path = _resolve_bgm_track(
                project,
                scratch,
                target_duration=plan.total_duration,
                library_root=library_root,
                allow_auto_bed=auto_music,
            )
            auto_music_used = bgm_path.parent == scratch.resolve()
            if getattr(effective_plan, "snap_to_music", True):
                sync_plan = promo_music_sfx.snap_beats_to_music(
                    effective_plan.beats, bgm_path, fps=fps
                )
                effective_plan = replace(
                    effective_plan,
                    beats=sync_plan.effective_beats,
                    total_duration=sync_plan.total_duration,
                )
            else:
                grid_bpm = (
                    (effective_plan.beat_grid or {}).get("bpm")
                    if effective_plan.beat_grid
                    else None
                )
                sync_plan = _direct_sync_plan(effective_plan.beats, bpm=float(grid_bpm or 120.0))
                effective_plan = replace(effective_plan, total_duration=sync_plan.total_duration)
            bpm = sync_plan.bpm
            sfx_cues = promo_music_sfx.build_sfx_cues(
                sync_plan,
                effective_plan.beats,
                profile=sfx_profile,
                library_root=library_root,
            )
            mastered_audio = promo_audio_stems.render_bgm_stem(
                bgm_path,
                media_dir / "audio-bgm.wav",
                total_duration=sync_plan.total_duration,
                target_lufs=-18.0,
            )
            sfx_audio = promo_audio_stems.render_sfx_stem(
                sfx_cues,
                media_dir / "audio-sfx.wav",
                total_duration=sync_plan.total_duration,
                target_lufs=-20.0,
                library_root=library_root,
            )
        else:
            vo_asset_rel = project.assets.get("voiceover") or project.assets.get("vo")
            vo_wav = scratch / "voiceover.wav"
            if vo_asset_rel and (project.root / vo_asset_rel).is_file():
                vo_src = project.root / vo_asset_rel
                audio.clean_voiceover(vo_src, output=vo_wav, target_lufs=-16.0)
            else:
                voice_id = (
                    project.brand.voice.voice_id if project.brand.voice else "id-ID-ArdiNeural"
                )
                engine = (
                    project.brand.voice.engine
                    if tts_engine == "auto" and project.brand.voice
                    else tts_engine
                )
                rate = project.brand.voice.rate if project.brand.voice else "+0%"
                audio_plan = promo_audio.synthesize_per_beat_vo(
                    effective_plan,
                    synthesize_fn=synthesize_speech,
                    scratch=scratch,
                    voice=voice_id,
                    engine=engine,
                    rate=rate,
                )
                vo_wav = audio_plan.vo_wav
                word_timings = list(audio_plan.words)
                word_beat_indices = list(audio_plan.word_beat_indices)
                effective_plan = replace(
                    effective_plan,
                    beats=audio_plan.effective_beats,
                    total_duration=audio_plan.total_duration,
                )

            padded_vo = media_dir / "audio-vo.wav"
            _pad_audio(vo_wav, padded_vo, total_duration=effective_plan.total_duration)
            vo_audio = padded_vo
            bgm_path = _resolve_bgm_track(
                project,
                scratch,
                target_duration=effective_plan.total_duration,
                library_root=library_root,
                allow_auto_bed=auto_music,
            )
            auto_music_used = bgm_path.parent == scratch.resolve()
            mastered_audio = promo_audio_stems.render_bgm_stem(
                bgm_path,
                media_dir / "audio-bgm.wav",
                total_duration=effective_plan.total_duration,
                target_lufs=-18.0,
                sidechain_path=padded_vo,
            )
            # VO drives beat timing, so derive the SFX grid from the final beat
            # durations instead of re-snapping to the music (which would desync VO).
            vo_sync_plan = _direct_sync_plan(effective_plan.beats, bpm=120.0)
            sfx_cues = promo_music_sfx.build_sfx_cues(
                vo_sync_plan,
                effective_plan.beats,
                profile=sfx_profile,
                library_root=library_root,
            )
            sfx_audio = promo_audio_stems.render_sfx_stem(
                sfx_cues,
                media_dir / "audio-sfx.wav",
                total_duration=effective_plan.total_duration,
                target_lufs=-20.0,
                library_root=library_root,
            )

        audio_engine = "ffmpeg"
        master_wav_path = media_dir / "audio-soundcraft-master.wav"
        stems_dir = media_dir / "stems"
        scraft_path: Path | None = None
        sc_spec = soundcraft.SoundCraftMixSpec(
            session_name=project.slug,
            bgm_path=bgm_path,
            sfx_cues=tuple(sfx_cues),
            vo_path=vo_audio,
            bpm=bpm,
            total_duration=effective_plan.total_duration,
            library_root=library_root,
        )
        bounced_master = mastered_audio
        try:
            bounced_master, audio_engine = promo_audio_stems.bounce_soundcraft_master(
                sc_spec,
                session_path=project.root / "out" / "promo" / f"{project.slug}.scraft",
                master_wav_path=master_wav_path,
                stems_dir=stems_dir,
                fallback_master=mastered_audio,
            )
            scraft_path = project.root / "out" / "promo" / f"{project.slug}.scraft"
            scraft_path = scraft_path if scraft_path.is_file() else None
        except Exception as exc:
            logger.warning("SoundCraft bounce failed; using ffmpeg master: %s", exc)
            audio_engine = "ffmpeg"

        # Brand palette and styling tokens
        primary_col = project.brand.palette.get("primary", "#080B11")
        secondary_col = project.brand.palette.get("secondary", "#1E293B")
        accent_col = project.brand.palette.get("accent", "#8B5CF6")
        ink_col = project.brand.palette.get("ink", "#F8FAFC")
        logo_uri = promo_backdrop.logo_to_data_uri(promo_backdrop.resolve_brand_logo(project))

        rendered_paths: dict[str, Path] = {}
        qc_results: dict[str, Any] = {}

        # 2. Per-deliverable loop: render visual components & compile FilmCraft project
        from media_studio import effectcraft_scene_world

        fallback_beats: set[int] = set()
        beat_groups = effectcraft_scene_world.group_contiguous_world_beats(
            effective_plan.beats,
            continuous_world=bool(getattr(effective_plan, "continuous_world", False)),
        )
        for deliv_id, final_mp4 in target_paths.items():
            aspect = _aspect_for_deliverable(project, deliv_id)
            out_w, out_h = OUTPUT_SIZE[aspect]
            cache_dir = project.root / "out" / "promo" / "cache"
            ecproj_dir = project.root / "out" / "promo" / "ecproj"

            def _render_group(
                group: list[tuple[int, Any]],
                *,
                deliv_id: str = deliv_id,
                aspect: str = aspect,
                out_w: int = out_w,
                out_h: int = out_h,
                cache_dir: Path = cache_dir,
                ecproj_dir: Path = ecproj_dir,
            ) -> tuple[PromoBeatMedia, set[int], list[str]]:
                local_fallbacks: set[int] = set()
                local_notes: list[str] = []
                if len(group) > 1:
                    g_start, g_end = group[0][0], group[-1][0]
                    world_path = media_dir / f"{deliv_id}-world-{g_start:02d}-{g_end:02d}.mp4"
                    specs = [
                        (
                            enrich_scene_craft_layers(
                                dict(getattr(b, "scene", None) or {}), project
                            ),
                            float(b.duration),
                            str(getattr(b, "transition", "portal_wipe") or "portal_wipe"),
                        )
                        for _, b in group
                    ]
                    effectcraft_scene_world.render_continuous_world(
                        specs,
                        world_path,
                        width=out_w,
                        height=out_h,
                        fps=float(fps),
                        transparent=False,
                        base_dir=project.root,
                    )
                    _persist_ecproj(
                        world_path, ecproj_dir, f"{deliv_id}-world-{g_start:02d}-{g_end:02d}"
                    )
                    trans = getattr(group[0][1], "transition", "cross_dissolve") or "cross_dissolve"
                    return (
                        PromoBeatMedia(
                            index=g_start,
                            duration=sum(float(b.duration) for _, b in group),
                            backdrop_path=world_path,
                            overlay_path=None,
                            title_path=None,
                            transition=trans,
                        ),
                        local_fallbacks,
                        local_notes,
                    )

                idx, beat = group[0]
                b_dur = float(beat.duration)
                custom_scene = getattr(beat, "scene", None)
                if isinstance(custom_scene, dict) and custom_scene:
                    from media_studio import effectcraft_scene

                    # Inject brand palette/font defaults for figcraft and vectorcraft scene layers.
                    enriched_scene = enrich_scene_craft_layers(custom_scene, project)
                    backdrop_path = media_dir / f"{deliv_id}-b{idx:02d}-scene.mp4"
                    c_key = compute_beat_cache_key(project, beat, idx, aspect=aspect, fps=fps)
                    force_beat = beats is not None and idx in set(beats)
                    cached_clip = None if force_beat else get_cached_beat(cache_dir, c_key)
                    if cached_clip is not None:
                        shutil.copyfile(cached_clip, backdrop_path)
                    else:
                        effectcraft_scene.render_custom_scene(
                            enriched_scene,
                            backdrop_path,
                            width=out_w,
                            height=out_h,
                            duration=b_dur,
                            fps=float(fps),
                            transparent=False,
                            base_dir=project.root,
                        )
                        put_cached_beat(cache_dir, c_key, backdrop_path)
                        _persist_ecproj(backdrop_path, ecproj_dir, f"{deliv_id}-b{idx:02d}-scene")
                    overlay_path, title_path = None, None
                else:
                    backdrop_path = media_dir / f"{deliv_id}-b{idx:02d}-backdrop.mp4"
                    promo_backdrop.render_motion_backdrop(
                        backdrop_path,
                        primary=primary_col,
                        secondary=secondary_col,
                        accent=accent_col,
                        ink=ink_col,
                        width=out_w,
                        height=out_h,
                        duration=b_dur,
                        fps=fps,
                        beat_kind=beat.kind,
                        logo_data_uri=logo_uri,
                        brand_title=project.title,
                    )
                    overlay_path, title_path, layer_failures = _render_beat_layers(
                        project,
                        beat,
                        media_dir,
                        deliv_id=deliv_id,
                        beat_index=idx,
                        out_w=out_w,
                        out_h=out_h,
                        fps=fps,
                        accent_color=accent_col,
                        primary_color=primary_col,
                    )
                    _persist_ecproj(overlay_path, ecproj_dir, f"{deliv_id}-b{idx:02d}-v2")
                    _persist_ecproj(title_path, ecproj_dir, f"{deliv_id}-b{idx:02d}-v3")
                    if layer_failures:
                        local_fallbacks.add(idx)
                        local_notes.extend(layer_failures)

                trans = getattr(beat, "transition", "cross_dissolve") or "cross_dissolve"
                return (
                    PromoBeatMedia(
                        index=idx,
                        duration=b_dur,
                        backdrop_path=backdrop_path,
                        overlay_path=overlay_path,
                        title_path=title_path,
                        transition=trans,
                    ),
                    local_fallbacks,
                    local_notes,
                )

            workers = _gpu_render_workers(len(beat_groups))
            if workers > 1 and len(beat_groups) > 1:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    group_results = list(pool.map(_render_group, beat_groups))
            else:
                group_results = [_render_group(g) for g in beat_groups]

            beat_media_list: list[PromoBeatMedia] = []
            for bm, fbs, nts in group_results:
                beat_media_list.append(bm)
                fallback_beats.update(fbs)
                notes.extend(nts)

            vo_path = None if audio_engine == "soundcraft" else vo_audio
            sfx_path = None if audio_engine == "soundcraft" else sfx_audio
            # Assemble native FilmCraft .fcproj project with discrete audio tracks.
            fcproj_path = project.root / "out" / "promo" / f"{deliv_id}.fcproj"
            build_promo_v2_fcproj(
                project.slug,
                fcproj_path,
                beat_media_list,
                bounced_master,
                width=out_w,
                height=out_h,
                fps=float(fps),
                vo_path=vo_path,
                sfx_path=sfx_path,
            )

            # Headless FilmCraft export (single-pass BT.709 when already compliant)
            intermediate_mp4 = scratch / f"{deliv_id}-fc-export.mp4"
            export_result = export_promo_v2_fcproj(
                fcproj_path,
                intermediate_mp4,
                target_lufs=project.loudness_lufs,
                fps=float(fps),
            )
            # Backward-compatible with Path-returning mocks/stubs.
            export_render_path = export_result[1] if isinstance(export_result, tuple) else "unknown"

            if _needs_bt709_reencode(intermediate_mp4):
                video.encode_with_loudness(
                    intermediate_mp4, final_mp4, target_lufs=project.loudness_lufs, fps=fps
                )
            else:
                final_mp4.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(intermediate_mp4, final_mp4)
            rendered_paths[deliv_id] = final_mp4
            qc_results[deliv_id] = video.qc_report(
                final_mp4,
                expected_duration=effective_plan.total_duration,
                target_lufs=project.loudness_lufs,
                engine="promo_v2",
                render_path=export_render_path,
            )

        # 3. Write promo-render-meta.json
        beat_ranges: list[dict[str, Any]] = []
        cursor_meta = 0.0
        for b_idx, b_item in enumerate(effective_plan.beats):
            b_start = round(cursor_meta, 3)
            b_end = round(cursor_meta + b_item.duration, 3)
            beat_ranges.append(
                {
                    "index": b_idx,
                    "kind": b_item.kind,
                    "start": b_start,
                    "end": b_end,
                    "duration": round(b_item.duration, 3),
                    "text": b_item.text,
                }
            )
            cursor_meta += b_item.duration

        word_meta: list[dict[str, Any]] = []
        for w_idx, w_obj in enumerate(word_timings):
            entry: dict[str, Any] = {"word": w_obj.word, "start": w_obj.start, "end": w_obj.end}
            if w_idx < len(word_beat_indices):
                entry["beat_index"] = word_beat_indices[w_idx]
            word_meta.append(entry)

        meta_path = project.root / "out" / "promo" / "promo-render-meta.json"
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        meta_path.write_text(
            json.dumps(
                {
                    "project_slug": project.slug,
                    "total_duration": round(effective_plan.total_duration, 3),
                    "auto_music_used": auto_music_used,
                    "fallback_beats": sorted(fallback_beats),
                    "beat_ranges": beat_ranges,
                    "word_timings": word_meta,
                    "beat_grid": plan.beat_grid,
                    "audio_mode": plan.audio_mode,
                    "composer": "v2",
                    "audio_engine": audio_engine,
                    "render_path": export_render_path,
                    "engine_version": (
                        CraftAppAdapter("filmcraft").version()
                        if CraftAppAdapter("filmcraft").is_available()
                        else "unknown"
                    ),
                    "bpm": round(bpm, 2),
                    "sfx_profile": sfx_profile,
                    "snap_to_music": bool(getattr(effective_plan, "snap_to_music", True)),
                    "sfx_count": len(sfx_cues),
                    "scraft_path": str(scraft_path) if scraft_path is not None else None,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

        # 4. OpenTimelineIO interchange export
        primary_deliv = deliverables[0]
        primary_path = rendered_paths[primary_deliv]
        export_otio_timeline(project, effective_plan, primary_deliv, primary_path, fps=fps)

        return PromoRenderResult(
            gated=False,
            storyboard=storyboard_path,
            deliverables=rendered_paths,
            qc=qc_results,
            notes=tuple(notes),
        )
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
