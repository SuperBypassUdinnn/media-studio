"""Tests for media_studio.svg_acquire: SVG-first acquisition ladder.

Covers the four-step ladder (library, external SVG, external PNG + trace,
generative fallback) and the raster-preservation guard.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from media_studio import svg_acquire


def test_acquire_svg_prefers_local_library_hit(tmp_path: Path):
    lib_root = tmp_path / "lib"
    src_svg = tmp_path / "spark.svg"
    src_svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        '<path d="M2 2h20v20H2z"/></svg>'
    )
    from media_studio import library

    library.register_asset(
        src_svg, name="spark-icon", type="image", tags=["svg", "spark"], root=lib_root
    )

    res = svg_acquire.acquire_svg_asset("spark", tmp_path / "out", library_root=lib_root)
    assert res.format == "svg"
    assert res.source == "library"
    assert res.traced is False
    assert res.path.suffix == ".svg"


def test_acquire_svg_preserves_raster_when_preserve_raster_true(tmp_path: Path, monkeypatch):
    png = tmp_path / "photo.png"
    Image.new("RGBA", (64, 64), (10, 20, 30, 255)).save(png)
    monkeypatch.setattr(svg_acquire, "_fetch_external_png", lambda q, d: (png, "wikimedia"))

    res = svg_acquire.acquire_svg_asset(
        "camera photo", tmp_path / "out", library_root=tmp_path / "empty", preserve_raster=True
    )
    assert res.format == "png"
    assert res.traced is False
    assert res.path.suffix == ".png"


def test_acquire_svg_traces_solid_bg_generated_png_as_last_resort(tmp_path: Path, monkeypatch):
    png = tmp_path / "gen.png"
    img = Image.new("RGBA", (64, 64), (0, 255, 0, 255))
    for x in range(20, 44):
        for y in range(20, 44):
            img.putpixel((x, y), (255, 255, 255, 255))
    img.save(png)
    monkeypatch.setattr(svg_acquire, "_fetch_external_svg", lambda q, d: None)
    monkeypatch.setattr(svg_acquire, "_fetch_external_png", lambda q, d: None)
    monkeypatch.setattr(svg_acquire, "_generate_solid_png", lambda q, d: png)

    res = svg_acquire.acquire_svg_asset(
        "shield emblem", tmp_path / "out", library_root=tmp_path / "empty"
    )
    assert res.format == "svg"
    assert res.source == "google_flow+vtracer"
    assert res.traced is True
    assert res.path.is_file() and "<svg" in res.path.read_text()


def test_acquire_svg_complex_png_returns_clean_rgba_not_svg(tmp_path: Path, monkeypatch):
    # A complex, >128-colour PNG (full-range gradient) routed through the
    # external-PNG step must degrade to a clean RGBA .png, never a traced SVG.
    png = tmp_path / "complex.png"
    img = Image.new("RGB", (64, 64))
    for x in range(64):
        for y in range(64):
            img.putpixel((x, y), (x * 4, y * 4, (x + y) * 2 % 256))
    img.save(png)

    monkeypatch.setattr(svg_acquire, "_fetch_external_svg", lambda q, d: None)
    monkeypatch.setattr(svg_acquire, "_fetch_external_png", lambda q, d: (png, "wikimedia"))
    monkeypatch.setattr(svg_acquire, "_generate_solid_png", lambda q, d: None)
    # Simulate the complexity guard rejecting the trace (too many colours).
    monkeypatch.setattr(svg_acquire, "_try_trace", lambda s, d, force=False: None)

    res = svg_acquire.acquire_svg_asset(
        "noisy texture", tmp_path / "out", library_root=tmp_path / "empty"
    )
    assert res.format == "png"
    assert res.traced is False
    assert res.path.suffix == ".png"
    assert res.path.is_file()
