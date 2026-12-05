"""EffectCraft SVG paste, 3D extrusion, and staggered spring entrance assembly.

Purpose
-------
Build EffectCraft command lists (and optional headless renders) that paste SVG
markup as a Shape layer, attach trim shape items for a spring draw-on, apply
front/bevel/side colour extrusion in advanced3D, and stagger a 3D entrance.

Data & Logic Flow
-----------------
sanitize_svg_for_effectcraft strips XML prologs, comments, and style blocks and
normalises viewBox plus stroke/fill attributes so edit.pasteSvg parses reliably.
paste_svg_assembly_commands emits edit.pasteSvg first, then layer.addShapeItem
(kind trim), optional threeD/motionBlur switches, trim draw-on keyframes, and a
staggered 3D entrance (scale, rotationY, position). render_svg_assembly_comp
writes the commands to a .ecproj and renders transparent ProRes 4444 via
EffectCraftRunner.

Key Components
--------------
- sanitize_svg_for_effectcraft: SVG markup normaliser for edit.pasteSvg.
- paste_svg_assembly_commands / render_svg_assembly_comp: SVG paste assembly builder/renderer.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from media_studio.effectcraft import EffectCraftRunner
from media_studio.effectcraft_3d import sample_spring_3d

__all__ = [
    "paste_svg_assembly_commands",
    "render_svg_assembly_comp",
    "sanitize_svg_for_effectcraft",
]

_XML_PROLOG = re.compile(r"<\?xml[^>]*\?>", re.IGNORECASE)
_XML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_STYLE_BLOCK = re.compile(r"<style[^>]*>.*?</style>", re.IGNORECASE | re.DOTALL)
_VIEWBOX = re.compile(r'viewBox\s*=\s*"[^"]*"', re.IGNORECASE)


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
    return [0.0, 0.0, 0.0, float(alpha)]


def sanitize_svg_for_effectcraft(svg_text: str, default_color: str | None = None) -> str:
    """Normalise SVG markup using ElementTree so edit.pasteSvg parses it reliably.

    Strips XML prolog, comments, and style blocks, ensures an explicit viewBox on
    the root svg element, and assigns safe default stroke/fill attributes to shape
    elements only when missing without emitting duplicate XML attributes. When
    ``default_color`` is given, ``currentColor`` references and implicit shape
    colours resolve to it instead of EffectCraft's default black.
    """

    text = svg_text.strip()
    text = _XML_PROLOG.sub("", text).strip()
    text = _XML_COMMENT.sub("", text).strip()
    text = _STYLE_BLOCK.sub("", text).strip()

    match = re.search(r'xmlns="([^"]+)"', text)
    if match:
        ET.register_namespace("", match.group(1))
    else:
        ET.register_namespace("", "http://www.w3.org/2000/svg")

    root = ET.fromstring(text)

    # Remove residual style elements from the DOM if present
    for parent in list(root.iter()):
        for child in list(parent):
            tag_name = child.tag.split("}")[-1].lower()
            if tag_name == "style":
                parent.remove(child)

    # Ensure explicit viewBox on root svg
    if "viewBox" not in root.attrib and "viewbox" not in root.attrib:
        w = root.attrib.get("width", "24").replace("px", "").strip()
        h = root.attrib.get("height", "24").replace("px", "").strip()
        try:
            w_val = int(float(w))
            h_val = int(float(h))
            root.attrib["viewBox"] = f"0 0 {w_val} {h_val}"
        except ValueError:
            root.attrib["viewBox"] = "0 0 24 24"

    shape_color = default_color or "#000000"
    # Shape elements without explicit stroke/fill get safe defaults; currentColor
    # inherits the caller-provided palette colour.
    shape_tags = {"path", "rect", "circle", "polygon", "polyline", "line", "ellipse"}
    for elem in root.iter():
        tag_name = elem.tag.split("}")[-1].lower()
        if tag_name in shape_tags:
            for attr_name in ("stroke", "fill", "color"):
                if elem.attrib.get(attr_name, "").lower() == "currentcolor":
                    elem.set(attr_name, shape_color)
            has_stroke = "stroke" in elem.attrib
            has_fill = "fill" in elem.attrib
            if not has_stroke and not has_fill:
                elem.set("stroke", shape_color)
                elem.set("fill", "none")
            elif has_stroke and not has_fill:
                elem.set("fill", "none")
            elif has_fill and not has_stroke:
                elem.set("stroke", "none")

    return ET.tostring(root, encoding="unicode")


def _svg_intrinsic_size(svg_markup: str) -> tuple[float, float]:
    """Return the declared or viewBox-derived intrinsic size of an SVG document."""

    match = re.search(r"<svg\b[^>]*>", svg_markup, re.IGNORECASE | re.DOTALL)
    if not match:
        return (24.0, 24.0)
    tag = match.group(0)

    def _attr(name: str) -> float | None:
        found = re.search(rf'{name}\s*=\s*"([^"]+)"', tag, re.IGNORECASE)
        if not found:
            return None
        value = found.group(1).replace("px", "").strip()
        try:
            return float(value)
        except ValueError:
            return None

    width, height = _attr("width"), _attr("height")
    if width and height:
        return (width, height)

    viewbox = re.search(r'viewBox\s*=\s*"([^"]+)"', tag, re.IGNORECASE)
    if viewbox:
        parts = viewbox.group(1).replace(",", " ").split()
        if len(parts) == 4:
            try:
                return (float(parts[2]), float(parts[3]))
            except ValueError:
                pass
    return (24.0, 24.0)


def paste_svg_assembly_commands(
    svg_markup: str,
    name: str,
    position: list[float],
    duration: float,
    stagger_delay: float,
    *,
    three_d: bool = True,
    motion_blur: bool = True,
    extrusion: bool = False,
    front_color: str | None = None,
    bevel_color: str | None = None,
    side_color: str | None = None,
    preserve_shape_colors: bool = False,
    scale_percent: float = 100.0,
) -> list[dict[str, Any]]:
    """Build commands to paste SVG markup as a Shape layer with trim draw-on.

    The first command is edit.pasteSvg. A layer.addShapeItem (kind trim) follows,
    then optional threeD/motionBlur switches, trim end keyframes (0% to 100%), and
    a staggered 3D entrance (scale, rotationY, position) beginning at stagger_delay.
    ``scale_percent`` overrides the settled scale so small intrinsic SVG icons can
    be fitted to the composition. When ``preserve_shape_colors`` is True, 3D
    extrusion skips overriding ``frontColor`` so each SVG shape retains its own
    fill and stroke colors on the front face.
    """

    commands: list[dict[str, Any]] = []

    commands.append({"id": "edit.pasteSvg", "params": {"svg": svg_markup, "name": name}})

    commands.append({"id": "layer.addShapeItem", "params": {"layer": name, "kind": "trim"}})

    if three_d:
        commands.append(
            {
                "id": "layer.setSwitch",
                "params": {"layers": [name], "switch": "threeD", "value": True},
            }
        )
    if motion_blur:
        commands.append(
            {
                "id": "layer.setSwitch",
                "params": {"layers": [name], "switch": "motionBlur", "value": True},
            }
        )

    # Extrusion colour surfaces in advanced3D.
    if extrusion:
        commands.append(
            {
                "id": "prop.set",
                "params": {
                    "layer": name,
                    "path": "geometryOptions/extrusionDepth",
                    "value": 12.0,
                },
            }
        )
        if front_color is not None and not preserve_shape_colors:
            commands.append(
                {
                    "id": "layer.addShapeItem",
                    "params": {"layer": name, "kind": "frontColor"},
                }
            )
            commands.append(
                {
                    "id": "prop.set",
                    "params": {
                        "layer": name,
                        "path": "contents/front/color",
                        "value": _hex_to_rgba(front_color),
                    },
                }
            )
        if bevel_color is not None:
            commands.append(
                {
                    "id": "layer.addShapeItem",
                    "params": {"layer": name, "kind": "bevelColor"},
                }
            )
            commands.append(
                {
                    "id": "prop.set",
                    "params": {
                        "layer": name,
                        "path": "contents/bevel/color",
                        "value": _hex_to_rgba(bevel_color),
                    },
                }
            )
        if side_color is not None:
            commands.append(
                {
                    "id": "layer.addShapeItem",
                    "params": {"layer": name, "kind": "sideColor"},
                }
            )
            commands.append(
                {
                    "id": "prop.set",
                    "params": {
                        "layer": name,
                        "path": "contents/side/color",
                        "value": _hex_to_rgba(side_color),
                    },
                }
            )

    # Trim draw-on: start hidden, finish inside [0.0, duration].
    t_trim_end = max(0.0, float(duration))
    t_trim_start = max(0.0, min(t_trim_end * 0.5, float(stagger_delay)))
    commands.append(
        {
            "id": "prop.addKey",
            "params": {
                "layer": name,
                "path": "contents/trim/end",
                "time": round(t_trim_start, 4),
                "value": 0.0,
            },
        }
    )
    commands.append(
        {
            "id": "prop.addKey",
            "params": {
                "layer": name,
                "path": "contents/trim/end",
                "time": round(t_trim_end, 4),
                "value": 100.0,
            },
        }
    )

    # Staggered 3D spring entrance: scale up, rotate Y back to front, settle in place.
    x, y, z = [float(v) for v in position]
    entrance_duration = min(float(duration), 0.8)
    sample_rate = 15.0

    scale_samples = sample_spring_3d(
        [0.0, 0.0, 0.0],
        [float(scale_percent), float(scale_percent), float(scale_percent)],
        duration=entrance_duration,
        fps=sample_rate,
    )
    rot_samples = sample_spring_3d(
        [90.0],
        [0.0],
        duration=entrance_duration,
        fps=sample_rate,
    )
    pos_samples = sample_spring_3d(
        [x, y, z + 400.0],
        [x, y, z],
        duration=entrance_duration,
        fps=sample_rate,
    )

    for s in scale_samples:
        commands.append(
            {
                "id": "prop.addKey",
                "params": {
                    "layer": name,
                    "path": "transform/scale",
                    "time": round(float(stagger_delay) + s["t"], 4),
                    "value": s["v"],
                },
            }
        )

    for s in rot_samples:
        commands.append(
            {
                "id": "prop.addKey",
                "params": {
                    "layer": name,
                    "path": "transform/rotationY",
                    "time": round(float(stagger_delay) + s["t"], 4),
                    "value": s["v"][0],
                },
            }
        )

    for s in pos_samples:
        commands.append(
            {
                "id": "prop.addKey",
                "params": {
                    "layer": name,
                    "path": "transform/position",
                    "time": round(float(stagger_delay) + s["t"], 4),
                    "value": s["v"],
                },
            }
        )

    return commands


def render_svg_assembly_comp(
    svg_markup: str,
    output: Path,
    *,
    name: str = "svg_layer",
    position: list[float] | None = None,
    duration: float = 2.4,
    stagger_delay: float = 0.12,
    width: int = 1920,
    height: int = 1080,
    fps: float = 60.0,
    three_d: bool = True,
    motion_blur: bool = True,
    extrusion: bool = False,
    front_color: str | None = None,
    bevel_color: str | None = None,
    side_color: str | None = None,
    preserve_shape_colors: bool = False,
    scale_percent: float | None = None,
    fit_fraction: float = 0.42,
    render_fps: float | None = None,
    gpu: str = "auto",
) -> Path:
    """Build and render an SVG paste assembly to transparent ProRes 4444 .mov.

    Small intrinsic SVGs (for example 17-24 px icons) are auto-fitted to
    ``fit_fraction`` of the shorter composition edge unless ``scale_percent`` is
    supplied explicitly. ``front_color`` also resolves ``currentColor`` so icon
    themes follow the brand accent instead of rendering black.

    Returns the rendered output path.
    """

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    ecproj = output.with_suffix(".ecproj")

    if position is None:
        position = [float(width) / 2.0, float(height) / 2.0, 0.0]

    sanitized = sanitize_svg_for_effectcraft(
        svg_markup, default_color=None if preserve_shape_colors else front_color
    )
    if scale_percent is None:
        intrinsic_w, intrinsic_h = _svg_intrinsic_size(sanitized)
        stage_size = min(float(width), float(height)) * float(fit_fraction)
        scale_percent = max(10.0, (stage_size / max(intrinsic_w, intrinsic_h)) * 100.0)

    commands: list[dict[str, Any]] = [
        {
            "id": "comp.new",
            "params": {
                "name": "Main",
                "width": int(width),
                "height": int(height),
                "fps": float(fps),
                "duration": float(stagger_delay) + float(duration) + 1.0,
                "renderer": "advanced3D",
                "motionBlurSamples": 16,
                "adaptiveSampleLimit": 128,
            },
        }
    ]
    commands.append({"id": "comp.setSwitch", "params": {"switch": "motionBlur", "value": True}})
    commands.extend(
        paste_svg_assembly_commands(
            svg_markup=sanitized,
            name=name,
            position=position,
            duration=duration,
            stagger_delay=stagger_delay,
            three_d=three_d,
            motion_blur=motion_blur,
            extrusion=extrusion,
            front_color=front_color,
            bevel_color=bevel_color,
            side_color=side_color,
            preserve_shape_colors=preserve_shape_colors,
            scale_percent=scale_percent,
        )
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
            f"SVG assembly render failed: output={result.output}, "
            f"report_path={result.report_path}, render_path={result.render_path}"
        )
    return output
