"""SVG file output, Inkscape PNG/PDF export, safe-area checks, and raster compare.

Purpose:
    Writes composed SVGs, invokes Inkscape for PNG/PDF rendering, validates
    text boxes against safe-area insets, and compares SVG renders to references.

Data & Logic Flow:
    SVG string/path -> ``write_svg`` / ``render_png`` / ``check_safe_area`` /
    ``compare`` -> exported artifacts & ``CompareReport``.

Key Components:
    - ``write_svg`` / ``render_png`` / ``check_safe_area``
    - ``CompareReport`` / ``compare``
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from .design import query_box
from .fonts import run_inkscape
from .manifest import Project
from .svg_paths import SvgError, _normalize_safe_area
from .svg_trace import _magick_size, _run


def render_png(
    svg_path: Path,
    png_path: Path,
    *,
    width: int,
    height: int | None = None,
    environment: dict[str, str] | None = None,
) -> Path:
    """Export an SVG to PNG (or PDF) with Inkscape, mirroring ``design.render_variant``."""

    svg_path = Path(svg_path)
    png_path = Path(png_path)
    png_path.parent.mkdir(parents=True, exist_ok=True)
    kind = png_path.suffix.lstrip(".")
    extra = [f"--export-width={width}"]
    if height is not None:
        extra.append(f"--export-height={height}")
    env = dict(os.environ) if environment is None else dict(environment)
    completed = run_inkscape(
        [
            f"--export-type={kind}",
            f"--export-filename={png_path}",
            *extra,
            str(svg_path),
        ],
        destination=png_path,
        environment=env,
    )
    if completed.returncode != 0 or not png_path.is_file():
        raise SvgError(
            f"inkscape could not export {kind} for {svg_path}: {completed.stderr.strip()[:200]}"
        )
    return png_path


def check_safe_area(svg_path: Path, safe_area: dict[str, float] | float) -> list[str]:
    """Report id'd elements whose boxes cross the safe-area inset."""

    svg_path = Path(svg_path)
    inset = _normalize_safe_area(safe_area)
    root = ElementTree.parse(str(svg_path)).getroot()
    view_box = root.get("viewBox") or ""
    parts = [float(v) for v in view_box.split()] if view_box else []
    if len(parts) < 4:
        width = float(root.get("width", "0") or 0)
        height = float(root.get("height", "0") or 0)
        canvas_x, canvas_y, canvas_w, canvas_h = 0.0, 0.0, width, height
    else:
        canvas_x, canvas_y, canvas_w, canvas_h = parts

    problems: list[str] = []
    for element in root.iter():
        tag = element.tag
        if "}" in tag:
            tag = tag.split("}", 1)[1]
        if tag != "text":
            continue
        element_id = element.get("id")
        if not element_id:
            continue
        box = query_box(svg_path, element_id)
        if box is None:
            problems.append(f"{element_id}: could not be measured against the safe area")
            continue
        x, y, w, h = box
        if (
            x < canvas_x + inset["left"]
            or y < canvas_y + inset["top"]
            or x + w > canvas_x + canvas_w - inset["right"]
            or y + h > canvas_y + canvas_h - inset["bottom"]
        ):
            problems.append(
                f"{element_id}: text box {x:.0f},{y:.0f} {w:.0f}x{h:.0f} leaves the "
                f"safe area inset by {inset}"
            )
    return problems


@dataclass(frozen=True)
class CompareReport:
    """Outcome of comparing one rendered SVG against its source raster."""

    pixel_diff_pct: float
    rmse: float
    components_missing: int
    components_extra: int
    sheet: Path | None
    distorted: bool


def _magick_mask(image: Path, mask: Path) -> None:
    """Write one ink mask: white where the image carries ink, black elsewhere."""

    _run(
        [
            "magick",
            str(image),
            "-background",
            "white",
            "-alpha",
            "remove",
            "-alpha",
            "off",
            "-colorspace",
            "gray",
            "-threshold",
            "50%",
            "-negate",
            str(mask),
        ],
        "magick ink-mask",
    )


def _magick_ae(source: Path, render: Path, diff: Path) -> int:
    """Count differing pixels via ``magick compare -metric AE`` (stderr integer).

    ``compare`` exits 1 when the images differ (expected) and writes the metric
    to stderr, so it is run directly rather than through the stdout-only
    ``_run`` helper; only unexpected failures raise ``SvgError``.
    """

    completed = subprocess.run(
        ["magick", "compare", "-metric", "AE", str(source), str(render), str(diff)],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode not in (0, 1):
        tail = completed.stderr.strip()[-2000:]
        raise SvgError(f"magick compare AE failed: {tail}")
    return int(float(completed.stderr.strip().split()[0]))


def _magick_rmse(source: Path, render: Path) -> float:
    """Return the RMSE metric between source and render (stderr value)."""

    completed = subprocess.run(
        ["magick", "compare", "-metric", "RMSE", str(source), str(render), "null:"],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode not in (0, 1):
        tail = completed.stderr.strip()[-2000:]
        raise SvgError(f"magick compare RMSE failed: {tail}")
    return float(completed.stderr.strip().split()[0])


def _count_components(mask: Path, min_area: int) -> int:
    """Count connected ink objects above ``min_area``; id 0 is the background.

    The labelled output of ``-connected-components 4`` assigns each object a
    distinct gray-level id (background is id 0). Counting unique colours minus
    the background id counts objects, not lines.
    """

    out = _run(
        [
            "magick",
            str(mask),
            "-define",
            f"connected-components:area-threshold={min_area}",
            "-connected-components",
            "4",
            "-unique-colors",
            "txt:-",
        ],
        "magick connected-components",
    )
    count = 0
    for line in out.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.search(r"\((\d+)\)", line)
        if m and int(m.group(1)) != 0:
            count += 1
    return count


def compare(
    source: Path,
    svg: Path,
    *,
    out: Path | None = None,
    min_area: int = 16,
    project: Project | None = None,
) -> CompareReport:
    """Compare one source raster against a rendered SVG, reporting metrics.

    The SVG is rendered at the source's pixel size (``--export-width`` /
    ``--export-height``) so a mismatched aspect is explicit and recorded as
    ``distorted``; nothing is cropped. ``pixel_diff_pct`` is the
    ``magick compare -metric AE`` differing-pixel count divided by source area
    (as a percent); ``rmse`` is the ``-metric RMSE`` value. Ink masks are
    built with ``-background white -alpha remove -alpha off -colorspace gray
    -threshold 50% -negate``; missing ink = source mask x negated render mask,
    extra ink = the reverse. Connected components (area threshold ``min_area``,
    4-connectivity) are counted on each mask, excluding id 0 which is the
    background. A three-panel labelled sheet (source | render | difference
    blend) is written to ``out`` or beside the source. Only infrastructure
    failures raise ``SvgError``; a bad match is reported, never raised.
    """

    source = Path(source)
    svg = Path(svg)
    if not source.is_file():
        raise SvgError(f"source image not found: {source}")
    if not svg.is_file():
        raise SvgError(f"svg not found: {svg}")

    source_w, source_h = _magick_size(source)
    svg_w, svg_h = _magick_size(svg)
    distorted = (source_w, source_h) != (svg_w, svg_h)

    render = source.with_suffix(".compare-render.png")
    try:
        render_png(svg, render, width=source_w, height=source_h)
    except SvgError:
        render.unlink(missing_ok=True)
        raise

    diff = source.with_suffix(".compare-diff.png")
    missing_mask = source.with_suffix(".compare-missing.png")
    extra_mask = source.with_suffix(".compare-extra.png")
    sheet = Path(out) if out is not None else source.with_stem(source.stem + "-sheet")
    try:
        ae = _magick_ae(source, render, diff)
        rmse = _magick_rmse(source, render)
        pixel_diff_pct = ae / (source_w * source_h) * 100.0

        source_mask = source.with_suffix(".compare-source-mask.png")
        _magick_mask(source, source_mask)
        render_mask = source.with_suffix(".compare-render-mask.png")
        try:
            _magick_mask(render, render_mask)
            _run(
                [
                    "magick",
                    str(source_mask),
                    "(",
                    str(render_mask),
                    "-negate",
                    ")",
                    "-compose",
                    "multiply",
                    "-composite",
                    str(missing_mask),
                ],
                "magick missing-mask",
            )
            _run(
                [
                    "magick",
                    str(render_mask),
                    "(",
                    str(source_mask),
                    "-negate",
                    ")",
                    "-compose",
                    "multiply",
                    "-composite",
                    str(extra_mask),
                ],
                "magick extra-mask",
            )
            components_missing = _count_components(missing_mask, min_area)
            components_extra = _count_components(extra_mask, min_area)
        finally:
            source_mask.unlink(missing_ok=True)
            render_mask.unlink(missing_ok=True)

        difference = source.with_suffix(".compare-difference.png")
        try:
            _run(
                [
                    "magick",
                    str(source),
                    str(render),
                    "-compose",
                    "difference",
                    "-composite",
                    "-auto-level",
                    str(difference),
                ],
                "magick difference-blend",
            )
            sheet.parent.mkdir(parents=True, exist_ok=True)
            _run(
                [
                    "magick",
                    "montage",
                    str(source),
                    str(render),
                    str(difference),
                    "-tile",
                    "1x",
                    "-background",
                    "none",
                    "-label",
                    "%t",
                    str(sheet),
                ],
                "magick montage sheet",
            )
        finally:
            difference.unlink(missing_ok=True)
    finally:
        for temporary in (render, diff, missing_mask, extra_mask):
            temporary.unlink(missing_ok=True)

    return CompareReport(
        pixel_diff_pct=pixel_diff_pct,
        rmse=rmse,
        components_missing=components_missing,
        components_extra=components_extra,
        sheet=sheet if sheet.is_file() else None,
        distorted=distorted,
    )
