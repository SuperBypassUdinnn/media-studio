"""Continuous multi-beat EffectCraft world compiler and portal wipe bridges.

Purpose:
    Merges adjacent Promo v2 custom-scene beats sharing a ``world_group`` (or
    under ``PromoPlan.continuous_world=True``) into a single multi-beat
    EffectCraft ``advanced3D`` composition with time-offset layers and vector
    ``portal_wipe`` seam transitions instead of isolated per-beat cuts.

Data & Logic Flow:
    PromoBeat sequence -> ``group_contiguous_world_beats`` -> per-beat
    ``build_custom_scene_commands`` with layer namespace disambiguation,
    ``layer.timing`` placement, shifted keyframe timestamps, and
    ``portal_wipe_commands`` -> single ``.ecproj`` render via ``EffectCraftRunner``.

Key Components:
    - ``group_contiguous_world_beats``
    - ``portal_wipe_commands``
    - ``build_continuous_world_commands``
    - ``render_continuous_world``
"""

from __future__ import annotations

import copy
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from media_studio import effectcraft_scene
from media_studio.effectcraft import EffectCraftError, EffectCraftRunner


def _beat_has_custom_scene(beat: Any) -> bool:
    scene = getattr(beat, "scene", None)
    return isinstance(scene, dict) and bool(scene)


def group_contiguous_world_beats(
    beats: Sequence[Any], *, continuous_world: bool = False
) -> list[list[tuple[int, Any]]]:
    """Group contiguous custom-scene beats that share one continuous world."""

    groups: list[list[tuple[int, Any]]] = []
    active_key: str | None = None

    for idx, beat in enumerate(beats):
        has_scene = _beat_has_custom_scene(beat)
        raw_group = getattr(beat, "world_group", None)
        if has_scene and raw_group:
            key: str | None = str(raw_group)
        elif has_scene and continuous_world:
            key = "__default_world__"
        else:
            key = None

        if key is not None and active_key == key and groups:
            groups[-1].append((idx, beat))
        else:
            groups.append([(idx, beat)])
            active_key = key

    return groups


def portal_wipe_commands(
    name: str,
    *,
    width: int,
    height: int,
    transition_time: float,
    wipe_duration: float = 0.45,
    color: str = "#FFFFFF",
    shape: str = "star",
) -> list[dict[str, Any]]:
    """Build a vector portal-wipe bridge layer expanding from 0% to 320% across a seam."""

    half = max(0.08, float(wipe_duration) * 0.5)
    t_in = max(0.0, round(transition_time - half, 4))
    t_peak = round(transition_time, 4)
    t_out = round(transition_time + half, 4)
    base_size = float(min(width, height)) * 0.45

    return [
        {
            "id": "layer.newShape",
            "params": {
                "kind": shape if shape in ("star", "rounded", "ellipse", "polygon") else "star",
                "name": name,
                "size": [round(base_size, 1), round(base_size, 1)],
                "fill": color,
                "position": [round(width * 0.5, 2), round(height * 0.5, 2)],
            },
        },
        {
            "id": "layer.timing",
            "params": {"layers": [name], "start": t_in, "in": t_in, "out": t_out},
        },
        {
            "id": "prop.addKey",
            "params": {
                "layer": name,
                "path": "transform/scale",
                "time": t_in,
                "value": [0.0, 0.0, 100.0],
            },
        },
        {
            "id": "prop.addKey",
            "params": {
                "layer": name,
                "path": "transform/scale",
                "time": t_peak,
                "value": [320.0, 320.0, 100.0],
            },
        },
        {
            "id": "prop.addKey",
            "params": {
                "layer": name,
                "path": "transform/opacity",
                "time": t_in,
                "value": 0.0,
            },
        },
        {
            "id": "prop.addKey",
            "params": {
                "layer": name,
                "path": "transform/opacity",
                "time": t_peak,
                "value": 100.0,
            },
        },
        {
            "id": "prop.addKey",
            "params": {
                "layer": name,
                "path": "transform/opacity",
                "time": t_out,
                "value": 0.0,
            },
        },
    ]


def _rewrite_beat_commands(
    beat_cmds: list[dict[str, Any]],
    *,
    prefix: str,
    t_offset: float,
    beat_duration: float,
) -> list[dict[str, Any]]:
    """Namespace layer names, shift keyframe times, and apply beat ``layer.timing``."""

    rename_map: dict[str, str] = {}
    rewritten: list[dict[str, Any]] = []
    created_layers: list[str] = []
    explicitly_timed: set[str] = set()

    for raw in beat_cmds:
        cmd_id = raw["id"]
        if cmd_id in ("comp.new", "comp.setSwitch"):
            continue
        cmd = copy.deepcopy(raw)
        params = cmd.setdefault("params", {})

        if cmd_id in (
            "layer.newSolid",
            "layer.newShape",
            "layer.newText",
            "layer.newLight",
            "layer.newCamera",
            "edit.pasteSvg",
        ):
            orig = str(params.get("name") or "")
            if orig:
                scoped = f"{prefix}_{orig}"
                rename_map[orig] = scoped
                params["name"] = scoped
                created_layers.append(scoped)
        elif cmd_id == "file.import":
            paths = params.get("paths") or []
            scoped_paths: list[str] = []
            for p in paths:
                src = Path(str(p))
                orig = src.name
                if orig:
                    scoped = f"{prefix}_{orig}"
                    dst = src.with_name(scoped)
                    if src.is_file() and src != dst:
                        dst.write_bytes(src.read_bytes())
                    rename_map[orig] = scoped
                    created_layers.append(scoped)
                    scoped_paths.append(str(dst))
                else:
                    scoped_paths.append(str(p))
            params["paths"] = scoped_paths
        else:
            if "layer" in params and isinstance(params["layer"], str):
                params["layer"] = rename_map.get(params["layer"], params["layer"])
            if "layers" in params and isinstance(params["layers"], list):
                params["layers"] = [rename_map.get(str(x), str(x)) for x in params["layers"]]

        if cmd_id == "prop.addKey" and "time" in params:
            params["time"] = round(float(params["time"]) + t_offset, 4)
        elif cmd_id == "layer.timing":
            for t_key in ("start", "in", "out"):
                if t_key in params:
                    params[t_key] = round(float(params[t_key]) + t_offset, 4)
            params.setdefault("in", round(t_offset, 4))
            params.setdefault("out", round(t_offset + beat_duration, 4))
            for layer_ref in params.get("layers") or ():
                explicitly_timed.add(str(layer_ref))

        rewritten.append(cmd)

    default_timed = [name for name in created_layers if name not in explicitly_timed]
    if default_timed:
        rewritten.append(
            {
                "id": "layer.timing",
                "params": {
                    "layers": default_timed,
                    "start": round(t_offset, 4),
                    "in": round(t_offset, 4),
                    "out": round(t_offset + beat_duration, 4),
                },
            }
        )
    return rewritten


def build_continuous_world_commands(
    beat_specs: Sequence[tuple[dict[str, Any], float, str]],
    *,
    width: int,
    height: int,
    fps: float,
    scratch: Path | None = None,
    base_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Compile multiple contiguous beat scene specs into one EffectCraft composition."""

    if not beat_specs:
        raise EffectCraftError("continuous world requires at least one beat scene")

    scratch_dir = scratch or Path(tempfile.mkdtemp(prefix="ec-world-", dir="/tmp/opencode"))
    scratch_dir.mkdir(parents=True, exist_ok=True)
    total_duration = round(sum(float(dur) for _, dur, _ in beat_specs), 4)
    first_stage = dict(beat_specs[0][0].get("stage") or {})
    bg_hex = str(first_stage.get("background", "#070913"))

    cmds: list[dict[str, Any]] = [
        {
            "id": "comp.new",
            "params": {
                "name": "Main",
                "width": int(width),
                "height": int(height),
                "fps": float(fps),
                "duration": total_duration,
                "background": bg_hex,
                "renderer": "advanced3D",
                "motionBlurSamples": int(first_stage.get("motion_blur_samples", 4)),
                "adaptiveSampleLimit": 32,
            },
        },
        {"id": "comp.setSwitch", "params": {"switch": "motionBlur", "value": True}},
    ]

    cursor = 0.0
    for idx, (scene_spec, beat_dur, transition) in enumerate(beat_specs):
        beat_scratch = scratch_dir / f"beat_{idx:02d}"
        beat_cmds = effectcraft_scene.build_custom_scene_commands(
            scene_spec,
            width=width,
            height=height,
            duration=float(beat_dur),
            fps=fps,
            scratch=beat_scratch,
            base_dir=base_dir,
        )
        cmds.extend(
            _rewrite_beat_commands(
                beat_cmds,
                prefix=f"w{idx:02d}",
                t_offset=cursor,
                beat_duration=float(beat_dur),
            )
        )
        if idx > 0:
            next_bg = str((scene_spec.get("stage") or {}).get("background", "#FFFFFF"))
            wipe_shape = "rounded" if transition == "slide_up" else "star"
            cmds.extend(
                portal_wipe_commands(
                    f"portal_wipe_{idx:02d}",
                    width=width,
                    height=height,
                    transition_time=cursor,
                    color=next_bg,
                    shape=wipe_shape,
                )
            )
        cursor += float(beat_dur)

    return cmds


def render_continuous_world(
    beat_specs: Sequence[tuple[dict[str, Any], float, str]],
    output: Path,
    *,
    width: int = 1920,
    height: int = 1080,
    fps: float = 60.0,
    transparent: bool = False,
    base_dir: Path | None = None,
    runner: EffectCraftRunner | None = None,
) -> Path:
    """Build and render a multi-beat continuous world into one clip."""

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    ec_runner = runner or EffectCraftRunner()

    with tempfile.TemporaryDirectory(prefix="ec-world-", dir="/tmp/opencode") as tmp:
        cmds = build_continuous_world_commands(
            beat_specs,
            width=width,
            height=height,
            fps=fps,
            scratch=Path(tmp),
            base_dir=base_dir,
        )
        ecproj = output.with_suffix(".ecproj")
        ec_runner.run_commands(cmds, empty=True, save_as=ecproj)
        fmt = "prores" if transparent else "h264"
        ch = "rgba" if transparent else "rgb"
        res = ec_runner.render_comp(ecproj, output, format=fmt, channels=ch, fps=fps)
        if not res.ok or not output.is_file():
            raise EffectCraftError(f"Continuous world render failed for {output}")
    return output
