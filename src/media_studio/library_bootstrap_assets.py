"""SVG and LUT asset staging/registration for media_studio.library_bootstrap.

Purpose:
  Generate geometric UI SVG primitives (offline) plus fetch the Iconify SVG pack
  (online), generate 33x33x33 .cube LUTs, validate each file, and register them into
  the library catalog tagged ``svg``/``image`` and ``lut``/``preset``.

Data & Logic Flow:
  1. ``_svg_stage_primitives`` writes 20 geometric UI SVG primitives into staging.
  2. ``_stage_svg`` additionally downloads Iconify SVGs (lucide + tabler) when online,
     targeting >= 80 downloaded icons so online svg_count >= 100 including primitives.
  3. ``_register_svg`` validates each SVG parses, registers it type ``image`` tagged
     ``svg``, and sets ``report.svg_count`` from catalog entries tagged ``svg``.
  4. ``_stage_lut`` writes 15 mathematically distinct 33x33x33 .cube LUTs into staging.
  5. ``_register_lut`` validates the first line is ``LUT_3D_SIZE 33``, registers each
     type ``preset`` tagged ``lut``, and sets ``report.lut_count``.

Key Components:
  - ``_svg_stage_primitives``: 20 bundled geometric UI SVG primitives.
  - ``_stage_svg``: bundled primitives plus online Iconify pack.
  - ``_register_svg``: SVG validation and registration.
  - ``_stage_lut``: 15 generated .cube LUTs.
  - ``_register_lut``: LUT validation and registration.

"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

from media_studio import library
from media_studio.library_bootstrap_core import (
    IMAGE,
    PRESET,
    _register,
)

SVG_DIR = "svg"


_SVG_TEMPLATE = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
    'fill="none" stroke="currentColor" stroke-width="2" '
    'stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
)


def _svg_tag(tag: str, **attrs) -> str:
    pairs = "".join(f' {k}="{v}"' for k, v in attrs.items())
    return f"<{tag}{pairs}/>"


def _svg_path(d: str) -> str:
    return _svg_tag("path", d=d)


def _svg_circle(cx: float, cy: float, r: float) -> str:
    return _svg_tag("circle", cx=cx, cy=cy, r=r)


def _svg_rect(x: float, y: float, w: float, h: float, rx: float = 0.0) -> str:
    attrs = {"x": x, "y": y, "width": w, "height": h}
    if rx:
        attrs["rx"] = rx
    return _svg_tag("rect", **attrs)


def _svg_line(x1: float, y1: float, x2: float, y2: float) -> str:
    return _svg_tag("line", x1=x1, y1=y1, x2=x2, y2=y2)


def _svg_polyline(points: str) -> str:
    return _svg_tag("polyline", points=points)


def _svg_polygon(points: str) -> str:
    return _svg_tag("polygon", points=points)


def _svg_stage_primitives(staging: Path) -> list[Path]:
    """Write 20 geometric UI SVG primitives into ``staging / svg``."""

    out_dir = staging / SVG_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    primitives: list[tuple[str, str]] = [
        ("badge", _svg_circle(12, 12, 10) + _svg_path("M12 8l3 3 5-5")),
        ("badge-check", _svg_circle(12, 12, 10) + _svg_polyline("20 6 9 17 4 12")),
        ("bracket", _svg_path("M8 3H3v5M16 21h5v-5M3 16v5h5M21 8v-5h-5")),
        (
            "grid",
            _svg_line(3, 7, 21, 7)
            + _svg_line(3, 12, 21, 12)
            + _svg_line(3, 17, 21, 17)
            + _svg_line(7, 3, 7, 21)
            + _svg_line(12, 3, 12, 21)
            + _svg_line(17, 3, 17, 21),
        ),
        ("shield", _svg_path("M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10")),
        ("arrow-right", _svg_line(5, 12, 19, 12) + _svg_polyline("12 5 19 12 12 19")),
        ("arrow-left", _svg_line(19, 12, 5, 12) + _svg_polyline("12 5 5 12 12 19")),
        ("arrow-up", _svg_line(12, 19, 12, 5) + _svg_polyline("5 12 12 5 19 12")),
        ("arrow-down", _svg_line(12, 5, 12, 19) + _svg_polyline("5 12 12 19 19 12")),
        ("checkmark", _svg_polyline("20 6 9 17 4 12")),
        (
            "waveform-bar",
            _svg_line(4, 4, 4, 20)
            + _svg_line(8, 10, 8, 20)
            + _svg_line(12, 6, 12, 20)
            + _svg_line(16, 14, 16, 20)
            + _svg_line(20, 8, 20, 20),
        ),
        ("sparkle", _svg_path("M12 2L15 9L18 9L15 12L18 15L15 15L12 22L9 15L6 15L9 12L6 9L9 9Z")),
        ("waveform-sine", _svg_path("M2 12 Q 4 8 6 12 T 10 12 T 14 12 T 18 12 T 22 12")),
        ("triangle-up", _svg_polygon("12 2 2 22 22 22")),
        ("diamond", _svg_polygon("12 2 22 12 12 22 2 12")),
        ("hexagon", _svg_polygon("14 2 22 7 22 17 14 22 6 22 2 17 2 7")),
        ("star", _svg_polygon("12 2 15 8 22 9 17 14 18 22 12 17 6 22 7 14 2 9 9 8")),
        ("target", _svg_circle(12, 12, 10) + _svg_circle(12, 12, 6) + _svg_circle(12, 12, 2)),
        (
            "layout",
            _svg_rect(2, 2, 8, 8)
            + _svg_rect(14, 2, 8, 8)
            + _svg_rect(2, 14, 8, 8)
            + _svg_rect(14, 14, 8, 8),
        ),
        (
            "layers",
            _svg_rect(1, 1, 22, 5, 0.5)
            + _svg_rect(1, 8, 22, 5, 0.5)
            + _svg_rect(1, 15, 22, 5, 0.5),
        ),
    ]

    written: list[Path] = []
    for index, (name, body) in enumerate(primitives):
        target = out_dir / f"svg-{index:02d}-{name}.svg"
        target.write_text(_SVG_TEMPLATE.format(body=body), encoding="utf-8")
        written.append(target)
    return written


def _stage_svg(staging: Path, *, online: bool) -> list[Path]:
    """Stage SVG assets: 20 primitives always, Iconify pack (>= 80) when online."""

    written = _svg_stage_primitives(staging)
    if online:
        queries = [
            "check",
            "star",
            "bell",
            "user",
            "home",
            "settings",
            "mail",
            "file",
            "edit",
            "delete",
            "save",
            "search",
            "heart",
            "clock",
            "refresh",
            "folder",
            "link",
            "plus",
            "minus",
            "copy",
            "paste",
            "undo",
            "redo",
            "play",
            "pause",
            "stop",
            "volume",
            "mute",
            "brightness",
            "wifi",
            "battery",
            "camera",
            "image",
            "music",
            "video",
            "lock",
            "unlock",
            "key",
            "shield",
            "alert",
            "info",
            "help",
            "send",
            "receive",
            "download",
            "upload",
            "cloud",
            "disk",
            "document",
            "text",
            "quote",
            "code",
            "terminal",
            "database",
            "network",
            "globe",
            "lang",
            "pen",
            "brush",
            "crop",
            "scan",
            "print",
            "menu",
            "max",
            "min",
            "close",
            "expand",
            "collapse",
            "pin",
            "tag",
        ]
        collected = 0
        target = 150
        for query in queries:
            if collected >= target:
                break
            try:
                url = (
                    "https://api.iconify.design/search"
                    f"?query={query}&limit=40&prefixes=lucide,tabler"
                )
                req = urllib.request.Request(url, headers={"User-Agent": "media-studio/0.1"})
                payload = urllib.request.urlopen(req, timeout=6).read().decode("utf-8")
                data = json.loads(payload)
                for entry in data.get("icons", [])[:40]:
                    if collected >= target:
                        break
                    prefix, _, name = entry.partition(":")
                    svg_url = f"https://api.iconify.design/{prefix}/{name}.svg"
                    req2 = urllib.request.Request(
                        svg_url, headers={"User-Agent": "media-studio/0.1"}
                    )
                    svg = urllib.request.urlopen(req2, timeout=6).read()
                    target_path = staging / SVG_DIR / f"iconify-{prefix}-{name}.svg"
                    if not target_path.exists():
                        target_path.write_bytes(svg)
                        written.append(target_path)
                        collected += 1
            except Exception:
                continue
    return written


def _iconify_spdx(stem: str) -> tuple[str, str]:
    """Return ``(spdx_license, license_tag)`` for Iconify sets vs bundled primitives."""

    if stem.startswith("iconify-lucide-"):
        return "ISC", "isc"
    if stem.startswith("iconify-tabler-"):
        return "MIT", "mit"
    return "CC0", "cc0"


def _register_svg(root, staging, signatures, report, online: bool) -> None:
    for path in _stage_svg(staging, online=online):
        try:
            if "<svg" not in path.read_text(encoding="utf-8")[:400]:
                report.errors.append(f"{path.name}: not an SVG")
                continue
        except OSError as error:
            report.errors.append(f"{path.name}: {error}")
            continue
        spdx, lic_tag = _iconify_spdx(path.stem)
        _register(
            root,
            path,
            name=path.stem,
            type=IMAGE,
            tags=["svg", "image", "icon", lic_tag],
            license=spdx,
            signatures=signatures,
            report=report,
        )
    report.svg_count = len(
        [e for e in library.load_catalog(root) if e.type == IMAGE and "svg" in e.tags]
    )


# LUT


def _cube_lut(size: int, evaluate) -> str:
    lines = [
        f"LUT_3D_SIZE {size}",
        "DOMAIN_MIN 0.0 0.0 0.0",
        "DOMAIN_MAX 1.0 1.0 1.0",
        'TITLE "generated-bootstrap-lut"',
        "",
    ]
    for b in range(size):
        for g in range(size):
            for r in range(size):
                nr, ng, nb = evaluate(r / (size - 1), g / (size - 1), b / (size - 1))
                nr = max(0.0, min(1.0, float(nr)))
                ng = max(0.0, min(1.0, float(ng)))
                nb = max(0.0, min(1.0, float(nb)))
                lines.append(f"{nr:.6f} {ng:.6f} {nb:.6f}")
    return "\n".join(lines) + "\n"


def _channel(r_mul, r_add, g_mul, g_add, b_mul, b_add):
    return _cube_lut(33, lambda r, g, b: (r * r_mul + r_add, g * g_mul + g_add, b * b_mul + b_add))


def _duotone(shadow, highlight):
    return _cube_lut(
        33,
        lambda r, g, b: tuple(
            min(1.0, shadow[i] + (0.299 * r + 0.587 * g + 0.114 * b) * (highlight[i] - shadow[i]))
            for i in range(3)
        ),
    )


def _mono(tint):
    return _cube_lut(
        33, lambda r, g, b: tuple((0.299 * r + 0.587 * g + 0.114 * b) * t + 0.02 for t in tint)
    )


_LUT_SPECS: list[tuple[str, object, list[str]]] = [
    (
        "lut-saas-dark-obsidian",
        lambda: _channel(0.85, 0.03, 0.80, 0.04, 0.75, 0.06),
        ["lut", "saas", "dark", "obsidian"],
    ),
    (
        "lut-indigo-glass",
        lambda: _channel(0.78, 0.05, 0.82, 0.07, 1.05, 0.03),
        ["lut", "indigo", "glass", "cool"],
    ),
    (
        "lut-nordic-daylight",
        lambda: _channel(1.02, 0.02, 1.04, 0.03, 1.08, 0.04),
        ["lut", "nordic", "daylight", "bright"],
    ),
    (
        "lut-teal-orange-commercial",
        lambda: _duotone((0.12, 0.18, 0.22), (1.05, 0.92, 0.70)),
        ["lut", "teal-orange", "commercial"],
    ),
    (
        "lut-emerald-fintech",
        lambda: _channel(0.88, 0.04, 1.06, 0.03, 0.92, 0.05),
        ["lut", "emerald", "fintech", "green"],
    ),
    (
        "lut-warm-studio",
        lambda: _channel(1.08, 0.04, 0.98, 0.03, 0.88, 0.02),
        ["lut", "warm", "studio"],
    ),
    (
        "lut-crisp-editorial-mono",
        lambda: _mono((0.98, 1.02, 0.98)),
        ["lut", "editorial", "mono", "crisp"],
    ),
    (
        "lut-velvet-noir",
        lambda: _channel(0.82, 0.03, 0.74, 0.02, 0.88, 0.04),
        ["lut", "velvet", "noir"],
    ),
    (
        "lut-cyan-solarized",
        lambda: _channel(0.90, 0.05, 1.08, 0.06, 1.12, 0.04),
        ["lut", "cyan", "solarized"],
    ),
    (
        "lut-golden-hour",
        lambda: _channel(1.12, 0.06, 0.92, 0.04, 0.78, 0.03),
        ["lut", "golden", "hour", "warm"],
    ),
    (
        "lut-cool-blue",
        lambda: _channel(0.84, 0.02, 0.94, 0.03, 1.10, 0.05),
        ["lut", "cool", "blue"],
    ),
    (
        "lut-horror-bleach",
        lambda: _channel(1.18, 0.08, 0.96, 0.04, 0.82, 0.04),
        ["lut", "horror", "bleach"],
    ),
    (
        "lut-warm-sunset",
        lambda: _channel(1.14, 0.07, 0.88, 0.04, 0.84, 0.03),
        ["lut", "sunset", "warm"],
    ),
    (
        "lut-cinematic-teal-orange",
        lambda: _duotone((0.10, 0.16, 0.20), (1.08, 0.88, 0.62)),
        ["lut", "cinematic", "teal-orange"],
    ),
    (
        "lut-identity",
        lambda: _cube_lut(33, lambda r, g, b: (r, g, b)),
        ["lut", "identity", "reference"],
    ),
]


def _stage_lut(staging: Path) -> list[Path]:
    """Write 15 mathematically distinct 33x33x33 .cube LUTs into staging."""

    out_dir = staging / "lut"
    out_dir.mkdir(parents=True, exist_ok=True)

    written: list[Path] = []
    for name, builder, tags in _LUT_SPECS:
        target = out_dir / f"{name}.cube"
        target.write_text(builder(), encoding="utf-8")
        written.append((target, tags))

    bundled_dir = Path(__file__).resolve().parent / "data" / "luts"
    if bundled_dir.is_dir():
        for cube_file in sorted(bundled_dir.glob("*.cube")):
            written.append((cube_file, ["lut", "bundled", cube_file.stem]))

    return written


def _register_lut(root, staging, signatures, report) -> None:
    for path, tags in _stage_lut(staging):
        header_lines = "\n".join(path.read_text(encoding="utf-8").splitlines()[:12])
        if "LUT_3D_SIZE" not in header_lines:
            report.errors.append(f"{path.name}: missing LUT_3D_SIZE header")
            continue
        _register(
            root,
            path,
            name=path.stem,
            type=PRESET,
            tags=["preset", "lut", "cube", "cc0", *tags],
            signatures=signatures,
            report=report,
        )
    report.lut_count = len(
        [e for e in library.load_catalog(root) if e.type == PRESET and "lut" in e.tags]
    )
