"""Promo beat decomposition, storyboard export, and OTIO/MLT timeline writers.

Purpose:
    Splits promo scripts into typed ``PromoBeat`` sequences, writes storyboard
    manifests, and exports OpenTimelineIO and legacy MLT timelines.

Data & Logic Flow:
    Script + ``Project`` -> ``plan_promo`` -> ``PromoPlan`` + ``promo-plan.json``;
    ``PromoPlan`` -> ``export_otio_timeline`` / ``export_mlt_timeline``.

Key Components:
    - ``plan_promo`` / ``save_promo_plan`` / ``load_promo_plan``
    - ``export_otio_timeline`` / ``export_mlt_timeline``
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from media_studio import promo_storyboard
from media_studio.manifest import Project
from media_studio.mlt import Clip, Timeline
from media_studio.promo_gen_policy import validate_video_gen_request
from media_studio.promo_types import (
    _SENTENCE_SPLIT,
    BEAT_KINDS,
    DEFAULT_ASPECTS,
    PromoBeat,
    PromoError,
    PromoPlan,
    _external_reference,
    _rational_time,
    _time_range,
)
from media_studio.reframe import ASPECTS, OUTPUT_SIZE

# Single source of truth for per-beat camera choreography (composer "v2" only).
# Maps each beat kind to a distinct named camera move implemented in
# ``effectcraft_3d._camera_move_target``.
BEAT_CAMERA_CHOREOGRAPHY: dict[str, str] = {
    "hook": "snap_zoom",
    "problem": "lateral_glide",
    "reveal": "center_push",
    "demo": "locked_drift",
    "feature": "orbital_arc",
    "proof": "crane_rise",
    "cta": "calm_settle",
}


def _p_get(name: str, default):
    import sys as _sys

    mod = _sys.modules.get("media_studio.promo")
    return getattr(mod, name, default) if mod is not None else default


def export_otio_timeline(
    project: Project,
    plan: PromoPlan,
    deliverable_id: str,
    deliverable_path: Path,
    *,
    fps: int,
) -> Path:
    """Write an OpenTimelineIO 1.0 JSON timeline for the assembled promo."""

    out_dir = project.root / "out" / "promo"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / "timeline.otio.json"

    video_children: list[dict[str, Any]] = []
    cursor = 0.0
    for idx, beat in enumerate(plan.beats):
        video_children.append(
            {
                "OTIO_SCHEMA": "Clip.1",
                "name": f"beat-{idx:02d}",
                "source_range": _time_range(cursor, beat.duration, fps),
                "media_reference": _external_reference(str(deliverable_path)),
            }
        )
        if idx < len(plan.beats) - 1:
            out_point = cursor + beat.duration
            video_children.append(
                {
                    "OTIO_SCHEMA": "Transition.1",
                    "name": beat.transition,
                    "transition_type": "Custom",
                    "in_offset": _rational_time(max(0.0, out_point - 0.18), fps),
                    "out_offset": _rational_time(out_point, fps),
                }
            )
        cursor += beat.duration

    tracks = [
        {
            "OTIO_SCHEMA": "Track.1",
            "name": "Video Track",
            "kind": "Video",
            "children": video_children,
        },
        {
            "OTIO_SCHEMA": "Track.1",
            "name": "Voiceover Track",
            "kind": "Audio",
            "children": [
                {
                    "OTIO_SCHEMA": "Clip.1",
                    "name": "voiceover",
                    "source_range": _time_range(0.0, plan.total_duration, fps),
                    "media_reference": _external_reference(str(deliverable_path)),
                }
            ],
        },
        {
            "OTIO_SCHEMA": "Track.1",
            "name": "Music Track",
            "kind": "Audio",
            "children": [
                {
                    "OTIO_SCHEMA": "Clip.1",
                    "name": "music",
                    "source_range": _time_range(0.0, plan.total_duration, fps),
                    "media_reference": _external_reference(str(deliverable_path)),
                }
            ],
        },
    ]

    payload = {
        "OTIO_SCHEMA": "Timeline.1",
        "name": f"{project.slug}-promo",
        "global_start_time": _rational_time(0.0, fps),
        "tracks": {"OTIO_SCHEMA": "Stack.1", "children": tracks},
    }
    target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return target


def export_mlt_timeline(
    project: Project,
    plan: PromoPlan,
    deliverable_id: str,
    deliverable_path: Path,
    *,
    fps: int,
) -> Path:
    """Write an MLT XML timeline for the assembled promo."""

    out_dir = project.root / "out" / "promo"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / "timeline.mlt"

    from media_studio.legacy.promo_v1_clips import _aspect_for_deliverable

    aspect = _aspect_for_deliverable(project, deliverable_id)
    out_w, out_h = OUTPUT_SIZE[aspect]

    clips: list[Clip] = []
    cursor = 0.0
    for idx, beat in enumerate(plan.beats):
        clips.append(
            Clip(
                resource=deliverable_path,
                duration=beat.duration,
                in_point=cursor,
                transition=beat.transition if idx > 0 else "cut",
            )
        )
        cursor += beat.duration

    timeline = Timeline(
        width=out_w,
        height=out_h,
        fps=float(fps),
        clips=tuple(clips),
        title=f"{project.slug}-promo",
    )
    target.write_text(timeline.to_xml(), encoding="utf-8")
    return target


def save_promo_plan(plan: PromoPlan, path: Path) -> Path:
    """Persist ``plan`` as formatted JSON at ``path``."""

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(plan.to_dict(), indent=2) + "\n", encoding="utf-8")
    return target


def load_promo_plan(path: Path) -> PromoPlan:
    """Load a :class:`PromoPlan` from a JSON file."""

    source = Path(path)
    if not source.is_file():
        raise PromoError(f"promo plan not found: {source}")
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise PromoError(f"invalid promo plan JSON in {source}: {error}") from error
    if not isinstance(payload, dict):
        raise PromoError(f"promo plan in {source} must be a JSON object")
    return PromoPlan.from_dict(payload, out_path=source)


def _split_script_segments(script: str) -> list[str]:
    segments = [part.strip() for part in _SENTENCE_SPLIT.split(script.strip()) if part.strip()]
    if len(segments) >= len(BEAT_KINDS):
        # Collapse extra middle segments into the demo beat so we emit 5 clean beats.
        head = segments[0]
        problem = segments[1]
        cta = segments[-1]
        proof = segments[-2]
        demo = " ".join(segments[2:-2])
        return [head, problem, demo, proof, cta]

    defaults = [
        "Stop scrolling and see what changes today.",
        "Manual workflows slow every launch down.",
        "One deterministic pipeline handles every format.",
        "Built for broadcast speed and measurable quality.",
        "Start your next campaign now.",
    ]
    padded = list(segments)
    while len(padded) < len(BEAT_KINDS):
        padded.append(defaults[len(padded)])
    return padded


def _beat_durations(total_duration: float) -> list[float]:
    weights = (0.12, 0.22, 0.30, 0.20, 0.16)
    raw = [round(total_duration * w, 3) for w in weights]
    diff = round(total_duration - sum(raw), 3)
    raw[-1] = round(raw[-1] + diff, 3)
    return raw


def _collect_references(project: Project) -> tuple[str, ...]:
    refs = project.brand.references
    ordered = [*refs.product, *refs.spokesperson, *refs.style_board]
    seen: set[str] = set()
    unique: list[str] = []
    for item in ordered:
        if item and item not in seen:
            seen.add(item)
            unique.append(item)
    return tuple(unique)


def _visual_asset_candidates(project: Project) -> list[str]:
    video_exts = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
    image_exts = {".png", ".jpg", ".jpeg", ".webp"}
    ref_ids = set(_collect_references(project))
    candidates: list[str] = []
    for asset_id, rel in project.assets.items():
        if "logo" in asset_id.lower() or asset_id in ref_ids:
            continue
        suffix = Path(rel).suffix.lower()
        if suffix in video_exts or suffix in image_exts:
            candidates.append(asset_id)
    return candidates


def plan_promo(
    project: Project,
    *,
    script: str,
    aspects: tuple[str, ...] = DEFAULT_ASPECTS,
    out_path: Path | None = None,
    target_duration: float = 30.0,
    audio_mode: str = "vo+bgm",
    promo_style: str = "motion",
    allow_video_gen: bool = False,
    composer: str = "v1",
) -> PromoPlan:
    """Decompose ``script`` into typed promo beats with brand references and quota estimate.

    ``audio_mode`` (``"vo+bgm"`` or ``"bgm-only"``), ``promo_style``
    (``"motion"``, ``"narrative"``, ``"education"``, ``"storytelling"``) and
    ``composer`` are recorded on the plan. ``allow_video_gen`` opts into AI
    video generation; the actual eligibility decision is delegated to
    ``promo_gen_policy.validate_video_gen_request``, which keeps motion
    promos free of generative B-roll calls by default.
    """

    cleaned_script = script.strip()
    if not cleaned_script:
        raise PromoError("script must not be empty")
    if target_duration <= 0.0:
        raise PromoError(f"target_duration must be positive, got {target_duration}")
    if not aspects:
        raise PromoError("at least one aspect ratio is required")
    for aspect in aspects:
        if aspect not in ASPECTS:
            raise PromoError(f"unknown aspect {aspect!r}; expected one of {sorted(ASPECTS)}")

    segments = _split_script_segments(cleaned_script)
    durations = _beat_durations(target_duration)
    references = _collect_references(project)
    visual_assets = _visual_asset_candidates(project)

    has_product = "product-cutout" in project.assets or (
        bool(
            project.brand
            and project.brand.references
            and getattr(project.brand.references, "product", ())
        )
    )
    demo_template = "cinematic-product-hero" if has_product else "saas-feature-card"

    beat_configs: dict[str, dict[str, Any]] = {
        "hook": {
            "preset": "promo-hook-slam",
            "template": None,
            "transition": "whip_pan_left",
            "sfx": "impact-hit",
            "needs_broll": True,
        },
        "problem": {
            "preset": "promo-kinetic-callout",
            "template": None,
            "transition": "slide_up",
            "sfx": "whoosh-fast",
            "needs_broll": True,
        },
        "demo": {
            "preset": None,
            "template": demo_template,
            "transition": "whip_pan_right",
            "sfx": "ui-pop",
            "needs_broll": False,
        },
        "proof": {
            "preset": None,
            "template": "metric-counter",
            "transition": "flash_white",
            "sfx": "riser-build",
            "needs_broll": False,
        },
        "cta": {
            "preset": "promo-cta-endcard",
            "template": None,
            "transition": "light_leak_warm",
            "sfx": "impact-sub",
            "needs_broll": False,
        },
    }

    beats: list[PromoBeat] = []
    asset_cursor = 0
    estimated_gen_calls = 0

    for kind, text, dur in zip(BEAT_KINDS, segments, durations, strict=True):
        cfg = beat_configs[kind]
        asset_id: str | None = None
        gen_prompt: str | None = None
        beat_gen_mode: str | None = None

        if cfg["needs_broll"]:
            if asset_cursor < len(visual_assets):
                asset_id = visual_assets[asset_cursor]
                asset_cursor += 1
            else:
                # Policy is fail-closed: allow_video_gen only *requests* generation;
                # validate_video_gen_request decides whether the request is legal.
                # Motion promos request a solid-object clip for keying; narrative
                # styles may request a full narrative scene.
                if not allow_video_gen:
                    requested_mode = None
                elif promo_style in ("narrative", "education", "storytelling"):
                    requested_mode = "narrative_scene"
                else:
                    requested_mode = "solid_object"
                verdict = validate_video_gen_request(
                    promo_style=promo_style,
                    audio_mode=audio_mode,
                    gen_mode=requested_mode,
                    has_local_or_stock=bool(asset_id),
                )
                if verdict.allowed:
                    gen_prompt = (
                        f"{project.title} {kind} b-roll: {text} {verdict.enforced_prompt_suffix}"
                    ).strip()
                    beat_gen_mode = requested_mode
                    estimated_gen_calls += 1

        beats.append(
            PromoBeat(
                kind=kind,
                text=text,
                duration=dur,
                asset_id=asset_id,
                template=cfg["template"],
                preset=cfg["preset"],
                transition=cfg["transition"],
                sfx=cfg["sfx"],
                gen_prompt=gen_prompt,
                gen_mode=beat_gen_mode,
                camera_move=BEAT_CAMERA_CHOREOGRAPHY[kind] if composer == "v2" else None,
            )
        )

    plan = PromoPlan(
        project_slug=project.slug,
        aspects=tuple(aspects),
        script=cleaned_script,
        beats=tuple(beats),
        estimated_gen_calls=estimated_gen_calls,
        references=references,
        total_duration=round(sum(b.duration for b in beats), 3),
        out_path=Path(out_path) if out_path is not None else None,
        audio_mode=audio_mode,
        promo_style=promo_style,
        composer=composer,
    )
    if out_path is not None:
        _p_get("save_promo_plan", save_promo_plan)(plan, Path(out_path))
    return plan


def _write_storyboard(project: Project, plan: PromoPlan, destination: Path) -> Path:
    """Render a Gate 1 visual storyboard contact-sheet PNG using real mid-beat frames."""

    sb = _p_get("promo_storyboard", promo_storyboard)
    return sb.render_real_storyboard(project, plan, destination)
