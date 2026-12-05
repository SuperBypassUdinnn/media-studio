"""Pure-geometry SVG path kernel, safe-area normalization, and token helpers.

Purpose:
    Computes tapered brush paths (``taper_path``), circular arcs (``arc_path``),
    coordinate anchor resolution, and template variable substitution for ``svg_kit``.

Data & Logic Flow:
    Path/geometry dict -> ``_spine`` / ``_width_profile`` / ``_arc_d`` ->
    SVG path ``d`` attribute string and layout token helpers.

Key Components:
    - ``SvgError`` / ``taper_path`` / ``arc_path``
    - ``_resolve_position`` / ``_normalize_safe_area`` / ``_presentation``
"""

from __future__ import annotations

import itertools
import math
from numbers import Real
from pathlib import Path


class SvgError(RuntimeError):
    """Raised when an SVG element cannot be turned into a path ``d`` string."""


def _num(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise SvgError(f"field '{field}' must be a number")
    return float(value)


def _point(value: object, field: str) -> tuple[float, float]:
    if (
        not isinstance(value, (list, tuple))
        or len(value) != 2
        or any(isinstance(item, bool) or not isinstance(item, Real) for item in value)
    ):
        raise SvgError(f"field '{field}' must be an [x, y] pair of numbers")
    return float(value[0]), float(value[1])


def _round2(value: float) -> str:
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "-0.0", "") else text


def _left_normal(tangent: tuple[float, float]) -> tuple[float, float]:
    """The left-hand normal of a unit tangent on screen: for +x it points up (-y)."""

    dx, dy = tangent
    return dy, -dx


def _quadratic_point(
    start: tuple[float, float], control: tuple[float, float], end: tuple[float, float], t: float
) -> tuple[float, float]:
    u = 1.0 - t
    return (
        u * u * start[0] + 2 * u * t * control[0] + t * t * end[0],
        u * u * start[1] + 2 * u * t * control[1] + t * t * end[1],
    )


def _spine(element: dict[str, object]) -> tuple[list[tuple[float, float]], bool]:
    """Sample the spine: a vertex list, or a quadratic through from/angle/length/bend."""

    points = element.get("points")
    if points is not None:
        if not isinstance(points, (list, tuple)) or len(points) < 2:
            raise SvgError("field 'points' needs at least two [x, y] vertices")
        return [_point(vertex, "points") for vertex in points], True

    origin = element.get("from")
    angle = element.get("angle")
    length = element.get("length")
    if origin is None or angle is None or length is None:
        raise SvgError("spine needs 'points', or 'from' with 'angle' and 'length'")
    x0, y0 = _point(origin, "from")
    angle_v = _num(angle, "angle")
    length_v = _num(length, "length")
    if length_v == 0:
        raise SvgError("field 'length' must not be zero")
    bend = _num(element.get("bend", 0.0), "bend")
    rad = math.radians(angle_v)
    dx, dy = math.cos(rad), math.sin(rad)
    end = (x0 + dx * length_v, y0 + dy * length_v)
    nx, ny = _left_normal((dx, dy))
    # The quadratic's midpoint bows by exactly `bend`, so its control point
    # sits at twice that offset from the chord midpoint.
    control = (
        (x0 + end[0]) / 2 + nx * 2 * bend,
        (y0 + end[1]) / 2 + ny * 2 * bend,
    )
    samples = [_quadratic_point((x0, y0), control, end, i / 32) for i in range(33)]
    return samples, False


def _arc_lengths(spine: list[tuple[float, float]]) -> list[float]:
    lengths = [0.0]
    for (x0, y0), (x1, y1) in itertools.pairwise(spine):
        lengths.append(lengths[-1] + math.hypot(x1 - x0, y1 - y0))
    return lengths


def _width_profile(
    element: dict[str, object], is_points: bool, vertex_count: int
) -> tuple[str, tuple[float, ...]]:
    widths = element.get("widths")
    constant = element.get("width")
    if widths is not None and constant is not None:
        raise SvgError("fields 'width' and 'widths' are mutually exclusive")
    if constant is not None:
        value = _num(constant, "width")
        if value < 0:
            raise SvgError("field 'width' must not be negative")
        return "const", (value,)
    if not isinstance(widths, (list, tuple)) or not widths:
        raise SvgError("field 'widths' must be a non-empty list of numbers")
    values = tuple(_num(value, "widths") for value in widths)
    if any(value < 0 for value in values):
        raise SvgError("field 'widths' values must not be negative")
    if is_points:
        if len(values) != vertex_count:
            raise SvgError(
                f"field 'widths' needs one value per 'points' vertex: "
                f"{vertex_count} vertices, got {len(values)}"
            )
        return "per_vertex", values
    if len(values) != 2:
        raise SvgError("field 'widths' needs exactly [base, tip] for a from/angle spine")
    return "linear", values


def _half_widths(
    profile: tuple[str, tuple[float, ...]],
    lengths: list[float],
    total: float,
) -> list[float]:
    kind, values = profile
    if kind == "const":
        return [values[0] / 2] * len(lengths)
    if kind == "linear":
        base, tip = values
        return [(base + (tip - base) * (s / total if total else 0.0)) / 2 for s in lengths]
    return [value / 2 for value in values]


def _unit(value: tuple[float, float], fallback: tuple[float, float]) -> tuple[float, float]:
    length = math.hypot(*value)
    if length == 0:
        return fallback
    return value[0] / length, value[1] / length


def _offset_side(
    spine: list[tuple[float, float]], halves: list[float], side: int
) -> list[tuple[float, float]]:
    """Offset the spine by +/- half width along the local unit normal (side +1 = left)."""

    offset: list[tuple[float, float]] = []
    previous = (0.0, -1.0)
    for index, (x, y) in enumerate(spine):
        if index == 0:
            delta = (spine[1][0] - spine[0][0], spine[1][1] - spine[0][1])
        elif index == len(spine) - 1:
            delta = (spine[-1][0] - spine[-2][0], spine[-1][1] - spine[-2][1])
        else:
            delta = (
                spine[index + 1][0] - spine[index - 1][0],
                spine[index + 1][1] - spine[index - 1][1],
            )
        normal = _left_normal(_unit(delta, previous))
        previous = normal
        offset.append((x + side * normal[0] * halves[index], y + side * normal[1] * halves[index]))
    return offset


def _smooth(points: list[tuple[float, float]], move: bool) -> list[str]:
    """Catmull-Rom through the samples, emitted as cubic Beziers."""

    if not points:
        return []
    commands = [f"M {_round2(points[0][0])} {_round2(points[0][1])}"] if move else []
    count = len(points)
    for i in range(count - 1):
        p0 = points[i - 1] if i > 0 else points[0]
        p1 = points[i]
        p2 = points[i + 1]
        p3 = points[i + 2] if i + 2 < count else points[-1]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        commands.append(
            f"C {_round2(c1[0])} {_round2(c1[1])} {_round2(c2[0])} {_round2(c2[1])} "
            f"{_round2(p2[0])} {_round2(p2[1])}"
        )
    return commands


def taper_path(element: dict[str, object]) -> str:
    """Return the ``d`` of one closed filled outline around a spine width profile."""

    if not isinstance(element, dict):
        raise SvgError("element must be a dict")
    spine, is_points = _spine(element)
    lengths = _arc_lengths(spine)
    total = lengths[-1]
    if total == 0:
        raise SvgError("spine has zero length")
    profile = _width_profile(element, is_points, len(spine))
    halves = _half_widths(profile, lengths, total)
    cap = element.get("caps", "round")
    if cap not in ("round", "flat"):
        raise SvgError("field 'caps' must be 'round' or 'flat'")

    left = _offset_side(spine, halves, +1)
    right = _offset_side(spine, halves, -1)
    commands = _smooth(left, move=True)
    if cap == "round":
        radius = halves[-1]
        commands.append(
            f"A {_round2(radius)} {_round2(radius)} 0 0 1 "
            f"{_round2(right[-1][0])} {_round2(right[-1][1])}"
        )
    else:
        commands.append(f"L {_round2(right[-1][0])} {_round2(right[-1][1])}")
    commands.extend(_smooth(list(reversed(right)), move=False))
    if cap == "round":
        radius = halves[0]
        commands.append(
            f"A {_round2(radius)} {_round2(radius)} 0 0 1 "
            f"{_round2(left[0][0])} {_round2(left[0][1])}"
        )
    else:
        commands.append(f"L {_round2(left[0][0])} {_round2(left[0][1])}")
    commands.append("Z")
    return " ".join(commands)


def _point_at(cx: float, cy: float, rx: float, ry: float, deg: float) -> tuple[float, float]:
    rad = math.radians(deg)
    return cx + rx * math.cos(rad), cy + ry * math.sin(rad)


def _arc_d(
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    start_deg: float,
    end_deg: float,
    close: str,
) -> str:
    """One arc as two ``A`` segments split at the mid angle, plus the requested closure.

    Two segments keep the numbers-per-command even and dodge the 180 deg
    ambiguity a single ``A`` has with a semicircle.
    """

    span = end_deg - start_deg
    if span == 0:
        raise SvgError("fields 'start_deg' and 'end_deg' must differ")
    span = math.copysign(abs(span) % 360 or 360, span)
    sweep = 1 if span > 0 else 0
    start = _point_at(cx, cy, rx, ry, start_deg)
    middle = _point_at(cx, cy, rx, ry, start_deg + span / 2)
    end = _point_at(cx, cy, rx, ry, start_deg + span)
    commands = [
        f"M {_round2(start[0])} {_round2(start[1])}",
        f"A {_round2(rx)} {_round2(ry)} 0 0 {sweep} {_round2(middle[0])} {_round2(middle[1])}",
        f"A {_round2(rx)} {_round2(ry)} 0 0 {sweep} {_round2(end[0])} {_round2(end[1])}",
    ]
    if close == "pie":
        commands.append(f"L {_round2(cx)} {_round2(cy)}")
        commands.append("Z")
    elif close == "chord":
        commands.append("Z")
    return " ".join(commands)


def arc_path(element: dict[str, object]) -> str:
    """Return the ``d`` of one arc path (explicit center form or from/to/sag chord)."""

    if not isinstance(element, dict):
        raise SvgError("element must be a dict")
    close = element.get("close", "open")
    if close not in ("pie", "chord", "open"):
        raise SvgError("field 'close' must be 'pie', 'chord' or 'open'")

    explicit = [element.get(name) for name in ("cx", "cy", "rx", "ry", "start_deg", "end_deg")]
    names = ("cx", "cy", "rx", "ry", "start_deg", "end_deg")
    if any(value is not None for value in explicit):
        missing = [name for value, name in zip(explicit, names, strict=True) if value is None]
        if missing:
            raise SvgError(f"explicit arc is missing required field(s): {', '.join(missing)}")
        cx, cy, rx, ry, start_deg, end_deg = (
            _num(value, name) for value, name in zip(explicit, names, strict=True)
        )
        if rx <= 0:
            raise SvgError("field 'rx' must be positive")
        if ry <= 0:
            raise SvgError("field 'ry' must be positive")
        return _arc_d(cx, cy, rx, ry, start_deg, end_deg, close)

    origin = element.get("from")
    target = element.get("to")
    sag = element.get("sag")
    if origin is None or target is None or sag is None:
        raise SvgError("chord arc needs 'from', 'to' and 'sag'")
    x0, y0 = _point(origin, "from")
    x1, y1 = _point(target, "to")
    sag_v = _num(sag, "sag")
    dx, dy = x1 - x0, y1 - y0
    chord = math.hypot(dx, dy)
    if chord == 0:
        raise SvgError("fields 'from' and 'to' must differ")
    if sag_v == 0:
        raise SvgError("field 'sag' must not be zero")
    ux, uy = dx / chord, dy / chord
    nx, ny = _left_normal((ux, uy))
    mid = ((x0 + x1) / 2, (y0 + y1) / 2)
    half_chord = chord / 2
    radius = (sag_v * sag_v + half_chord * half_chord) / (2 * abs(sag_v))
    offset = radius - abs(sag_v)
    sign = 1 if sag_v > 0 else -1
    cx = mid[0] - nx * offset * sign
    cy = mid[1] - ny * offset * sign

    def angle_of(px: float, py: float) -> float:
        return math.degrees(math.atan2(py - cy, px - cx))

    return _arc_d(cx, cy, radius, radius, angle_of(x0, y0), angle_of(x1, y1), close)


def _format(value: float) -> str:
    """One attribute number, matching the kernel's rounding style."""
    return _round2(value)


def _escape(text: str) -> str:
    """Escape SVG attribute/character data."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _resolve_position(
    value: object,
    axis: str,
    canvas: dict[str, float],
    safe_area: dict[str, float],
    size: float = 0.0,
) -> float:
    """Resolve one positional value (number or anchor keyword) to a top-left coordinate."""
    if isinstance(value, str):
        if axis == "x":
            dim = canvas["width"]
            if value == "left":
                return safe_area["left"]
            if value == "right":
                return dim - safe_area["right"] - size
            if value == "center":
                return dim / 2 - size / 2
        else:
            dim = canvas["height"]
            if value == "top":
                return safe_area["top"]
            if value == "bottom":
                return dim - safe_area["bottom"] - size
            if value == "middle":
                return dim / 2 - size / 2
        raise SvgError(f"unknown anchor {value!r}")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SvgError("positional value must be a number or an anchor keyword")
    return float(value)


def _normalize_safe_area(safe_area: object) -> dict[str, float]:
    """Turn a number or per-edge dict into {top, right, bottom, left}."""
    if safe_area is None:
        return {"top": 0.0, "right": 0.0, "bottom": 0.0, "left": 0.0}
    if isinstance(safe_area, (int, float)) and not isinstance(safe_area, bool):
        value = float(safe_area)
        return {"top": value, "right": value, "bottom": value, "left": value}
    if not isinstance(safe_area, dict):
        raise SvgError("field 'safe_area' must be a number or a dict of edges")
    edges = {"top": 0.0, "right": 0.0, "bottom": 0.0, "left": 0.0}
    for name in edges:
        value = safe_area.get(name, 0.0)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise SvgError(f"field 'safe_area.{name}' must be a number")
        edges[name] = float(value)
    return edges


def _substitute(text: object, variables: dict[str, str], tokens: dict[str, str]) -> str:
    """Substitute {name} tokens and {variable} references in a string field."""
    if not isinstance(text, str):
        raise SvgError("field must be a string")
    result = text
    for name, value in {**tokens, **variables}.items():
        result = result.replace("{" + name + "}", str(value))
    return result


def _presentation(
    element: dict[str, object], variables: dict[str, str], tokens: dict[str, str]
) -> str:
    """Common fill/stroke/stroke_width attributes, with token substitution."""
    parts: list[str] = []
    for field in ("fill", "stroke", "stroke_width"):
        value = element.get(field)
        if value is None:
            continue
        if field == "stroke_width":
            parts.append(f'stroke-width="{_num(value, field)}"')
        else:
            parts.append(f'{field}="{_escape(_substitute(str(value), variables, tokens))}"')
    return " ".join(parts)


def _next_id(counters: dict[str, int], kind: str) -> str:
    counters[kind] = counters.get(kind, 0) + 1
    return f"el-{kind}-{counters[kind]}"


def _text_size(element: dict[str, object]) -> float:
    return _num(element.get("size", 12), "size")


def _text_lines(element: dict[str, object]) -> list[str]:
    return str(element.get("text", "")).split("\n")


def _child_height(child: dict[str, object], default_size: float = 12.0) -> float:
    """Estimate a child's height for stack layout (text: size * 1.2 * lines)."""
    kind = child.get("type")
    if kind == "text":
        return _text_size(child) * 1.2 * len(_text_lines(child))
    if kind in ("rect", "spacer"):
        value = child.get("height")
        if value is not None:
            return _num(value, "height")
        return _num(child.get("width", 0), "width")
    if kind in ("circle", "ellipse"):
        return _num(child.get("ry", child.get("r", 0)), "radius") * 2
    return default_size


def write_svg(text: str, out: Path) -> Path:
    """Write SVG text to ``out`` and return the path."""

    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return out


def _build_taper(
    element: dict[str, object],
    counters: dict[str, int],
    variables: dict[str, str],
    tokens: dict[str, str],
) -> str:
    element_id = _next_id(counters, "taper")
    d = taper_path(element)
    fill = _substitute(str(element.get("fill", "{ink}")), variables, tokens)
    return f'<path id="{element_id}" d="{_escape(d)}" fill="{fill}"/>'


def _build_arc(
    element: dict[str, object],
    counters: dict[str, int],
    variables: dict[str, str],
    tokens: dict[str, str],
) -> str:
    element_id = _next_id(counters, "arc")
    d = arc_path(element)
    fill = _substitute(str(element.get("fill", "none")), variables, tokens)
    stroke = element.get("stroke")
    stroke_width = element.get("stroke_width")
    attrs = [f'id="{element_id}"', f'd="{_escape(d)}"', f'fill="{fill}"']
    if stroke is not None:
        attrs.append(f'stroke="{_substitute(str(stroke), variables, tokens)}"')
    if stroke_width is not None:
        attrs.append(f'stroke-width="{_num(stroke_width, "stroke_width")}"')
    cap = element.get("cap")
    if cap is not None:
        attrs.append(f'stroke-linecap="{cap}"')
    return f"<path {' '.join(attrs)}/>"
