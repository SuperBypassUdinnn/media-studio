"""EffectCraft advanced3D physics rig, camera/light rig, solid keying, and 3D card composition.

Purpose
-------
Build EffectCraft command lists (and optional headless renders) for advanced3D
compositions: a damped-spring 3D physics sampler, a card scene with camera and
light rigs, solid background keying commands, and a Blender-stage hybrid gate.

Data & Logic Flow
-----------------
sample_spring_3d consumes effectcraft.calc_spring and emits per-frame 3D vector
samples keyed by time. build_3d_card_commands assembles an advanced3D comp
(comp.new, motionBlur switch, newCamera/newLight, prop.set keyframes,
effect.apply for cclightsweep and glow) plus threeD/motionBlur layer switches
and card placements. render_3d_card_scene writes those commands to a .ecproj via
EffectCraftRunner.run_commands and renders with render_comp. apply_solid_key_commands
emits ec.key.linearcolor and ec.key.advancedspill steps. should_use_blender_stage
inspects beat metadata for a model path or blender preset to decide on a hybrid
Blender pass.

Key Components
--------------
- sample_spring_3d: analytical damped-harmonic 3D vector spring sampler.
- build_3d_card_commands / render_3d_card_scene: advanced3D card scene builder/renderer.
- apply_solid_key_commands: solid background keying command steps.
- should_use_blender_stage: hybrid Blender pass gate.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from media_studio.effectcraft import (
    EffectCraftRunner,
    calc_spring,
)
from media_studio.promo_planner import BEAT_CAMERA_CHOREOGRAPHY

__all__ = [
    "_camera_move_target",
    "apply_solid_key_commands",
    "build_3d_card_commands",
    "build_3d_card_comp",
    "render_3d_card_scene",
    "sample_spring_3d",
    "should_use_blender_stage",
]

# Legacy moves plus every choreography matrix value are recognized camera targets.
_KNOWN_CAMERA_MOVES = frozenset(
    {"dolly", "pan", "orbit", "dof", "orbit_dolly", *BEAT_CAMERA_CHOREOGRAPHY.values()}
)


def _hex_to_rgba(hex_color: str, alpha: float = 1.0) -> list[float]:
    """Convert #RGB, #RRGGBB, or #RRGGBBAA hex string to [r, g, b, a] floats 0..1."""
    color = hex_color.lstrip("#")
    if len(color) == 3:
        color = "".join(c * 2 for c in color)
    if len(color) == 6:
        r = int(color[0:2], 16) / 255.0
        g = int(color[2:4], 16) / 255.0
        b = int(color[4:6], 16) / 255.0
        return [round(r, 4), round(g, 4), round(b, 4), float(alpha)]
    if len(color) == 8:
        r = int(color[0:2], 16) / 255.0
        g = int(color[2:4], 16) / 255.0
        b = int(color[4:6], 16) / 255.0
        a = int(color[6:8], 16) / 255.0
        return [round(r, 4), round(g, 4), round(b, 4), round(a, 4)]
    return [0.0, 1.0, 0.0, float(alpha)]


def sample_spring_3d(
    start: list[float],
    end: list[float],
    duration: float,
    fps: float,
    *,
    damping: float = 12.0,
    stiffness: float = 100.0,
    mass: float = 1.0,
) -> list[dict[str, Any]]:
    """Sample a damped-harmonic spring from ``start`` to ``end`` over ``duration``.

    Each component is interpolated independently through ``effectcraft.calc_spring``,
    which returns a normalised 0-to-1 value that naturally overshoots past 1.0 and
    settles back to 1.0. The first sample equals ``start`` and the last equals ``end``.

    Parameters
    ----------
    start:
        Starting vector (position [x, y, z], scale [sx, sy, sz], or a scalar as [x]).
    end:
        Ending vector of the same length as ``start``.
    duration:
        Total animation time in seconds.
    fps:
        Sample rate in frames per second.
    damping:
        Damping coefficient ``c``; higher values reduce oscillation.
    stiffness:
        Spring stiffness ``k``; higher values oscillate faster.
    mass:
        Oscillating mass ``m``.

    Returns
    -------
    list of dict
        Each entry is ``{"t": seconds, "v": [component values]}``.
    """

    if len(start) != len(end):
        raise ValueError("start and end must have the same number of components")

    duration = max(float(duration), 1e-6)
    fps = max(float(fps), 1e-6)
    count = max(1, round(duration * fps))

    samples: list[dict[str, Any]] = []
    for index in range(count + 1):
        t = index * duration / count
        spring = calc_spring(t, duration=duration, damping=damping, stiffness=stiffness, mass=mass)
        vector = [
            float(s) + (float(e) - float(s)) * spring for s, e in zip(start, end, strict=False)
        ]
        samples.append({"t": round(t, 6), "v": [round(v, 6) for v in vector]})

    return samples


def _camera_move_target(camera_move: str, cx: float, cy: float) -> tuple[list[float], list[float]]:
    """Return ``(end_position, end_orientation)`` for a named camera move."""

    move = (camera_move or "orbit_dolly").lower()
    if move not in _KNOWN_CAMERA_MOVES:
        move = "orbit_dolly"
    if move == "dolly":
        return [cx, cy, -850.0], [0.0, 0.0, 0.0]
    if move == "pan":
        return [cx - 220.0, cy, -1400.0], [0.0, -8.0, 0.0]
    if move == "orbit":
        return [cx + 260.0, cy, -1000.0], [0.0, 18.0, 0.0]
    if move == "dof":
        return [cx + 180.0, cy - 80.0, -780.0], [4.0, 10.0, 0.0]
    if move == "snap_zoom":
        return [cx, cy, -400.0], [0.0, 0.0, 0.0]
    if move == "lateral_glide":
        return [cx + 300.0, cy, -1100.0], [0.0, -12.0, 0.0]
    if move == "center_push":
        return [cx, cy, -700.0], [0.0, 0.0, 0.0]
    if move == "locked_drift":
        return [cx + 60.0, cy - 40.0, -950.0], [2.0, -3.0, 0.0]
    if move == "orbital_arc":
        return [cx + 280.0, cy, -900.0], [0.0, 22.0, 0.0]
    if move == "crane_rise":
        return [cx, cy - 180.0, -900.0], [-8.0, 0.0, 0.0]
    if move == "calm_settle":
        return [cx, cy, -1000.0], [0.0, 0.0, 0.0]
    return [cx + 200.0, cy - 100.0, -700.0], [5.0, 12.0, 0.0]


def build_3d_card_commands(
    card_paths: list[Path],
    title: str,
    subtitle: str,
    width: int,
    height: int,
    duration: float,
    fps: float,
    *,
    camera_move: str = "orbit_dolly",
    accent_color: str = "#8B5CF6",
    card_3d: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Build an advanced3D composition command list for a 3D card scene.

    Produces comp.new (renderer advanced3D, motionBlurSamples 16,
    adaptiveSampleLimit 128), comp.setSwitch motionBlur, a comp-centered twoNode
    35mm camera with orbit/dolly/pan/dof keyframes, Spot and Ambient lights, solid
    card placements with threeD and motionBlur switches, position/scale/rotationX/
    rotationY/rotationZ/opacity spring entrance keyframes, ec.generate.cclightsweep
    and ec.stylize.glow effects, and kinetic 3D text layers. Every animated property
    is finally switched to continuous-bezier interpolation.

    ``card_3d`` optionally carries a resting pose ``{rx, ry, z_depth, light_sweep}``
    so a beat can art-direct card tilt, depth and light-sweep usage.
    """

    commands: list[dict[str, Any]] = []
    w = float(width)
    h = float(height)
    cx = w / 2.0
    cy = h / 2.0
    duration = max(float(duration), 1e-3)
    t_end = round(duration, 4)

    cfg = card_3d if isinstance(card_3d, dict) else {}
    rest_rx = float(cfg.get("rx", 0.0) or 0.0)
    rest_ry = float(cfg.get("ry", 0.0) or 0.0)
    z_depth = float(cfg.get("z_depth", 0.0) or 0.0)
    light_sweep = bool(cfg.get("light_sweep", True))

    # Keyframe references are collected so one keys.select + keys.interpolation
    # pass can convert every animated property to continuous-bezier easing.
    key_refs: list[tuple[str, str, float]] = []

    def add_key(layer: str, path: str, time: float, value: Any) -> None:
        rounded = round(float(time), 4)
        commands.append(
            {
                "id": "prop.addKey",
                "params": {"layer": layer, "path": path, "time": rounded, "value": value},
            }
        )
        key_refs.append((layer, path, rounded))

    commands.append(
        {
            "id": "comp.new",
            "params": {
                "name": "Main",
                "width": int(width),
                "height": int(height),
                "fps": float(fps),
                "duration": float(duration),
                "renderer": "advanced3D",
                "motionBlurSamples": 16,
                "adaptiveSampleLimit": 128,
            },
        }
    )

    commands.append({"id": "comp.setSwitch", "params": {"switch": "motionBlur", "value": True}})

    # Camera rig: comp-centered twoNode 35mm with optional depth of field.
    cam_end, orient_end = _camera_move_target(camera_move, cx, cy)
    commands.append(
        {
            "id": "layer.newCamera",
            "params": {
                "name": "Camera 1",
                "type": "twoNode",
                "preset": "35mm",
                "dof": camera_move in ("orbit_dolly", "dof", "orbit"),
                "focusDistance": 1000.0,
                "aperture": 1.8,
                "position": [cx, cy, -1400.0],
                "poi": [cx, cy, 0.0],
            },
        }
    )
    add_key("Camera 1", "transform/position", 0.0, [cx, cy, -1400.0])
    add_key("Camera 1", "transform/position", t_end, cam_end)
    add_key("Camera 1", "transform/orientation", 0.0, [0.0, 0.0, 0.0])
    add_key("Camera 1", "transform/orientation", t_end, orient_end)

    # Lights: Spot key light in front of the cards (camera side), Ambient PBR fill.
    commands.append(
        {
            "id": "layer.newLight",
            "params": {
                "name": "Key Light",
                "kind": "Spot",
                "color": "#FFFFFF",
                "intensity": 1.6,
                "coneAngle": 55.0,
                "position": [cx + 600.0, cy - 400.0, -900.0],
                "poi": [cx, cy, 0.0],
                "castsShadows": True,
            },
        }
    )
    commands.append(
        {
            "id": "layer.newLight",
            "params": {
                "name": "Fill Light",
                "kind": "Ambient",
                "color": accent_color,
                "intensity": 0.35,
            },
        }
    )

    # Cards: imported footage cards (or fallback solid) with 3D switches,
    # spring entrance keyframes, lightsweep, and glow.
    card_items = [Path(p) for p in card_paths]
    is_fallback = not card_items
    targets = card_items if not is_fallback else [Path("card-0")]
    columns = max(1, min(len(targets), 4))
    entrance_duration = min(duration, 0.8)
    sample_rate = min(float(fps), 15.0)

    for index, item in enumerate(targets):
        card_name = item.name
        if is_fallback:
            commands.append(
                {
                    "id": "layer.newSolid",
                    "params": {
                        "name": card_name,
                        "color": "#FFFFFF",
                        "width": 360.0,
                        "height": 240.0,
                    },
                }
            )
        else:
            commands.append(
                {
                    "id": "file.import",
                    "params": {"paths": [str(item)], "addToComp": True},
                }
            )
        commands.append(
            {
                "id": "layer.setSwitch",
                "params": {"layers": [card_name], "switch": "threeD", "value": True},
            }
        )
        commands.append(
            {
                "id": "layer.setSwitch",
                "params": {"layers": [card_name], "switch": "motionBlur", "value": True},
            }
        )

        column = index % columns
        row = index // columns
        offset_x = (column - (columns - 1) / 2.0) * 450.0 if not is_fallback else 0.0
        offset_y = ((1 - row) * 300.0 - 150.0) if not is_fallback else 0.0
        target_x = cx + offset_x
        target_y = cy + offset_y
        target_z = z_depth

        stagger_time = 0.08 * index
        pos_samples = sample_spring_3d(
            [target_x, target_y + 120.0, target_z + 400.0],
            [target_x, target_y, target_z],
            duration=entrance_duration,
            fps=sample_rate,
        )
        rot_x_samples = sample_spring_3d(
            [rest_rx + 15.0], [rest_rx], duration=entrance_duration, fps=sample_rate
        )
        rot_y_samples = sample_spring_3d(
            [rest_ry - 35.0], [rest_ry], duration=entrance_duration, fps=sample_rate
        )
        rot_z_samples = sample_spring_3d([-6.0], [0.0], duration=entrance_duration, fps=sample_rate)
        scale_samples = sample_spring_3d(
            [0.0, 0.0, 0.0], [100.0, 100.0, 100.0], duration=entrance_duration, fps=sample_rate
        )
        opacity_samples = sample_spring_3d(
            [0.0], [100.0], duration=entrance_duration, fps=sample_rate
        )

        for s in pos_samples:
            add_key(card_name, "transform/position", stagger_time + s["t"], s["v"])
        for s in rot_x_samples:
            add_key(card_name, "transform/rotationX", stagger_time + s["t"], s["v"][0])
        for s in rot_y_samples:
            add_key(card_name, "transform/rotationY", stagger_time + s["t"], s["v"][0])
        for s in rot_z_samples:
            add_key(card_name, "transform/rotation", stagger_time + s["t"], s["v"][0])
        for s in scale_samples:
            add_key(card_name, "transform/scale", stagger_time + s["t"], s["v"])
        for s in opacity_samples:
            add_key(card_name, "transform/opacity", stagger_time + s["t"], s["v"][0])

        if light_sweep:
            commands.append(
                {
                    "id": "effect.apply",
                    "params": {
                        "effect": "ec.generate.cclightsweep",
                        "layers": [card_name],
                    },
                }
            )
        commands.append(
            {
                "id": "effect.apply",
                "params": {"effect": "ec.stylize.glow", "layers": [card_name]},
            }
        )

    # Kinetic 3D text layers (title and subtitle).
    commands.append(
        {
            "id": "layer.newText",
            "params": {
                "name": "title",
                "text": title,
                "size": 56.0,
                "fill": "#FFFFFF",
                "position": [cx, cy - 60.0, 0.0],
            },
        }
    )
    commands.append(
        {
            "id": "layer.setSwitch",
            "params": {"layers": ["title"], "switch": "threeD", "value": True},
        }
    )
    commands.append(
        {
            "id": "layer.newText",
            "params": {
                "name": "subtitle",
                "text": subtitle,
                "size": 32.0,
                "fill": accent_color,
                "position": [cx, cy + 60.0, 0.0],
            },
        }
    )
    commands.append(
        {
            "id": "layer.setSwitch",
            "params": {"layers": ["subtitle"], "switch": "threeD", "value": True},
        }
    )

    # Convert every animated property to smooth continuous-bezier easing. Both
    # commands must run in the same batch, so selection is emitted here directly.
    if key_refs:
        commands.append(
            {
                "id": "keys.select",
                "params": {
                    "keys": [
                        {"layer": layer, "path": path, "time": time}
                        for layer, path, time in key_refs
                    ]
                },
            }
        )
        commands.append(
            {"id": "keys.interpolation", "params": {"interpolation": "continuousBezier"}}
        )

    return commands


# Alias retained for interface compatibility with the Promo v2 plan.
build_3d_card_comp = build_3d_card_commands


def render_3d_card_scene(
    card_paths: list[Path],
    output: Path,
    *,
    title: str,
    subtitle: str,
    width: int = 1920,
    height: int = 1080,
    duration: float = 3.2,
    fps: float = 60.0,
    camera_move: str = "orbit_dolly",
    accent_color: str = "#8B5CF6",
    card_3d: dict[str, Any] | None = None,
    render_fps: float | None = None,
    gpu: str = "auto",
) -> Path:
    """Build and render a 3D card scene to a transparent ProRes 4444 .mov.

    Returns the rendered output path.
    """

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    ecproj = output.with_suffix(".ecproj")

    commands = build_3d_card_commands(
        card_paths=card_paths,
        title=title,
        subtitle=subtitle,
        width=width,
        height=height,
        duration=duration,
        fps=fps,
        camera_move=camera_move,
        accent_color=accent_color,
        card_3d=card_3d,
    )

    effective_render_fps = float(fps if render_fps is None else render_fps)
    runner = EffectCraftRunner()
    runner.run_commands(commands, save_as=ecproj, empty=True)
    result = runner.render_comp(
        ecproj,
        output,
        format="prores",
        channels="rgba",
        prores_profile="4444",
        fps=effective_render_fps,
        gpu=gpu,
    )
    if not result.ok or not output.exists():
        from media_studio.effectcraft import EffectCraftError

        raise EffectCraftError(
            f"3D card render failed: output={result.output}, "
            f"report_path={result.report_path}, render_path={result.render_path}"
        )
    return result.output


def apply_solid_key_commands(
    clip_path: Path | str,
    *,
    background: str = "#00FF00",
    spill_suppression: float = 0.5,
    tolerance: float = 15.0,
    softness: float = 10.0,
) -> list[dict[str, Any]]:
    """Build solid background keying command steps for a clip.

    Emits ec.key.linearcolor and prop.set keyColor/tolerance/softness to key the
    solid background, then ec.key.advancedspill and prop.set suppression to
    suppress colour spill on the foreground edges.
    """

    layer_name = str(clip_path)
    rgba = _hex_to_rgba(background)

    return [
        {
            "id": "effect.apply",
            "params": {
                "effect": "ec.key.linearcolor",
                "layers": [layer_name],
            },
        },
        {
            "id": "prop.set",
            "params": {
                "layer": layer_name,
                "path": "effects/#1/keyColor",
                "value": rgba,
            },
        },
        {
            "id": "prop.set",
            "params": {
                "layer": layer_name,
                "path": "effects/#1/tolerance",
                "value": float(tolerance),
            },
        },
        {
            "id": "prop.set",
            "params": {
                "layer": layer_name,
                "path": "effects/#1/softness",
                "value": float(softness),
            },
        },
        {
            "id": "effect.apply",
            "params": {
                "effect": "ec.key.advancedspill",
                "layers": [layer_name],
            },
        },
        {
            "id": "prop.set",
            "params": {
                "layer": layer_name,
                "path": "effects/#2/suppression",
                "value": float(spill_suppression),
            },
        },
    ]


def should_use_blender_stage(beat_meta: Any) -> bool:
    """Return True only when a Blender 3D stage is declared in beat metadata.

    A hybrid Blender pass is warranted when ``model_path`` points at a
    .glb/.fbx/.obj asset, or when ``blender_preset`` (refractive glass or
    volumetric 3D stage) is declared. Any other metadata returns False.
    """

    if not isinstance(beat_meta, dict):
        return False

    model_path = beat_meta.get("model_path")
    if model_path is not None:
        suffix = Path(str(model_path)).suffix.lower()
        if suffix in (".glb", ".fbx", ".obj"):
            return True

    preset = beat_meta.get("blender_preset")
    return bool(isinstance(preset, str) and preset.strip())
