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
import subprocess
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any

from media_studio import (
    audio,
    effectcraft,
    effectcraft_3d,
    effectcraft_svg,
    html_motion,
    promo_audio,
    promo_audio_stems,
    promo_backdrop,
    promo_music_sfx,
    promo_storyboard,
    stage_3d,
    svg_acquire,
    video,
)
from media_studio.library import LIBRARY_ROOT, search_assets
from media_studio.manifest import Project
from media_studio.promo import (
    DEFAULT_DELIVERABLES,
    OUTPUT_SIZE,
    PromoError,
    PromoPlan,
    PromoRenderResult,
    _aspect_for_deliverable,
    _pad_audio,
    export_otio_timeline,
)
from media_studio.promo_gen_policy import validate_video_gen_request
from media_studio.promo_v2_filmcraft import (
    PromoBeatMedia,
    build_promo_v2_fcproj,
    export_promo_v2_fcproj,
)
from media_studio.sfx import SfxCue
from media_studio.tts import WordTiming, synthesize_speech

logger = logging.getLogger(__name__)

SCRATCH_ROOT = Path(tempfile.gettempdir()) / "media-studio" / "promo-v2"


def _resolve_bgm_track(
    project: Project,
    scratch: Path,
    *,
    target_duration: float,
    library_root: Path = LIBRARY_ROOT,
    allow_auto_bed: bool = True,
) -> Path:
    """Resolve a background music file from project assets, media library, or auto-bed."""

    for key in ("music", "bgm"):
        rel = project.assets.get(key)
        if rel and (project.root / rel).is_file():
            return (project.root / rel).resolve()

    try:
        matches = search_assets(type="audio", tags=["bgm"], root=library_root)
        if matches:
            # Prefer real downloaded music over synthetic fallback beds
            real_matches = [
                m
                for m in matches
                if "real" in m.tags
                or "online" in m.name
                or not (
                    m.name.startswith("bgm-0") and ("ambient-" in m.name or "tech-pulse-" in m.name)
                )
            ]
            chosen = real_matches[0] if real_matches else matches[0]
            return chosen.file_path.resolve()
    except Exception as exc:
        logger.warning("Library search for BGM failed: %s", exc)

    if allow_auto_bed:
        auto_bed = promo_audio.build_auto_music_bed(scratch, total_duration=target_duration)
        if auto_bed and auto_bed.is_file():
            return auto_bed.resolve()

    raise PromoError("no background music resolved for promo v2; add music to assets or library")


def _extract_hero_frame(video_or_anim: Path, output_png: Path) -> Path:
    """Extract a representative RGBA frame from video or image."""

    output_png.parent.mkdir(parents=True, exist_ok=True)
    if video_or_anim.suffix.lower() == ".png":
        shutil.copy(video_or_anim, output_png)
        return output_png

    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        "0.5",
        "-i",
        str(video_or_anim),
        "-vframes",
        "1",
        "-pix_fmt",
        "rgba",
        str(output_png),
    ]
    subprocess.run(cmd, check=False)
    if not output_png.is_file():
        cmd[6] = "0.0"
        subprocess.run(cmd, check=False)
    return output_png


def _composite_overlays(
    paths: list[Path],
    output: Path,
    *,
    width: int,
    height: int,
    duration: float,
    fps: int,
) -> Path | None:
    """Overlay several transparent clips into one ProRes 4444 clip (best effort)."""

    existing = [p for p in paths if p.is_file()]
    if not existing:
        return None
    if len(existing) == 1:
        return existing[0]

    inputs: list[str] = []
    for p in existing:
        inputs.extend(["-i", str(p)])

    filter_parts = ["[0:v]format=yuva444p10le[base]"]
    prev = "base"
    for index in range(1, len(existing)):
        out_label = f"v{index}"
        filter_parts.append(f"[{prev}][{index}:v]overlay=0:0:format=auto[{out_label}]")
        prev = out_label

    output.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        *inputs,
        "-filter_complex",
        ";".join(filter_parts),
        "-map",
        f"[{prev}]",
        "-t",
        f"{float(duration):.6f}",
        "-r",
        str(int(fps)),
        "-c:v",
        "prores_ks",
        "-profile:v",
        "4444",
        "-pix_fmt",
        "yuva444p10le",
        str(output),
    ]
    completed = subprocess.run(cmd, capture_output=True, text=True)
    if completed.returncode != 0 or not output.is_file():
        logger.warning("Overlay composite failed, using first layer: %s", completed.stderr[-400:])
        return existing[0]
    return output


def _render_beat_layers(
    project: Project,
    beat: Any,
    scratch: Path,
    *,
    deliv_id: str,
    beat_index: int,
    out_w: int,
    out_h: int,
    fps: int,
    accent_color: str,
    primary_color: str,
) -> tuple[Path | None, Path | None, list[str]]:
    """Render V2 (3D card / Blender pass / SVG) and V3 (preset title / CTA / SVG) layers.

    Returns ``(v2_path, v3_path, failures)`` where ``failures`` names every optional
    layer that could not be produced, so the caller can surface silent drops instead
    of masking them.
    """

    b_dur = float(getattr(beat, "duration", 3.0))
    prefix = f"{deliv_id}-b{beat_index:02d}"
    failures: list[str] = []

    camera_move = getattr(beat, "camera_move", None) or "orbit_dolly"
    raw_card_3d = getattr(beat, "card_3d", False)
    card_3d = raw_card_3d if isinstance(raw_card_3d, dict) and raw_card_3d else None

    v2_path: Path | None = None
    v3_path: Path | None = None
    has_v2_card_or_mesh = False

    def render_card(still: Path, label: str) -> Path | None:
        scene_mov = scratch / f"{prefix}-v2_{label}.mov"
        return effectcraft_3d.render_3d_card_scene(
            [still],
            output=scene_mov,
            title=getattr(beat, "text", "")[:40],
            subtitle=getattr(beat, "kind", "").upper(),
            width=out_w,
            height=out_h,
            duration=b_dur,
            fps=float(fps),
            camera_move=camera_move,
            accent_color=accent_color,
            card_3d=card_3d,
            render_fps=float(fps),
        )

    # 1. V2 layer: Hybrid Blender 3D mesh pass or Playwright HTML UI card -> EffectCraft 3D
    model_asset = getattr(beat, "model_asset", None)
    should_blender = bool(model_asset) or effectcraft_3d.should_use_blender_stage(
        beat.to_dict() if hasattr(beat, "to_dict") else {}
    )

    if should_blender:
        model_path = None
        if model_asset and model_asset in project.assets:
            model_path = project.root / project.assets[model_asset]
        elif isinstance(getattr(beat, "model_path", None), (str, Path)):
            model_path = Path(beat.model_path)

        spec = stage_3d.Stage3DSpec(
            model_path=model_path,
            primary_color=primary_color,
            accent_color=accent_color,
        )
        blender_still = scratch / f"{prefix}-blender.png"
        try:
            stage_3d.render_3d_stage_still(spec, blender_still, width=out_w, height=out_h)
            if blender_still.is_file():
                v2_path = render_card(blender_still, "blendercard")
                has_v2_card_or_mesh = True
            else:
                failures.append(f"beat {beat_index}: Blender still was not written")
        except Exception as exc:
            logger.warning("Blender stage 3D render failed for beat %d: %s", beat_index, exc)
            failures.append(f"beat {beat_index}: Blender stage failed: {exc}")

    elif getattr(beat, "template", None):
        card_mov = scratch / f"{prefix}-card_motion.mov"
        try:
            html_motion.render_html_motion(
                beat.template,
                output=card_mov,
                project=project,
                width=out_w,
                height=out_h,
                fps=fps,
                duration=b_dur,
                transparent=True,
            )
            hero_png = scratch / f"{prefix}-card_hero.png"
            _extract_hero_frame(card_mov, hero_png)
            if hero_png.is_file():
                v2_path = render_card(hero_png, "card3d")
                has_v2_card_or_mesh = True
            else:
                failures.append(f"beat {beat_index}: HTML card hero frame was not written")
        except Exception as exc:
            logger.warning("UI card 3D render failed for beat %d: %s", beat_index, exc)
            failures.append(f"beat {beat_index}: UI card render failed: {exc}")

    # 2. SVG acquisition & vector assembly rendering (all declared queries)
    svg_queries = list(getattr(beat, "svg_queries", ()) or ())
    svg_target = "v3" if has_v2_card_or_mesh else "v2"
    svg_movs: list[Path] = []
    for svg_index, query in enumerate(svg_queries):
        try:
            svg_res = svg_acquire.acquire_svg_asset(
                query, scratch / f"{prefix}-svg{svg_index}", allow_gen_fallback=False
            )
            if svg_res and svg_res.path.suffix.lower() == ".svg":
                svg_markup = svg_res.path.read_text(encoding="utf-8")
                if len(svg_queries) == 1:
                    svg_out = scratch / f"{prefix}-{svg_target}_svg.mov"
                else:
                    svg_out = scratch / f"{prefix}-svg{svg_index}_layer.mov"
                svg_movs.append(
                    effectcraft_svg.render_svg_assembly_comp(
                        svg_markup,
                        output=svg_out,
                        duration=b_dur,
                        width=out_w,
                        height=out_h,
                        fps=float(fps),
                        front_color=accent_color,
                        render_fps=float(fps),
                    )
                )
            elif svg_res:
                failures.append(
                    f"beat {beat_index}: SVG query {query!r} resolved non-vector "
                    f"{svg_res.path.name}"
                )
        except Exception as exc:
            logger.warning(
                "SVG acquire/render failed for beat %d query %r: %s", beat_index, query, exc
            )
            failures.append(f"beat {beat_index}: SVG {query!r} failed: {exc}")

    svg_mov: Path | None = None
    if len(svg_movs) == 1:
        svg_mov = svg_movs[0]
    elif svg_movs:
        svg_mov = _composite_overlays(
            svg_movs,
            scratch / f"{prefix}-{svg_target}_svg.mov",
            width=out_w,
            height=out_h,
            duration=b_dur,
            fps=fps,
        )

    if not has_v2_card_or_mesh and svg_mov:
        v2_path = svg_mov
    elif has_v2_card_or_mesh and svg_mov:
        v3_path = svg_mov

    # 3. V3 layer: EffectCraft promo preset for title / CTA (never overwrites SVG V3)
    preset = getattr(beat, "preset", None)
    if preset:
        preset_out = scratch / f"{prefix}-v3_preset.mov"
        try:
            m_res = effectcraft.render_promo_preset(
                preset,
                output=preset_out,
                text=getattr(beat, "text", "")[:56],
                subtext=getattr(beat, "kind", "").upper(),
                project=project,
                width=out_w,
                height=out_h,
                fps=fps,
                duration=b_dur,
            )
            preset_path = m_res.output
            if v3_path is None:
                v3_path = preset_path
            elif preset_path.is_file():
                v3_path = _composite_overlays(
                    [v3_path, preset_path],
                    scratch / f"{prefix}-v3_combined.mov",
                    width=out_w,
                    height=out_h,
                    duration=b_dur,
                    fps=fps,
                )
        except Exception as exc:
            logger.warning("EffectCraft preset render failed for beat %d: %s", beat_index, exc)
            failures.append(f"beat {beat_index}: preset {preset!r} failed: {exc}")

    return v2_path, v3_path, failures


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

        if plan.audio_mode == "bgm-only":
            bgm_path = _resolve_bgm_track(
                project,
                scratch,
                target_duration=plan.total_duration,
                library_root=library_root,
                allow_auto_bed=auto_music,
            )
            auto_music_used = bgm_path.parent == scratch.resolve()
            sync_plan = promo_music_sfx.snap_beats_to_music(effective_plan.beats, bgm_path, fps=fps)
            effective_plan = replace(
                effective_plan,
                beats=sync_plan.effective_beats,
                total_duration=sync_plan.total_duration,
            )
            bpm = sync_plan.bpm
            sfx_cues = promo_music_sfx.build_luxury_sfx_cues(
                sync_plan, effective_plan.beats, library_root=library_root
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
            beat_starts: list[float] = []
            cursor_sfx = 0.0
            for beat in effective_plan.beats:
                beat_starts.append(round(cursor_sfx, 4))
                cursor_sfx += float(beat.duration)
            vo_sync_plan = promo_music_sfx.BeatSyncPlan(
                bpm=120.0,
                beats=tuple(beat_starts),
                downbeats=tuple(beat_starts),
                beat_starts=tuple(beat_starts),
                effective_beats=effective_plan.beats,
                total_duration=effective_plan.total_duration,
            )
            sfx_cues = promo_music_sfx.build_luxury_sfx_cues(
                vo_sync_plan, effective_plan.beats, library_root=library_root
            )
            sfx_audio = promo_audio_stems.render_sfx_stem(
                sfx_cues,
                media_dir / "audio-sfx.wav",
                total_duration=effective_plan.total_duration,
                target_lufs=-20.0,
                library_root=library_root,
            )

        # Brand palette and styling tokens
        primary_col = project.brand.palette.get("primary", "#080B11")
        secondary_col = project.brand.palette.get("secondary", "#1E293B")
        accent_col = project.brand.palette.get("accent", "#8B5CF6")
        ink_col = project.brand.palette.get("ink", "#F8FAFC")
        logo_uri = promo_backdrop.logo_to_data_uri(promo_backdrop.resolve_brand_logo(project))

        rendered_paths: dict[str, Path] = {}
        qc_results: dict[str, Any] = {}

        # 2. Per-deliverable loop: render visual components & compile FilmCraft project
        fallback_beats: set[int] = set()
        for deliv_id, final_mp4 in target_paths.items():
            aspect = _aspect_for_deliverable(project, deliv_id)
            out_w, out_h = OUTPUT_SIZE[aspect]
            beat_media_list: list[PromoBeatMedia] = []

            for idx, beat in enumerate(effective_plan.beats):
                b_dur = float(beat.duration)
                custom_scene = getattr(beat, "scene", None)
                if isinstance(custom_scene, dict) and custom_scene:
                    from media_studio import effectcraft_scene

                    backdrop_path = media_dir / f"{deliv_id}-b{idx:02d}-scene.mp4"
                    effectcraft_scene.render_custom_scene(
                        custom_scene,
                        backdrop_path,
                        width=out_w,
                        height=out_h,
                        duration=b_dur,
                        fps=float(fps),
                        transparent=False,
                        base_dir=project.root,
                    )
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
                    if layer_failures:
                        fallback_beats.add(idx)
                        notes.extend(layer_failures)

                trans = getattr(beat, "transition", "cross_dissolve") or "cross_dissolve"
                beat_media_list.append(
                    PromoBeatMedia(
                        index=idx,
                        duration=b_dur,
                        backdrop_path=backdrop_path,
                        overlay_path=overlay_path,
                        title_path=title_path,
                        transition=trans,
                    )
                )

            # Assemble native FilmCraft .fcproj project with discrete audio tracks.
            fcproj_path = project.root / "out" / "promo" / f"{deliv_id}.fcproj"
            build_promo_v2_fcproj(
                project.slug,
                fcproj_path,
                beat_media_list,
                mastered_audio,
                width=out_w,
                height=out_h,
                fps=float(fps),
                vo_path=vo_audio,
                sfx_path=sfx_audio,
            )

            # Headless FilmCraft export
            intermediate_mp4 = scratch / f"{deliv_id}-fc-export.mp4"
            export_promo_v2_fcproj(
                fcproj_path,
                intermediate_mp4,
                target_lufs=project.loudness_lufs,
            )

            # Conform color and loudness to BT.709
            video.encode_with_loudness(
                intermediate_mp4, final_mp4, target_lufs=project.loudness_lufs, fps=fps
            )
            rendered_paths[deliv_id] = final_mp4
            qc_results[deliv_id] = video.qc_report(
                final_mp4,
                expected_duration=effective_plan.total_duration,
                target_lufs=project.loudness_lufs,
                engine="promo_v2",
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
                    "bpm": round(bpm, 2),
                    "sfx_count": len(sfx_cues),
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
