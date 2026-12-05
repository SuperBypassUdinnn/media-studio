"""High-level EffectCraft motion templates (titles, lyrics, lower thirds, scaffolds).

Purpose:
    Provides turnkey generators for title sequences, lyric overlays, logo
    reveals, lower thirds, starter projects, and empty composition scaffolds.

Data & Logic Flow:
    Template arguments + optional ``Project`` -> EffectCraft spec/commands ->
    ``render`` / ``EffectCraftRunner`` -> ``MotionResult`` or ``.ecproj``.

Key Components:
    - ``title_sequence`` / ``lyric_overlay`` / ``logo_reveal`` / ``lower_third``
    - ``motion_project`` / ``scaffold_spec`` / ``new_composition``
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from media_studio.effectcraft_compile import _validate_spec, build_ecp, render
from media_studio.effectcraft_runner import (
    EffectCraftError,
    MotionResult,
    check_installation,
)


def _e_get(name: str, default):
    import sys as _sys

    mod = _sys.modules.get("media_studio.effectcraft")
    return getattr(mod, name, default) if mod is not None else default


def title_sequence(
    text: str,
    output: Path,
    ecp_path: Path,
    *,
    duration: float = 3.0,
    fps: float = 30.0,
    width: int = 1280,
    height: int = 720,
    font: str = "Noto Sans",
    font_size: float = 72.0,
    color: str = "#FFFFFF",
    animation: str = "fade_in_up",
    glow: bool = False,
    glow_intensity: float = 0.5,
    transparent: bool = True,
) -> MotionResult:
    """Generate an animated title sequence with alpha channel."""
    output = Path(output).resolve()
    if transparent:
        output = output.with_suffix(".mov")
    spec = {
        "width": width,
        "height": height,
        "fps": fps,
        "duration": duration,
        "layers": [
            {
                "type": "text",
                "name": "title",
                "params": {
                    "text": text,
                    "font": font,
                    "font_size": font_size,
                    "color": color,
                    "animation": animation,
                    "glow": glow,
                    "glow_intensity": glow_intensity,
                    "transparent": True,
                },
            }
        ],
    }
    _validate_spec(spec)
    _e_get("check_installation", check_installation)()
    build_ecp(spec, ecp_path)
    return _e_get("render", render)(ecp_path, output, fps=fps, transparent=True)


def lyric_overlay(
    lines: list[tuple[float, float, str]],
    output: Path,
    ecp_path: Path,
    *,
    fps: float = 30.0,
    width: int = 1280,
    height: int = 720,
    style: str = "default",
) -> MotionResult:
    """Generate a lyric subtitle overlay track with alpha channel."""
    layers = []
    for index, (start, end, text) in enumerate(lines):
        layers.append(
            {
                "type": "text",
                "name": f"lyric-{index}",
                "params": {
                    "text": text,
                    "in_point": start,
                    "out_point": end,
                    "style": style,
                    "transparent": True,
                },
            }
        )

    spec = {
        "width": width,
        "height": height,
        "fps": fps,
        "duration": max((end for _, end, _ in lines), default=3.0),
        "layers": layers,
    }
    _validate_spec(spec)
    _e_get("check_installation", check_installation)()
    build_ecp(spec, ecp_path)
    return _e_get("render", render)(ecp_path, output, fps=fps, transparent=True)


def logo_reveal(
    logo_path: Path,
    output: Path,
    ecp_path: Path,
    *,
    duration: float = 2.0,
    fps: float = 30.0,
    width: int = 1280,
    height: int = 720,
    animation: str = "scale_up",
) -> MotionResult:
    """Generate a logo reveal animation with alpha channel."""
    if not logo_path.exists():
        raise EffectCraftError(f"logo file not found: {logo_path}")

    spec = {
        "width": width,
        "height": height,
        "fps": fps,
        "duration": duration,
        "layers": [
            {
                "type": "image",
                "name": "logo",
                "params": {
                    "path": str(logo_path),
                    "animation": animation,
                    "transparent": True,
                },
            }
        ],
    }
    _validate_spec(spec)
    _e_get("check_installation", check_installation)()
    build_ecp(spec, ecp_path)
    return _e_get("render", render)(ecp_path, output, fps=fps, transparent=True)


def lower_third(
    title: str,
    subtitle: str = "",
    *,
    output: Path | None = None,
    ecp_path: Path | None = None,
    duration: float = 4.0,
    fps: float = 30.0,
    width: int = 1920,
    height: int = 1080,
    title_size: float = 48.0,
    subtitle_size: float = 28.0,
) -> MotionResult:
    """Generate a lower-third title and subtitle animation with alpha channel."""
    out_file = output or Path("out/motion/lower_third.mov")
    out_file.parent.mkdir(parents=True, exist_ok=True)
    project_file = ecp_path or out_file.with_suffix(".ecproj")

    # Paragraph boxes anchor text left in the lower safe area; a bare position would
    # centre the layer on that point and clip wide titles off the left edge.
    margin_x = round(width * 0.0625)
    box_width = width - margin_x * 2
    title_box = [margin_x, round(height * 0.74), box_width, round(height * 0.11)]
    subtitle_box = [margin_x, round(height * 0.855), box_width, round(height * 0.09)]

    layers = [
        {
            "type": "text",
            "name": "title",
            "params": {
                "text": title,
                "font_size": title_size,
                "box": title_box,
                "justify": "left",
            },
        }
    ]
    if subtitle:
        layers.append(
            {
                "type": "text",
                "name": "subtitle",
                "params": {
                    "text": subtitle,
                    "font_size": subtitle_size,
                    "box": subtitle_box,
                    "justify": "left",
                },
            }
        )

    spec = {
        "width": width,
        "height": height,
        "fps": fps,
        "duration": duration,
        "layers": layers,
    }
    _validate_spec(spec)
    _e_get("check_installation", check_installation)()
    build_ecp(spec, project_file)
    return _e_get("render", render)(project_file, out_file, fps=fps, transparent=True)


def motion_project(
    sequences: list[dict],
    project_root: Path | None = None,
    output_dir: Path | None = None,
) -> list[MotionResult]:
    """Render every motion-graphics sequence declared in project spec."""
    _e_get("check_installation", check_installation)()
    results: list[MotionResult] = []
    if not sequences:
        return results

    root = project_root or Path.cwd()
    target_dir = output_dir or (root / "out" / "motion")
    target_dir.mkdir(parents=True, exist_ok=True)

    for seq in sequences:
        seq_id = seq.get("id", "seq")
        seq_type = seq.get("type", "title")
        out_file = target_dir / f"{seq_id}.mov"
        ecp_file = target_dir / f"{seq_id}.ecproj"

        if seq_type == "title":
            res = title_sequence(
                seq.get("text", "Title"),
                out_file,
                ecp_file,
                duration=float(seq.get("duration", 3.0)),
            )
            results.append(res)
        elif seq_type == "lyrics":
            res = lyric_overlay(
                seq.get("lines", []),
                out_file,
                ecp_file,
            )
            results.append(res)
        elif seq_type == "logo":
            logo_p = Path(seq.get("path", ""))
            res = logo_reveal(
                logo_p,
                out_file,
                ecp_file,
                duration=float(seq.get("duration", 2.0)),
            )
            results.append(res)
        elif seq_type in ("lower_third", "lower-third", "lowerthird"):
            res = lower_third(
                seq.get("title", seq.get("text", "Name")),
                seq.get("subtitle", ""),
                output=out_file,
                ecp_path=ecp_file,
                duration=float(seq.get("duration", 4.0)),
            )
            results.append(res)

    return results


# ---------------------------------------------------------------------------
# Composition scaffolding (`ms motion new`, design 5.7)
# ---------------------------------------------------------------------------

MOTION_TEMPLATES: tuple[str, ...] = (
    "lower-third",
    "title-card",
    "logo-sting",
    "lyric-overlay",
    "explainer-beat",
)


def _text_layer(
    name: str,
    text: str,
    *,
    size: float,
    position: list[float],
    fill: str,
    font: str | None = None,
) -> dict[str, Any]:
    """A text layer spec with brand tokens already applied."""
    params: dict[str, Any] = {
        "text": text,
        "font_size": size,
        "position": position,
        "fill": fill,
    }
    if font:
        params["font"] = font
    return {"type": "text", "name": name, "params": params}


def scaffold_spec(
    template: str,
    *,
    width: int,
    height: int,
    fps: float,
    duration: float,
    palette: dict[str, str] | None = None,
    fonts: dict[str, str] | None = None,
    title: str = "Title",
    subtitle: str = "Subtitle",
) -> dict[str, Any]:
    """Build a motion spec for a named template with brand tokens injected.

    Templates are the five from design 5.7. Colours come from the project
    palette (``text`` for copy, ``accent`` then ``primary`` for decoration)
    and fonts from ``fonts.display`` so every scaffold matches the brand
    without manual styling.
    """
    palette = palette or {}
    fonts = fonts or {}
    text_colour = palette.get("text", "#f8fafc")
    accent_colour = palette.get("accent") or palette.get("primary", "#3b82f6")
    display_font = fonts.get("display")

    def text(name: str, body: str, size: float, position: list[float]) -> dict[str, Any]:
        return _text_layer(
            name, body, size=size, position=position, fill=text_colour, font=display_font
        )

    def bar(x: float, y: float, w: float, h: float) -> dict[str, Any]:
        return {
            "type": "solid",
            "name": "accent-bar",
            "params": {"color": accent_colour, "width": w, "height": h},
        }

    if template == "lower-third":
        layers = [
            bar(100, height - 240, 8, 160),
            text("title", title, 64, [128, height - 220]),
            text("subtitle", subtitle, 36, [128, height - 140]),
        ]
    elif template == "title-card":
        layers = [
            bar(width / 2 - 60, height / 2 - 150, 120, 8),
            text("headline", title, 96, [width / 2 - 240, height / 2 - 110]),
            text("subhead", subtitle, 40, [width / 2 - 180, height / 2 + 10]),
        ]
    elif template == "logo-sting":
        layers = [
            {
                "type": "image",
                "name": "logo",
                "params": {"path": "", "position": [width / 2 - 96, height / 2 - 96]},
            },
            text("brand", title, 72, [width / 2 - 180, height / 2 + 120]),
        ]
    elif template == "lyric-overlay":
        layers = [
            text("lyric", title, 56, [width / 2 - 320, height - 180]),
        ]
    elif template == "explainer-beat":
        layers = [
            text("heading", title, 64, [120, 120]),
            text("body", subtitle, 36, [120, 220]),
        ]
    else:
        raise EffectCraftError(
            f"unknown template {template!r}; choose one of: {', '.join(MOTION_TEMPLATES)}"
        )

    return {
        "width": width,
        "height": height,
        "fps": fps,
        "duration": duration,
        "layers": layers,
    }


def new_composition(
    project_root: Path,
    comp_id: str,
    template: str = "lower-third",
    *,
    duration: float | None = None,
    deliverable_resolution: str | None = None,
    deliverable_fps: float | None = None,
    palette: dict[str, str] | None = None,
    fonts: dict[str, str] | None = None,
    title: str = "Title",
    subtitle: str = "Subtitle",
    force: bool = False,
) -> Path:
    """Scaffold a composition file for ``ms motion new`` and return its path.

    The scaffold is a spec document (compiled to native form on first render)
    written to ``<project>/motion/<comp>.ecproj``. An existing composition is
    refused unless ``force`` is set, so agent scaffolds never clobber hand-edited
    work.
    """
    geometry = deliverable_resolution or "1920x1080"
    try:
        width_s, height_s = geometry.lower().split("x", 1)
        width, height = int(width_s), int(height_s)
    except ValueError as error:
        raise EffectCraftError(f"invalid resolution {geometry!r}") from error
    fps = float(deliverable_fps or 30.0)
    comp_duration = float(duration if duration is not None else 4.0)

    spec = scaffold_spec(
        template,
        width=width,
        height=height,
        fps=fps,
        duration=comp_duration,
        palette=palette,
        fonts=fonts,
        title=title,
        subtitle=subtitle,
    )

    target = (project_root / "motion" / f"{comp_id}.ecproj").resolve()
    if target.exists() and not force:
        raise EffectCraftError(
            f"{target.name} already exists; pick another --comp id or pass --force to overwrite"
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    build_ecp(spec, target)
    return target
