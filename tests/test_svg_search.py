"""Tests for SVG-first external sources: Iconify, Wikimedia SVG, and SVG ranking.

Everything runs offline: each client receives an injected fetcher that serves a recorded
fixture response, so parsing is pinned without touching a provider.
"""

from __future__ import annotations

from media_studio import search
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
