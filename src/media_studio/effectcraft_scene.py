"""Open declarative multi-layer 3D scene authoring for EffectCraft advanced3D.

Purpose:
    Compiles freeform per-scene specifications (custom stage backgrounds, 3D
    camera trajectories, PBR lights, stacked UI card PNGs/HTMLs, SVG assemblies,
    geometric shapes, and kinetic 3D text) directly into native EffectCraft
    ``.ecproj`` compositions without hardcoded templates or slot lock-in.

Data & Logic Flow:
    Scene spec dict (``stage``, ``camera``, ``lights``, ``layers[]``) ->
    HTML still capture & SVG sanitization -> EffectCraft command list
    (``advanced3D``, ``threeD``, ``motionBlur``, ``sample_spring_3d``) ->
    rendered MP4/ProRes clip or single-frame PNG preview.

Key Components:
    - ``build_custom_scene_commands``
    - ``render_custom_scene``
    - ``render_custom_scene_frame``
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from media_studio import effectcraft_svg, svg_acquire
from media_studio.effectcraft import EffectCraftError, EffectCraftRunner
from media_studio.effectcraft_scene_helpers import (
    animate_prop_commands,
    hex_to_rgba,
    materialize_card_png,
    resolve_size2,
    resolve_vec3,
    stage_commands,
)
from media_studio.effectcraft_scene_text import (
    material_commands,
    scale_anim_for_dpr,
    text_3d_and_animator_commands,
)

SUPPORTED_LAYER_TYPES = frozenset({"card", "image", "svg", "text", "shape"})


def build_custom_scene_commands(
    scene_spec: dict[str, Any],
    *,
    width: int,
    height: int,
    duration: float,
    fps: float,
    scratch: Path | None = None,
    base_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Build native EffectCraft ``advanced3D`` commands for a multi-layer custom scene."""

    scratch_dir = scratch or Path(tempfile.mkdtemp(prefix="ec-scene-", dir="/tmp/opencode"))
    scratch_dir.mkdir(parents=True, exist_ok=True)
    stage = dict(scene_spec.get("stage") or {})
    camera = dict(scene_spec.get("camera") or {})
    lights = list(scene_spec.get("lights") or [])
    layers = list(scene_spec.get("layers") or [])

    bg_hex = str(stage.get("background", "#070913"))
    use_comp_mb = bool(stage.get("motion_blur", False)) or any(
        bool(layer.get("motion_blur", False)) for layer in layers
    )
    comp_params: dict[str, Any] = {
        "name": "Main",
        "width": int(width),
        "height": int(height),
        "fps": float(fps),
        "duration": float(duration),
        "background": bg_hex,
        "renderer": "advanced3D",
    }
    if use_comp_mb:
        comp_params["motionBlurSamples"] = int(stage.get("motion_blur_samples", 4))
        comp_params["adaptiveSampleLimit"] = 32
    cmds: list[dict[str, Any]] = [
        {"id": "comp.new", "params": comp_params},
        {"id": "comp.setSwitch", "params": {"switch": "motionBlur", "value": use_comp_mb}},
    ]
    cmds.extend(stage_commands(stage, width=width, height=height, duration=duration))

    # Build content layers bottom-to-top
    for idx, layer in enumerate(layers):
        ltype = str(layer.get("type", "shape")).lower()
        name = str(layer.get("name") or f"layer_{idx:02d}")
        three_d = bool(layer.get("three_d", True))
        motion_blur = bool(layer.get("motion_blur", False))

        is_html_card = ltype in ("card", "image") and bool(layer.get("html"))
        dpr = float(layer.get("dpr", 2.0)) if is_html_card else 1.0
        if ltype in ("card", "image"):
            asset_path = materialize_card_png(
                layer, scratch_dir, width=width, height=height, base_dir=base_dir, index=idx
            )
            # Ensure unique imported layer name by copying if filename collides
            target_file = scratch_dir / f"l{idx:02d}_{asset_path.name}"
            if asset_path.resolve() != target_file.resolve():
                target_file.write_bytes(asset_path.read_bytes())
            name = target_file.name
            cmds.append(
                {"id": "file.import", "params": {"paths": [str(target_file)], "addToComp": True}}
            )
        elif ltype == "svg":
            svg_markup = str(layer.get("svg") or "")
            if not svg_markup and layer.get("path"):
                raw_p = Path(str(layer["path"]))
                svg_p = raw_p if raw_p.is_absolute() or base_dir is None else (base_dir / raw_p)
                svg_markup = svg_p.read_text(encoding="utf-8")
            elif not svg_markup and layer.get("query"):
                res = svg_acquire.acquire_svg_asset(
                    str(layer["query"]), scratch_dir / f"svg_{idx}", allow_gen_fallback=False
                )
                if res.path.is_file() and res.format == "svg":
                    svg_markup = res.path.read_text(encoding="utf-8")
            if not svg_markup:
                continue
            sanitized = effectcraft_svg.sanitize_svg_for_effectcraft(svg_markup)
            cmds.append({"id": "edit.pasteSvg", "params": {"svg": sanitized, "name": name}})
            if layer.get("trim"):
                cmds.append({"id": "layer.addShapeItem", "params": {"layer": name, "kind": "trim"}})
                t_start = float(layer.get("trim_delay", 0.05))
                t_end = min(duration, t_start + float(layer.get("trim_duration", 0.8)))
                cmds.append(
                    {
                        "id": "prop.addKey",
                        "params": {
                            "layer": name,
                            "path": "contents/trim/end",
                            "time": round(t_start, 4),
                            "value": 0.0,
                        },
                    }
                )
                cmds.append(
                    {
                        "id": "prop.addKey",
                        "params": {
                            "layer": name,
                            "path": "contents/trim/end",
                            "time": round(t_end, 4),
                            "value": 100.0,
                        },
                    }
                )
            if layer.get("extrusion"):
                cmds.append(
                    {
                        "id": "prop.set",
                        "params": {
                            "layer": name,
                            "path": "geometryOptions/extrusionDepth",
                            "value": float(layer.get("extrusion_depth", 14.0)),
                        },
                    }
                )
                for kind, key, prop_p in (
                    ("frontColor", "front_color", "contents/front/color"),
                    ("bevelColor", "bevel_color", "contents/bevel/color"),
                    ("sideColor", "side_color", "contents/side/color"),
                ):
                    if layer.get(key):
                        cmds.append(
                            {"id": "layer.addShapeItem", "params": {"layer": name, "kind": kind}}
                        )
                        cmds.append(
                            {
                                "id": "prop.set",
                                "params": {
                                    "layer": name,
                                    "path": prop_p,
                                    "value": hex_to_rgba(str(layer[key])),
                                },
                            }
                        )
        elif ltype == "shape":
            shape_size = resolve_size2(
                layer, width=width, height=height, default_px=[round(min(width, height) * 0.45)] * 2
            )
            shape_params: dict[str, Any] = {
                "kind": str(layer.get("kind", "ellipse")),
                "name": name,
                "size": shape_size,
                "position": [width * 0.5, height * 0.5],
            }
            if layer.get("fill") is None or str(layer.get("fill")).lower() == "none":
                shape_params["fillType"] = "none"
            else:
                shape_params["fill"] = str(layer["fill"])
            if layer.get("stroke"):
                shape_params["stroke"] = str(layer["stroke"])
                shape_params["strokeWidth"] = float(layer.get("stroke_width", 5.0))
            cmds.append({"id": "layer.newShape", "params": shape_params})
            if layer.get("trim"):
                cmds.append({"id": "layer.addShapeItem", "params": {"layer": name, "kind": "trim"}})
                t_end = min(duration, float(layer.get("trim_duration", 0.85)))
                cmds.append(
                    {
                        "id": "prop.addKey",
                        "params": {
                            "layer": name,
                            "path": "contents/trim/end",
                            "time": 0.0,
                            "value": 0.0,
                        },
                    }
                )
                cmds.append(
                    {
                        "id": "prop.addKey",
                        "params": {
                            "layer": name,
                            "path": "contents/trim/end",
                            "time": round(t_end, 4),
                            "value": 100.0,
                        },
                    }
                )
        elif ltype == "text":
            raw_size = float(layer.get("size", 0.075))
            font_px = round(raw_size * min(width, height), 1) if raw_size <= 1.0 else raw_size
            text_params: dict[str, Any] = {
                "name": name,
                "text": str(layer.get("text", "")),
                "font": str(layer.get("font", "Poppins")),
                "size": font_px,
                "fill": str(layer.get("color", "#F8FAFC")),
                "justify": str(layer.get("justify", "center")),
                "position": [width * 0.5, height * 0.5],
            }
            if layer.get("font_style"):
                text_params["style"] = str(layer["font_style"])
            cmds.append({"id": "layer.newText", "params": text_params})
        else:
            continue

        if three_d:
            cmds.append(
                {
                    "id": "layer.setSwitch",
                    "params": {"layers": [name], "switch": "threeD", "value": True},
                }
            )
            default_self_lit = not (
                (ltype == "svg" and bool(layer.get("extrusion")))
                or (ltype == "text" and float(layer.get("extrusion_depth", 0.0)) > 0.0)
            )
            cmds.extend(
                material_commands(
                    name,
                    self_lit=bool(layer.get("self_lit", default_self_lit)),
                    casts_shadows=bool(layer.get("casts_shadows", False)),
                    accepts_shadows=bool(layer.get("accepts_shadows", False)),
                )
            )
        if motion_blur:
            cmds.append(
                {
                    "id": "layer.setSwitch",
                    "params": {"layers": [name], "switch": "motionBlur", "value": True},
                }
            )

        if ltype == "text":
            cmds.extend(
                text_3d_and_animator_commands(
                    name, layer, duration=duration, fps=fps, width=width, height=height
                )
            )

        # Base static placement if not animated by transform/position
        animate = dict(layer.get("animate") or {})
        if "position" not in animate and "pos" not in animate:
            base_pos = resolve_vec3(
                layer, width=width, height=height, default_px=[width * 0.5, height * 0.5, 0.0]
            )
            cmds.append(
                {
                    "id": "prop.set",
                    "params": {"layer": name, "path": "transform/position", "value": base_pos},
                }
            )

        for prop_key, path in (
            ("pos", "transform/position"),
            ("position", "transform/position"),
            ("scale", "transform/scale"),
            ("rotationX", "transform/rotationX"),
            ("rotationY", "transform/rotationY"),
            ("rotation", "transform/rotation"),
            ("opacity", "transform/opacity"),
        ):
            if prop_key in animate:
                anim_val = (
                    scale_anim_for_dpr(animate[prop_key], dpr)
                    if prop_key == "scale" and dpr > 1.0 + 1e-6
                    else animate[prop_key]
                )
                cmds.extend(
                    animate_prop_commands(
                        name,
                        path,
                        anim_val,
                        duration=duration,
                        fps=fps,
                        width=width,
                        height=height,
                        is_pos_norm=(prop_key == "pos"),
                    )
                )

        if dpr > 1.0 + 1e-6 and "scale" not in animate and "scale" not in layer:
            inv_pct = round(100.0 / dpr, 3)
            cmds.append(
                {
                    "id": "prop.set",
                    "params": {
                        "layer": name,
                        "path": "transform/scale",
                        "value": [inv_pct, inv_pct, 100.0],
                    },
                }
            )

        for static_key, path in (
            ("scale", "transform/scale"),
            ("rotationX", "transform/rotationX"),
            ("rotationY", "transform/rotationY"),
            ("rotation", "transform/rotation"),
            ("opacity", "transform/opacity"),
        ):
            if static_key in layer and static_key not in animate:
                static_val = (
                    scale_anim_for_dpr(layer[static_key], dpr)
                    if static_key == "scale" and dpr > 1.0 + 1e-6
                    else layer[static_key]
                )
                cmds.append(
                    {
                        "id": "prop.set",
                        "params": {"layer": name, "path": path, "value": static_val},
                    }
                )

        if layer.get("glow"):
            effect_count = sum(
                1 for c in cmds if c["id"] == "effect.apply" and c["params"].get("layers") == [name]
            )
            glow_index = effect_count + 1
            cmds.append(
                {
                    "id": "effect.apply",
                    "params": {"effect": "ec.stylize.glow", "layers": [name]},
                }
            )
            if layer.get("glow_pulse"):
                pulse = float(layer.get("glow_pulse_interval", 0.96))
                t = 0.0
                level = 1.0
                while t <= duration + 1e-6:
                    cmds.append(
                        {
                            "id": "prop.addKey",
                            "params": {
                                "layer": name,
                                "path": f"effects/#{glow_index}/intensity",
                                "time": round(t, 3),
                                "value": level,
                            },
                        }
                    )
                    level = 1.9 if level < 1.5 else 1.0
                    t += pulse
        if layer.get("light_sweep"):
            cmds.append(
                {
                    "id": "effect.apply",
                    "params": {"effect": "ec.generate.cclightsweep", "layers": [name]},
                }
            )

    # Lights & Camera
    if not lights:
        lights = [
            {
                "kind": "Spot",
                "name": "KeyLight",
                "color": "#FFFFFF",
                "intensity": 135.0,
                "pos": [0.25, 0.2, -900.0],
                "poi": [0.5, 0.5, 0.0],
            },
            {"kind": "Ambient", "name": "FillLight", "color": "#E2E8F0", "intensity": 75.0},
        ]
    for idx, lspec in enumerate(lights):
        lkind = str(lspec.get("kind", "Spot"))
        lparams: dict[str, Any] = {
            "kind": lkind,
            "name": str(lspec.get("name") or f"Light_{idx}"),
            "color": str(lspec.get("color", "#FFFFFF")),
            "intensity": float(lspec.get("intensity", 100.0)),
        }
        if lkind in ("Spot", "Point", "Parallel"):
            lparams["position"] = resolve_vec3(
                lspec, width=width, height=height, default_px=[width * 0.3, height * 0.2, -850.0]
            )
        if lkind in ("Spot", "Parallel"):
            lparams["poi"] = resolve_vec3(
                lspec,
                width=width,
                height=height,
                default_px=[width * 0.5, height * 0.5, 0.0],
                pos_key="poi_norm",
                px_key="poi",
            )
        cmds.append({"id": "layer.newLight", "params": lparams})

    cam_name = str(camera.get("name") or "SceneCam")
    cam_pos = camera.get("position")
    cam_poi = camera.get("poi")

    def _first_vec(val: Any) -> Any:
        if isinstance(val, list) and val and isinstance(val[0], dict):
            return val[0].get("v")
        if isinstance(val, dict):
            return val.get("start", val.get("end"))
        return val

    def _is_norm(vec: Any) -> bool:
        return (
            isinstance(vec, (list, tuple))
            and len(vec) >= 2
            and all(abs(float(x)) <= 1.5 for x in vec[:2])
        )

    raw_cam0 = _first_vec(cam_pos)
    raw_poi0 = _first_vec(cam_poi)
    pos_is_norm = _is_norm(raw_cam0)
    poi_is_norm = _is_norm(raw_poi0)

    init_cam_pos = resolve_vec3(
        {"pos": raw_cam0} if pos_is_norm else {"position": raw_cam0},
        width=width,
        height=height,
        default_px=[width * 0.5, height * 0.5, -1350.0],
    )
    init_cam_poi = resolve_vec3(
        {"pos": raw_poi0} if poi_is_norm else {"position": raw_poi0},
        width=width,
        height=height,
        default_px=[width * 0.5, height * 0.5, 0.0],
    )
    cam_params: dict[str, Any] = {
        "name": cam_name,
        "type": "twoNode",
        "preset": str(camera.get("preset", "35mm")),
        "position": init_cam_pos,
        "poi": init_cam_poi,
    }
    if camera.get("dof"):
        cam_params["dof"] = True
        cam_params["aperture"] = float(camera.get("aperture", 28.0))
        cam_params["focusDistance"] = float(camera.get("focus_distance", 1350.0))
    cmds.append({"id": "layer.newCamera", "params": cam_params})

    for cam_val, prop_path, is_n in (
        (cam_pos, "transform/position", pos_is_norm),
        (cam_poi, "transform/poi", poi_is_norm),
    ):
        if isinstance(cam_val, list) and len(cam_val) >= 2:
            cmds.extend(
                animate_prop_commands(
                    cam_name,
                    prop_path,
                    cam_val,
                    duration=duration,
                    fps=fps,
                    width=width,
                    height=height,
                    is_pos_norm=is_n,
                )
            )
        elif isinstance(cam_val, dict) and "start" in cam_val and "end" in cam_val:
            cmds.extend(
                animate_prop_commands(
                    cam_name,
                    prop_path,
                    {
                        **cam_val,
                        "duration": float(cam_val.get("duration", duration)),
                        "spring": bool(cam_val.get("spring", False)),
                    },
                    duration=duration,
                    fps=fps,
                    width=width,
                    height=height,
                    is_pos_norm=is_n,
                )
            )
    return cmds


def render_custom_scene(
    scene_spec: dict[str, Any],
    output: Path,
    *,
    width: int = 1920,
    height: int = 1080,
    duration: float = 3.0,
    fps: float = 60.0,
    transparent: bool = False,
    base_dir: Path | None = None,
    runner: EffectCraftRunner | None = None,
) -> Path:
    """Compile and render an open multi-layer EffectCraft ``advanced3D`` scene."""

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    ec_runner = runner or EffectCraftRunner()

    with tempfile.TemporaryDirectory(prefix="ec-scene-", dir="/tmp/opencode") as tmp:
        scratch = Path(tmp)
        cmds = build_custom_scene_commands(
            scene_spec,
            width=width,
            height=height,
            duration=duration,
            fps=fps,
            scratch=scratch,
            base_dir=base_dir,
        )
        ecproj = output.with_suffix(".ecproj")
        ec_runner.run_commands(cmds, empty=True, save_as=ecproj)
        fmt = "prores" if transparent else "h264"
        ch = "rgba" if transparent else "rgb"
        res = ec_runner.render_comp(ecproj, output, format=fmt, channels=ch, fps=fps)
        if not res.ok or not output.is_file():
            raise EffectCraftError(f"Custom scene render failed for {output}")
    return output


def render_custom_scene_frame(
    scene_spec: dict[str, Any],
    output_png: Path,
    *,
    width: int = 960,
    height: int = 540,
    duration: float = 3.0,
    fps: float = 30.0,
    time_sec: float | None = None,
    base_dir: Path | None = None,
    runner: EffectCraftRunner | None = None,
) -> Path:
    """Render a real mid-beat PNG frame from a multi-layer EffectCraft scene."""

    output_png = Path(output_png)
    output_png.parent.mkdir(parents=True, exist_ok=True)
    ec_runner = runner or EffectCraftRunner()
    at_s = round(duration * 0.55, 3) if time_sec is None else float(time_sec)

    with tempfile.TemporaryDirectory(prefix="ec-sb-", dir="/tmp/opencode") as tmp:
        scratch = Path(tmp)
        cmds = build_custom_scene_commands(
            scene_spec,
            width=width,
            height=height,
            duration=duration,
            fps=fps,
            scratch=scratch,
            base_dir=base_dir,
        )
        ecproj = scratch / "storyboard_scene.ecproj"
        ec_runner.run_commands(cmds, empty=True, save_as=ecproj)
        return ec_runner.render_frame(
            ecproj, output_png, seconds=at_s, transparent=False, scale=1.0
        )
