"""FilmCraft multi-track timeline compilation and export for Promo v2.

Purpose:
    Compiles EffectCraft ProRes 4444 overlays, aurora backdrops, 3D titles,
    and mastered audio stems into a native FilmCraft .fcproj project with
    multi-track layering (V1-V3, A1-A3) and native video transitions.

Data & Logic Flow:
    Rendered component clips (V1 backdrop, V2 EffectCraft 3D/SVG, V3 titles,
    A2 master audio) -> FilmCraft batch commands (project, sequence, tracks,
    import, place, applyVideoTransition) -> .fcproj file -> FilmCraft export.

Key Components:
    - ``PromoBeatMedia``
    - ``build_promo_v2_fcproj``
    - ``export_promo_v2_fcproj``
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from media_studio.filmcraft import FilmCraftError, FilmCraftRunner

logger = logging.getLogger(__name__)

TRANSITION_EFFECT_MAP: dict[str, str | None] = {
    # Hard cut & in-scene EffectCraft object zoom-through rely on scene motion, not NLE overlays.
    "cut": None,
    "match_cut": None,
    "zoom_through": None,
    "flip_motion": "flip_motion",
    "fold_motion": "fold_motion",
    "spin_3d": "spin_3d",
    "spinback_3d": "spinback_3d",
    "block_motion": "block_motion",
    "light_sweep": "light_sweep",
    "whip": "whip",
    "whip_pan_left": "whip",
    "whip_pan_right": "whip",
    "slide_up": "slide",
    "flash_white": "flash",
    "light_leak_warm": "light_leak",
    "cross_dissolve": "cross_dissolve",
}

DEFAULT_TRACKS: tuple[tuple[str, str], ...] = (
    ("V1", "Aurora / Stage"),
    ("V2", "EffectCraft 3D / SVG"),
    ("V3", "3D Titles / CTA"),
    ("A1", "Voiceover"),
    ("A2", "Master Audio"),
    ("A3", "SFX Cues"),
)


@dataclass(frozen=True)
class PromoBeatMedia:
    """Media assets rendered for a single promo beat."""

    index: int
    duration: float
    backdrop_path: Path
    overlay_path: Path | None = None
    title_path: Path | None = None
    transition: str = "cross_dissolve"


def build_promo_v2_fcproj(
    project_slug: str,
    target_fcproj: Path,
    beat_media: list[PromoBeatMedia],
    audio_path: Path,
    *,
    width: int = 1920,
    height: int = 1080,
    fps: float = 30.0,
    runner: FilmCraftRunner | None = None,
    vo_path: Path | None = None,
    sfx_path: Path | None = None,
) -> Path:
    """Assemble native FilmCraft .fcproj project for multi-track Promo v2.

    ``audio_path`` is the background-music bed placed on ``A2``. ``vo_path`` (when
    present) is placed on ``A1``, and ``sfx_path`` (when present) on ``A3``, keeping
    voiceover, music and SFX on discrete editable tracks.
    """

    runner = runner or FilmCraftRunner()
    target_fcproj = target_fcproj.resolve()
    target_fcproj.parent.mkdir(parents=True, exist_ok=True)
    runner.allowed_root = target_fcproj.parent

    # 1. Project & Sequence creation + track configuration
    init_commands: list[dict[str, Any]] = [
        {"id": "file.newProject", "params": {"name": project_slug}},
        {
            "id": "file.newSequence",
            "params": {
                "name": "main",
                "width": int(width),
                "height": int(height),
                "fps": float(fps),
                "video": 3,
                "audio": 3,
            },
        },
    ]
    for track_id, track_name in DEFAULT_TRACKS:
        init_commands.append(
            {
                "id": "timeline.setTrack",
                "params": {"track": track_id, "name": track_name},
            }
        )

    runner.run_batch(init_commands, save_as=target_fcproj)

    # 2. Gather unique paths to import into project
    paths_to_import: list[Path] = []
    for b in beat_media:
        if b.backdrop_path.is_file() and b.backdrop_path not in paths_to_import:
            paths_to_import.append(b.backdrop_path)
        if b.overlay_path and b.overlay_path.is_file() and b.overlay_path not in paths_to_import:
            paths_to_import.append(b.overlay_path)
        if b.title_path and b.title_path.is_file() and b.title_path not in paths_to_import:
            paths_to_import.append(b.title_path)
    if audio_path.is_file() and audio_path not in paths_to_import:
        paths_to_import.append(audio_path)
    if vo_path is not None and vo_path.is_file() and vo_path not in paths_to_import:
        paths_to_import.append(vo_path)
    if sfx_path is not None and sfx_path.is_file() and sfx_path not in paths_to_import:
        paths_to_import.append(sfx_path)

    imported_items: dict[Path, int] = {}
    for p in paths_to_import:
        res = runner.exec(
            "file.import",
            params={"paths": [str(p)]},
            project_path=target_fcproj,
            save=True,
        )
        items = res.result.get("items", []) if isinstance(res.result, dict) else []
        if items:
            imported_items[p] = items[0]
        else:
            raise FilmCraftError(f"Failed to import {p} into FilmCraft project {target_fcproj}")

    # 3. Place clips along timeline
    cursor = 0.0
    v1_clip_ids: list[int] = []

    for b in beat_media:
        b_dur = float(b.duration)

        # Place V1 backdrop clip
        if b.backdrop_path in imported_items:
            item_id = imported_items[b.backdrop_path]
            place_res = runner.exec(
                "timeline.place",
                params={
                    "item": item_id,
                    "track": "V1",
                    "seconds": cursor,
                    "duration": {"seconds": b_dur},
                    "video": True,
                    "audio": False,
                },
                project_path=target_fcproj,
                save=True,
            )
            clips = place_res.result.get("clips", []) if isinstance(place_res.result, dict) else []
            if clips:
                v1_clip_id = clips[0]
                if v1_clip_ids and len(beat_media) > 1:
                    prev_id = v1_clip_ids[-1]
                    effect = TRANSITION_EFFECT_MAP.get(b.transition, "cross_dissolve")
                    if effect is not None:
                        trans_frames = max(1, round(0.14 * fps))
                        runner.exec(
                            "sequence.applyVideoTransition",
                            params={
                                "clip": prev_id,
                                "effect": effect,
                                "edge": "out",
                                "frames": trans_frames,
                            },
                            project_path=target_fcproj,
                            save=True,
                        )
                v1_clip_ids.append(v1_clip_id)

        # Place V2 overlay clip (3D card or SVG assembly)
        if b.overlay_path and b.overlay_path in imported_items:
            item_id = imported_items[b.overlay_path]
            runner.exec(
                "timeline.place",
                params={
                    "item": item_id,
                    "track": "V2",
                    "seconds": cursor,
                    "duration": {"seconds": b_dur},
                    "video": True,
                    "audio": False,
                },
                project_path=target_fcproj,
                save=True,
            )

        # Place V3 title/CTA clip
        if b.title_path and b.title_path in imported_items:
            item_id = imported_items[b.title_path]
            runner.exec(
                "timeline.place",
                params={
                    "item": item_id,
                    "track": "V3",
                    "seconds": cursor,
                    "duration": {"seconds": b_dur},
                    "video": True,
                    "audio": False,
                },
                project_path=target_fcproj,
                save=True,
            )

        cursor += b_dur

    # Place master audio stem on A2
    if audio_path in imported_items:
        runner.exec(
            "timeline.place",
            params={
                "item": imported_items[audio_path],
                "track": "A2",
                "seconds": 0.0,
                "duration": {"seconds": cursor},
                "video": False,
                "audio": True,
            },
            project_path=target_fcproj,
            save=True,
        )

    # Place voiceover on A1 and the SFX bed on A3, when supplied.
    for track_id, path in (("A1", vo_path), ("A3", sfx_path)):
        if path is not None and path in imported_items:
            runner.exec(
                "timeline.place",
                params={
                    "item": imported_items[path],
                    "track": track_id,
                    "seconds": 0.0,
                    "duration": {"seconds": cursor},
                    "video": False,
                    "audio": True,
                },
                project_path=target_fcproj,
                save=True,
            )

    return target_fcproj


def export_promo_v2_fcproj(
    fcproj_path: Path,
    output_mp4: Path,
    *,
    target_lufs: float = -14.0,
    fps: float | None = None,
    runner: FilmCraftRunner | None = None,
) -> tuple[Path, str]:
    """Export FilmCraft project to h264 MP4 with specified loudness and BT.709 tags.

    Returns ``(output_mp4, render_path)`` where ``render_path`` is ``"gpu"`` or
    ``"cpu"`` from ``FilmCraftRunner.export``, preserving the real render path
    for telemetry propagation.
    """

    runner = runner or FilmCraftRunner()
    output_mp4 = output_mp4.resolve()
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    runner.allowed_root = fcproj_path.parent

    res = runner.export(
        fcproj_path,
        output_mp4,
        format="h264",
        loudness_lufs=target_lufs,
    )
    if not res.ok or not output_mp4.is_file():
        err = res.stderr or res.stdout or f"exit code {res.returncode}"
        raise FilmCraftError(f"FilmCraft export failed for {fcproj_path}: {err}")
    return output_mp4, res.render_path
