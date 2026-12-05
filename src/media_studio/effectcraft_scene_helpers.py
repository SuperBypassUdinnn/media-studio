"""Helper functions for open EffectCraft multi-layer 3D scene authoring.

Purpose:
    Provides color parsing, normalized 3D vector resolution, spring/linear
    property keyframe expansion, HTML card PNG capture, and 4-color gradient
    stage setup for ``effectcraft_scene``.

Data & Logic Flow:
    Scene property specs -> resolved pixel coordinates & sampled keyframes /
    PNG card captures -> EffectCraft command list fragments.

Key Components:
    - ``hex_to_rgba``
    - ``resolve_vec3`` / ``resolve_size2``
    - ``animate_prop_commands``
    - ``materialize_card_media`` / ``materialize_card_png``
    - ``stage_commands``
    - ``resolve_preview_geometry`` / ``ensure_exact_png_size``
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from media_studio import effectcraft_3d, effectcraft_svg, html_motion
from media_studio.effectcraft import EffectCraftError


def hex_to_rgba(color: str, default: tuple[float, float, float] = (1.0, 1.0, 1.0)) -> list[float]:
    cleaned = str(color or "").strip().lstrip("#")
    if len(cleaned) != 6:
        return [default[0], default[1], default[2], 1.0]
    try:
        r = int(cleaned[0:2], 16) / 255.0
        g = int(cleaned[2:4], 16) / 255.0
        b = int(cleaned[4:6], 16) / 255.0
        return [round(r, 4), round(g, 4), round(b, 4), 1.0]
    except ValueError:
        return [default[0], default[1], default[2], 1.0]


def resolve_vec3(
    spec: dict[str, Any],
    *,
    width: int,
    height: int,
    default_px: list[float],
    pos_key: str = "pos",
    px_key: str = "position",
) -> list[float]:
    if pos_key in spec and isinstance(spec[pos_key], (list, tuple)) and len(spec[pos_key]) >= 2:
        raw = spec[pos_key]
        z = float(raw[2]) if len(raw) > 2 else 0.0
        return [round(float(raw[0]) * width, 2), round(float(raw[1]) * height, 2), round(z, 2)]
    if px_key in spec and isinstance(spec[px_key], (list, tuple)) and len(spec[px_key]) >= 2:
        raw = spec[px_key]
        z = float(raw[2]) if len(raw) > 2 else 0.0
        return [round(float(raw[0]), 2), round(float(raw[1]), 2), round(z, 2)]
    return list(default_px)


def resolve_size2(
    spec: dict[str, Any],
    *,
    width: int,
    height: int,
    default_px: list[float],
) -> list[float]:
    raw = spec.get("size")
    if not isinstance(raw, (list, tuple)) or len(raw) < 2:
        return list(default_px)
    w_val, h_val = float(raw[0]), float(raw[1])
    if 0.0 < w_val <= 1.5 and 0.0 < h_val <= 1.5:
        if spec.get("square"):
            base = float(min(width, height))
            return [round(w_val * base, 2), round(h_val * base, 2)]
        return [round(w_val * width, 2), round(h_val * height, 2)]
    return [round(w_val, 2), round(h_val, 2)]


def _ease_progress(u: float, ease: str) -> float:
    u = max(0.0, min(1.0, float(u)))
    if ease == "linear":
        return u
    if ease == "expo_out":
        return 1.0 if u >= 1.0 else 1.0 - pow(2.0, -10.0 * u)
    if ease == "expo_in":
        return 0.0 if u <= 0.0 else pow(2.0, 10.0 * (u - 1.0))
    if ease in ("expo_in_out", "speed_ramp"):
        if u <= 0.0:
            return 0.0
        if u >= 1.0:
            return 1.0
        if ease == "speed_ramp":
            # Fast launch, expressive mid-hold plateau, rapid whip out
            if u < 0.5:
                return 0.5 * pow(2.0 * u, 0.38)
            return 1.0 - 0.5 * pow(2.0 * (1.0 - u), 0.38)
        if u < 0.5:
            return pow(2.0, 20.0 * u - 10.0) / 2.0
        return (2.0 - pow(2.0, -20.0 * u + 10.0)) / 2.0
    # Smooth cubic ease in-out fallback
    return 3.0 * u * u - 2.0 * u * u * u


def _norm_pos(val: Any, width: int, height: int) -> Any:
    if isinstance(val, (list, tuple)) and len(val) >= 2:
        z = float(val[2]) if len(val) > 2 else 0.0
        return [round(float(val[0]) * width, 2), round(float(val[1]) * height, 2), round(z, 2)]
    return val


def _emit_segment_samples(
    layer_name: str,
    prop_path: str,
    start_v: Any,
    end_v: Any,
    *,
    t0: float,
    t1: float,
    ease: str,
    fps: float,
    damping: float = 13.0,
    stiffness: float = 190.0,
) -> list[dict[str, Any]]:
    cmds: list[dict[str, Any]] = []
    seg_dur = max(0.05, t1 - t0)
    is_list = isinstance(start_v, (list, tuple))
    s_list = [float(x) for x in start_v] if is_list else [float(start_v)]
    e_list = [float(x) for x in end_v] if is_list else [float(end_v)]

    if ease == "spring":
        samples = effectcraft_3d.sample_spring_3d(
            s_list,
            e_list,
            duration=seg_dur,
            fps=min(fps, 30.0),
            damping=damping,
            stiffness=stiffness,
        )
        for sample in samples:
            val = sample["v"] if is_list else sample["v"][0]
            cmds.append(
                {
                    "id": "prop.addKey",
                    "params": {
                        "layer": layer_name,
                        "path": prop_path,
                        "time": round(t0 + float(sample["t"]), 4),
                        "value": val,
                    },
                }
            )
        return cmds

    if ease == "linear":
        cmds.append(
            {
                "id": "prop.addKey",
                "params": {
                    "layer": layer_name,
                    "path": prop_path,
                    "time": round(t0, 4),
                    "value": start_v,
                },
            }
        )
        cmds.append(
            {
                "id": "prop.addKey",
                "params": {
                    "layer": layer_name,
                    "path": prop_path,
                    "time": round(t1, 4),
                    "value": end_v,
                },
            }
        )
        return cmds

    steps = max(4, min(24, round(seg_dur * min(fps, 24.0))))
    for step in range(steps + 1):
        u = step / steps
        e = _ease_progress(u, ease)
        interp = [round(sv + (ev - sv) * e, 4) for sv, ev in zip(s_list, e_list, strict=True)]
        cmds.append(
            {
                "id": "prop.addKey",
                "params": {
                    "layer": layer_name,
                    "path": prop_path,
                    "time": round(t0 + seg_dur * u, 4),
                    "value": interp if is_list else interp[0],
                },
            }
        )
    return cmds


def animate_prop_commands(
    layer_name: str,
    prop_path: str,
    anim: Any,
    *,
    duration: float,
    fps: float,
    width: int,
    height: int,
    is_pos_norm: bool = False,
) -> list[dict[str, Any]]:
    cmds: list[dict[str, Any]] = []
    if isinstance(anim, list) and len(anim) >= 2:
        for i in range(len(anim) - 1):
            k0, k1 = anim[i], anim[i + 1]
            v0 = _norm_pos(k0["v"], width, height) if is_pos_norm else k0["v"]
            v1 = _norm_pos(k1["v"], width, height) if is_pos_norm else k1["v"]
            t0 = max(0.0, float(k0.get("t", 0.0)))
            t1 = min(duration, float(k1.get("t", duration)))
            if t1 <= t0:
                continue
            ease = str(k1.get("ease") or k0.get("ease") or "expo_in_out")
            seg_cmds = _emit_segment_samples(
                layer_name,
                prop_path,
                v0,
                v1,
                t0=t0,
                t1=t1,
                ease=ease,
                fps=fps,
                damping=float(k1.get("damping", 13.0)),
                stiffness=float(k1.get("stiffness", 190.0)),
            )
            if i > 0 and seg_cmds and abs(seg_cmds[0]["params"]["time"] - t0) < 1e-3:
                seg_cmds = seg_cmds[1:]
            cmds.extend(seg_cmds)
        return cmds

    if not isinstance(anim, dict) or ("start" not in anim and "end" not in anim):
        val = _norm_pos(anim, width, height) if is_pos_norm else anim
        cmds.append(
            {"id": "prop.set", "params": {"layer": layer_name, "path": prop_path, "value": val}}
        )
        return cmds

    raw_start = anim.get("start", anim.get("end"))
    raw_end = anim.get("end", raw_start)
    start_v = _norm_pos(raw_start, width, height) if is_pos_norm else raw_start
    end_v = _norm_pos(raw_end, width, height) if is_pos_norm else raw_end
    delay = max(0.0, float(anim.get("delay", 0.0)))
    anim_dur = max(0.08, min(duration - delay, float(anim.get("duration", min(0.75, duration)))))
    ease = str(anim.get("ease") or ("spring" if anim.get("spring", True) else "linear"))
    cmds.extend(
        _emit_segment_samples(
            layer_name,
            prop_path,
            start_v,
            end_v,
            t0=delay,
            t1=delay + anim_dur,
            ease=ease,
            fps=fps,
            damping=float(anim.get("damping", 13.0)),
            stiffness=float(anim.get("stiffness", 190.0)),
        )
    )

    if "exit" in anim:
        exit_dur = float(anim.get("exit_duration", 0.3))
        t_exit = max(delay + anim_dur + 0.05, duration - exit_dur)
        exit_v = _norm_pos(anim["exit"], width, height) if is_pos_norm else anim["exit"]
        exit_ease = str(anim.get("exit_ease", "expo_in"))
        cmds.extend(
            _emit_segment_samples(
                layer_name,
                prop_path,
                end_v,
                exit_v,
                t0=t_exit,
                t1=duration,
                ease=exit_ease,
                fps=fps,
            )
        )
    return cmds


def materialize_card_media(
    layer: dict[str, Any],
    scratch: Path,
    *,
    width: int,
    height: int,
    base_dir: Path | None,
    index: int,
    duration: float = 3.0,
    fps: float = 60.0,
    animate_html: bool = False,
) -> Path:
    """Resolve a card layer to either a static PNG or an alpha HTML motion ``.mov``."""

    if layer.get("html"):
        raw_html = Path(str(layer["html"]))
        html_path = (
            raw_html if raw_html.is_absolute() or base_dir is None else (base_dir / raw_html)
        )
        card_w = int(layer.get("card_width", max(600, round(width * 0.68))))
        card_h = int(layer.get("card_height", max(450, round(height * 0.68))))
        transparent = bool(layer.get("transparent", True))
        if animate_html:
            clip_dur = max(0.1, float(layer.get("html_duration", duration)))
            clip_fps = max(1, round(float(layer.get("html_fps", fps))))
            key_str = f"mov:{index}:{html_path}:{card_w}x{card_h}:{clip_dur:.3f}:{clip_fps}"
            digest = hashlib.sha256(key_str.encode()).hexdigest()[:10]
            out_mov = scratch / f"card_{index:02d}_{digest}.mov"
            res = html_motion.render_html_motion(
                html_path,
                output=out_mov,
                params=dict(layer.get("params") or {}),
                width=card_w,
                height=card_h,
                fps=clip_fps,
                duration=clip_dur,
                transparent=transparent,
            )
            return Path(getattr(res, "output", out_mov))

        dpr = float(layer.get("dpr", 2.0))
        key_str = f"{index}:{html_path}:{card_w}x{card_h}:{dpr}"
        digest = hashlib.sha256(key_str.encode()).hexdigest()[:10]
        out_png = scratch / f"card_{index:02d}_{digest}.png"
        return html_motion.render_html_still_png(
            html_path,
            output=out_png,
            params=dict(layer.get("params") or {}),
            width=card_w,
            height=card_h,
            transparent=transparent,
            time_sec=float(layer.get("time_sec", 0.5)),
            device_scale_factor=dpr,
        )

    raw_path = Path(str(layer.get("path") or ""))
    img_path = raw_path if raw_path.is_absolute() or base_dir is None else (base_dir / raw_path)
    if not img_path.is_file():
        raise EffectCraftError(f"scene layer image/card not found: {img_path}")
    return img_path


def materialize_card_png(
    layer: dict[str, Any],
    scratch: Path,
    *,
    width: int,
    height: int,
    base_dir: Path | None,
    index: int,
) -> Path:
    return materialize_card_media(
        layer,
        scratch,
        width=width,
        height=height,
        base_dir=base_dir,
        index=index,
        animate_html=False,
    )


def stage_commands(
    stage: dict[str, Any],
    *,
    width: int,
    height: int,
    duration: float = 0.0,
) -> list[dict[str, Any]]:
    cmds: list[dict[str, Any]] = []
    bg_hex = str(stage.get("background", "#070913"))
    cmds.append(
        {
            "id": "layer.newSolid",
            "params": {"name": "__stage_bg", "color": bg_hex, "width": width, "height": height},
        }
    )
    gradient = stage.get("gradient")
    if isinstance(gradient, (list, tuple)) and len(gradient) >= 4:
        cmds.append(
            {
                "id": "effect.apply",
                "params": {"effect": "ec.generate.fourcolor", "layers": ["__stage_bg"]},
            }
        )
        pts = [[0.0, 0.0], [float(width), 0.0], [0.0, float(height)], [float(width), float(height)]]
        drift_pts = [
            [round(width * 0.22, 1), round(height * 0.18, 1)],
            [round(width * 0.82, 1), round(height * 0.22, 1)],
            [round(width * 0.18, 1), round(height * 0.80, 1)],
            [round(width * 0.80, 1), round(height * 0.84, 1)],
        ]
        for i in range(4):
            prop_pt = f"effects/#1/positionsColors/point{i + 1}"
            cmds.append(
                {
                    "id": "prop.set",
                    "params": {"layer": "__stage_bg", "path": prop_pt, "value": pts[i]},
                }
            )
            if duration > 0.2 and bool(stage.get("ambient_drift", True)):
                cmds.append(
                    {
                        "id": "prop.addKey",
                        "params": {
                            "layer": "__stage_bg",
                            "path": prop_pt,
                            "time": 0.0,
                            "value": pts[i],
                        },
                    }
                )
                cmds.append(
                    {
                        "id": "prop.addKey",
                        "params": {
                            "layer": "__stage_bg",
                            "path": prop_pt,
                            "time": round(duration, 4),
                            "value": drift_pts[i],
                        },
                    }
                )
            cmds.append(
                {
                    "id": "prop.set",
                    "params": {
                        "layer": "__stage_bg",
                        "path": f"effects/#1/positionsColors/color{i + 1}",
                        "value": hex_to_rgba(str(gradient[i])),
                    },
                }
            )
    return cmds


def resolve_preview_geometry(
    width: int,
    height: int,
    *,
    canonical_width: int | None = None,
    canonical_height: int | None = None,
) -> tuple[int, int, float]:
    """Return canonical comp dimensions and EffectCraft render scale for 1:1 framing."""

    w = max(1, int(width))
    h = max(1, int(height))
    if canonical_width is not None and canonical_height is not None:
        base_w = max(1, int(canonical_width))
        base_h = max(1, int(canonical_height))
    elif w >= h:
        base_w = max(1920, w)
        base_h = max(1, round(base_w * (h / w)))
    else:
        base_h = max(1920, h)
        base_w = max(1, round(base_h * (w / h)))
    scale = round(float(w) / float(base_w), 4)
    return base_w, base_h, max(0.05, scale)


def layer_timing_commands(layer_name: str, layer: dict[str, Any]) -> list[dict[str, Any]]:
    """Emit ``layer.timing`` when a layer declares explicit start/in/out bounds."""

    if not any(k in layer for k in ("start_time", "in_point", "out_point")):
        return []
    params: dict[str, Any] = {"layers": [layer_name]}
    if "start_time" in layer:
        params["start"] = float(layer["start_time"])
    if "in_point" in layer:
        params["in"] = float(layer["in_point"])
    if "out_point" in layer:
        params["out"] = float(layer["out_point"])
    return [{"id": "layer.timing", "params": params}]


def import_media_file_commands(
    asset_path: Path,
    layer: dict[str, Any],
    scratch_dir: Path,
    *,
    index: int,
) -> tuple[str, list[dict[str, Any]]]:
    """Copy a materialized media file into ``scratch_dir`` and emit ``file.import``."""

    target_file = scratch_dir / f"l{index:02d}_{asset_path.name}"
    if asset_path.resolve() != target_file.resolve():
        target_file.write_bytes(asset_path.read_bytes())
    name = target_file.name
    cmds: list[dict[str, Any]] = [
        {"id": "file.import", "params": {"paths": [str(target_file)], "addToComp": True}},
        *layer_timing_commands(name, layer),
    ]
    return name, cmds


def import_card_layer_commands(
    layer: dict[str, Any],
    scratch_dir: Path,
    *,
    width: int,
    height: int,
    base_dir: Path | None,
    index: int,
    duration: float,
    fps: float,
    animate_html: bool,
) -> tuple[str, list[dict[str, Any]]]:
    """Materialize a card/image/HTML-video layer and return ``(layer_name, commands)``."""

    asset_path = materialize_card_media(
        layer,
        scratch_dir,
        width=width,
        height=height,
        base_dir=base_dir,
        index=index,
        duration=duration,
        fps=fps,
        animate_html=animate_html,
    )
    return import_media_file_commands(asset_path, layer, scratch_dir, index=index)


def paste_svg_layer_commands(
    name: str,
    svg_markup: str,
    layer: dict[str, Any],
    *,
    duration: float,
) -> list[dict[str, Any]]:
    """Build ``edit.pasteSvg``, optional trim draw-on, and 3D extrusion commands."""

    preserve = bool(layer.get("preserve_shape_colors", False))
    default_col = str(layer["front_color"]) if layer.get("front_color") and not preserve else None
    clean = effectcraft_svg.sanitize_svg_for_effectcraft(svg_markup, default_color=default_col)
    cmds: list[dict[str, Any]] = [{"id": "edit.pasteSvg", "params": {"svg": clean, "name": name}}]
    if layer.get("trim"):
        cmds.append({"id": "layer.addShapeItem", "params": {"layer": name, "kind": "trim"}})
        t0 = float(layer.get("trim_delay", 0.05))
        t1 = min(duration, t0 + float(layer.get("trim_duration", 0.8)))
        for t_val, pct in ((t0, 0.0), (t1, 100.0)):
            p = {"layer": name, "path": "contents/trim/end", "time": round(t_val, 4), "value": pct}
            cmds.append({"id": "prop.addKey", "params": p})
    if layer.get("extrusion"):
        depth = float(layer.get("extrusion_depth", 14.0))
        ex_p = {"layer": name, "path": "geometryOptions/extrusionDepth", "value": depth}
        cmds.append({"id": "prop.set", "params": ex_p})
        for kind, key, prop_p in (
            ("frontColor", "front_color", "contents/front/color"),
            ("bevelColor", "bevel_color", "contents/bevel/color"),
            ("sideColor", "side_color", "contents/side/color"),
        ):
            if kind == "frontColor" and preserve:
                continue
            if layer.get(key):
                p_set = {"layer": name, "path": prop_p, "value": hex_to_rgba(str(layer[key]))}
                cmds.append({"id": "layer.addShapeItem", "params": {"layer": name, "kind": kind}})
                cmds.append({"id": "prop.set", "params": p_set})
    return cmds


def ensure_exact_png_size(output_png: Path, width: int, height: int) -> Path:
    """Normalise fractional scale rounding so preview PNGs match requested dimensions."""

    if output_png.is_file():
        from PIL import Image

        with Image.open(output_png) as im:
            if im.size != (width, height):
                im.resize((width, height), Image.Resampling.LANCZOS).save(output_png)
    return output_png
