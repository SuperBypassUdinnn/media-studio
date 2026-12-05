"""Animated branded motion backdrops, logo lockups, and real storyboard previews.

Purpose:
    Replaces slow Playwright frame-by-frame backdrops with fast FFmpeg aurora
    motion backdrops + crisp Inkscape/Pillow brand lockups, resolves brand logos
    into data URIs, and renders Gate 1 storyboard tiles from real mid-beat frames.

Data & Logic Flow:
    Project brand palette + logo -> NumPy radial aurora glow PNG + optional
    lockup PNG -> single-pass FFmpeg animated backdrop (or HTML fallback).

Key Components:
    - ``hex_luminance`` / ``adaptive_theme_for``
    - ``resolve_brand_logo`` / ``logo_to_data_uri``
    - ``render_motion_backdrop``
    - ``render_real_storyboard``
"""

from __future__ import annotations

import base64
import io
import mimetypes
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from media_studio import fonts, media, video
from media_studio.html_motion import HtmlMotionError, render_html_motion
from media_studio.manifest import Project


def hex_luminance(hex_color: str) -> float:
    """Return WCAG relative luminance in ``[0.0, 1.0]`` for a hex colour string."""

    h = hex_color.strip().lstrip("#")
    if len(h) != 6:
        return 0.05
    try:
        rgb = [int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    except ValueError:
        return 0.05

    def _lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (_lin(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def adaptive_theme_for(primary_hex: str) -> str:
    """Select ``'dark'`` or ``'light'`` card styling from brand primary luminance."""

    return "light" if hex_luminance(primary_hex) >= 0.35 else "dark"


def resolve_brand_logo(project: Project) -> Path | None:
    """Locate the project's brand logo asset if declared and present on disk."""

    for key in ("logo", "brand-logo", "brand_logo"):
        rel = project.assets.get(key)
        if rel:
            candidate = project.root / rel
            if candidate.is_file():
                return candidate
    for key, rel in project.assets.items():
        if "logo" in key.lower():
            candidate = project.root / rel
            if candidate.is_file():
                return candidate
    return None


def logo_to_data_uri(logo_path: Path | None) -> str | None:
    """Encode an SVG or raster logo file as a base64 ``data:`` URI for HTML templates."""

    if logo_path is None or not logo_path.is_file():
        return None
    suffix = logo_path.suffix.lower()
    mime = "image/svg+xml" if suffix == ".svg" else mimetypes.guess_type(logo_path.name)[0]
    if not mime:
        mime = "image/png"
    raw = logo_path.read_bytes()
    encoded = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _hex_rgb(hex_val: str, default: tuple[int, int, int]) -> tuple[int, int, int]:
    h = hex_val.strip().lstrip("#")
    if len(h) != 6:
        return default
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return default


def _build_aurora_glow_png(path: Path, *, accent: str, size: int) -> Path:
    r_c, g_c, b_c = _hex_rgb(accent, (139, 92, 246))
    dim = max(64, size)
    yy, xx = np.mgrid[0:dim, 0:dim]
    cx = (dim - 1) / 2.0
    dist2 = ((xx - cx) ** 2 + (yy - cx) ** 2) / (cx**2)
    alpha = np.clip(np.exp(-3.2 * dist2) * 145.0, 0, 255).astype(np.uint8)
    rgba = np.zeros((dim, dim, 4), dtype=np.uint8)
    rgba[..., 0] = r_c
    rgba[..., 1] = g_c
    rgba[..., 2] = b_c
    rgba[..., 3] = alpha
    Image.fromarray(rgba, mode="RGBA").save(path, format="PNG")
    return path


def _rasterize_data_uri_logo(
    logo_data_uri: str, scratch: Path, *, size_px: int
) -> Image.Image | None:
    if ";base64," not in logo_data_uri:
        return None
    header, b64_data = logo_data_uri.split(";base64,", 1)
    try:
        raw = base64.b64decode(b64_data)
    except Exception:
        return None
    if "svg" in header.lower():
        svg_path = scratch / "logo-src.svg"
        png_path = scratch / "logo-src.png"
        svg_path.write_bytes(raw)
        completed = fonts.run_inkscape(
            [
                "--export-type=png",
                f"--export-filename={png_path}",
                f"--export-width={size_px}",
                str(svg_path),
            ],
            destination=png_path,
            environment=None,
        )
        if completed.returncode == 0 and png_path.is_file():
            return Image.open(png_path).convert("RGBA")
        return None
    try:
        img = Image.open(io.BytesIO(raw)).convert("RGBA")
        img.thumbnail((size_px, size_px))
        return img
    except Exception:
        return None


def _build_lockup_png(
    path: Path,
    *,
    scratch: Path,
    beat_kind: str,
    logo_data_uri: str | None,
    brand_title: str,
    accent: str,
    ink: str,
    theme: str,
    canvas_min: int,
) -> Path | None:
    if beat_kind not in ("hook", "cta") or (not logo_data_uri and not brand_title):
        return None

    is_cta = beat_kind == "cta"
    icon_px = round(canvas_min * (0.11 if is_cta else 0.045))
    logo_img = (
        _rasterize_data_uri_logo(logo_data_uri, scratch, size_px=icon_px) if logo_data_uri else None
    )
    font_size = max(18, round(canvas_min * (0.044 if is_cta else 0.026)))
    try:
        font = ImageFont.truetype("/usr/share/fonts/TTF/DejaVuSans-Bold.ttf", font_size)
    except OSError:
        font = ImageFont.load_default()

    r_a, g_a, b_a = _hex_rgb(accent, (139, 92, 246))
    r_i, g_i, b_i = _hex_rgb(ink, (248, 250, 252))
    fill_bg = (255, 255, 255, 225) if theme == "light" else (15, 23, 42, 205)
    text_col = (15, 23, 42, 255) if theme == "light" else (r_i, g_i, b_i, 255)
    border_col = (r_a, g_a, b_a, 165)

    dummy = Image.new("RGBA", (10, 10))
    d = ImageDraw.Draw(dummy)
    bbox = d.textbbox((0, 0), brand_title, font=font) if brand_title else (0, 0, 0, 0)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]

    if is_cta:
        pad_x, pad_y, gap = (
            round(canvas_min * 0.04),
            round(canvas_min * 0.03),
            round(canvas_min * 0.02),
        )
        iw = logo_img.width if logo_img else 0
        ih = logo_img.height if logo_img else 0
        w = max(iw, tw) + pad_x * 2
        h = ih + (gap if logo_img and brand_title else 0) + th + pad_y * 2
        card = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        cd = ImageDraw.Draw(card)
        cd.rounded_rectangle(
            [0, 0, w - 1, h - 1],
            radius=round(canvas_min * 0.03),
            fill=fill_bg,
            outline=border_col,
            width=2,
        )
        y_cur = pad_y
        if logo_img:
            card.paste(logo_img, ((w - iw) // 2, y_cur), logo_img)
            y_cur += ih + gap
        if brand_title:
            cd.text(
                ((w - tw) // 2 - bbox[0], y_cur - bbox[1]), brand_title, font=font, fill=text_col
            )
    else:
        pad_x, pad_y, gap = (
            round(canvas_min * 0.024),
            round(canvas_min * 0.012),
            round(canvas_min * 0.014),
        )
        iw = logo_img.width if logo_img else 0
        ih = logo_img.height if logo_img else 0
        w = iw + (gap if logo_img and brand_title else 0) + tw + pad_x * 2
        h = max(ih, th) + pad_y * 2
        card = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        cd = ImageDraw.Draw(card)
        cd.rounded_rectangle(
            [0, 0, w - 1, h - 1], radius=h // 2, fill=fill_bg, outline=border_col, width=2
        )
        x_cur = pad_x
        if logo_img:
            card.paste(logo_img, (x_cur, (h - ih) // 2), logo_img)
            x_cur += iw + gap
        if brand_title:
            cd.text(
                (x_cur - bbox[0], (h - th) // 2 - bbox[1]), brand_title, font=font, fill=text_col
            )

    card.save(path, format="PNG")
    return path


def _ffmpeg_animated_backdrop(
    output: Path,
    *,
    primary: str,
    secondary: str,
    accent: str,
    ink: str = "#F8FAFC",
    width: int,
    height: int,
    duration: float,
    fps: int,
    beat_kind: str = "hook",
    logo_data_uri: str | None = None,
    brand_title: str = "",
) -> Path:
    def _clean(hex_val: str, default: str) -> str:
        c = hex_val.strip().lstrip("#")
        return c if len(c) == 6 else default

    p_col = _clean(primary, "080b11")
    s_col = _clean(secondary, "1e293b")
    a_col = _clean(accent, "8b5cf6")
    theme = adaptive_theme_for(primary)
    canvas_min = min(width, height)

    with tempfile.TemporaryDirectory(prefix="ms-bg-") as tmp:
        scratch = Path(tmp)
        glow_png = _build_aurora_glow_png(
            scratch / "glow.png", accent=accent, size=round(canvas_min * 0.72)
        )
        lockup_png = _build_lockup_png(
            scratch / "lockup.png",
            scratch=scratch,
            beat_kind=beat_kind,
            logo_data_uri=logo_data_uri,
            brand_title=brand_title,
            accent=accent,
            ink=ink,
            theme=theme,
            canvas_min=canvas_min,
        )

        bg_input = (
            f"gradients=s={width}x{height}:r={fps}:d={duration:.4f}:"
            f"c0=0x{p_col}:c1=0x{s_col}:c2=0x{a_col}:c3=0x{p_col}:speed=0.35"
        )
        filter_parts = [
            "[0:v]format=rgba[bg]",
            "[1:v]format=rgba[glow]",
            "[bg][glow]overlay="
            "x='(W-w)/2+sin(t*2.1)*W*0.24':y='(H-h)/2+cos(t*1.6)*H*0.20':shortest=1[lit]",
        ]
        last_label = "[lit]"
        extra_inputs: list[str] = ["-loop", "1", "-t", f"{duration:.4f}", "-i", str(glow_png)]
        if lockup_png is not None:
            extra_inputs.extend(["-loop", "1", "-t", f"{duration:.4f}", "-i", str(lockup_png)])
            y_frac = 0.20 if beat_kind == "cta" else 0.11
            filter_parts.append(
                f"{last_label}[2:v]overlay=x='(W-w)/2':y='H*{y_frac}':shortest=1[branded]"
            )
            last_label = "[branded]"

        filter_parts.append(
            f"{last_label}scale=in_range=auto:out_range=limited,format=yuv420p[outv]"
        )
        filter_complex = ";".join(filter_parts)

        def build(encoder_flags: list[str]) -> list[str]:
            return [
                media.FFMPEG,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                bg_input,
                *extra_inputs,
                "-f",
                "lavfi",
                "-i",
                f"anullsrc=r=48000:cl=stereo:d={duration:.4f}",
                "-filter_complex",
                filter_complex,
                "-map",
                "[outv]",
                "-map",
                f"{3 if lockup_png is not None else 2}:a:0",
                *encoder_flags,
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-shortest",
                str(output),
            ]

        video.run_ffmpeg_encode_with_fallback(
            build,
            output=output,
            label=f"animated backdrop {output.name}",
            fps=fps,
            is_intermediate=True,
        )
    return output


def render_motion_backdrop(
    output: Path,
    *,
    primary: str = "#080B11",
    secondary: str = "#1E293B",
    accent: str = "#8B5CF6",
    ink: str = "#F8FAFC",
    width: int = 1080,
    height: int = 1920,
    duration: float = 3.0,
    fps: int = 30,
    beat_kind: str = "hook",
    logo_data_uri: str | None = None,
    brand_title: str = "",
    use_html: bool = False,
) -> Path:
    """Render an animated branded motion backdrop MP4 (fast FFmpeg aurora by default)."""

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if use_html:
        lockup_mode = beat_kind if beat_kind in ("hook", "cta") and logo_data_uri else "none"
        theme = adaptive_theme_for(primary)
        try:
            render_html_motion(
                "promo-backdrop",
                output=output,
                params={
                    "primary": primary,
                    "secondary": secondary,
                    "accent": accent,
                    "ink": ink,
                    "theme": theme,
                    "lockup_mode": lockup_mode,
                    "logo_uri": logo_data_uri or "",
                    "brand_title": brand_title,
                },
                width=width,
                height=height,
                fps=fps,
                duration=duration,
                transparent=False,
            )
            if output.is_file() and output.stat().st_size > 0:
                return output
        except (HtmlMotionError, OSError):
            pass

    return _ffmpeg_animated_backdrop(
        output,
        primary=primary,
        secondary=secondary,
        accent=accent,
        ink=ink,
        width=width,
        height=height,
        duration=duration,
        fps=fps,
        beat_kind=beat_kind,
        logo_data_uri=logo_data_uri,
        brand_title=brand_title,
    )
