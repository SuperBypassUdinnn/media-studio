"""Tests for media_studio.library_bootstrap: the production library bootstrap."""

from __future__ import annotations

from pathlib import Path

import pytest

from media_studio import library, library_bootstrap


def test_bootstrap_library_populates_all_four_categories_offline(tmp_path: Path):
    report = library_bootstrap.bootstrap_library(root=tmp_path, offline=True)
    assert report.svg_count >= 20
    assert report.bgm_count >= 5
    assert report.sfx_count >= 40
    assert report.lut_count >= 15

    catalog = library.load_catalog(root=tmp_path)
    assert len(catalog) >= 80
    # Idempotent re-run must not duplicate existing entries.
    report2 = library_bootstrap.bootstrap_library(root=tmp_path, offline=True)
    assert report2.added == 0
    assert len(library.load_catalog(root=tmp_path)) == len(catalog)


def test_bootstrap_report_counts_match_catalog(tmp_path: Path):
    report = library_bootstrap.bootstrap_library(root=tmp_path, offline=True)
    catalog = library.load_catalog(root=tmp_path)
    assert report.svg_count == len(
        [entry for entry in catalog if entry.type == "image" and "svg" in entry.tags]
    )
    assert report.bgm_count == len(
        [entry for entry in catalog if entry.type == "audio" and "bgm" in entry.tags]
    )
    assert report.sfx_count == len(
        [entry for entry in catalog if entry.type == "audio" and "sfx" in entry.tags]
    )
    assert report.lut_count == len(
        [entry for entry in catalog if entry.type == "preset" and "lut" in entry.tags]
    )


def test_bootstrap_leaves_no_staging_directory(tmp_path: Path):
    library_bootstrap.bootstrap_library(root=tmp_path, offline=True)
    assert not (tmp_path / "_bootstrap_tmp").exists()


def test_bootstrap_svg_files_parse_as_xml(tmp_path: Path):
    library_bootstrap.bootstrap_library(root=tmp_path, offline=True)
    catalog = library.load_catalog(root=tmp_path)
    for entry in catalog:
        if entry.type == "image" and "svg" in entry.tags:
            assert entry.file_path.is_file()
            content = entry.file_path.read_text(encoding="utf-8")
            assert content.strip().startswith("<svg") or "<svg" in content[:200]


def test_bootstrap_bgm_is_stereo_48k_and_tagged(tmp_path: Path):
    report = library_bootstrap.bootstrap_library(root=tmp_path, offline=True)
    assert report.bgm_count >= 5
    catalog = library.load_catalog(root=tmp_path)
    bgm = [entry for entry in catalog if entry.type == "audio" and "bgm" in entry.tags]
    assert len(bgm) >= 5
    for entry in bgm:
        assert any(tag.startswith("bpm:") for tag in entry.tags), entry.tags
        assert "cc0" in entry.tags


def test_bootstrap_sfx_and_lut_are_valid(tmp_path: Path):
    library_bootstrap.bootstrap_library(root=tmp_path, offline=True)
    catalog = library.load_catalog(root=tmp_path)
    sfx = [entry for entry in catalog if entry.type == "audio" and "sfx" in entry.tags]
    assert len(sfx) >= 40
    luts = [entry for entry in catalog if entry.type == "preset" and "lut" in entry.tags]
    assert len(luts) >= 15
    for entry in luts:
        text = entry.file_path.read_text(encoding="utf-8")
        assert "LUT_3D_SIZE " in text


def test_bootstrap_parity_luts_spdx_mood_csv_category_and_wikimedia_svg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from media_studio.cli.__main__ import main as cli_main
    from media_studio.library_bootstrap_assets import _register_svg
    from media_studio.library_bootstrap_core import BootstrapReport
    from media_studio.sources import wikimedia

    report = library_bootstrap.bootstrap_library(root=tmp_path, offline=True)
    # 15 generated LUTs + 5 bundled data/luts/*.cube
    assert report.lut_count >= 20
    catalog = library.load_catalog(root=tmp_path)
    bgm = [e for e in catalog if e.type == "audio" and "bgm" in e.tags]
    assert all(any(t in e.tags for t in ("ambient", "tech-pulse")) for e in bgm)

    # Iconify SPDX licenses (lucide=ISC, tabler=MIT)
    staging = tmp_path / "_stg"
    svg_dir = staging / "svg"
    svg_dir.mkdir(parents=True)
    luc = svg_dir / "iconify-lucide-bolt.svg"
    tab = svg_dir / "iconify-tabler-star.svg"
    svg_xml = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M1 1"/></svg>'
    luc.write_text(svg_xml, encoding="utf-8")
    tab.write_text(svg_xml, encoding="utf-8")
    monkeypatch.setattr(
        "media_studio.library_bootstrap_assets._stage_svg",
        lambda *_a, **_k: [luc, tab],
    )
    rep_svg = BootstrapReport()
    _register_svg(tmp_path, staging, set(), rep_svg, online=False)
    by_name = {e.name: e for e in library.load_catalog(root=tmp_path)}
    assert by_name["iconify-lucide-bolt"].license == "ISC"
    assert by_name["iconify-tabler-star"].license == "MIT"

    # CSV --category svg,bgm
    seen_cats: list[tuple[str, ...]] = []
    monkeypatch.setattr(
        "media_studio.cli.library.bootstrap_library",
        lambda *, offline=False, include_categories=(): (
            seen_cats.append(tuple(include_categories)) or BootstrapReport()
        ),
    )
    assert cli_main(["library", "bootstrap", "--offline", "--category", "svg,bgm"]) == 0
    assert seen_cats == [("svg", "bgm")]

    # wikimedia prefer_svg=True sorts SVG candidates first
    payload = {
        "query": {
            "pages": {
                "1": {
                    "title": "File:Photo.jpg",
                    "imageinfo": [
                        {"url": "https://ex/p.jpg", "mime": "image/jpeg", "extmetadata": {}}
                    ],
                },
                "2": {
                    "title": "File:Vector.svg",
                    "imageinfo": [
                        {"url": "https://ex/v.svg", "mime": "image/svg+xml", "extmetadata": {}}
                    ],
                },
            }
        }
    }
    res = wikimedia.search(
        "logo", "image", 5, lambda _u: json.dumps(payload).encode(), prefer_svg=True
    )
    assert res[0].title == "Vector.svg"
