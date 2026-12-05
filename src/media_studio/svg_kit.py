"""Backward-compatible facade re-exporting modularized ``svg_kit`` components.

Purpose:
    Preserves the full ``media_studio.svg_kit`` API while keeping geometry,
    composition, export/compare, and raster tracing modules under 600 LOC.

Data & Logic Flow:
    Callers import from ``media_studio.svg_kit`` -> delegated to ``svg_paths``,
    ``svg_compose``, ``svg_export``, and ``svg_trace``.

Key Components:
    Re-exports ``SvgError``, ``taper_path``, ``arc_path``, ``build_spec``,
    ``write_svg``, ``render_png``, ``check_safe_area``, ``trace``, ``compare``.
"""

from __future__ import annotations

from xml.etree import ElementTree

from .svg_compose import (
    _build_group,
    _build_image,
    _build_rect,
    _build_stack,
    _build_text,
    build_spec,
)
from .svg_export import (
    CompareReport,
    _count_components,
    check_safe_area,
    compare,
    render_png,
)
from .svg_paths import (
    SvgError,
    _arc_d,
    _build_arc,
    _build_taper,
    _child_height,
    _escape,
    _left_normal,
    _next_id,
    _normalize_safe_area,
    _num,
    _point,
    _presentation,
    _quadratic_point,
    _resolve_position,
    _round2,
    _spine,
    _substitute,
    _text_lines,
    _text_size,
    _width_profile,
    arc_path,
    taper_path,
    write_svg,
)
from .svg_trace import (
    TraceResult,
    _group_paths_by_fill,
    _quantized_colours,
    trace,
)

ElementTree.register_namespace("", "http://www.w3.org/2000/svg")

__all__ = [
    "CompareReport",
    "SvgError",
    "TraceResult",
    "_arc_d",
    "_build_arc",
    "_build_group",
    "_build_image",
    "_build_rect",
    "_build_stack",
    "_build_taper",
    "_build_text",
    "_child_height",
    "_count_components",
    "_escape",
    "_group_paths_by_fill",
    "_left_normal",
    "_next_id",
    "_normalize_safe_area",
    "_num",
    "_point",
    "_presentation",
    "_quadratic_point",
    "_quantized_colours",
    "_resolve_position",
    "_round2",
    "_spine",
    "_substitute",
    "_text_lines",
    "_text_size",
    "_width_profile",
    "arc_path",
    "build_spec",
    "check_safe_area",
    "compare",
    "render_png",
    "taper_path",
    "trace",
    "write_svg",
]
