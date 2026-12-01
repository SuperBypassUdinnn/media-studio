"""SVG-first asset acquisition with trace fallback.

Purpose
  Provide a single entry point, ``acquire_svg_asset``, that resolves a free,
  SVG-suitable asset for a query through a four-step ladder: local library,
  external SVG, external PNG plus optional trace, and generative fallback.
  The result is always an ``SvgAcquireResult`` carrying the local path,
  format, source, and tracing flag so callers can commit to vector or raster
  output without repeating discovery logic.

Data & Logic Flow
  1. Query the local library with ``type="image"`` and ``tags=["svg"]``; on a
     hit copy the referenced file into ``dest_dir`` and return ``source="library"``.
  2. Otherwise run an external SVG search (``iconify`` / ``wikimedia`` via
     ``search.run_search(..., kind="svg", prefer_svg=True)``); download the top
     candidate whose URL ends in ``.svg`` into ``dest_dir`` and return
     ``source="external_svg"``.
  3. Otherwise run an external PNG search (``search.run_search(..., kind="image")``);
     download the PNG, remove the background when needed, and trace with
     ``svg_kit.trace(..., engine="vtracer", mode="color")``.  When
     ``preserve_raster=True`` return the clean RGBA PNG untraced; when traced
     output exceeds the complexity guard (> 128 quantized colors and not forced)
     return the clean RGBA PNG instead.
  4. Last resort, when ``allow_gen_fallback=True``: generate a solid
     ``#00FF00`` PNG via ``gen.pipeline.generate_asset(kind="image", ...)``,
     strip the solid background, trace it, and return
     ``source="google_flow+vtracer"``.

Key Components
  - ``SvgAcquireResult``: dataclass with ``path`` (Path), ``format`` (str),
    ``source`` (str), ``traced`` (bool).
  - ``acquire_svg_asset(query, dest_dir, *, allow_gen_fallback=True,
    preserve_raster=False, library_root=LIBRARY_ROOT)``: the four-step ladder.
  - ``_fetch_external_svg(query, dest_dir)``: external SVG candidate download.
  - ``_fetch_external_png(query, dest_dir)``: external PNG candidate download.
  - ``_generate_solid_png(query, dest_dir)``: generative solid-bg PNG last resort.
  - ``_clean_rgba_png`` / ``_remove_solid_background``: raster cleanup helpers.
  - ``_complexity_ok(path)``: > 128 quantized colors guard.
"""

from __future__ import annotations

import re
import subprocess
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image

from . import search
from .cutout import remove_background
from .gen.base import GenRequest
from .gen.pipeline import generate_asset
from .library import LIBRARY_ROOT, search_assets
from .svg_kit import trace

SVG_FORMAT = "svg"
PNG_FORMAT = "png"

MAX_TRACE_COLORS = 128
SOLID_BACKGROUND_HEX = "#00FF00"

_SVG_KIND = "svg"
_IMAGE_KIND = "image"


@dataclass
class SvgAcquireResult:
    """Outcome of one :func:`acquire_svg_asset` call."""

    path: Path
    format: str
    source: str
    traced: bool


def acquire_svg_asset(
    query: str,
    dest_dir: Path,
    *,
    allow_gen_fallback: bool = True,
    preserve_raster: bool = False,
    library_root: Path = LIBRARY_ROOT,
) -> SvgAcquireResult:
    """Resolve an SVG-suitable asset for ``query`` through a four-step ladder.

    Args:
        query: free-text description of the wanted asset.
        dest_dir: directory where the resolved asset is written.
        allow_gen_fallback: when true, the generative solid-background PNG is
            used as the last resort before reporting failure.
        preserve_raster: when true, an externally sourced PNG is returned as a
            clean RGBA PNG without tracing.
        library_root: root of the local asset library searched in step 1.

    Returns:
        An :class:`SvgAcquireResult` describing the resolved asset.

    Raises:
        SvgAcquireError: when every step of the ladder fails.
    """

    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)

    # Step 1 & Step 2: SVG-first lookup (skipped when caller explicitly wants raster PNG).
    if not preserve_raster:
        hits = search_assets(query=query, type=_IMAGE_KIND, tags=["svg"], root=library_root)
        for hit in hits:
            copied = _copy_into(dest_dir, hit.file_path)
            if copied is not None:
                return SvgAcquireResult(
                    path=copied, format=SVG_FORMAT, source="library", traced=False
                )

        svg_result = _fetch_external_svg(query, dest_dir)
        if svg_result is not None:
            svg_path, _source = svg_result
            return SvgAcquireResult(
                path=svg_path, format=SVG_FORMAT, source="external_svg", traced=False
            )

    # Step 3: external PNG search -> optional background strip + trace.
    png_result = _fetch_external_png(query, dest_dir)
    if png_result is not None:
        png_path, _source = png_result
        if preserve_raster:
            cleaned = _clean_rgba_png(png_path, dest_dir)
            return SvgAcquireResult(
                path=cleaned, format=PNG_FORMAT, source="external_png", traced=False
            )
        stripped = _remove_solid_background(png_path, dest_dir)
        traced_result = _try_trace(stripped, dest_dir, force=False)
        if traced_result is not None:
            return traced_result
        cleaned = _clean_rgba_png(png_path, dest_dir)
        return SvgAcquireResult(
            path=cleaned, format=PNG_FORMAT, source="external_png", traced=False
        )

    # Step 4: generative fallback (solid #00FF00 background -> strip -> trace).
    if allow_gen_fallback:
        solid_png = _generate_solid_png(query, dest_dir)
        if solid_png is not None:
            stripped = _remove_solid_background(solid_png, dest_dir)
            traced_result = _try_trace(stripped, dest_dir, force=True)
            if traced_result is not None:
                return SvgAcquireResult(
                    path=traced_result.path,
                    format=SVG_FORMAT,
                    source="google_flow+vtracer",
                    traced=True,
                )
            cleaned = _clean_rgba_png(stripped, dest_dir)
            return SvgAcquireResult(
                path=cleaned,
                format=PNG_FORMAT,
                source="google_flow+vtracer",
                traced=False,
            )

    raise SvgAcquireError(f"no SVG-suitable asset resolved for query {query!r}")


def _fetch_external_svg(query: str, dest_dir: Path) -> tuple[Path, str] | None:
    """Download the top ranked external SVG candidate, or None when none is usable."""

    try:
        outcome = search.run_search(query, _SVG_KIND, prefer_svg=True)
    except search.SearchError:
        return None
    if not outcome or not outcome.candidates:
        return None
    for candidate in outcome.candidates:
        url = getattr(candidate, "download_url", None)
        if not url:
            continue
        mime = str(getattr(candidate, "extra", {}).get("mime", "")).lower()
        is_svg = mime == "image/svg+xml" or urlparse(url).path.lower().endswith(".svg")
        if is_svg:
            path = _download(url, dest_dir, default_ext=".svg")
            if path is not None:
                return (path, "external_svg")
    return None


def _fetch_external_png(query: str, dest_dir: Path) -> tuple[Path, str] | None:
    """Download the top ranked external PNG/image candidate, or None when none is usable."""

    try:
        outcome = search.run_search(query, _IMAGE_KIND)
    except search.SearchError:
        return None
    if not outcome or not outcome.candidates:
        return None
    for candidate in outcome.candidates:
        url = getattr(candidate, "download_url", None)
        if not url:
            continue
        mime = str(getattr(candidate, "extra", {}).get("mime", "")).lower()
        if mime == "image/svg+xml" or urlparse(url).path.lower().endswith(".svg"):
            continue
        path = _download(url, dest_dir, default_ext=".png")
        if path is not None:
            return (path, "external_png")
    return None


def _generate_solid_png(query: str, dest_dir: Path) -> Path | None:
    """Generate a solid #00FF00 background PNG as the last-resort generative asset."""

    output = dest_dir / f"{_slug(query)}.solid.png"
    try:
        generate_asset(
            GenRequest(
                kind=_IMAGE_KIND,
                prompt=(
                    f"{query}, flat vector icon on pure solid {SOLID_BACKGROUND_HEX} "
                    "background, centered, no text"
                ),
                size="1024x1024",
            ),
            output=output,
            preferred_provider="google_flow",
            allow_keyless=False,
        )
    except Exception:
        return None
    return output if output.is_file() else None


def _try_trace(source: Path, dest_dir: Path, *, force: bool) -> SvgAcquireResult | None:
    """Trace one raster into SVG, honoring the complexity guard unless forced."""

    output = dest_dir / f"{source.stem}.traced.svg"
    try:
        result = trace(source, output, engine="vtracer", mode="color")
    except Exception:
        return None
    if not force and not _complexity_ok(output):
        return None
    return SvgAcquireResult(
        path=result.svg_path, format=SVG_FORMAT, source="external_png+vtracer", traced=True
    )


def _complexity_ok(svg_path: Path) -> bool:
    """Return False when the traced SVG exceeds the 128-color complexity guard.

    Fails closed: when color measurement cannot be performed at all, the
    traced output is treated as too complex (returns ``False``) so a clean
    RGBA PNG is emitted instead of bloated path soup.
    """

    colours = _quantized_colours_count(svg_path)
    if colours is None:
        return False
    return colours <= MAX_TRACE_COLORS


def _quantized_colours_count(svg_path: Path) -> int | None:
    """Count quantized colours in a rasterised rendering of ``svg_path``.

    Uses ImageMagick when available, falling back to Pillow's
    ``getcolors(maxcolors=129)`` which returns ``None`` once more than 128
    distinct colours are present. Returns ``None`` when measurement fails.
    """

    png = svg_path.with_suffix(".complexity.png")
    try:
        subprocess.run(
            ["magick", str(svg_path), str(png)],
            check=True,
            capture_output=True,
        )
        txt = subprocess.run(
            ["magick", str(png), "-unique-colors", "txt:-"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        colours = {
            m.group(1).lower()
            for line in txt.splitlines()
            if (m := re.search(r"#([0-9a-fA-F]{6})", line))
        }
        return len(colours)
    except (OSError, subprocess.CalledProcessError):
        # ImageMagick unavailable or failed: fall back to Pillow.
        pass
    finally:
        png.unlink(missing_ok=True)

    if svg_path.suffix.lower() == ".svg":
        return None
    try:
        image = Image.open(svg_path).convert("RGB")
        counted = image.getcolors(maxcolors=MAX_TRACE_COLORS + 1)
    except (OSError, ValueError):
        return None
    if counted is None:
        # More than MAX_TRACE_COLORS distinct colours present.
        return MAX_TRACE_COLORS + 1
    return len(counted)


def _clean_rgba_png(source: Path, dest_dir: Path) -> Path:
    """Return a clean RGBA PNG copy of ``source`` in ``dest_dir``."""

    image = Image.open(source).convert("RGBA")
    destination = dest_dir / f"{source.stem}.clean.png"
    image.save(destination, format="PNG")
    return destination


def _remove_solid_background(source: Path, dest_dir: Path) -> Path:
    """Strip a solid background from ``source`` and return an RGBA PNG.

    Prefers AI segmentation (``cutout.remove_background``); when that is
    unavailable, falls back to chroma keying against the detected solid
    background (the corner pixel, or ``#00FF00``) with a modest tolerance
    so generative solid-bg PNGs still strip before tracing.
    """

    try:
        result = remove_background(source)
        destination = dest_dir / f"{source.stem}.nobg.png"
        image = Image.open(result.destination).convert("RGBA")
        image.save(destination, format="PNG")
        return destination
    except Exception:
        pass

    try:
        image = Image.open(source).convert("RGBA")
        width, height = image.size
        corner = image.getpixel((0, 0))
        target = tuple(corner[:3]) if corner[3] > 0 else (0, 255, 0)
        tolerance = 40
        pixels = image.load()
        for y in range(height):
            for x in range(width):
                r, g, b, _a = pixels[x, y]
                if (
                    abs(r - target[0]) <= tolerance
                    and abs(g - target[1]) <= tolerance
                    and abs(b - target[2]) <= tolerance
                ):
                    pixels[x, y] = (r, g, b, 0)
        destination = dest_dir / f"{source.stem}.nobg.png"
        image.save(destination, format="PNG")
        return destination
    except Exception:
        return _clean_rgba_png(source, dest_dir)


def _copy_into(dest_dir: Path, source: Path) -> Path | None:
    """Copy ``source`` into ``dest_dir`` preserving its name, or None on failure."""

    try:
        destination = dest_dir / source.name
        if not destination.exists():
            destination.write_bytes(Path(source).read_bytes())
        return destination if destination.is_file() else None
    except OSError:
        return None


def _download(url: str, dest_dir: Path, *, default_ext: str = "") -> Path | None:
    """Download one URL into ``dest_dir`` preserving its file extension, or None on failure."""

    try:
        url_path = urlparse(url).path
        suffix = Path(url_path).suffix.lower()
        if suffix not in {".svg", ".png", ".jpg", ".jpeg", ".webp"}:
            suffix = default_ext
        stem = _slug(
            url_path[: -len(suffix)] if suffix and url_path.lower().endswith(suffix) else url
        )
        destination = dest_dir / f"{stem}{suffix}"
        with urllib.request.urlopen(url, timeout=45) as response:
            data = response.read()
        destination.write_bytes(data)
        return destination if destination.is_file() else None
    except Exception:
        return None


def _slug(text: str) -> str:
    """Derive a filesystem-safe slug from arbitrary text."""

    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "asset"


class SvgAcquireError(RuntimeError):
    """Raised when the SVG acquisition ladder cannot resolve an asset."""
