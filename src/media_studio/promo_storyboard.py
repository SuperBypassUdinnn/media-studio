"""Real mid-beat storyboard renderer for Gate 1 promo approval.

Purpose:
    Generates ``out/promo/storyboard.png`` by rendering mid-beat composite
    preview frames from staged assets, motion backdrops, HTML cards, and
    EffectCraft presets instead of abstract wireframe placeholders.

Data & Logic Flow:
    PromoPlan beats -> mid-beat backdrop + overlay still frames -> contact sheet PNG.

Key Components:
    - ``render_real_storyboard``
"""

from __future__ import annotations

import io
import logging
import subprocess
import tempfile
import textwrap
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from media_studio import media
from media_studio.html_motion import HtmlMotionError, render_html_motion
from media_studio.manifest import Project
from media_studio.promo_backdrop import (
    _hex_rgb,
    logo_to_data_uri,
    render_motion_backdrop,
    resolve_brand_logo,
)

logger = logging.getLogger(__name__)


def _extract_mid_frame(video_path: Path, at_sec: float) -> Image.Image | None:
    if not video_path.is_file():
        return None
    cmd = [
        media.FFMPEG,
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{max(0.05, at_sec):.3f}",
        "-i",
        str(video_path),
        "-vframes",
        "1",
        "-f",
        "image2pipe",
        "-vcodec",
        "png",
        "-",
    ]
    cp = subprocess.run(cmd, capture_output=True, timeout=15, check=False)
    if cp.returncode != 0 or not cp.stdout:
        return None
    try:
        return Image.open(io.BytesIO(cp.stdout)).convert("RGBA")
    except Exception:
        return None


def _preview_dimensions(project: Project, plan: Any) -> tuple[int, int, int, int]:
    """Return ``(preview_w, preview_h, canonical_w, canonical_h)`` for the primary aspect."""

    aspects = tuple(getattr(plan, "aspects", ()) or ())
    if not aspects and getattr(project, "deliverables", None):
        aspects = tuple(d.aspect for d in project.deliverables if getattr(d, "aspect", None))
    primary = aspects[0] if aspects else "16:9"
    if primary == "9:16":
        return (540, 960, 1080, 1920)
    if primary == "1:1":
        return (540, 540, 1080, 1080)
    return (960, 540, 1920, 1080)


def _render_preview_frame_for_beat(
    project: Project,
    beat: Any,
    scratch: Path,
    idx: int,
    *,
    logo_uri: str | None,
    preview_dims: tuple[int, int, int, int] = (960, 540, 1920, 1080),
) -> Image.Image | None:
    from media_studio.effectcraft import EffectCraftError, render_promo_preset

    prev_w, prev_h, canon_w, canon_h = preview_dims
    primary = project.brand.palette.get("primary", "#080B11")
    secondary = project.brand.palette.get("secondary", "#1E293B")
    accent = project.brand.palette.get("accent", "#8B5CF6")
    ink = project.brand.palette.get("ink", "#F8FAFC")

    if beat.asset_id and beat.asset_id in project.assets:
        asset_path = project.root / project.assets[beat.asset_id]
        if asset_path.is_file():
            if asset_path.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                try:
                    return Image.open(asset_path).convert("RGBA")
                except Exception:
                    return None
            if asset_path.suffix.lower() in (".mp4", ".mov", ".mkv", ".webm"):
                return _extract_mid_frame(asset_path, 0.2)

    if getattr(beat, "scene", None):
        from media_studio.effectcraft_scene import render_custom_scene_frame
        from media_studio.effectcraft_scene_helpers import enrich_scene_craft_layers

        sb_png = scratch / f"sb-scene-{idx}.png"
        try:
            render_custom_scene_frame(
                enrich_scene_craft_layers(beat.scene, project),
                sb_png,
                width=prev_w,
                height=prev_h,
                duration=float(getattr(beat, "duration", 3.0)),
                fps=30.0,
                base_dir=project.root,
                canonical_width=canon_w,
                canonical_height=canon_h,
            )
            if sb_png.is_file():
                return Image.open(sb_png).convert("RGBA")
        except Exception as exc:
            logger.warning("custom scene preview failed for beat %s: %s", idx, exc)

    preview_dur = 0.6
    bg_clip = scratch / f"sb-bg-{idx}.mp4"
    render_motion_backdrop(
        bg_clip,
        primary=primary,
        secondary=secondary,
        accent=accent,
        ink=ink,
        width=prev_w,
        height=prev_h,
        duration=preview_dur,
        fps=10,
        beat_kind=beat.kind,
        logo_data_uri=logo_uri,
        brand_title=project.title,
    )
    bg_img = _extract_mid_frame(bg_clip, preview_dur * 0.5)
    if bg_img is None:
        return None

    overlay_clip: Path | None = None
    overlay_img: Image.Image | None = None
    if getattr(beat, "figcraft", None) not in (None, False):
        from media_studio.effectcraft_scene_helpers import normalize_figcraft_layer

        fig_spec = normalize_figcraft_layer(beat, project)
        if fig_spec is not None:
            try:
                from media_studio.craft_adapter import CraftError
                from media_studio.figcraft import materialize_scene_layer

                fig_png = materialize_scene_layer(
                    fig_spec,
                    scratch,
                    width=canon_w,
                    height=canon_h,
                    base_dir=project.root,
                    index=idx,
                )
                if fig_png.is_file():
                    overlay_img = Image.open(fig_png).convert("RGBA")
            except (CraftError, OSError) as exc:
                logger.warning("figcraft preview failed for beat %s: %s", idx, exc)
    elif getattr(beat, "vectorcraft", None):
        from media_studio.effectcraft_scene_helpers import normalize_vectorcraft_layers

        vec_specs = normalize_vectorcraft_layers(beat, accent)
        if vec_specs:
            try:
                from media_studio.craft_adapter import CraftError
                from media_studio.svg_export import render_png
                from media_studio.vectorcraft import materialize_scene_svg

                svg_markup = materialize_scene_svg(
                    vec_specs[0],
                    scratch,
                    width=prev_w,
                    height=prev_h,
                    base_dir=project.root,
                    index=idx,
                )
                vec_svg = scratch / f"sb-vec-{idx}.svg"
                vec_png = scratch / f"sb-vec-{idx}.png"
                vec_svg.write_text(svg_markup, encoding="utf-8")
                render_png(vec_svg, vec_png, width=max(120, int(min(prev_w, prev_h) * 0.45)))
                if vec_png.is_file():
                    overlay_img = Image.open(vec_png).convert("RGBA")
            except (CraftError, OSError) as exc:
                logger.warning("vectorcraft preview failed for beat %s: %s", idx, exc)
    elif beat.template:
        html_mov = scratch / f"sb-html-{idx}.mov"
        try:
            from media_studio.promo import _beat_html_params

            params = _beat_html_params(
                project,
                beat,
                placement={"anchor_y": 0.46, "scale": 1.0, "zone": beat.layout_zone},
                logo_data_uri=logo_uri,
            )
            render_html_motion(
                beat.template,
                output=html_mov,
                params=params,
                project=project,
                width=prev_w,
                height=prev_h,
                fps=10,
                duration=preview_dur,
                transparent=True,
            )
            if html_mov.is_file():
                overlay_clip = html_mov
        except HtmlMotionError:
            overlay_clip = None
    elif beat.preset:
        ec_mov = scratch / f"sb-ec-{idx}.mov"
        try:
            ec_res = render_promo_preset(
                beat.preset,
                ec_mov,
                text=beat.text,
                subtext=project.title,
                project=project,
                width=prev_w,
                height=prev_h,
                fps=10,
                duration=preview_dur,
            )
            if ec_res.ok and ec_res.output.is_file():
                overlay_clip = ec_res.output
        except EffectCraftError:
            overlay_clip = None

    if overlay_img is not None:
        card_thumb = overlay_img.copy()
        card_thumb.thumbnail((int(bg_img.width * 0.72), int(bg_img.height * 0.72)))
        cx = (bg_img.width - card_thumb.width) // 2
        cy = (bg_img.height - card_thumb.height) // 2
        bg_img.alpha_composite(card_thumb, (cx, cy))
    elif overlay_clip is not None:
        ov_img = _extract_mid_frame(overlay_clip, preview_dur * 0.5)
        if ov_img is not None:
            ov_img = ov_img.resize(bg_img.size)
            bg_img = Image.alpha_composite(bg_img, ov_img)
    return bg_img


def render_real_storyboard(project: Project, plan: Any, destination: Path) -> Path:
    """Render a Gate 1 visual storyboard sheet with real mid-beat preview frames."""

    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    n_beats = max(1, len(plan.beats))
    tile_w, tile_h = 440, 320
    header_h = 64
    sheet_w = n_beats * tile_w + (n_beats + 1) * 16
    sheet_h = header_h + tile_h + 24

    canvas = Image.new("RGBA", (sheet_w, sheet_h), (8, 12, 22, 255))
    draw = ImageDraw.Draw(canvas)

    accent_hex = project.brand.palette.get("accent", "#8B5CF6")
    accent_rgb = _hex_rgb(accent_hex, (139, 92, 246))

    title_text = (
        f"STORYBOARD: {project.slug.upper()} | "
        f"{len(plan.beats)} BEATS (~{plan.total_duration:.1f}s est) | "
        f"GEN_CALLS={plan.estimated_gen_calls}"
    )
    draw.text((20, 22), title_text, fill=accent_rgb)

    logo_uri = logo_to_data_uri(resolve_brand_logo(project))
    preview_dims = _preview_dimensions(project, plan)
    with tempfile.TemporaryDirectory(prefix="ms-storyboard-") as tmp_dir:
        scratch = Path(tmp_dir)
        for idx, beat in enumerate(plan.beats):
            x0 = 16 + idx * (tile_w + 16)
            y0 = header_h + 8
            x1 = x0 + tile_w
            y1 = y0 + tile_h

            draw.rounded_rectangle(
                [x0, y0, x1, y1],
                radius=10,
                fill=(18, 24, 38, 255),
                outline=(45, 58, 86, 255),
                width=2,
            )
            draw.text(
                (x0 + 14, y0 + 12),
                f"BEAT {idx}: {beat.kind.upper()} ({beat.duration:.1f}s)",
                fill=accent_rgb,
            )
            source_label = (
                "custom-3d-scene"
                if getattr(beat, "scene", None)
                else (
                    "figcraft"
                    if getattr(beat, "figcraft", None) not in (None, False)
                    else (
                        "vectorcraft"
                        if getattr(beat, "vectorcraft", None)
                        else (beat.template or beat.preset or "backdrop")
                    )
                )
            )
            if beat.gen_prompt:
                source_label = f"{source_label} + backdrop-fallback"
            draw.text(
                (x0 + 14, y0 + 32),
                f"{beat.layout_zone} | {source_label} | {beat.transition}",
                fill=(148, 163, 184, 255),
            )

            box_x0, box_y0 = x0 + 14, y0 + 54
            box_x1, box_y1 = x1 - 14, y0 + 244
            draw.rounded_rectangle(
                [box_x0, box_y0, box_x1, box_y1],
                radius=6,
                fill=(10, 14, 24, 255),
                outline=(30, 41, 59, 255),
                width=1,
            )

            frame_img = _render_preview_frame_for_beat(
                project, beat, scratch, idx, logo_uri=logo_uri, preview_dims=preview_dims
            )
            if frame_img is not None:
                thumb = frame_img.copy()
                thumb.thumbnail((box_x1 - box_x0 - 4, box_y1 - box_y0 - 4))
                tx = box_x0 + ((box_x1 - box_x0) - thumb.width) // 2
                ty = box_y0 + ((box_y1 - box_y0) - thumb.height) // 2
                canvas.paste(thumb, (tx, ty), thumb if thumb.mode == "RGBA" else None)
            else:
                draw.text(
                    (box_x0 + 16, box_y0 + 82),
                    f"PREVIEW: {source_label}",
                    fill=(226, 232, 240, 255),
                )

            text_y = box_y1 + 10
            for line in textwrap.wrap(beat.text or "", width=52)[:3]:
                draw.text((x0 + 14, text_y), line, fill=(203, 213, 225, 255))
                text_y += 16

    canvas.save(destination, format="PNG")
    return destination
