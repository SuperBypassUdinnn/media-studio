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

from media_studio import figcraft, svg_acquire, vectorcraft
from media_studio.effectcraft import EffectCraftError, EffectCraftRunner
from media_studio.effectcraft_scene_helpers import (
    animate_prop_commands,
    ensure_exact_png_size,
    import_card_layer_commands,
    import_media_file_commands,
    paste_svg_layer_commands,
    resolve_preview_geometry,
    resolve_size2,
    resolve_vec3,
    stage_commands,
)
from media_studio.effectcraft_scene_text import (
    material_commands,
    scale_anim_for_dpr,
    text_3d_and_animator_commands,
)
from media_studio.stage_3d import Stage3DSpec, render_3d_stage_still
from media_studio.stage_3d_devices import DEVICE_RIG_PRESETS

SUPPORTED_LAYER_TYPES = frozenset(
    {
        "card",
        "image",
        "html_video",
        "svg",
        "text",
        "shape",
        "figcraft",
        "vectorcraft",
        "anicraft",
        "blender_3d",
    }
)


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

        animate_html = ltype == "html_video" or (
            ltype in ("card", "image")
            and bool(layer.get("html"))
            and (bool(layer.get("animate_html", False)) or "html_duration" in layer)
        )
        is_html_still = ltype in ("card", "image") and bool(layer.get("html")) and not animate_html
        if ltype == "anicraft":
            from media_studio import anicraft

            dpr = 1.0
            asset_path = anicraft.materialize_scene_layer(
                layer,
                scratch_dir,
                width=width,
                height=height,
                fps=fps,
                base_dir=base_dir,
                index=idx,
            )
            name, card_cmds = import_media_file_commands(asset_path, layer, scratch_dir, index=idx)
            cmds.extend(card_cmds)
        elif ltype == "figcraft":
            dpr = float(layer.get("dpr", layer.get("render_scale", 2.0)))
            asset_path = figcraft.materialize_scene_layer(
                layer, scratch_dir, width=width, height=height, base_dir=base_dir, index=idx
            )
            name, card_cmds = import_media_file_commands(asset_path, layer, scratch_dir, index=idx)
            cmds.extend(card_cmds)
        elif ltype in ("card", "image", "html_video"):
            dpr = float(layer.get("dpr", 2.0)) if is_html_still else 1.0
            name, card_cmds = import_card_layer_commands(
                layer,
                scratch_dir,
                width=width,
                height=height,
                base_dir=base_dir,
                index=idx,
                duration=duration,
                fps=fps,
                animate_html=animate_html,
            )
            cmds.extend(card_cmds)
        elif ltype in ("svg", "vectorcraft"):
            dpr = 1.0
            if ltype == "vectorcraft":
                svg_markup = vectorcraft.materialize_scene_svg(
                    layer, scratch_dir, width=width, height=height, base_dir=base_dir, index=idx
                )
            else:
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
            cmds.extend(paste_svg_layer_commands(name, svg_markup, layer, duration=duration))
        elif ltype == "shape":
            dpr = 1.0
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
            dpr = 1.0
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
        elif ltype == "blender_3d":
            dpr = 1.0
            preset = str(layer.get("preset") or "curved-phone-ui")
            if preset not in DEVICE_RIG_PRESETS:
                continue
            model_path = layer.get("model_path")
            screen_texture_path = layer.get("screen_texture_path")
            spec = Stage3DSpec(
                model_path=Path(model_path) if model_path else None,
                preset_geometry=preset,
                screen_texture_path=Path(screen_texture_path) if screen_texture_path else None,
                primary_color=str(layer.get("primary_color", "#080B11")),
                accent_color=str(layer.get("accent_color", "#F59E0B")),
                product_rotation_deg=float(layer.get("product_rotation_deg", 0.0)),
            )
            scratch_png = scratch_dir / f"blender3d_{idx:02d}.png"
            render_3d_stage_still(spec, scratch_png, width=width, height=height)
            name, card_cmds = import_media_file_commands(scratch_png, layer, scratch_dir, index=idx)
            cmds.extend(card_cmds)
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
                (ltype in ("svg", "vectorcraft") and bool(layer.get("extrusion")))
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
    cam_pos = camera.get("position") or camera.get("pos")
    cam_poi = camera.get("poi") or camera.get("poi_norm")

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
    canonical_width: int | None = None,
    canonical_height: int | None = None,
) -> Path:
    """Render a mid-beat PNG frame at canonical deliverable scale so framing matches 1:1."""

    output_png = Path(output_png)
    output_png.parent.mkdir(parents=True, exist_ok=True)
    ec_runner = runner or EffectCraftRunner()
    at_s = round(duration * 0.55, 3) if time_sec is None else float(time_sec)
    base_w, base_h, scale = resolve_preview_geometry(
        width, height, canonical_width=canonical_width, canonical_height=canonical_height
    )
    with tempfile.TemporaryDirectory(prefix="ec-sb-", dir="/tmp/opencode") as tmp:
        scratch = Path(tmp)
        cmds = build_custom_scene_commands(
            scene_spec,
            width=base_w,
            height=base_h,
            duration=duration,
            fps=fps,
            scratch=scratch,
            base_dir=base_dir,
        )
        ecproj = scratch / "storyboard_scene.ecproj"
        ec_runner.run_commands(cmds, empty=True, save_as=ecproj)
        rendered = ec_runner.render_frame(
            ecproj, output_png, seconds=at_s, transparent=False, scale=scale
        )
    return ensure_exact_png_size(rendered, int(width), int(height))
