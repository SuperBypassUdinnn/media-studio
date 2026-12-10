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
                "time": 0.0,
                "value": [0.0, 0.0, 100.0],
            },
        },
        {
            "id": "prop.addKey",
            "params": {
                "layer": name,
                "path": "transform/scale",
                "time": half,
                "value": [320.0, 320.0, 100.0],
            },
        },
        {
            "id": "prop.addKey",
            "params": {
                "layer": name,
                "path": "transform/opacity",
                "time": 0.0,
                "value": 0.0,
            },
        },
        {
            "id": "prop.addKey",
            "params": {
                "layer": name,
                "path": "transform/opacity",
                "time": half,
                "value": 100.0,
            },
        },
        {
            "id": "prop.addKey",
            "params": {
                "layer": name,
                "path": "transform/opacity",
                "time": 2 * half,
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
            if cmd_id == "keys.select" and isinstance(params.get("keys"), list):
                for entry in params["keys"]:
                    if isinstance(entry, dict) and isinstance(entry.get("layer"), str):
                        entry["layer"] = rename_map.get(entry["layer"], entry["layer"])

        if cmd_id == "prop.addKey" and "time" in params:
            # Keyframe timestamps stay in layer-local beat seconds (0..beat_dur).
            # layer.timing.start (+t_offset) shifts the layer into comp time, so
            # shifting prop.addKey as well would double-offset every beat k >= 1.
            pass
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
        # Shared composition camera bridging every beat. Its keys live in comp time
        # (0..total_duration); per-beat layer.newCamera layers are suppressed below
        # and their position/poi keys are remapped onto __WorldCam.
        {
            "id": "layer.newCamera",
            "params": {
                "name": "__WorldCam",
                "type": "twoNode",
                "preset": "35mm",
                "position": [round(width * 0.5, 2), round(height * 0.5, 2), -1350.0],
                "poi": [round(width * 0.5, 2), round(height * 0.5, 2), 0.0],
            },
        },
        {
            "id": "layer.timing",
            "params": {"layers": ["__WorldCam"], "start": 0.0, "in": 0.0, "out": total_duration},
        },
        # Shared background layer cross-tweened at beat seams alongside portal_wipe.
        {
            "id": "layer.newSolid",
            "params": {
                "name": "__stage_bg",
                "color": bg_hex,
                "width": int(width),
                "height": int(height),
            },
        },
        {
            "id": "layer.timing",
            "params": {"layers": ["__stage_bg"], "start": 0.0, "in": 0.0, "out": total_duration},
        },
    ]

    cursor = 0.0
    world_cam_keys: list[dict[str, Any]] = []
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
        rewritten = _rewrite_beat_commands(
            beat_cmds,
            prefix=f"w{idx:02d}",
            t_offset=cursor,
            beat_duration=float(beat_dur),
        )

        # Suppress each beat's duplicate layer.newCamera and remap its
        # transform/position / transform/poi keys onto the shared __WorldCam in
        # comp time (layer-local key + cursor). Keys already stay layer-local
        # because _rewrite_beat_commands no longer offsets prop.addKey.
        camera_layer_name: str | None = None
        last_select_was_cam = False
        beat_out: list[dict[str, Any]] = []
        for cmd in rewritten:
            cmd_id = cmd["id"]
            params = cmd.setdefault("params", {})
            if cmd_id == "layer.newCamera":
                camera_layer_name = str(params.get("name") or "")
                continue  # suppress duplicate per-beat camera layer
            if (
                cmd_id == "prop.addKey"
                and camera_layer_name
                and params.get("layer") == camera_layer_name
                and params.get("path") in ("transform/position", "transform/poi")
            ):
                key = copy.deepcopy(cmd)
                key["params"] = copy.deepcopy(params)
                key["params"]["layer"] = "__WorldCam"
                key["params"]["time"] = round(float(params["time"]) + cursor, 4)
                world_cam_keys.append(key)
                continue
            if (
                cmd_id == "keys.select"
                and camera_layer_name
                and isinstance(params.get("keys"), list)
            ):
                cam_entries: list[dict[str, Any]] = []
                other_entries: list[Any] = []
                for entry in params["keys"]:
                    if isinstance(entry, dict) and entry.get("layer") == camera_layer_name:
                        remapped = dict(entry)
                        remapped["layer"] = "__WorldCam"
                        remapped["time"] = round(float(entry["time"]) + cursor, 4)
                        cam_entries.append(remapped)
                    else:
                        other_entries.append(entry)
                if cam_entries:
                    cam_sel = copy.deepcopy(cmd)
                    cam_sel["params"] = {**copy.deepcopy(params), "keys": cam_entries}
                    world_cam_keys.append(cam_sel)
                    last_select_was_cam = not other_entries
                    if not other_entries:
                        continue
                    params["keys"] = other_entries
                else:
                    last_select_was_cam = False
            elif cmd_id == "keys.interpolation":
                if last_select_was_cam:
                    world_cam_keys.append(copy.deepcopy(cmd))
                    last_select_was_cam = False
                    continue
                last_select_was_cam = False
            elif (
                cmd_id == "keys.setEase"
                and camera_layer_name
                and params.get("layer") == camera_layer_name
            ):
                ease_cmd = copy.deepcopy(cmd)
                ease_cmd["params"] = copy.deepcopy(params)
                ease_cmd["params"]["layer"] = "__WorldCam"
                ease_cmd["params"]["time"] = round(float(params["time"]) + cursor, 4)
                world_cam_keys.append(ease_cmd)
                continue
            beat_out.append(cmd)

        # A suppressed per-beat camera must not survive in any layer.timing
        # command: the timing rows were built for the beat-local layer list
        # before the camera layer was removed above.
        if camera_layer_name:
            timed_out: list[dict[str, Any]] = []
            for cmd in beat_out:
                if cmd["id"] == "layer.timing":
                    kept = [
                        str(name)
                        for name in (cmd.get("params", {}).get("layers") or [])
                        if str(name) != camera_layer_name
                    ]
                    if not kept:
                        continue
                    cmd.setdefault("params", {})["layers"] = kept
                timed_out.append(cmd)
            beat_out = timed_out

        cmds.extend(beat_out)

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
            # Smooth __stage_bg opacity cross-tween at the seam (0 -> 100 over
            # ~0.35s), ending at the seam time so the incoming stage fades in
            # alongside the portal wipe.
            fade_dur = 0.35
            seam = cursor
            t_start = round(max(0.0, seam - fade_dur), 4)
            cmds.extend(
                [
                    {
                        "id": "prop.addKey",
                        "params": {
                            "layer": "__stage_bg",
                            "path": "transform/opacity",
                            "time": t_start,
                            "value": 0.0,
                        },
                    },
                    {
                        "id": "prop.addKey",
                        "params": {
                            "layer": "__stage_bg",
                            "path": "transform/opacity",
                            "time": seam,
                            "value": 100.0,
                        },
                    },
                ]
            )
        cursor += float(beat_dur)

    # Append the shared camera trajectory keys (comp time, 0..total_duration).
    cmds.extend(world_cam_keys)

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
