"""Declarative SVG document builder and element composition helpers.

Purpose:
    Turns declarative JSON/dict SVG specs (canvas, safe area, variables, groups,
    stacks, text, shapes, tapered strokes, arcs) into complete SVG strings.

Data & Logic Flow:
    Spec dict + optional ``Project`` -> ``build_spec`` (dispatches element
    builders) -> UTF-8 SVG XML string.

Key Components:
    - ``build_spec``
    - ``_build_text`` / ``_build_rect`` / ``_build_image`` / ``_build_group`` / ``_build_stack``
"""

from __future__ import annotations

import re
from numbers import Real

from .design import DEFAULT_TOKENS, brand_tokens, font_environment, font_families
from .manifest import Project
from .svg_paths import (
    SvgError,
    _build_arc,
    _build_taper,
    _child_height,
    _escape,
    _format,
    _next_id,
    _normalize_safe_area,
    _num,
    _point,
    _presentation,
    _resolve_position,
    _substitute,
    _text_size,
)


def build_spec(
    spec: dict[str, object], *, project: Project | None = None, base: str | None = None
) -> str:
    """Compose one declarative spec into SVG text."""

    if not isinstance(spec, dict):
        raise SvgError("spec must be a JSON object")

    variables = spec.get("variables", {})
    if not isinstance(variables, dict):
        raise SvgError("field 'variables' must be an object")
    variables = {str(k): str(v) for k, v in variables.items()}

    tokens = dict(DEFAULT_TOKENS) if project is None else brand_tokens(project)

    safe_area = _normalize_safe_area(spec.get("safe_area"))

    if base is not None:
        if not isinstance(base, str):
            raise SvgError("field 'base' must be a string")
        if "</svg>" not in base:
            raise SvgError("base SVG is missing a closing </svg> tag")
        head = base[: base.rindex("</svg>")]
        m_width = re.search(r'width="([0-9.]+)"', head)
        m_height = re.search(r'height="([0-9.]+)"', head)
        m_view = re.search(r'viewBox="[0-9.]+ [0-9.]+ ([0-9.]+) ([0-9.]+)"', head)
        width = float(m_width.group(1)) if m_width else (float(m_view.group(1)) if m_view else 0)
        height = float(m_height.group(1)) if m_height else (float(m_view.group(2)) if m_view else 0)
    else:
        canvas = spec.get("canvas")
        if not isinstance(canvas, dict):
            raise SvgError("field 'canvas' is required unless 'base' is given")
        width = _num(canvas.get("width"), "canvas.width")
        height = _num(canvas.get("height"), "canvas.height")
        head = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{_format(width)}" '
            f'height="{_format(height)}" viewBox="0 0 {_format(width)} {_format(height)}">'
        )

    parts: list[str] = [head]

    background = spec.get("background")
    if background is not None:
        if not isinstance(background, dict) or background.get("type") != "solid":
            raise SvgError("field 'background' must be {type: solid, color: ...}")
        color = _substitute(str(background.get("color", "{ink}")), variables, tokens)
        parts.append(
            f'<rect data-bg="true" x="0" y="0" width="{_format(width)}" '
            f'height="{_format(height)}" fill="{color}"/>'
        )

    if any(v > 0 for v in safe_area.values()):
        sx = safe_area["left"]
        sy = safe_area["top"]
        sw = width - safe_area["left"] - safe_area["right"]
        sh = height - safe_area["top"] - safe_area["bottom"]
        parts.append(
            f'<rect id="safe" data-safe="true" x="{_format(sx)}" y="{_format(sy)}" '
            f'width="{_format(max(sw, 0))}" height="{_format(max(sh, 0))}" '
            f'fill="none" stroke="none"/>'
        )

    elements = spec.get("elements", [])
    if not isinstance(elements, list):
        raise SvgError("field 'elements' must be a list")
    counters: dict[str, int] = {}

    environment = font_environment(project) if project is not None else {}
    families = font_families(project, environment) if project is not None else {}

    for element in elements:
        if not isinstance(element, dict):
            raise SvgError("each element must be an object")
        kind = element.get("type")
        if kind == "text":
            parts.append(
                _build_text(
                    element, counters, width, height, safe_area, families, variables, tokens
                )
            )
        elif kind == "rect":
            parts.append(
                _build_rect(element, counters, width, height, safe_area, variables, tokens)
            )
        elif kind == "circle":
            parts.append(_build_circle(element, counters, variables, tokens))
        elif kind == "ellipse":
            parts.append(_build_ellipse(element, counters, variables, tokens))
        elif kind == "line":
            parts.append(_build_line(element, counters, variables, tokens))
        elif kind == "polygon":
            parts.append(_build_polygon(element, counters, variables, tokens))
        elif kind == "polyline":
            parts.append(_build_polyline(element, counters, variables, tokens))
        elif kind == "path":
            parts.append(_build_path(element, counters, variables, tokens))
        elif kind == "image":
            parts.append(
                _build_image(element, counters, width, height, safe_area, variables, tokens)
            )
        elif kind == "group":
            parts.append(
                _build_group(
                    element, counters, width, height, safe_area, variables, tokens, families
                )
            )
        elif kind == "stack":
            parts.append(
                _build_stack(
                    element, counters, width, height, safe_area, variables, tokens, families
                )
            )
        elif kind == "spacer":
            parts.append(_build_spacer(element, counters))
        elif kind == "taper":
            parts.append(_build_taper(element, counters, variables, tokens))
        elif kind == "arc":
            parts.append(_build_arc(element, counters, variables, tokens))
        else:
            raise SvgError(f"unknown element type {kind!r}")

    parts.append("</svg>")
    return "".join(parts)


def _family_for(role: str, families: dict[str, str]) -> str:
    return families.get(role, "sans-serif") if role in families else "sans-serif"


def _build_text(
    element: dict[str, object],
    counters: dict[str, int],
    width: float,
    height: float,
    safe_area: dict[str, float],
    families: dict[str, str],
    variables: dict[str, str],
    tokens: dict[str, str],
    position: tuple[float, float] | None = None,
) -> str:
    element_id = _next_id(counters, "text")
    role = str(element.get("role", "body"))
    size = _text_size(element)
    if position is not None:
        # A stack positions its children at its own cursor.
        x, y = position[0], position[1] + size
    else:
        x = _resolve_position(
            element.get("x", 0), "x", {"width": width, "height": height}, safe_area
        )
        y = _resolve_position(
            element.get("y", 0), "y", {"width": width, "height": height}, safe_area
        )
    text = _substitute(str(element.get("text", "")), variables, tokens)
    color = _escape(_substitute(str(element.get("color", "{ink}")), variables, tokens))
    anchor = element.get("anchor", "start")
    if anchor not in ("start", "middle", "end"):
        raise SvgError("field 'anchor' must be 'start', 'middle' or 'end'")
    weight = element.get("weight")
    if weight is not None:
        weight_ok = weight in ("normal", "bold", "bolder", "lighter") or (
            isinstance(weight, Real) and not isinstance(weight, bool) and 100 <= weight <= 900
        )
        if not weight_ok:
            raise SvgError("field 'weight' must be normal/bold/bolder/lighter or 100..900")
    letter_spacing = element.get("letter_spacing")
    parts = [
        f'<text id="{element_id}" data-role="text" x="{_format(x)}" y="{_format(y)}" '
        f'font-size="{_format(size)}" font-family="{_escape(_family_for(role, families))}" '
        f'text-anchor="{anchor}" fill="{color}"'
    ]
    if weight is not None:
        parts[-1] += f' font-weight="{weight}"'
    if letter_spacing is not None:
        parts[-1] += f' letter-spacing="{_format(_num(letter_spacing, "letter_spacing"))}"'
    parts[-1] += ">"
    dy = 0.0
    for line in text.split("\n"):
        parts.append(f'<tspan x="{_format(x)}" dy="{_format(dy)}">{_escape(line)}</tspan>')
        dy += size * 1.2
    parts.append("</text>")
    return "".join(parts)


def _build_rect(
    element: dict[str, object],
    counters: dict[str, int],
    width: float,
    height: float,
    safe_area: dict[str, float],
    variables: dict[str, str],
    tokens: dict[str, str],
) -> str:
    element_id = _next_id(counters, "rect")
    rect_width = _num(element.get("width", 0), "width")
    rect_height = _num(element.get("height", 0), "height")
    x = _resolve_position(
        element.get("x", 0), "x", {"width": width, "height": height}, safe_area, rect_width
    )
    y = _resolve_position(
        element.get("y", 0), "y", {"width": width, "height": height}, safe_area, rect_height
    )
    radius = element.get("radius")
    attrs = [
        f'id="{element_id}"',
        f'x="{_format(x)}"',
        f'y="{_format(y)}"',
        f'width="{_format(rect_width)}"',
        f'height="{_format(rect_height)}"',
    ]
    if radius is not None:
        r = _num(radius, "radius")
        attrs.append(f'rx="{_format(r)}" ry="{_format(r)}"')
    attrs.append(_presentation(element, variables, tokens))
    return f"<rect {' '.join(attrs)}/>"


def _build_circle(
    element: dict[str, object],
    counters: dict[str, int],
    variables: dict[str, str],
    tokens: dict[str, str],
) -> str:
    element_id = _next_id(counters, "circle")
    cx = _num(element.get("cx", 0), "cx")
    cy = _num(element.get("cy", 0), "cy")
    r = _num(element.get("r", 0), "r")
    attrs = [
        f'id="{element_id}"',
        f'cx="{_format(cx)}"',
        f'cy="{_format(cy)}"',
        f'r="{_format(r)}"',
        _presentation(element, variables, tokens),
    ]
    return f"<circle {' '.join(attrs)}/>"


def _build_ellipse(
    element: dict[str, object],
    counters: dict[str, int],
    variables: dict[str, str],
    tokens: dict[str, str],
) -> str:
    element_id = _next_id(counters, "ellipse")
    cx = _num(element.get("cx", 0), "cx")
    cy = _num(element.get("cy", 0), "cy")
    rx = _num(element.get("rx", 0), "rx")
    ry = _num(element.get("ry", 0), "ry")
    attrs = [
        f'id="{element_id}"',
        f'cx="{_format(cx)}"',
        f'cy="{_format(cy)}"',
        f'rx="{_format(rx)}"',
        f'ry="{_format(ry)}"',
        _presentation(element, variables, tokens),
    ]
    return f"<ellipse {' '.join(attrs)}/>"


def _build_line(
    element: dict[str, object],
    counters: dict[str, int],
    variables: dict[str, str],
    tokens: dict[str, str],
) -> str:
    element_id = _next_id(counters, "line")
    attrs = [
        f'id="{element_id}"',
        f'x1="{_format(_num(element.get("x1", 0), "x1"))}"',
        f'y1="{_format(_num(element.get("y1", 0), "y1"))}"',
        f'x2="{_format(_num(element.get("x2", 0), "x2"))}"',
        f'y2="{_format(_num(element.get("y2", 0), "y2"))}"',
        _presentation(element, variables, tokens),
    ]
    cap = element.get("cap")
    if cap is not None:
        attrs.append(f'stroke-linecap="{cap}"')
    return f"<line {' '.join(attrs)}/>"


def _points_string(points: object, field: str) -> str:
    if not isinstance(points, (list, tuple)) or len(points) < 2:
        raise SvgError(f"field '{field}' must be a list of at least two [x, y] pairs")
    pairs = []
    for vertex in points:
        x, y = _point(vertex, field)
        pairs.append(f"{_format(x)} {_format(y)}")
    return " ".join(pairs)


def _build_polygon(
    element: dict[str, object],
    counters: dict[str, int],
    variables: dict[str, str],
    tokens: dict[str, str],
) -> str:
    element_id = _next_id(counters, "polygon")
    attrs = [
        f'id="{element_id}"',
        f'points="{_points_string(element.get("points"), "points")}"',
        _presentation(element, variables, tokens),
    ]
    return f"<polygon {' '.join(attrs)}/>"


def _build_polyline(
    element: dict[str, object],
    counters: dict[str, int],
    variables: dict[str, str],
    tokens: dict[str, str],
) -> str:
    element_id = _next_id(counters, "polyline")
    attrs = [
        f'id="{element_id}"',
        f'points="{_points_string(element.get("points"), "points")}"',
        _presentation(element, variables, tokens),
    ]
    return f"<polyline {' '.join(attrs)}/>"


def _build_path(
    element: dict[str, object],
    counters: dict[str, int],
    variables: dict[str, str],
    tokens: dict[str, str],
) -> str:
    element_id = _next_id(counters, "path")
    d = element.get("d")
    if not isinstance(d, str):
        raise SvgError("field 'd' is required for a path element")
    attrs = [f'id="{element_id}"', f'd="{_escape(d)}"', _presentation(element, variables, tokens)]
    return f"<path {' '.join(attrs)}/>"


def _build_image(
    element: dict[str, object],
    counters: dict[str, int],
    width: float,
    height: float,
    safe_area: dict[str, float],
    variables: dict[str, str],
    tokens: dict[str, str],
) -> str:
    element_id = _next_id(counters, "image")
    href = element.get("href")
    if not isinstance(href, str) or not href:
        raise SvgError("field 'href' is required for an image element")
    img_width = element.get("width")
    img_height = element.get("height")
    if img_width is None and img_height is None:
        raise SvgError("an image needs 'width' or 'height'")
    if img_width is not None:
        img_width = _num(img_width, "width")
    if img_height is not None:
        img_height = _num(img_height, "height")
    x = _resolve_position(
        element.get("x", 0), "x", {"width": width, "height": height}, safe_area, img_width or 0
    )
    y = _resolve_position(
        element.get("y", 0), "y", {"width": width, "height": height}, safe_area, img_height or 0
    )
    attrs = [
        f'id="{element_id}"',
        f'href="{_escape(href)}"',
        f'x="{_format(x)}"',
        f'y="{_format(y)}"',
    ]
    if img_width is not None:
        attrs.append(f'width="{_format(img_width)}"')
    if img_height is not None:
        attrs.append(f'height="{_format(img_height)}"')
    opacity = element.get("opacity")
    if opacity is not None:
        attrs.append(f'opacity="{_num(opacity, "opacity")}"')
    return f"<image {' '.join(attrs)}/>"


def _build_group(
    element: dict[str, object],
    counters: dict[str, int],
    width: float,
    height: float,
    safe_area: dict[str, float],
    variables: dict[str, str],
    tokens: dict[str, str],
    families: dict[str, str],
) -> str:
    element_id = _next_id(counters, "group")
    transform = element.get("transform")
    opacity = element.get("opacity")
    children = element.get("children", [])
    if not isinstance(children, list):
        raise SvgError("field 'children' must be a list")
    parts = [f'<g id="{element_id}"']
    if transform is not None:
        parts.append(f' transform="{_escape(str(transform))}"')
    if opacity is not None:
        parts.append(f' opacity="{_num(opacity, "opacity")}"')
    parts.append(">")
    for child in children:
        if not isinstance(child, dict):
            raise SvgError("each child must be an object")
        kind = child.get("type")
        if kind == "text":
            parts.append(
                _build_text(child, counters, width, height, safe_area, families, variables, tokens)
            )
        elif kind == "rect":
            parts.append(_build_rect(child, counters, width, height, safe_area, variables, tokens))
        elif kind == "circle":
            parts.append(_build_circle(child, counters, variables, tokens))
        elif kind == "ellipse":
            parts.append(_build_ellipse(child, counters, variables, tokens))
        elif kind == "line":
            parts.append(_build_line(child, counters, variables, tokens))
        elif kind == "polygon":
            parts.append(_build_polygon(child, counters, variables, tokens))
        elif kind == "polyline":
            parts.append(_build_polyline(child, counters, variables, tokens))
        elif kind == "path":
            parts.append(_build_path(child, counters, variables, tokens))
        elif kind == "image":
            parts.append(_build_image(child, counters, width, height, safe_area, variables, tokens))
        elif kind == "group":
            parts.append(
                _build_group(child, counters, width, height, safe_area, variables, tokens, families)
            )
        elif kind == "stack":
            parts.append(
                _build_stack(child, counters, width, height, safe_area, variables, tokens, families)
            )
        elif kind == "spacer":
            parts.append(_build_spacer(child, counters))
        elif kind == "taper":
            parts.append(_build_taper(child, counters, variables, tokens))
        elif kind == "arc":
            parts.append(_build_arc(child, counters, variables, tokens))
        else:
            raise SvgError(f"unknown element type {kind!r}")
    parts.append("</g>")
    return "".join(parts)


def _build_stack(
    element: dict[str, object],
    counters: dict[str, int],
    width: float,
    height: float,
    safe_area: dict[str, float],
    variables: dict[str, str],
    tokens: dict[str, str],
    families: dict[str, str],
) -> str:
    element_id = _next_id(counters, "stack")
    direction = str(element.get("direction", "vertical"))
    if direction not in ("vertical", "horizontal"):
        raise SvgError("field 'direction' must be 'vertical' or 'horizontal'")
    gap = _num(element.get("gap", 0), "gap")
    x = _resolve_position(element.get("x", 0), "x", {"width": width, "height": height}, safe_area)
    y = _resolve_position(element.get("y", 0), "y", {"width": width, "height": height}, safe_area)
    align = element.get("align", "start")
    if align not in ("start", "center", "end"):
        raise SvgError("field 'align' must be 'start', 'center' or 'end'")
    children = element.get("children", [])
    if not isinstance(children, list):
        raise SvgError("field 'children' must be a list")
    parts = [f'<g id="{element_id}"']
    if align != "start":
        parts.append(f' text-anchor="{align}"')
    parts.append(">")
    cx = x
    cy = y
    for child in children:
        if not isinstance(child, dict):
            raise SvgError("each child must be an object")
        if child.get("type") == "spacer":
            spacer_size = _child_height(child)
            if direction == "vertical":
                cy += spacer_size + gap
            else:
                cx += spacer_size + gap
            continue
        kind = child.get("type")
        if kind == "text":
            parts.append(
                _build_text(
                    child,
                    counters,
                    width,
                    height,
                    safe_area,
                    families,
                    variables,
                    tokens,
                    position=(cx, cy),
                )
            )
            step = _child_height(child) + gap
            cy += step if direction == "vertical" else 0
            cx += step if direction == "horizontal" else 0
        elif kind == "rect":
            child_width = _num(child.get("width", 0), "width")
            child_height = _num(child.get("height", 0), "height")
            child_x = cx
            child_y = cy
            parts.append(
                f'<rect id="{_next_id(counters, "rect")}" '
                f'x="{_format(child_x)}" y="{_format(child_y)}" '
                f'width="{_format(child_width)}" height="{_format(child_height)}" '
                f"{_presentation(child, variables, tokens)}/>"
            )
            cy += child_height + gap if direction == "vertical" else 0
            cx += child_width + gap if direction == "horizontal" else 0
        else:
            # Generic child: render at the current cursor position.
            child_x = cx
            child_y = cy
            if kind == "circle":
                parts.append(_build_circle(child, counters, variables, tokens))
                step = _child_height(child)
            elif kind == "ellipse":
                parts.append(_build_ellipse(child, counters, variables, tokens))
                step = _child_height(child)
            else:
                step = _child_height(child)
            cy += step + gap if direction == "vertical" else 0
            cx += step + gap if direction == "horizontal" else 0
    parts.append("</g>")
    return "".join(parts)


def _build_spacer(element: dict[str, object], counters: dict[str, int]) -> str:
    element_id = _next_id(counters, "spacer")
    width = element.get("width")
    height = element.get("height")
    if width is None and height is None:
        raise SvgError("a spacer needs 'width' or 'height'")
    attrs = [f'id="{element_id}"', 'fill="none"']
    if width is not None:
        attrs.append(f'width="{_format(_num(width, "width"))}"')
    if height is not None:
        attrs.append(f'height="{_format(_num(height, "height"))}"')
    return f"<rect {' '.join(attrs)}/>"
