"""Tests for SVG-first external sources: Iconify, Wikimedia SVG, and SVG ranking.

Everything runs offline: each client receives an injected fetcher that serves a recorded
fixture response, so parsing is pinned without touching a provider.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import media_studio.cli as cli_module
import media_studio.ledger as ledger_module
from media_studio import search
from media_studio.cli import main
from media_studio.ledger import read_sidecar
from media_studio.project import scaffold_project
from media_studio.sources import iconify, wikimedia


def test_iconify_search_parses_lucide_candidates():
    def fake_fetch(url: str) -> bytes:
        assert "api.iconify.design/search" in url
        return (
            b'{"icons":["lucide:zap","tabler:bolt"],'
            b'"collections":{"lucide":{"name":"Lucide","license":{"spdx":"ISC"}},'
            b'"tabler":{"name":"Tabler Icons","license":{"spdx":"MIT"}}}}'
        )

    items = iconify.search("zap", "svg", 5, fake_fetch)
    assert len(items) == 2
    assert items[0].source == "iconify"
    assert items[0].download_url == "https://api.iconify.design/lucide/zap.svg"
    assert items[0].license_text == "ISC"
    assert items[0].extra["mime"] == "image/svg+xml"


def test_wikimedia_svg_uses_drawing_filter():
    seen_urls = []

    def fake_fetch(url: str) -> bytes:
        seen_urls.append(url)
        return b'{"query":{"pages":{"1":{"title":"File:Bolt.svg","imageinfo":[{"url":"https://upload.wikimedia.org/bolt.svg","mime":"image/svg+xml","extmetadata":{"LicenseShortName":{"value":"CC0"}}}]}}}}'

    items = wikimedia.search("bolt", "svg", 3, fake_fetch)
    assert "filetype%3Adrawing" in seen_urls[0] or "filetype:drawing" in seen_urls[0]
    assert items[0].extra["mime"] == "image/svg+xml"


def test_rank_candidates_prefers_svg_when_prefer_svg_true():
    png = search.Candidate(
        source="wikimedia",
        identifier="1",
        title="Zap.png",
        kind="image",
        license_text="CC0-1.0",
        download_url="https://example.com/zap.png",
        extra={"mime": "image/png"},
    )
    svg = search.Candidate(
        source="iconify",
        identifier="lucide:zap",
        title="lucide zap",
        kind="svg",
        license_text="CC0-1.0",
        download_url="https://api.iconify.design/lucide/zap.svg",
        extra={"mime": "image/svg+xml"},
    )
    ranked = search.rank_candidates([png, svg], "zap", prefer_svg=True)
    assert ranked[0].source == "iconify"


def _stage_offline(monkeypatch: pytest.MonkeyPatch, payload: bytes) -> list[str]:
    fetched: list[str] = []

    class Response:
        def read(self) -> bytes:
            return payload

        def __enter__(self) -> Response:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    def opener(request: object, timeout: int | None = None) -> Response:
        fetched.append(request.full_url)  # type: ignore[attr-defined]
        assert timeout is not None
        return Response()

    real_stage = ledger_module.stage_asset

    def stage(project: object, **kwargs: object) -> object:
        kwargs["opener"] = opener
        return real_stage(project, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(cli_module, "stage_asset", stage)
    return fetched


def _stub_sparkles_svg_search(monkeypatch: pytest.MonkeyPatch) -> None:
    candidate = search.Candidate(
        source="iconify",
        identifier="tabler:sparkles",
        title="tabler sparkles",
        kind="svg",
        license_text="MIT",
        creator="Tabler Icons",
        source_page="https://icon-sets.iconify.design/tabler/sparkles/",
        download_url="https://api.iconify.design/tabler/sparkles.svg",
        extra={"mime": "image/svg+xml", "format": "svg"},
    )
    outcome = search.SearchOutcome(
        query="sparkles",
        kind="svg",
        searched_at="2026-12-01T00:00:00+00:00",
        candidates=(candidate,),
        reports=(search.SourceReport("iconify", ok=True, count=1),),
    )
    monkeypatch.setattr(cli_module, "run_search", lambda *args, **kwargs: outcome)


def test_svg_search_to_pull_with_explicit_svg_class_stages_under_design(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project_root = scaffold_project("svg-pull-explicit", root=tmp_path).path
    saved = tmp_path / "sparkles.json"
    _stub_sparkles_svg_search(monkeypatch)
    svg_bytes = b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0h10v10z"/></svg>'
    fetched = _stage_offline(monkeypatch, svg_bytes)

    search_exit = main(["assets", "search", "sparkles", "--class", "svg", "--save", str(saved)])
    capsys.readouterr()
    assert search_exit == 0
    assert saved.is_file()

    pull_exit = main(
        [
            "assets",
            "pull",
            str(project_root),
            "--search",
            str(saved),
            "--index",
            "1",
            "--class",
            "svg",
        ]
    )
    output = capsys.readouterr().out

    assert pull_exit == 0
    assert fetched == ["https://api.iconify.design/tabler/sparkles.svg"]
    assert "staged assets/design/sparkles.svg" in output
    staged_path = project_root / "assets" / "design" / "sparkles.svg"
    assert staged_path.read_bytes() == svg_bytes
    assert not (project_root / "assets" / "svg").exists()
    sidecar = read_sidecar(staged_path)
    assert sidecar["Class"] == "design"
    assert sidecar["SPDX-License-Identifier"] == "MIT"
    assert sidecar["File"] == "assets/design/sparkles.svg"


def test_svg_search_to_pull_without_class_flag_derives_design(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project_root = scaffold_project("svg-pull-derived", root=tmp_path).path
    saved = tmp_path / "sparkles.json"
    _stub_sparkles_svg_search(monkeypatch)
    svg_bytes = b'<svg xmlns="http://www.w3.org/2000/svg"><circle cx="5" cy="5" r="4"/></svg>'
    _stage_offline(monkeypatch, svg_bytes)

    assert main(["assets", "search", "sparkles", "--class", "svg", "--save", str(saved)]) == 0
    capsys.readouterr()

    pull_exit = main(["assets", "pull", str(project_root), "--search", str(saved), "--index", "1"])
    output = capsys.readouterr().out

    assert pull_exit == 0
    assert "staged assets/design/sparkles.svg" in output
    staged_path = project_root / "assets" / "design" / "sparkles.svg"
    assert staged_path.read_bytes() == svg_bytes
    assert not (project_root / "assets" / "svg").exists()
    assert read_sidecar(staged_path)["Class"] == "design"
