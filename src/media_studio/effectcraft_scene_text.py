"""Kinetic 3D typography, color-sweep animators, and self-lit material helpers.

Purpose:
    Extends ``effectcraft_scene`` with high-craft EffectCraft ``advanced3D`` text
    and surface styling: self-lit UI materials (preventing Spot lights from dimming
    pure white cards), per-character 3D extrusion/bevels, range-selector kinetic
    text animators, continuous per-character hue color waves, and animated 4-color
    gradient sweeps. Card depth accents belong in the card HTML itself (glow
    borders), not in 3D backing quads.

Data & Logic Flow:
    Layer spec dict (``self_lit``, ``text_animator``, ``color_sweep``, ``color_wave``,
    ``gradient``) -> EffectCraft command dicts (``material.set``, ``layer.newShape``,
    ``layer.addTextAnimator``, ``ec.generate.fourcolor``, ``prop.addKey``) ->
    consumed by ``effectcraft_scene.build_custom_scene_commands``.

Key Components:
    - ``material_commands``
    - ``color_wave_commands``
    - ``text_3d_and_animator_commands``
"""

from __future__ import annotations

from typing import Any

from media_studio.effectcraft_scene_helpers import (
    animate_prop_commands,
    hex_to_rgba,
)

_BEVEL_STYLE_MAP: dict[str, int] = {
    "none": 0,
    "angular": 1,
    "concave": 2,
    "convex": 3,
}

_BASED_ON_MAP: dict[str, int] = {
    "char": 0,
    "chars": 0,
    "characters": 0,
    "word": 2,
    "words": 2,
    "line": 3,
    "lines": 3,
}

_SHAPE_MAP: dict[str, int] = {
    "square": 0,
    "ramp_up": 1,
    "ramp_down": 2,
    "triangle": 3,
    "round": 4,
    "smooth": 5,
}


def material_commands(
    layer_name: str,
    *,
    self_lit: bool = True,
    casts_shadows: bool = False,
    accepts_shadows: bool = False,
) -> list[dict[str, Any]]:
    """Return ``material.set`` command controlling light/shadow shading for a 3D layer."""

    return [
        {
            "id": "material.set",
            "params": {
                "layers": [layer_name],
                "acceptsLights": not self_lit,
                "acceptsShadows": "on" if accepts_shadows else "off",
                "castsShadows": "on" if casts_shadows else "off",
            },
        }
    ]


def _scale_for_logical_card(val: Any, dpr: float) -> Any:
    if isinstance(val, (list, tuple)) and len(val) >= 2:
        z = float(val[2]) if len(val) > 2 else 100.0
        return [round(float(val[0]) * dpr, 3), round(float(val[1]) * dpr, 3), z]
    return val


def scale_anim_for_dpr(anim: Any, dpr: float) -> Any:
    """Scale logical ``transform/scale`` values by ``1 / dpr`` for high-DPI card PNGs."""

    if dpr <= 1.0 + 1e-6:
        return anim
    inv = 1.0 / dpr
    if isinstance(anim, list) and anim and all(isinstance(item, (int, float)) for item in anim):
        # Static numeric vector [sx, sy, sz]: scale it directly, never emit a scalar.
        return _scale_for_logical_card(anim, inv)
    if isinstance(anim, list):
        return [{**item, "v": _scale_for_logical_card(item["v"], inv)} for item in anim]
    if isinstance(anim, dict):
        out = dict(anim)
        for k in ("start", "end", "exit"):
            if k in out:
                out[k] = _scale_for_logical_card(out[k], inv)
        return out
    return _scale_for_logical_card(anim, inv)


def color_wave_commands(
    layer_name: str,
    spec: dict[str, Any],
    *,
    duration: float,
    fps: float,
    anim_index: int,
) -> list[dict[str, Any]]:
    """Build a continuous per-character hue wave (Supahub-style living color).

    ``spec`` keys: ``base_color`` (glyph color the hue rotates from), ``hue``
    (rotation degrees the band applies, default 90), ``cycle`` (seconds per
    wave pass, default 1.2), ``delay`` (start, default 0.0). The range
    selector band sweeps linearly and loops for the whole scene duration.
    """

    anim_node = "animator" if anim_index == 1 else f"animator#{anim_index}"
    base = f"text/animators/{anim_node}"
    sel = f"{base}/selectors/rangeSelector"
    hue = float(spec.get("hue", 90.0))
    cycle = max(0.4, float(spec.get("cycle", 1.2)))
    delay = max(0.0, float(spec.get("delay", 0.0)))

    cmds: list[dict[str, Any]] = [
        {
            "id": "layer.addTextAnimator",
            "params": {
                "layer": layer_name,
                "properties": ["fillColor", "fillHue"],
                "name": "ColorWave",
            },
        },
        {
            "id": "prop.set",
            "params": {
                "layer": layer_name,
                "path": f"{base}/properties/fillColor",
                "value": hex_to_rgba(str(spec.get("base_color", "#F8FAFC"))),
            },
        },
        {
            "id": "prop.set",
            "params": {"layer": layer_name, "path": f"{base}/properties/fillHue", "value": hue},
        },
        {"id": "prop.set", "params": {"layer": layer_name, "path": f"{sel}/start", "value": 0.0}},
        {"id": "prop.set", "params": {"layer": layer_name, "path": f"{sel}/end", "value": 100.0}},
        {
            "id": "prop.set",
            "params": {"layer": layer_name, "path": f"{sel}/advanced/basedOn", "value": 0},
        },
        {
            "id": "prop.set",
            "params": {"layer": layer_name, "path": f"{sel}/advanced/shape", "value": 5},
        },
    ]

    # Linear loop: offset runs -50 -> 150 each cycle, then restarts (hue wraps).
    t = delay
    while t < duration - 0.05:
        t_end = min(duration, t + cycle)
        frac = (t_end - t) / cycle
        cmds.append(
            {
                "id": "prop.addKey",
                "params": {
                    "layer": layer_name,
                    "path": f"{sel}/offset",
                    "time": round(t, 3),
                    "value": -50.0,
                },
            }
        )
        cmds.append(
            {
                "id": "prop.addKey",
                "params": {
                    "layer": layer_name,
                    "path": f"{sel}/offset",
                    "time": round(t_end, 3),
                    "value": round(-50.0 + 200.0 * frac, 2),
                },
            }
        )
        t = t_end
    return cmds


def text_3d_and_animator_commands(
    layer_name: str,
    layer: dict[str, Any],
    *,
    duration: float,
    fps: float,
    width: int,
    height: int,
) -> list[dict[str, Any]]:
    """Emit EffectCraft 3D extrusion, per-char kinetic animators, and color/gradient sweeps."""

    cmds: list[dict[str, Any]] = []

    extrusion = float(layer.get("extrusion_depth", 0.0))
    if extrusion > 0.0:
        cmds.append(
            {
                "id": "prop.set",
                "params": {
                    "layer": layer_name,
                    "path": "geometryOptions/extrusionDepth",
                    "value": extrusion,
                },
            }
        )
        bevel_raw = layer.get("bevel_style", "angular")
        bevel_val = (
            int(bevel_raw)
            if isinstance(bevel_raw, int)
            else _BEVEL_STYLE_MAP.get(str(bevel_raw).lower(), 1)
        )
        cmds.append(
            {
                "id": "prop.set",
                "params": {
                    "layer": layer_name,
                    "path": "geometryOptions/bevelStyle",
                    "value": bevel_val,
                },
            }
        )
        if "bevel_depth" in layer:
            cmds.append(
                {
                    "id": "prop.set",
                    "params": {
                        "layer": layer_name,
                        "path": "geometryOptions/bevelDepth",
                        "value": float(layer["bevel_depth"]),
                    },
                }
            )

    anim_spec = layer.get("text_animator")
    sweep_spec = layer.get("color_sweep")
    wave_spec = layer.get("color_wave")
    per_char = bool(
        layer.get("per_char_3d", bool(anim_spec or sweep_spec or wave_spec or extrusion > 0.0))
    )
    if per_char:
        cmds.append(
            {
                "id": "prop.set",
                "params": {"layer": layer_name, "path": "text/perChar3d", "value": True},
            }
        )

    anim_idx = 0
    if isinstance(anim_spec, dict):
        anim_idx += 1
        preset = str(anim_spec.get("preset", "rise_in")).lower()
        props = list(anim_spec.get("properties") or ["position", "scale", "opacity", "rotation"])
        if anim_spec.get("fill_color") and "fillColor" not in props:
            props.append("fillColor")
        cmds.append(
            {
                "id": "layer.addTextAnimator",
                "params": {"layer": layer_name, "properties": props, "name": "KineticIn"},
            }
        )
        base_path = "text/animators/animator"
        based_on = _BASED_ON_MAP.get(str(anim_spec.get("based_on", "char")).lower(), 0)
        shape = _SHAPE_MAP.get(str(anim_spec.get("shape", "smooth")).lower(), 5)
        cmds.append(
            {
                "id": "prop.set",
                "params": {
                    "layer": layer_name,
                    "path": f"{base_path}/selectors/rangeSelector/advanced/basedOn",
                    "value": based_on,
                },
            }
        )
        cmds.append(
            {
                "id": "prop.set",
                "params": {
                    "layer": layer_name,
                    "path": f"{base_path}/selectors/rangeSelector/advanced/shape",
                    "value": shape,
                },
            }
        )

        # Default offsets by preset
        default_pos = (
            [0.0, 42.0, -90.0] if preset in ("rise_in", "word_wave") else [0.0, 0.0, -140.0]
        )
        default_scale = [78.0, 78.0, 100.0] if preset == "pop_3d" else [92.0, 92.0, 100.0]
        default_rot = -18.0 if preset == "cascade_rotate" else 0.0

        prop_vals = {
            "position": anim_spec.get("position", default_pos),
            "scale": anim_spec.get("scale", default_scale),
            "opacity": float(anim_spec.get("opacity", 0.0)),
            "rotation": float(anim_spec.get("rotation", default_rot)),
        }
        for pname in props:
            if pname == "fillColor" and anim_spec.get("fill_color"):
                cmds.append(
                    {
                        "id": "prop.set",
                        "params": {
                            "layer": layer_name,
                            "path": f"{base_path}/properties/fillColor",
                            "value": hex_to_rgba(str(anim_spec["fill_color"])),
                        },
                    }
                )
            elif pname in prop_vals:
                cmds.append(
                    {
                        "id": "prop.set",
                        "params": {
                            "layer": layer_name,
                            "path": f"{base_path}/properties/{pname}",
                            "value": prop_vals[pname],
                        },
                    }
                )

        t_delay = max(0.0, float(anim_spec.get("delay", 0.0)))
        t_dur = max(0.15, min(duration - t_delay, float(anim_spec.get("duration", 0.85))))
        ease = str(anim_spec.get("ease", "expo_out"))
        cmds.extend(
            animate_prop_commands(
                layer_name,
                f"{base_path}/selectors/rangeSelector/start",
                {"start": 0.0, "end": 100.0, "delay": t_delay, "duration": t_dur, "ease": ease},
                duration=duration,
                fps=fps,
                width=width,
                height=height,
            )
        )

    if isinstance(sweep_spec, dict):
        anim_idx += 1
        sweep_color = str(sweep_spec.get("to") or sweep_spec.get("color") or "#38BDF8")
        cmds.append(
            {
                "id": "layer.addTextAnimator",
                "params": {"layer": layer_name, "properties": ["fillColor"], "name": "ColorSweep"},
            }
        )
        # Note: EffectCraft names first animator `animator`, subsequent animators `animator#2`, `#3`
        anim_node = "animator" if anim_idx == 1 else f"animator#{anim_idx}"
        sel_base = f"text/animators/{anim_node}/selectors/rangeSelector"
        based_on = _BASED_ON_MAP.get(str(sweep_spec.get("based_on", "word")).lower(), 2)
        cmds.append(
            {
                "id": "prop.set",
                "params": {
                    "layer": layer_name,
                    "path": f"text/animators/{anim_node}/properties/fillColor",
                    "value": hex_to_rgba(sweep_color),
                },
            }
        )
        cmds.append(
            {
                "id": "prop.set",
                "params": {
                    "layer": layer_name,
                    "path": f"{sel_base}/advanced/basedOn",
                    "value": based_on,
                },
            }
        )
        cmds.append(
            {
                "id": "prop.set",
                "params": {"layer": layer_name, "path": f"{sel_base}/advanced/shape", "value": 5},
            }
        )
        cmds.append(
            {
                "id": "prop.set",
                "params": {"layer": layer_name, "path": f"{sel_base}/start", "value": 0.0},
            }
        )
        cmds.append(
            {
                "id": "prop.set",
                "params": {
                    "layer": layer_name,
                    "path": f"{sel_base}/end",
                    "value": float(sweep_spec.get("band_width", 45.0)),
                },
            }
        )
        t_delay = max(0.0, float(sweep_spec.get("delay", 0.2)))
        t_dur = max(0.2, min(duration - t_delay, float(sweep_spec.get("duration", 1.2))))
        cmds.extend(
            animate_prop_commands(
                layer_name,
                f"{sel_base}/offset",
                {
                    "start": -50.0,
                    "end": 100.0,
                    "delay": t_delay,
                    "duration": t_dur,
                    "ease": str(sweep_spec.get("ease", "speed_ramp")),
                },
                duration=duration,
                fps=fps,
                width=width,
                height=height,
            )
        )

    gradient = layer.get("gradient")
    if isinstance(gradient, (list, tuple)) and len(gradient) >= 4:
        cmds.append(
            {
                "id": "effect.apply",
                "params": {"effect": "ec.generate.fourcolor", "layers": [layer_name]},
            }
        )
        pts = [[0.0, 0.0], [float(width), 0.0], [0.0, float(height)], [float(width), float(height)]]
        sweep_pts = [
            [round(width * 0.72, 1), round(height * 0.15, 1)],
            [round(width * 0.25, 1), round(height * 0.82, 1)],
            [round(width * 0.85, 1), round(height * 0.78, 1)],
            [round(width * 0.18, 1), round(height * 0.22, 1)],
        ]
        for i in range(4):
            cmds.append(
                {
                    "id": "prop.set",
                    "params": {
                        "layer": layer_name,
                        "path": f"effects/#1/positionsColors/color{i + 1}",
                        "value": hex_to_rgba(str(gradient[i])),
                    },
                }
            )
            pt_path = f"effects/#1/positionsColors/point{i + 1}"
            if bool(layer.get("gradient_sweep", True)) and duration > 0.2:
                cmds.append(
                    {
                        "id": "prop.addKey",
                        "params": {
                            "layer": layer_name,
                            "path": pt_path,
                            "time": 0.0,
                            "value": pts[i],
                        },
                    }
                )
                cmds.append(
                    {
                        "id": "prop.addKey",
                        "params": {
                            "layer": layer_name,
                            "path": pt_path,
                            "time": round(duration, 4),
                            "value": sweep_pts[i],
                        },
                    }
                )
            else:
                cmds.append(
                    {
                        "id": "prop.set",
                        "params": {"layer": layer_name, "path": pt_path, "value": pts[i]},
                    }
                )

    if isinstance(wave_spec, dict):
        anim_idx += 1
        cmds.extend(
            color_wave_commands(
                layer_name, wave_spec, duration=duration, fps=fps, anim_index=anim_idx
            )
        )
    return cmds
