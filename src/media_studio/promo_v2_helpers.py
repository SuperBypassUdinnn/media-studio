"""Promo v2 beat rendering, GPU concurrency, BT.709 probing, and cache helpers.

Purpose:
    Extracts helper primitives from ``promo_v2`` so each module stays under
    the 600-LOC ceiling while preserving ``render_promo_v2`` orchestration.

Data & Logic Flow:
    ``PromoBeat`` / media outputs -> ``_render_beat_layers`` /
    ``_resolve_bgm_track`` / ``_gpu_render_workers`` / ``_needs_bt709_reencode``
    / ``_persist_ecproj`` -> normalized per-beat media paths and probes.

Key Components:
    - ``_gpu_render_workers`` / ``_needs_bt709_reencode`` / ``_persist_ecproj``
    - ``_direct_sync_plan`` / ``_resolve_bgm_track`` / ``_extract_hero_frame``
    - ``_composite_overlays`` / ``_render_beat_layers``
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from media_studio import (
    effectcraft,
    effectcraft_3d,
    effectcraft_svg,
    figcraft,
    html_motion,
    promo_audio,
    promo_music_sfx,
    stage_3d,
    svg_acquire,
    vectorcraft,
)
from media_studio.effectcraft_scene_helpers import (
    normalize_figcraft_layer,
    normalize_vectorcraft_layers,
)
from media_studio.library import LIBRARY_ROOT, search_assets
from media_studio.manifest import Project
from media_studio.promo import PromoBeat, PromoError
from media_studio.promo_planner import BEAT_CAMERA_CHOREOGRAPHY

# Legacy moves plus every choreography matrix value are recognized camera targets.
_KNOWN_CAMERA_MOVES = frozenset(
    {"dolly", "pan", "orbit", "dof", "orbit_dolly", *BEAT_CAMERA_CHOREOGRAPHY.values()}
)

logger = logging.getLogger(__name__)


def _gpu_render_workers(group_count: int) -> int:
    """Return bounded worker concurrency respecting available GPU VRAM."""

    cap = min(4, max(1, os.cpu_count() or 1), max(1, group_count))
    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            vals = [int(ln.strip()) for ln in proc.stdout.splitlines() if ln.strip().isdigit()]
            if vals:
                free_mib = max(vals)
                if free_mib < 5120:
                    return 1
                if free_mib < 8192:
                    return min(2, cap)
    except Exception:
        pass
    return cap


def _needs_bt709_reencode(mp4_path: Path) -> bool:
    """Return True when ``mp4_path`` lacks h264/yuv420p/bt709/tv tags."""

    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=codec_name,pix_fmt,color_space,color_range",
            "-of",
            "json",
            str(mp4_path),
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return True
    try:
        streams = json.loads(proc.stdout or "{}").get("streams") or []
        if not streams:
            return True
        st = streams[0]
        return not (
            st.get("codec_name") == "h264"
            and st.get("pix_fmt") == "yuv420p"
            and st.get("color_space") == "bt709"
            and st.get("color_range") == "tv"
        )
    except Exception:
        return True


def _persist_ecproj(src_media: Path | None, ecproj_dir: Path, label: str) -> None:
    """Persist an EffectCraft ``.ecproj`` project file beside promo outputs."""

    if src_media is None:
        return
    ec_src = Path(src_media).with_suffix(".ecproj")
    if ec_src.is_file():
        ecproj_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ec_src, ecproj_dir / f"{label}.ecproj")


def _direct_sync_plan(
    beats: tuple[PromoBeat, ...], *, bpm: float = 120.0
) -> promo_music_sfx.BeatSyncPlan:
    """Build a BeatSyncPlan directly from authored beat durations without tempo snapping."""

    beat_starts: list[float] = []
    cursor = 0.0
    for beat in beats:
        beat_starts.append(round(cursor, 4))
        cursor += float(beat.duration)
    return promo_music_sfx.BeatSyncPlan(
        bpm=round(float(bpm), 2),
        beats=tuple(beat_starts),
        downbeats=tuple(beat_starts),
        beat_starts=tuple(beat_starts),
        effective_beats=beats,
        total_duration=round(cursor, 4),
    )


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
    if camera_move not in _KNOWN_CAMERA_MOVES:
        camera_move = "orbit_dolly"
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

        screen_tex: Path | None = None
        raw_scr = getattr(beat, "screen_texture_path", None)
        if isinstance(raw_scr, (str, Path)) and str(raw_scr):
            cand = Path(raw_scr)
            screen_tex = cand if cand.is_absolute() else (project.root / cand)
        preset_geom = str(
            getattr(beat, "preset_geometry", None)
            or getattr(beat, "blender_preset", None)
            or "luxury-perfume-flacon"
        )

        spec = stage_3d.Stage3DSpec(
            model_path=model_path,
            preset_geometry=preset_geom,
            primary_color=primary_color,
            accent_color=accent_color,
            screen_texture_path=screen_tex,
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

    elif (fig_spec := normalize_figcraft_layer(beat, project)) is not None:
        try:
            from media_studio import effectcraft_scene

            fig_png = figcraft.materialize_scene_layer(
                fig_spec,
                scratch,
                width=out_w,
                height=out_h,
                base_dir=project.root,
                index=beat_index,
            )
            if fig_png.is_file():
                fig_dpr = float(fig_spec.get("dpr", fig_spec.get("render_scale", 2.0)))
                inv_pct = round(100.0 / max(0.25, fig_dpr), 3)
                fig_scene: dict[str, Any] = {
                    "stage": {"transparent": True},
                    "camera": {
                        "pos": {"start": [0.5, 0.5, -1420.0], "end": [0.5, 0.5, -1260.0]},
                    },
                    "layers": [
                        {
                            "type": "card",
                            "name": f"figcraft_{beat_index:02d}",
                            "path": str(fig_png),
                            "self_lit": True,
                            "scale": [inv_pct, inv_pct, 100.0],
                            "animate": {
                                "pos": {
                                    "start": [0.5, 0.53, -120.0],
                                    "end": [0.5, 0.5, 0.0],
                                    "ease": "speed_ramp",
                                },
                                "rotationY": {"start": 10.0, "end": 0.0, "ease": "expo_out"},
                            },
                        }
                    ],
                }
                fig_mov = scratch / f"{prefix}-v2_figcraft.mov"
                v2_path = effectcraft_scene.render_custom_scene(
                    fig_scene,
                    fig_mov,
                    width=out_w,
                    height=out_h,
                    duration=b_dur,
                    fps=float(fps),
                    transparent=True,
                    base_dir=project.root,
                )
                has_v2_card_or_mesh = True
            else:
                failures.append(f"beat {beat_index}: FigCraft card was not written")
        except Exception as exc:
            logger.warning("FigCraft card render failed for beat %d: %s", beat_index, exc)
            failures.append(f"beat {beat_index}: FigCraft card failed: {exc}")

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

    # 2. SVG acquisition, VectorCraft authoring, & vector assembly rendering
    svg_queries = list(getattr(beat, "svg_queries", ()) or ())
    vec_specs = normalize_vectorcraft_layers(beat, accent_color)
    svg_target = "v3" if has_v2_card_or_mesh else "v2"
    svg_movs: list[Path] = []
    total_vectors = len(svg_queries) + len(vec_specs)
    for svg_index, query in enumerate(svg_queries):
        try:
            svg_res = svg_acquire.acquire_svg_asset(
                query, scratch / f"{prefix}-svg{svg_index}", allow_gen_fallback=False
            )
            if svg_res and svg_res.path.suffix.lower() == ".svg":
                svg_markup = svg_res.path.read_text(encoding="utf-8")
                if total_vectors == 1:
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

    for vec_index, vec_spec in enumerate(vec_specs):
        try:
            svg_markup = vectorcraft.materialize_scene_svg(
                vec_spec,
                scratch / f"{prefix}-vec{vec_index}",
                width=out_w,
                height=out_h,
                base_dir=project.root,
                index=vec_index,
            )
            if total_vectors == 1:
                vec_out = scratch / f"{prefix}-{svg_target}_vectorcraft.mov"
            else:
                vec_out = scratch / f"{prefix}-vec{vec_index}_layer.mov"
            svg_movs.append(
                effectcraft_svg.render_svg_assembly_comp(
                    svg_markup,
                    output=vec_out,
                    duration=b_dur,
                    width=out_w,
                    height=out_h,
                    fps=float(fps),
                    front_color=str(vec_spec.get("front_color") or accent_color),
                    extrusion=bool(vec_spec.get("extrusion", False)),
                    preserve_shape_colors=bool(vec_spec.get("preserve_shape_colors", True)),
                    render_fps=float(fps),
                )
            )
        except Exception as exc:
            logger.warning(
                "VectorCraft render failed for beat %d item %d: %s", beat_index, vec_index, exc
            )
            failures.append(f"beat {beat_index}: VectorCraft failed: {exc}")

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
