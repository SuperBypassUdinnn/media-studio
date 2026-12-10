"""Iconify: keyless SVG icon search across Lucide, Tabler, Ph, Heroicons, and Solar.

Purpose: Answer ``svg`` and ``image`` searches with direct SVG download URLs from the
Iconify API, carrying each icon set's SPDX licence so the ledger can classify it.
The endpoint needs no credentials, so Iconify is a keyless source.

Data & Logic Flow:
  1. ``search()`` builds ``https://api.iconify.design/search?query=...&limit=...&prefixes=...``
     and fetches it through an injected ``fetch`` callable (tests run offline).
  2. Each ``"prefix:name"`` icon in the response becomes one ``Candidate`` whose
     ``download_url`` is ``https://api.iconify.design/<prefix>/<name>.svg``.
  3. The SPDX licence is read from ``collections[prefix].license.spdx``, defaulting to
     ``"MIT"`` when the collection omits it. ``extra`` always carries
     ``{"mime": "image/svg+xml", "format": "svg"}``.

Key Components:
  - ``NAME``: source name ``"iconify"``.
  - ``KINDS``: ``("image", "svg")``.
  - ``search(query, kind, limit, fetch)``: the client entry point returning ``list[Candidate]``.

From __future__ import annotations keeps all type hints as strings at runtime.
"""

from __future__ import annotations

from .base import Candidate, Fetcher, SourceError, build_url, fetch_json, text

NAME = "iconify"
KINDS = ("image", "svg")
SEARCH = "https://api.iconify.design/search"
ICON_URL = "https://api.iconify.design/{prefix}/{name}.svg"
DEFAULT_LICENSE = "MIT"
ICON_PREFIXES = "lucide,tabler,ph,heroicons,solar"


def search(query: str, kind: str, limit: int, fetch: Fetcher) -> list[Candidate]:
    """Search the Iconify API and map each icon set entry onto a direct SVG candidate."""

    url = build_url(
        SEARCH,
        {
            "query": query,
            "limit": min(max(limit, 1), 100),
            "prefixes": ICON_PREFIXES,
        },
    )
    payload = fetch_json(url, fetch)
    icons = payload.get("icons") if isinstance(payload, dict) else None
    collections = payload.get("collections") if isinstance(payload, dict) else {}
    if not isinstance(icons, list) or not isinstance(collections, dict):
        raise SourceError(f"{url}: unexpected response shape")

    candidates: list[Candidate] = []
    for entry in icons[: max(limit, 1)]:
        if not isinstance(entry, str):
            continue
        prefix, _, name = entry.partition(":")
        if not prefix or not name:
            continue
        collection = collections.get(prefix) or {}
        license_info = collection.get("license") or {}
        license_text = text(license_info.get("spdx")) or DEFAULT_LICENSE

        author = collection.get("author")
        if isinstance(author, dict):
            creator = text(author.get("name"))
        else:
            creator = text(author) or text(collection.get("name"))
        license_url = text(license_info.get("url"))
        source_page = f"https://icon-sets.iconify.design/{prefix}/{name}/"

        candidates.append(
            Candidate(
                source=NAME,
                identifier=entry,
                title=f"{prefix} {name}",
                kind=kind,
                license_text=license_text,
                creator=creator,
                license_url=license_url,
                source_page=source_page,
                download_url=ICON_URL.format(prefix=prefix, name=name),
                extra={"mime": "image/svg+xml", "format": "svg"},
            )
        )
    return candidates
