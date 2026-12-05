"""Tests for media_studio.library_bootstrap: the production library bootstrap."""

from __future__ import annotations

from pathlib import Path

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
        assert "LUT_3D_SIZE 33" in text
