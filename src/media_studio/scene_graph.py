"""Composable multi-engine Scene-Graph orchestrator for Media-Studio projects."""

from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from media_studio import video
from media_studio.manifest import Project
from media_studio.reframe import OUTPUT_SIZE
from media_studio.sfx import SfxCue, mix_transition_sfx
from media_studio.stage_3d import Stage3DSpec, render_3d_stage_clip


@dataclass(frozen=True)
class SceneNode:
    """One composable scene production node."""

    id: str
    duration: float
    engine: str = "composite"
    shot_scale: str = "MS"
    camera_angle: str = "low-hero"
    focal_point: tuple[float, float] = (0.5, 0.5)
    camera: dict[str, Any] = field(default_factory=dict)
    blender_3d: dict[str, Any] | None = None
    typography_3d: dict[str, Any] | None = None
    flow_gen: dict[str, Any] | None = None
    transition_out: dict[str, Any] | None = None
    sound_events: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SceneNode:
        fp = data.get("focal_point") or [0.5, 0.5]
        return cls(
            id=str(data.get("id", "scene")),
            duration=float(data.get("duration", 4.0)),
            engine=str(data.get("engine", "composite")),
            shot_scale=str(data.get("shot_scale", "MS")),
            camera_angle=str(data.get("camera_angle", "low-hero")),
            focal_point=(float(fp[0]), float(fp[1])),
            camera=dict(data.get("camera") or {}),
            blender_3d=dict(data["blender_3d"]) if data.get("blender_3d") else None,
            typography_3d=dict(data["typography_3d"]) if data.get("typography_3d") else None,
            flow_gen=dict(data["flow_gen"]) if data.get("flow_gen") else None,
            transition_out=dict(data["transition_out"]) if data.get("transition_out") else None,
            sound_events=tuple(dict(x) for x in data.get("sound_events") or ()),
        )


@dataclass(frozen=True)
class SceneGraph:
    """Top-level multi-scene project timeline graph."""

    project_slug: str
    aspects: tuple[str, ...] = ("9:16", "16:9")
    fps: int = 60
    subtitles: bool = False
    audio: dict[str, Any] = field(default_factory=dict)
    scenes: tuple[SceneNode, ...] = field(default_factory=tuple)

    @property
    def total_duration(self) -> float:
        return sum(s.duration for s in self.scenes)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SceneGraph:
        scenes = tuple(SceneNode.from_dict(item) for item in data.get("scenes") or ())
        return cls(
            project_slug=str(data.get("project_slug", "project")),
            aspects=tuple(str(a) for a in data.get("aspects") or ("9:16", "16:9")),
            fps=int(data.get("fps", 60)),
            subtitles=bool(data.get("subtitles", False)),
            audio=dict(data.get("audio") or {}),
            scenes=scenes,
        )


def load_scene_graph(path: Path) -> SceneGraph:
    """Parse a scene-graph.json file into a SceneGraph instance."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return SceneGraph.from_dict(data)


def compute_scene_cache_key(project: Project, scene: SceneNode, *, aspect: str, fps: int) -> str:
    """Compute content-addressed SHA256 cache key for one scene node."""
    meta = {
        "project": project.slug,
        "scene_id": scene.id,
        "duration": scene.duration,
        "engine": scene.engine,
        "camera": scene.camera,
        "b3d": scene.blender_3d,
        "typo": scene.typography_3d,
        "aspect": aspect,
        "fps": fps,
        "brand": getattr(project.brand, "palette", {}),
    }
    raw = json.dumps(meta, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


#: Formal JSON Schema contract for scene-graph documents, published alongside
#: this module at ``schemas/scene-graph.schema.json``.
SCHEMA_PATH = Path(__file__).resolve().parent.parent.parent / "schemas" / "scene-graph.schema.json"

#: Engines declared by the scene-graph schema, in canonical order.
VALID_ENGINES = ("blender-3d", "effectcraft", "html-motion", "remotion", "flow-gen", "composite")


def _load_valid_engines() -> tuple[str, ...]:
    """Read the engine enum from the formal schema, falling back to VALID_ENGINES."""
    try:
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        enum = (
            schema.get("properties", {})
            .get("scenes", {})
            .get("items", {})
            .get("properties", {})
            .get("engine", {})
            .get("enum")
        )
        if isinstance(enum, list) and enum:
            return tuple(str(item) for item in enum)
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    return VALID_ENGINES


def validate_scene_graph_schema(data: Any) -> list[str]:
    """Validate a scene-graph document against the formal JSON schema.

    Returns a list of human-readable error messages; an empty list means the
    document is valid. The engine field is constrained to the enum declared in
    ``schemas/scene-graph.schema.json``.
    """
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["scene graph must be a JSON object"]

    project_slug = data.get("project_slug")
    if not isinstance(project_slug, str) or not project_slug:
        errors.append("scene graph: project_slug is required and must be a non-empty string")

    scenes = data.get("scenes")
    if not isinstance(scenes, list):
        errors.append("scene graph: scenes must be a list")
        return errors

    valid_engines = _load_valid_engines()
    for index, scene in enumerate(scenes):
        prefix = f"scene graph: scenes[{index}]"
        if not isinstance(scene, dict):
            errors.append(f"{prefix}: must be an object")
            continue

        scene_id = scene.get("id")
        if not isinstance(scene_id, str) or not scene_id:
            errors.append(f"{prefix}: id is required and must be a non-empty string")

        duration = scene.get("duration")
        if not isinstance(duration, (int, float)) or isinstance(duration, bool) or duration <= 0:
            errors.append(f"{prefix}: duration must be a positive number, got {duration!r}")

        engine = scene.get("engine")
        if not isinstance(engine, str) or engine not in valid_engines:
            errors.append(f"{prefix}: engine {engine!r} is not one of {', '.join(valid_engines)}")

    return errors


def render_blender_3d_clip(
    project: Project,
    scene: SceneNode,
    output_mp4: Path,
    *,
    aspect: str = "16:9",
    width: int = 1920,
    height: int = 1080,
    fps: int = 60,
) -> Path:
    """Render one scene node with the blender-3d engine (3D stage + optical finish)."""
    output_mp4 = Path(output_mp4)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    palette = getattr(project.brand, "palette", {}) or {}
    primary = palette.get("primary", "#080B11")
    accent = palette.get("accent", "#F59E0B")

    with tempfile.TemporaryDirectory(prefix=f"sc-{scene.id}-", dir="/tmp/opencode") as tmp_dir:
        scratch = Path(tmp_dir)
        raw_clip = scratch / "raw.mp4"

        b3d = dict(scene.blender_3d or {})
        raw_model = b3d.get("model_path")
        model_path = (
            (project.root / raw_model)
            if raw_model and not Path(str(raw_model)).is_absolute()
            else (Path(str(raw_model)) if raw_model else None)
        )
        stage_spec = Stage3DSpec(
            model_path=model_path,
            preset_geometry=str(b3d.get("preset_geometry", "minimal-studio-pedestal")),
            shot_scale=scene.shot_scale,
            camera_angle=scene.camera_angle,
            camera_move=str(scene.camera.get("move", "slow-dolly-in")),
            focal_length_mm=float(scene.camera.get("focal_length_mm", 85.0)),
            dof_fstop=float(scene.camera.get("dof_fstop", 1.8)),
            primary_color=primary,
            accent_color=accent,
            typography_3d=scene.typography_3d,
            product_rotation_deg=float(scene.camera.get("product_rotation_deg", 18.0)),
        )
        render_3d_stage_clip(
            stage_spec,
            raw_clip,
            duration=scene.duration,
            fps=fps,
            width=width,
            height=height,
        )

        # 2. Master Optical Finish (35mm grain, color contrast calibration)
        cmd_grade = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(raw_clip),
            "-vf",
            "noise=alls=2:allf=t+u,eq=contrast=1.03:saturation=1.02",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-color_range",
            "tv",
            "-colorspace",
            "bt709",
            str(output_mp4),
        ]
        subprocess.run(cmd_grade, check=True)

    return output_mp4


def render_effectcraft_clip(
    project: Project,
    scene: SceneNode,
    output_mp4: Path,
    *,
    aspect: str = "16:9",
    width: int = 1920,
    height: int = 1080,
    fps: int = 60,
) -> Path:
    """Render one scene node with the effectcraft engine."""
    output_mp4 = Path(output_mp4)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    from media_studio.effectcraft import build_ecp
    from media_studio.effectcraft import render as ec_render

    spec = {
        "width": width,
        "height": height,
        "fps": float(fps),
        "duration": float(scene.duration),
        "layers": list((scene.flow_gen or {}).get("layers", [])),
    }
    ec_proj = Path(tempfile.mkdtemp(prefix="ec-", dir="/tmp/opencode")) / "composition.json"
    build_ecp(spec, ec_proj)
    ec_render(ec_proj, output_mp4, fps=fps, transparent=False)
    return output_mp4


def render_html_motion_clip(
    project: Project,
    scene: SceneNode,
    output_mp4: Path,
    *,
    aspect: str = "16:9",
    width: int = 1920,
    height: int = 1080,
    fps: int = 60,
) -> Path:
    """Render one scene node with the html-motion engine."""
    output_mp4 = Path(output_mp4)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    from media_studio.html_motion import render_html_motion

    params = dict(scene.camera or {})
    params.update({"duration": scene.duration, "transparent": False})
    template_name = str(
        (scene.camera or {}).get("template")
        or (scene.flow_gen or {}).get("template")
        or "cinematic-product-hero.html"
    )
    render_html_motion(
        template_name,
        output=output_mp4,
        params=params,
        project=project,
        width=width,
        height=height,
        fps=fps,
        duration=scene.duration,
    )
    return output_mp4


def render_composite_clip(
    project: Project,
    scene: SceneNode,
    output_mp4: Path,
    *,
    aspect: str = "16:9",
    width: int = 1920,
    height: int = 1080,
    fps: int = 60,
) -> Path:
    """Composite engine: routes custom EffectCraft scenes when declared, else 3D stage."""
    flow_cfg = scene.flow_gen or {}
    if isinstance(flow_cfg, dict) and ("layers" in flow_cfg or "stage" in flow_cfg):
        from media_studio import effectcraft_scene

        return effectcraft_scene.render_custom_scene(
            flow_cfg,
            output_mp4,
            width=width,
            height=height,
            duration=scene.duration,
            fps=float(fps),
            transparent=False,
            base_dir=project.root,
        )
    return render_blender_3d_clip(
        project, scene, output_mp4, aspect=aspect, width=width, height=height, fps=fps
    )


def render_scene_clip(
    project: Project,
    scene: SceneNode,
    output_mp4: Path,
    *,
    aspect: str = "16:9",
    width: int = 1920,
    height: int = 1080,
    fps: int = 60,
) -> Path:
    """Render one scene node to an encoded MP4 clip using its configured engine.

    Dispatches by ``scene.engine`` to the appropriate engine renderer instead of
    hardcoding the 3D perfume flacon path for every scene.
    """
    output_mp4 = Path(output_mp4)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)

    if scene.engine == "blender-3d":
        return render_blender_3d_clip(
            project, scene, output_mp4, aspect=aspect, width=width, height=height, fps=fps
        )
    if scene.engine == "effectcraft":
        return render_effectcraft_clip(
            project, scene, output_mp4, aspect=aspect, width=width, height=height, fps=fps
        )
    if scene.engine == "html-motion":
        return render_html_motion_clip(
            project, scene, output_mp4, aspect=aspect, width=width, height=height, fps=fps
        )
    # composite (default) and any future engines fall through to the composite path.
    return render_composite_clip(
        project, scene, output_mp4, aspect=aspect, width=width, height=height, fps=fps
    )


def render_scene_graph(
    project: Project,
    graph: SceneGraph,
    *,
    scenes: Sequence[str] | None = None,
    deliverables: tuple[str, ...] = ("reel-9x16", "master-16x9"),
    force: bool = False,
) -> dict[str, Path]:
    """Render all scene nodes, assemble multi-track audio, and export video deliverables."""
    results: dict[str, Path] = {}
    fps = graph.fps
    cache_dir = project.root / "out" / "cache" / "scenes"
    cache_dir.mkdir(parents=True, exist_ok=True)

    for deliv in deliverables:
        aspect = "9:16" if "9x16" in deliv else "16:9"
        w, h = OUTPUT_SIZE.get(aspect, (1920, 1080))
        scene_clips: list[Path] = []
        elapsed = 0.0
        sfx_cues: list[SfxCue] = []

        for sc in graph.scenes:
            ckey = compute_scene_cache_key(project, sc, aspect=aspect, fps=fps)
            cached_mp4 = cache_dir / f"{ckey}.mp4"
            if scenes:
                should_render = (sc.id in set(scenes)) and (force or not cached_mp4.is_file())
            else:
                should_render = force or not cached_mp4.is_file()

            if should_render:
                print(
                    f"rendering {deliv} scene: {sc.id} ({sc.duration:.1f}s)...",
                    flush=True,
                )
                render_scene_clip(
                    project, sc, cached_mp4, aspect=aspect, width=w, height=h, fps=fps
                )
            scene_clips.append(cached_mp4)

            # Process scene-adaptive sound events
            for se in sc.sound_events:
                aid = se.get("asset_id") or "impact-sub"
                sfx_cues.append(
                    SfxCue(
                        path_or_id=aid,
                        at=max(0.0, elapsed + float(se.get("start_offset_s", 0.0))),
                        gain_db=float(se.get("gain_db", -4.0)),
                        lead_in_sec=float(se.get("lead_in_sec", 0.0)),
                        trail_out_sec=float(se.get("trail_out_s", 0.0)),
                    )
                )
            elapsed += sc.duration

        # Concat video scenes
        print(f"concatenating and mixing audio for {deliv}...", flush=True)
        final_mp4 = project.root / "out" / "video" / f"{deliv}.mp4"
        final_mp4.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="concat-", dir="/tmp/opencode") as c_dir:
            c_scratch = Path(c_dir)
            list_txt = c_scratch / "scenes.txt"
            list_txt.write_text(
                "\n".join(f"file '{p.resolve()}'" for p in scene_clips), encoding="utf-8"
            )
            v_concat = c_scratch / "v_concat.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-v",
                    "error",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(list_txt),
                    "-c",
                    "copy",
                    str(v_concat),
                ],
                check=True,
            )

            # Mix audio bed
            a_mixed = c_scratch / "a_mixed.wav"
            mix_transition_sfx(
                None, sfx_cues, output=a_mixed, total_duration=elapsed, target_lufs=-14.0
            )

            # Mux video + audio into intermediate
            v_mux = c_scratch / "v_mux.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-v",
                    "error",
                    "-i",
                    str(v_concat),
                    "-i",
                    str(a_mixed),
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-shortest",
                    str(v_mux),
                ],
                check=True,
            )

            # Final loudness-normalized encode
            video.encode_with_loudness(
                v_mux,
                final_mp4,
                target_lufs=-14.0,
                fps=fps,
            )

        results[deliv] = final_mp4

    return results
