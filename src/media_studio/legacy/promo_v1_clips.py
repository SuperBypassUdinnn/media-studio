"""Legacy Promo v1 FFmpeg clip builders, backdrop renderers, and audio helpers.

Purpose:
    Renders solid/backdrop clips, normalizes beat clips, composites overlays,
    pads/muxes audio tracks, and prepares HTML motion card parameters for v1.

Data & Logic Flow:
    ``PromoBeat`` + scratch dir -> FFmpeg / ``promo_backdrop`` /
    ``html_motion`` -> normalized per-beat clips & audio beds.

Key Components:
    - ``_render_solid_clip`` / ``_render_backdrop_clip`` / ``_normalize_clip``
    - ``_composite_overlay`` / ``_pad_audio`` / ``_mux_video_and_audio``
    - ``_mix_vo_and_music`` / ``_beat_html_params``
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from media_studio import media, promo_backdrop, video
from media_studio.manifest import Project
from media_studio.promo_types import (
    DELIVERABLE_ASPECT_MAP,
    PromoBeat,
)


def _p_get(name: str, default):
    import sys as _sys

    mod = _sys.modules.get("media_studio.promo")
    return getattr(mod, name, default) if mod is not None else default


def _value_from_text(text: str) -> int:
    """Parse the leading integer from ``text`` (e.g. "98% off" -> 98), else 98."""

    match = re.search(r"(\d+)", text or "")
    return int(match.group(1)) if match else 98


def _aspect_for_deliverable(project: Project, deliverable_id: str) -> str:
    for d in project.deliverables:
        if d.id == deliverable_id and d.resolution:
            if d.resolution == "1080x1920":
                return "9:16"
            if d.resolution == "1920x1080":
                return "16:9"
            if d.resolution == "1080x1080":
                return "1:1"
    if deliverable_id in DELIVERABLE_ASPECT_MAP:
        return DELIVERABLE_ASPECT_MAP[deliverable_id]
    if "9x16" in deliverable_id or "reel" in deliverable_id:
        return "9:16"
    if "1x1" in deliverable_id or "square" in deliverable_id:
        return "1:1"
    return "16:9"


def _resolve_reference_paths(project: Project, references: tuple[str, ...]) -> list[str]:
    resolved: list[str] = []
    for ref in references:
        rel = project.assets.get(ref)
        if rel:
            candidate = project.root / rel
            if candidate.is_file():
                resolved.append(str(candidate))
    return resolved


def _render_solid_clip(
    output: Path,
    *,
    width: int,
    height: int,
    duration: float,
    color: str,
    fps: int = 30,
    secondary: str = "#1E293B",
    accent: str = "#8B5CF6",
    **_unused: object,
) -> Path:
    def _clean(h: str, default: str) -> str:
        c = h.strip().lstrip("#")
        return c if len(c) == 6 else default

    col = _clean(color, "080b11")
    sec = _clean(secondary, "1e293b")
    acc = _clean(accent, "8b5cf6")

    vf = (
        f"scale={width}:{height}:flags=lanczos,scale=in_range=auto:out_range=limited,format=yuv420p"
    )
    bg_input = (
        f"gradients=s={width}x{height}:r={fps}:d={duration:.4f}:"
        f"c0=0x{col}:c1=0x{sec}:c2=0x{acc}:c3=0x{col}:speed=0.18"
    )

    def build(encoder_flags: list[str]) -> list[str]:
        return [
            _p_get("media", media).FFMPEG,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            bg_input,
            "-f",
            "lavfi",
            "-i",
            f"anullsrc=r=48000:cl=stereo:d={duration:.4f}",
            "-vf",
            vf,
            *encoder_flags,
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-shortest",
            str(output),
        ]

    _p_get("video", video).run_ffmpeg_encode_with_fallback(
        build,
        output=output,
        label=f"solid clip {output.name}",
        fps=fps,
        is_intermediate=True,
    )
    return output


_DEFAULT_SOLID_CLIP = _render_solid_clip


def _render_backdrop_clip(
    output: Path,
    *,
    width: int,
    height: int,
    duration: float,
    color: str,
    fps: int = 30,
    secondary: str = "#1E293B",
    accent: str = "#8B5CF6",
    ink: str = "#F8FAFC",
    beat_kind: str = "hook",
    logo_data_uri: str | None = None,
    brand_title: str = "",
) -> Path:
    if _render_solid_clip is not _DEFAULT_SOLID_CLIP:
        return _render_solid_clip(
            output,
            width=width,
            height=height,
            duration=duration,
            color=color,
            fps=fps,
            secondary=secondary,
            accent=accent,
            ink=ink,
            beat_kind=beat_kind,
            logo_data_uri=logo_data_uri,
            brand_title=brand_title,
        )
    return _p_get("promo_backdrop", promo_backdrop).render_motion_backdrop(
        output,
        primary=color,
        secondary=secondary,
        accent=accent,
        ink=ink,
        width=width,
        height=height,
        duration=duration,
        fps=fps,
        beat_kind=beat_kind,
        logo_data_uri=logo_data_uri,
        brand_title=brand_title,
    )


def _normalize_clip(
    source: Path,
    output: Path,
    *,
    width: int,
    height: int,
    duration: float,
    fps: int = 30,
) -> Path:
    image_exts = {".png", ".jpg", ".jpeg", ".webp"}
    vf = (
        f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={width}:{height},fps={fps},scale=in_range=auto:out_range=limited,format=yuv420p"
    )
    audio_input = f"anullsrc=r=48000:cl=stereo:d={duration:.4f}"
    time_flag = f"{duration:.4f}"

    def build(encoder_flags: list[str]) -> list[str]:
        if source.suffix.lower() in image_exts:
            return [
                _p_get("media", media).FFMPEG,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-loop",
                "1",
                "-i",
                str(source),
                "-f",
                "lavfi",
                "-i",
                audio_input,
                "-vf",
                vf,
                "-t",
                time_flag,
                *encoder_flags,
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-shortest",
                str(output),
            ]
        return [
            _p_get("media", media).FFMPEG,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-stream_loop",
            "-1",
            "-i",
            str(source),
            "-f",
            "lavfi",
            "-i",
            audio_input,
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-vf",
            vf,
            "-t",
            time_flag,
            *encoder_flags,
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            str(output),
        ]

    _p_get("video", video).run_ffmpeg_encode_with_fallback(
        build, output=output, label=f"normalize clip {output.name}", fps=fps, is_intermediate=True
    )
    return output


def _composite_overlay(base: Path, overlay: Path, output: Path, *, width: int, height: int) -> Path:
    filter_complex = (
        f"[1:v]scale={width}:{height}:flags=lanczos,format=rgba[ov];"
        f"[0:v][ov]overlay=0:0:shortest=1,scale=in_range=auto:out_range=limited,format=yuv420p[outv]"
    )

    def build(encoder_flags: list[str]) -> list[str]:
        return [
            _p_get("media", media).FFMPEG,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(base),
            "-i",
            str(overlay),
            "-filter_complex",
            filter_complex,
            "-map",
            "[outv]",
            "-map",
            "0:a?",
            *encoder_flags,
            "-c:a",
            "copy",
            str(output),
        ]

    _p_get("video", video).run_ffmpeg_encode_with_fallback(
        build, output=output, label=f"composite overlay {output.name}", is_intermediate=True
    )
    return output


def _pad_audio(source: Path, output: Path, *, total_duration: float) -> Path:
    _p_get("media", media).run_command(
        [
            _p_get("media", media).FFMPEG,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(source),
            "-af",
            f"aformat=sample_rates=48000:channel_layouts=stereo,apad=whole_dur={total_duration:.6f},atrim=0:{total_duration:.6f}",
            "-c:a",
            "pcm_s16le",
            str(output),
        ],
        label=f"pad audio {output.name}",
        expect_stdout=False,
    )
    return output


_DEFAULT_PAD_AUDIO = _pad_audio


def _mux_video_and_audio(video_in: Path, audio_in: Path, output: Path) -> Path:
    _p_get("media", media).run_command(
        [
            _p_get("media", media).FFMPEG,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(video_in),
            "-i",
            str(audio_in),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            str(output),
        ],
        label=f"mux {output.name}",
        expect_stdout=False,
    )
    return output


def _mix_vo_and_music(
    vo_wav: Path, ducked_music: Path, output: Path, *, total_duration: float
) -> Path:
    _p_get("media", media).run_command(
        [
            _p_get("media", media).FFMPEG,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(vo_wav),
            "-i",
            str(ducked_music),
            "-filter_complex",
            (
                f"[0:a]aformat=sample_rates=48000:channel_layouts=stereo,atrim=0:{total_duration:.6f}[vo];"
                f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo,atrim=0:{total_duration:.6f}[bgm];"
                "[vo][bgm]amix=inputs=2:duration=first:weights=1 0.45:normalize=0[outa]"
            ),
            "-map",
            "[outa]",
            "-c:a",
            "pcm_s16le",
            str(output),
        ],
        label=f"mix vo and music {output.name}",
        expect_stdout=False,
    )
    return output


def _resolve_music_path(project: Project) -> Path | None:
    music_id: str | None = None
    if project.video is not None and project._p_get("video", video).music is not None:
        music_id = project._p_get("video", video).music.asset
    elif "music" in project.assets:
        music_id = "music"
    elif "bgm" in project.assets:
        music_id = "bgm"
    if not music_id:
        return None
    rel = project.assets.get(music_id)
    if not rel:
        return None
    candidate = project.root / rel
    return candidate if candidate.is_file() else None


def _beat_html_params(
    project: Project,
    beat: PromoBeat,
    *,
    placement: dict[str, Any],
    logo_data_uri: str | None = None,
) -> dict[str, Any]:
    """Build semantic, brand-adaptive template parameters without generic placeholders."""

    primary_col = project.brand.palette.get("primary", "#080B11")
    theme = _p_get("promo_backdrop", promo_backdrop).adaptive_theme_for(primary_col)
    text = (beat.text or "").strip()
    value = _value_from_text(text)

    product_img_src = ""
    if "product-cutout" in project.assets:
        product_img_src = str(project.root / project.assets["product-cutout"])
    elif logo_path := _p_get("promo_backdrop", promo_backdrop).resolve_brand_logo(project):
        product_img_src = str(logo_path)

    is_product_hero = beat.template == "cinematic-product-hero"
    suffix = "%"
    if re.search(r"\d+\s*x\b", text, re.IGNORECASE):
        suffix = "x"
    elif "%" not in text and re.search(r"\d+\+", text):
        suffix = "+"

    clauses = [
        part.strip(" .") for part in re.split(r"[,;:\u2014-]+|\bwith\b", text) if part.strip()
    ]
    short_clause = clauses[0] if clauses else project.title
    detail_clause = clauses[1] if len(clauses) > 1 else text

    if is_product_hero or "product-cutout" in project.assets:
        is_perfume = "perfume" in project.slug.lower() or "fragrance" in project.title.lower()
        sub_label = "Pure Essence" if is_perfume else detail_clause[:48]
        target_btn = "Explore Collection &rarr;"
        feature_txt = (
            detail_clause[:54] if detail_clause != short_clause else f"{project.title} Live"
        )
    else:
        sub_label = detail_clause[:48] if detail_clause else f"{project.title} Impact"
        target_btn = "Get Started Free &rarr;"
        feature_txt = detail_clause[:54] if len(clauses) > 1 else f"Built into {project.title}"

    headline_txt = text if len(text) <= 56 else short_clause[:56]
    subhead_txt = text if len(text) > 56 else f"Powered by {project.title}"

    return {
        "headline": headline_txt,
        "subhead": subhead_txt,
        "feature": feature_txt,
        "label": "VERIFIED IMPACT" if beat.kind == "proof" else beat.kind.upper(),
        "sub": sub_label,
        "target": target_btn,
        "product_image": product_img_src,
        "logo_uri": logo_data_uri or "",
        "theme": theme,
        "eyebrow": f"{project.title} · {beat.kind.upper()}",
        "badge": (
            "Mastercraft Edition" if "perfume" in project.slug.lower() else f"{project.title} Live"
        ),
        "value": value,
        "suffix": suffix,
        "ink": "#0F172A",
        "card_anchor_y": placement["anchor_y"],
        "card_scale": placement["scale"],
        "layout_zone": placement["zone"],
    }


def _write_promo_render_meta(
    project: Project,
    effective_plan: Any,
    word_timings: list[Any],
    word_beat_indices: list[int],
    *,
    auto_music_used: bool,
    fallback_beats: set[int],
) -> Path:
    """Persist ``promo-render-meta.json`` with exact VO-driven beat/word timings."""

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
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return meta_path


def _collect_beat_sfx_cues(
    beat: PromoBeat,
    idx: int,
    *,
    elapsed: float,
    clip_dur: float,
    quant_td: float,
    sfx_cue_cls: type[Any],
) -> list[Any]:
    """Build transition and intra-beat motion SFX cues for one v1 beat."""

    cues: list[Any] = []
    if idx > 0:
        cut_mid = max(0.0, elapsed - quant_td * 0.5)
        cues.append(sfx_cue_cls(path_or_id=beat.sfx, at=cut_mid, gain_db=-4.0))
        if beat.sfx not in ("impact-hit", "impact-sub", "ui-pop"):
            cues.append(sfx_cue_cls(path_or_id="impact-hit", at=cut_mid, gain_db=-7.0))
    if beat.template == "metric-counter":
        active_count_dur = clip_dur * 0.52
        t_curr = 0.35
        while t_curr < active_count_dur - 0.1:
            cues.append(
                sfx_cue_cls(path_or_id="ui-pop", at=max(0.0, elapsed + t_curr), gain_db=-12.0)
            )
            t_curr += 0.4
        cues.append(
            sfx_cue_cls(path_or_id="ui-pop", at=max(0.0, elapsed + active_count_dur), gain_db=-4.0)
        )
    elif beat.template == "saas-feature-card":
        cues.append(
            sfx_cue_cls(path_or_id="ui-pop", at=max(0.0, elapsed + clip_dur * 0.76), gain_db=-4.0)
        )
    return cues
