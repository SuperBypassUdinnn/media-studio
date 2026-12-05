"""Two-stage raster-to-SVG vectorizer with colour-quantized layers.

Purpose:
    Converts raster artwork into layered SVGs using quantized colour masks
    and ``vtracer`` / ``potrace`` path extraction.

Data & Logic Flow:
    Input raster -> ``_quantized_colours`` -> per-colour tracing ->
    ``_group_paths_by_fill`` -> ``TraceResult``.

Key Components:
    - ``TraceResult`` / ``trace``
    - ``_quantized_colours`` / ``_group_paths_by_fill``
"""

from __future__ import annotations

import hashlib
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from .svg_paths import SvgError, write_svg

_VECTOR_INSTALL_HINT = "uv pip install -e '.[vector]'"


@dataclass(frozen=True)
class TraceResult:
    """Outcome of tracing one raster to a layered SVG."""

    svg_path: Path
    input_path: Path
    engine: str
    layers: int


_VECTOR_INSTALL_HINT = "uv pip install -e '.[vector]'"


def _run(cmd: list[str], label: str) -> str:
    """Run one external tool; raise SvgError with the stderr tail on failure."""

    completed = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if completed.returncode != 0:
        tail = completed.stderr.strip()[-2000:]
        raise SvgError(f"{label} failed: {tail}")
    return completed.stdout


def _magick_size(image: Path) -> tuple[int, int]:
    """Return (width, height) of one image in pixels."""

    out = _run(["magick", "identify", "-format", "%w %h", str(image)], "magick identify")
    width, height = out.split()
    return int(width), int(height)


def _magick_preprocess(
    source: Path, intermediate: Path, *, flatten_bg: str | None, fill_holes: int, despeckle: int
) -> None:
    """Flatten alpha, close holes, despeckle; keep the intermediate for stage 2."""

    cmd = ["magick", str(source)]
    if flatten_bg is not None:
        cmd += ["-background", flatten_bg, "-flatten", "-define", "png:color-type=6"]
    if fill_holes and fill_holes > 0:
        cmd += ["-morphology", "Close", f"disk:{fill_holes}"]
    if despeckle and despeckle > 0:
        cmd += ["-morphology", "Open", f"disk:{despeckle}"]
    cmd.append(str(intermediate))
    _run(cmd, "magick preprocess")


def _lower_hex(color: str) -> str:
    """Normalise one colour to lowercase #rrggbb."""

    color = color.strip().lstrip("#")
    if len(color) == 3:
        color = "".join(ch * 2 for ch in color)
    return f"#{color.lower():06s}"


def _normalise_fill(value: str) -> str:
    """Lowercase hex fills (vtracer emits uppercase); leave named/none/url paints alone."""

    if re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        return value.lower()
    if re.fullmatch(r"#[0-9a-fA-F]{3}", value):
        return _lower_hex(value)
    return value


def _svg_header(engine: str, params: str, source_sha: str) -> str:
    """Header comment text recording engine, parameters, and source hash."""

    return f"traced with {engine}, {params}; source sha256={source_sha}"


def _potrace_path_d(pbm: Path) -> str:
    """Trace one PBM mask with potrace, return the concatenated path data."""

    svg_text = _run(["potrace", str(pbm), "-s", "-o", "-"], "potrace")
    root = ElementTree.fromstring(svg_text)
    parts: list[str] = []
    for path in root.iter():
        tag = path.tag
        if "}" in tag:
            tag = tag.split("}", 1)[1]
        if tag == "path" and path.get("d"):
            parts.append(path.get("d"))
    return " ".join(parts)


def _quantized_colours(image: Path, colors: int) -> list[tuple[float, str]]:
    """Quantise to ``colors`` and return [(area_percent, #rrggbb), ...]."""

    quantized = image.with_suffix(".quantized.png")
    _run(
        ["magick", str(image), "+dither", "-colors", str(colors), str(quantized)], "magick quantize"
    )
    txt = _run(["magick", str(quantized), "-unique-colors", "txt:-"], "magick unique-colors")
    colours: list[tuple[float, str]] = []
    seen: set[str] = set()
    for line in txt.splitlines():
        m = re.search(r"#([0-9a-fA-F]{6})(?:[0-9a-fA-F]{2})?", line)
        if not m:
            continue
        fill = _lower_hex(m.group(1))
        if fill in seen:
            continue
        seen.add(fill)
        pct = _run(
            [
                "magick",
                str(quantized),
                "-fill",
                "white",
                "+opaque",
                fill,
                "-fill",
                "black",
                "-opaque",
                fill,
                "-format",
                "%[fx:100*(1-mean)]",
                "info:",
            ],
            "magick colour-area",
        )
        try:
            area = float(pct)
        except ValueError:
            area = 0.0
        colours.append((area, fill))
    quantized.unlink(missing_ok=True)
    colours.sort(key=lambda item: item[0], reverse=True)
    return colours


def _normalise_potrace_svg(svg_text: str, source_w: int, source_h: int, header: str) -> str:
    """Inject header comment and size into a potrace/vtracer SVG root."""

    root = ElementTree.fromstring(svg_text)
    root.set("width", str(source_w))
    root.set("height", str(source_h))
    root.set("viewBox", f"0 0 {source_w} {source_h}")
    comment = ElementTree.Comment(header)
    root.insert(0, comment)
    return ElementTree.tostring(root, encoding="unicode")


def _tag_of(element: ElementTree.Element) -> str:
    """Return an element's local tag name, stripping any namespace prefix."""

    tag = element.tag
    if not isinstance(tag, str):  # comments and processing instructions
        return ""
    if "}" in tag:
        tag = tag.split("}", 1)[1]
    return tag


def _group_paths_by_fill(svg_text: str) -> str:
    """Wrap consecutive same-fill ``<path>`` elements in ``trace-layer-N`` groups.

    Paths are visited in document order; each run of adjacent paths sharing a fill
    becomes one group, numbered from 1 (painter order: the first group is layer 1).
    The group carries the shared fill as its own ``fill`` attribute. Returns the SVG
    text with bare paths replaced by the groups, leaving the header comment and root
    attributes intact.
    """

    parser = ElementTree.XMLParser(target=ElementTree.TreeBuilder(insert_comments=True))
    root = ElementTree.fromstring(svg_text, parser=parser)
    ns = ""
    if "}" in root.tag:
        ns = root.tag.split("}", 1)[0] + "}"
    paths = [element for element in list(root) if _tag_of(element) == "path"]
    if not paths:
        return svg_text
    for element in paths:
        root.remove(element)
    layer = 0
    index = 0
    while index < len(paths):
        fill = _normalise_fill(str(paths[index].get("fill", "none")))
        group = ElementTree.Element(f"{ns}g")
        layer += 1
        group.set("id", f"trace-layer-{layer}")
        group.set("fill", fill)
        while index < len(paths) and _normalise_fill(str(paths[index].get("fill", "none"))) == fill:
            group.append(paths[index])
            index += 1
        root.append(group)
    return ElementTree.tostring(root, encoding="unicode")


def _source_sha(source: Path) -> str:
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    return digest[:16]


def trace(
    source: Path,
    out: Path,
    *,
    engine: str = "auto",
    mode: str = "color",
    colors: int = 6,
    threshold: int = 50,
    flatten_bg: str | None = None,
    fill_holes: int = 0,
    despeckle: int = 0,
) -> TraceResult:
    """Trace one raster image into a layered SVG.

    Stage 1 of the svg helper suite. ``engine`` selects ``vtracer`` (when
    importable) or ``potrace``; ``auto`` prefers vtracer and falls back to
    potrace. The preprocessed intermediate is kept as
    ``<out stem>.trace-input.png``.
    """

    source = Path(source)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    intermediate = out.with_suffix(".trace-input.png")
    _magick_preprocess(
        source,
        intermediate,
        flatten_bg=flatten_bg,
        fill_holes=fill_holes,
        despeckle=despeckle,
    )
    source_w, source_h = _magick_size(intermediate)
    source_sha = _source_sha(source)

    def _build_vtracer() -> TraceResult:
        try:
            import vtracer
        except ImportError:
            raise SvgError(
                "vtracer is not installed; install the optional 'vector' extra: "
                f"{_VECTOR_INSTALL_HINT}"
            ) from None
        colormode = "color" if mode == "color" else "binary"
        precision = max(1, min(colors, 256))
        speckle = despeckle if despeckle > 0 else 1
        if hasattr(vtracer, "convert_image_to_svg_py"):
            vtracer.convert_image_to_svg_py(
                str(intermediate),
                str(out),
                colormode=colormode,
                color_precision=precision,
                filter_speckle=speckle,
            )
        else:
            cfg = vtracer.Config(
                clustering="color-cluster" if mode == "color" else "bw",
                color_precision=precision,
                filter_speckle=speckle,
            )
            cfg.convert_file(str(intermediate), str(out))
        svg_text = out.read_text(encoding="utf-8")
        svg_text = _normalise_potrace_svg(
            svg_text,
            source_w,
            source_h,
            _svg_header("vtracer", f"mode={mode},colors={colors}", source_sha),
        )
        svg_text = _group_paths_by_fill(svg_text)
        out.write_text(svg_text, encoding="utf-8")
        layers = svg_text.count('<g id="trace-layer-')
        return TraceResult(svg_path=out, input_path=intermediate, engine="vtracer", layers=layers)

    def _build_potrace() -> TraceResult:
        if mode == "color":
            return _build_potrace_color()
        return _build_potrace_bw()

    def _build_potrace_bw() -> TraceResult:
        pbm = out.with_suffix(".trace-bw.pbm")
        _run(
            ["magick", str(intermediate), "-threshold", f"{threshold}%", str(pbm)],
            "magick threshold",
        )
        d = _potrace_path_d(pbm)
        pbm.unlink(missing_ok=True)
        header = _svg_header("potrace", f"mode=bw,threshold={threshold}%", source_sha)
        svg_text = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{source_w}" '
            f'height="{source_h}" viewBox="0 0 {source_w} {source_h}">'
            f"<!-- {header} -->"
            f'<g id="trace-layer-1" fill="#000000">'
            f'<path d="{d}"/></g>'
            f"</svg>"
        )
        write_svg(svg_text, out)
        return TraceResult(svg_path=out, input_path=intermediate, engine="potrace", layers=1)

    def _build_potrace_color() -> TraceResult:
        colours = _quantized_colours(intermediate, colors)
        colours.sort(key=lambda item: item[0], reverse=True)
        groups: list[str] = []
        for index, (_count, fill) in enumerate(colours, start=1):
            mask = out.with_suffix(f".trace-mask-{index}.pbm")
            _run(
                [
                    "magick",
                    str(intermediate),
                    "-fill",
                    "white",
                    "+opaque",
                    fill,
                    "-fill",
                    "black",
                    "-opaque",
                    fill,
                    str(mask),
                ],
                "magick mask",
            )
            d = _potrace_path_d(mask)
            mask.unlink(missing_ok=True)
            groups.append(f'<g id="trace-layer-{index}" fill="{fill}"><path d="{d}"/></g>')
        header = _svg_header(
            "potrace", f"mode=color,colors={colors},threshold={threshold}%", source_sha
        )
        svg_text = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{source_w}" '
            f'height="{source_h}" viewBox="0 0 {source_w} {source_h}">'
            f"<!-- {header} -->"
            f"{''.join(groups)}"
            f"</svg>"
        )
        write_svg(svg_text, out)
        return TraceResult(
            svg_path=out, input_path=intermediate, engine="potrace", layers=len(groups)
        )

    if engine == "vtracer":
        result = _build_vtracer()
    elif engine == "potrace":
        result = _build_potrace()
    else:
        try:
            import vtracer  # noqa: F401
        except ImportError:
            result = _build_potrace()
        else:
            result = _build_vtracer()
    return result
