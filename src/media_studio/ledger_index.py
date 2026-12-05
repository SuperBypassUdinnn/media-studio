"""Derived asset index, quota reporting, and CREDITS.md writer for asset ledger.

Purpose:
    Builds ``assets/index.json`` and ``assets/CREDITS.md`` purely from REUSE
    ``.license`` sidecars and tracks project quota headroom.

Data & Logic Flow:
    Staged ``.license`` sidecars -> ``build_index`` -> ``AssetIndex`` ->
    ``render_credits`` / ``write_index_and_credits``.

Key Components:
    - ``StagedAsset`` / ``AssetRecord`` / ``Totals`` / ``Quota`` / ``AssetIndex``
    - ``build_index`` / ``render_credits`` / ``write_index_and_credits``
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .manifest import Budget, Project
from .sidecar import (
    PLACEHOLDER_ATTRIBUTIONS,
    UNKNOWN_SPDX,
    read_sidecar,
)

ASSET_CLASSES = ("3d", "video", "audio", "music", "design")
INDEX_NAME = "index.json"
CREDITS_NAME = "CREDITS.md"
QUARANTINE_CLASS = "unverified"
LICENCE_FOOTER = "Generated from the asset ledger by media-studio. Do not edit by hand; re-run"


@dataclass(frozen=True)
class LicenseInfo:
    """A licence decision: what it is, and what it demands."""

    spdx: str
    label: str
    attribution_required: bool
    commercial_ok: bool
    derivatives_ok: bool


# (spdx, label, attribution_required, commercial_ok, derivatives_ok, provider spellings)
LICENSE_TABLE: tuple[tuple[str, str, bool, bool, bool, tuple[str, ...]], ...] = (
    ("CC0-1.0", "CC0 1.0", False, True, True, ("cc0", "cc-0", "cc0-1.0", "cc0 1.0")),
    (
        "CC-PDDC",
        "Public domain",
        False,
        True,
        True,
        ("public domain", "public-domain", "publicdomain", "pdm", "cc-pddc"),
    ),
    ("Unlicense", "Unlicense", False, True, True, ("unlicense",)),
    (
        "CC-BY-4.0",
        "CC BY 4.0",
        True,
        True,
        True,
        ("cc by 4.0", "cc-by-4.0", "cc by", "cc-by", "ccby4", "ccby"),
    ),
    ("CC-BY-3.0", "CC BY 3.0", True, True, True, ("cc by 3.0", "cc-by-3.0", "ccby3")),
    (
        "CC-BY-SA-4.0",
        "CC BY-SA 4.0",
        True,
        True,
        True,
        ("cc by-sa 4.0", "cc-by-sa-4.0", "cc by sa", "ccbysa"),
    ),
    ("MIT", "MIT", True, True, True, ("mit", "mit license")),
    ("Apache-2.0", "Apache 2.0", True, True, True, ("apache-2.0", "apache 2.0", "apache")),
    ("OFL-1.1", "SIL Open Font License 1.1", True, True, True, ("ofl-1.1", "ofl", "sil ofl")),
    ("BSD-3-Clause", "BSD 3-Clause", True, True, True, ("bsd-3-clause", "bsd 3")),
    (
        "LicenseRef-Pixabay",
        "Pixabay Content Licence",
        False,
        True,
        True,
        (
            "pixabay content licence",
            "pixabay content license",
            "pixabay licence",
            "pixabay license",
            "pixabay",
        ),
    ),
    (
        "CC-BY-NC-4.0",
        "CC BY-NC 4.0 (non-commercial)",
        True,
        False,
        True,
        ("cc by-nc 4.0", "cc-by-nc-4.0", "cc by-nc", "ccbync"),
    ),
    (
        "CC-BY-ND-4.0",
        "CC BY-ND 4.0 (no derivatives)",
        True,
        True,
        False,
        ("cc-by-nd-4.0", "cc by-nd"),
    ),
    (
        "LicenseRef-AI-Generated",
        "AI Generated (attribution required)",
        True,
        True,
        True,
        ("license-ref-ai-generated", "ai generated", "license-ref-ai"),
    ),
)


def is_quarantined(spdx: str, class_name: str) -> bool:
    """True when a record has no usable licence, so no deliverable may reference it."""

    return spdx == UNKNOWN_SPDX or class_name == QUARANTINE_CLASS


def classify_license(text: str) -> LicenseInfo | None:
    """Map a provider's licence wording onto a known licence, or None when unknown."""

    normalized = " ".join(text.lower().split()) if text else ""
    if not normalized:
        return None
    for spdx, label, attribution, commercial, derivatives, spellings in LICENSE_TABLE:
        for spelling in (spdx.lower(), label.lower(), *spellings):
            if normalized == spelling or normalized.startswith(f"{spelling} "):
                return LicenseInfo(
                    spdx=spdx,
                    label=label,
                    attribution_required=attribution,
                    commercial_ok=commercial,
                    derivatives_ok=derivatives,
                )
    return None


def _project_bytes(root: Path) -> int:
    """Total bytes the project holds, ignoring the git object store."""

    total = 0
    for path in root.rglob("*"):
        if not path.is_file() or ".git" in path.parts:
            continue
        total += path.stat().st_size
    return total


def _iter_sidecars(root: Path) -> list[Path]:
    assets_dir = root / "assets"
    if not assets_dir.is_dir():
        return []
    found: list[Path] = []
    for path in sorted(assets_dir.rglob("*.license")):
        asset = path.with_suffix("")
        if asset.is_file():
            found.append(path)
    return found


def _now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class StagedAsset:
    """The result of one staging call."""

    path: Path
    relative: str
    class_name: str
    sha256: str
    size_bytes: int
    spdx: str
    license_label: str
    attribution_required: bool
    attribution: str
    source_url: str
    provider: str
    retrieved_at: str
    duplicate_of: str | None = None

    @property
    def quarantined(self) -> bool:
        return is_quarantined(self.spdx, self.class_name)


@dataclass(frozen=True)
class AssetRecord:
    """One row of the derived index."""

    path: str
    class_name: str
    bytes: int
    sha256: str
    spdx: str
    attribution: str
    attribution_required: bool
    source_url: str
    provider: str
    retrieved_at: str

    @property
    def quarantined(self) -> bool:
        return is_quarantined(self.spdx, self.class_name)

    @property
    def attribution_missing(self) -> bool:
        """A credit line is required but no real name was recorded."""

        return self.attribution_required and (
            not self.attribution or self.attribution in PLACEHOLDER_ATTRIBUTIONS
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "path": self.path,
            "class": self.class_name,
            "bytes": self.bytes,
            "sha256": self.sha256,
            "spdx": self.spdx,
            "attribution": self.attribution,
            "attribution_required": self.attribution_required,
            "attribution_missing": self.attribution_missing,
            "quarantined": self.quarantined,
            "source_url": self.source_url,
            "provider": self.provider,
            "retrieved_at": self.retrieved_at,
        }


@dataclass(frozen=True)
class Totals:
    """Counts across the index."""

    count: int
    bytes: int
    attribution_required: int
    quarantined: int

    def to_dict(self) -> dict[str, int]:
        return {
            "count": self.count,
            "bytes": self.bytes,
            "attribution_required": self.attribution_required,
            "quarantined": self.quarantined,
        }


@dataclass(frozen=True)
class Quota:
    """Budget state of the project."""

    max_asset_bytes: int
    max_project_bytes: int
    staged_bytes: int
    project_bytes: int
    ok: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "max_asset_bytes": self.max_asset_bytes,
            "max_project_bytes": self.max_project_bytes,
            "staged_bytes": self.staged_bytes,
            "project_bytes": self.project_bytes,
            "ok": self.ok,
        }


@dataclass(frozen=True)
class AssetIndex:
    """The derived view of everything staged in a project."""

    generated_at: str
    slug: str
    title: str
    assets: tuple[AssetRecord, ...]
    duplicates: dict[str, list[str]]
    unlicensed: tuple[str, ...]
    totals: Totals
    quota: Quota

    def to_dict(self) -> dict[str, object]:
        return {
            "generated_at": self.generated_at,
            "project": {"slug": self.slug, "title": self.title},
            "assets": [record.to_dict() for record in self.assets],
            "duplicates": self.duplicates,
            "unlicensed": list(self.unlicensed),
            "totals": self.totals.to_dict(),
            "quota": self.quota.to_dict(),
        }


def build_index(project: Project) -> AssetIndex:
    """Derive the asset index from the sidecars on disk."""

    records: list[AssetRecord] = []
    duplicates: dict[str, list[str]] = {}
    unlicensed: list[str] = []

    assets_dir = project.root / "assets"
    if assets_dir.is_dir():
        for path in sorted(assets_dir.rglob("*")):
            if not path.is_file() or path.name.endswith(".license"):
                continue
            if path.name in (INDEX_NAME, CREDITS_NAME):
                continue
            relative = str(path.relative_to(project.root))
            fields = read_sidecar(path)
            if not fields:
                unlicensed.append(relative)
                continue
            spdx = fields.get("SPDX-License-Identifier", UNKNOWN_SPDX)
            info = classify_license(spdx)
            digest = fields.get("SHA256", "")
            duplicates.setdefault(digest, []).append(relative)
            records.append(
                AssetRecord(
                    path=relative,
                    class_name=fields.get("Class", "unknown"),
                    bytes=path.stat().st_size,
                    sha256=digest,
                    spdx=spdx,
                    attribution=fields.get("Attribution", ""),
                    attribution_required=bool(info and info.attribution_required),
                    source_url=fields.get("Source-URL", ""),
                    provider=fields.get("Provider", ""),
                    retrieved_at=fields.get("Retrieved-At", ""),
                )
            )

    return AssetIndex(
        generated_at=_now(),
        slug=project.slug,
        title=project.title,
        assets=tuple(records),
        duplicates={digest: paths for digest, paths in duplicates.items() if len(paths) > 1},
        unlicensed=tuple(sorted(unlicensed)),
        totals=Totals(
            count=len(records),
            bytes=sum(record.bytes for record in records),
            attribution_required=sum(1 for record in records if record.attribution_required),
            quarantined=sum(1 for record in records if record.quarantined),
        ),
        quota=_quota(project.root, project.budget, sum(record.bytes for record in records)),
    )


def _quota(root: Path, budget: Budget, staged_bytes: int) -> Quota:
    project_bytes = _project_bytes(root)
    return Quota(
        max_asset_bytes=budget.max_asset_bytes,
        max_project_bytes=budget.max_project_bytes,
        staged_bytes=staged_bytes,
        project_bytes=project_bytes,
        ok=project_bytes <= budget.max_project_bytes,
    )


def render_credits(index: AssetIndex) -> str:
    """Render ``CREDITS.md`` from an index."""

    credited = [record for record in index.assets if record.attribution_required]
    quarantined = [record for record in index.assets if record.quarantined]
    lines = [
        "# Credits",
        "",
        LICENCE_FOOTER,
        "`ms assets index` instead.",
        "",
        f"Project: {index.title} ({index.slug})",
        f"Assets: {index.totals.count} staged, {len(credited)} requiring attribution",
        f"Generated: {index.generated_at}",
        "",
    ]
    if credited:
        lines.extend(["## Attribution required", ""])
        for record in credited:
            credit = record.attribution or "author not recorded"
            lines.append(f"- {record.path}")
            lines.append(f"  - Credit: {credit}")
            lines.append(f"  - Licence: {record.spdx}")
            if record.source_url:
                lines.append(f"  - Source: {record.source_url}")
        lines.append("")
    else:
        lines.extend(["No staged asset requires attribution.", ""])

    if quarantined:
        lines.extend(
            [
                "## Quarantined: licence unknown",
                "",
                "These files are not referenced by any deliverable. Confirm the licence, then",
                "stage the same bytes again with the correct licence string; the quarantined",
                "copy is replaced automatically.",
                "",
            ]
        )
        lines.extend(f"- {record.path}" for record in quarantined)
        lines.append("")

    if index.unlicensed:
        lines.extend(
            [
                "## Files without a sidecar",
                "",
                "A file with no sidecar is invisible to the ledger. Restage it through",
                "`ms assets stage`.",
                "",
            ]
        )
        lines.extend(f"- {path}" for path in index.unlicensed)
        lines.append("")

    if index.duplicates:
        lines.extend(["## Duplicate files", ""])
        for digest, paths in sorted(index.duplicates.items()):
            lines.append(f"- {digest[:12]}: {', '.join(paths)}")
        lines.append("")
    return "\n".join(lines)


def write_index_and_credits(project: Project) -> tuple[Path, Path, AssetIndex]:
    """Write both derived files, returning their paths and the index."""

    index = build_index(project)
    assets_dir = project.root / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    index_path = assets_dir / INDEX_NAME
    credits_path = assets_dir / CREDITS_NAME
    index_path.write_text(json.dumps(index.to_dict(), indent=2) + "\n", encoding="utf-8")
    credits_path.write_text(render_credits(index), encoding="utf-8")
    return index_path, credits_path, index
