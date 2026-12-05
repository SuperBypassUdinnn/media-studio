"""Asset ledger: staged files, license sidecars, and the derived index and credits.

Purpose:
    Stages project media assets with REUSE ``.license`` sidecars, enforcing
    licence policy, SHA-256 deduplication, and project byte quotas.

Data & Logic Flow:
    Local/remote asset + licence -> ``stage_asset`` (temp-dir download, SHA-256,
    policy/quota checks) -> ``assets/<class>/<file>`` + ``.license`` sidecar;
    delegates index/credits generation to ``ledger_index``.

Key Components:
    - ``LedgerError`` / ``QuotaError`` / ``LicensePolicyError``
    - ``stage_asset`` / ``resolve_asset_class`` / ``sidecar_text``
"""

from __future__ import annotations

import errno
import hashlib
import re
import shutil
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from .ledger_index import (
    LICENSE_TABLE,
    AssetIndex,
    AssetRecord,
    LicenseInfo,
    Quota,
    StagedAsset,
    Totals,
    _project_bytes,
    _quota,
    build_index,
    classify_license,
    is_quarantined,
    render_credits,
    write_index_and_credits,
)
from .manifest import Project
from .sidecar import (
    ATTRIBUTION_NOT_RECORDED,
    ATTRIBUTION_NOT_REQUIRED,
    UNKNOWN_SPDX,
    parse_sidecar_text,
    read_sidecar,
    sidecar_path,
)

ASSET_CLASSES = ("3d", "video", "audio", "music", "design")
ASSET_CLASS_ALIASES: dict[str, str] = {"svg": "design"}
# A search class is not always a physical directory: stock photos and SVGs stage under design.
STAGING_CLASS_FOR_KIND: dict[str, str] = {
    "image": "design",
    "svg": "design",
    "video": "video",
    "audio": "audio",
    "music": "music",
}
QUARANTINE_CLASS = "unverified"
MUSIC_CLASS = "music"
CC0_SPDX = "CC0-1.0"
INDEX_NAME = "index.json"
CREDITS_NAME = "CREDITS.md"
DOWNLOAD_TIMEOUT_SECONDS = 120
USER_AGENT = "media-studio/0.1 (local asset ledger)"
UNSAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")

LICENCE_FOOTER = "Generated from the asset ledger by media-studio. Do not edit by hand; re-run"

SIDECAR_ORDER = (
    "SPDX-FileCopyrightText",
    "SPDX-License-Identifier",
    "Source-URL",
    "Attribution",
    "Retrieved-At",
    "SHA256",
    "Provider",
    "Class",
    "File",
)


class LedgerError(RuntimeError):
    """Raised when an asset cannot be staged or the ledger cannot be read."""


class QuotaError(LedgerError):
    """Raised when staging would exceed a project budget."""


class LicensePolicyError(LedgerError):
    """Raised when a licence cannot be used in a deliverable."""


def resolve_asset_class(class_name: str) -> str:
    """Map a logical asset class alias (such as ``svg``) to its physical staging class."""

    return ASSET_CLASS_ALIASES.get(class_name, class_name)


def sha256_of(path: Path) -> str:
    """Hash a file without loading it into memory."""

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sidecar_text(asset: StagedAsset) -> str:
    """REUSE-style sidecar body for one staged asset."""

    values = {
        "SPDX-FileCopyrightText": asset.attribution or "unknown",
        "SPDX-License-Identifier": asset.spdx,
        "Source-URL": asset.source_url or "unknown",
        "Attribution": asset.attribution
        or (ATTRIBUTION_NOT_RECORDED if asset.attribution_required else ATTRIBUTION_NOT_REQUIRED),
        "Retrieved-At": asset.retrieved_at,
        "SHA256": asset.sha256,
        "Provider": asset.provider or "unknown",
        "Class": asset.class_name,
        "File": asset.relative,
    }
    return "".join(f"{key}: {values[key]}\n" for key in SIDECAR_ORDER)


def _safe_name(name: str) -> str:
    cleaned = UNSAFE_NAME.sub("-", Path(name.split("?")[0]).name).strip("-.")
    return cleaned or "asset.bin"


def _declared_size(response: object) -> int | None:
    """The Content-Length a server advertised, when it advertised one."""

    headers = getattr(response, "headers", None)
    value = headers.get("Content-Length") if headers is not None else None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _download(url: str, target_dir: Path, opener: Callable[..., object], max_bytes: int) -> Path:
    """Fetch into the staging directory, refusing the transfer when the size is already known."""

    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with opener(request, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response:
            declared = _declared_size(response)
            if declared is not None and declared > max_bytes:
                raise QuotaError(
                    f"{url} advertises {declared} bytes, over budget.max_asset_bytes "
                    f"({max_bytes}); the transfer was refused"
                )
            data = response.read()
    except urllib.error.URLError as error:
        raise LedgerError(f"download failed for {url}: {error}") from error
    if len(data) > max_bytes:
        raise QuotaError(
            f"{url} delivered {len(data)} bytes, over budget.max_asset_bytes ({max_bytes}); "
            "the download was discarded"
        )
    destination = target_dir / _safe_name(url)
    destination.write_bytes(data)
    return destination


def _iter_sidecars(root: Path) -> list[tuple[Path, dict[str, str]]]:
    """Every sidecar under ``assets/`` with the media file it describes."""

    assets_dir = root / "assets"
    if not assets_dir.is_dir():
        return []
    found: list[tuple[Path, dict[str, str]]] = []
    for path in sorted(assets_dir.rglob("*.license")):
        fields = parse_sidecar_text(path.read_text(encoding="utf-8"))
        found.append((path.with_name(path.name[: -len(".license")]), fields))
    return found


def _staged_by_hash(root: Path) -> dict[str, str]:
    """Map SHA256 to the staged path for every licensed asset already in the project."""

    found: dict[str, str] = {}
    for media, fields in _iter_sidecars(root):
        digest = fields.get("SHA256")
        if not digest or digest in found or not media.is_file():
            continue
        if is_quarantined(fields.get("SPDX-License-Identifier", UNKNOWN_SPDX), fields["Class"]):
            continue
        found[digest] = str(media.relative_to(root))
    return found


def _existing_staged(
    project: Project, relative: str, digest: str, retrieved_at: str
) -> StagedAsset:
    """Rebuild a staging result from the sidecar of an asset that is already in the ledger."""

    path = project.root / relative
    fields = read_sidecar(path)
    spdx = fields.get("SPDX-License-Identifier", UNKNOWN_SPDX)
    info = classify_license(spdx)
    return StagedAsset(
        path=path,
        relative=relative,
        class_name=fields.get("Class", "unknown"),
        sha256=digest,
        size_bytes=path.stat().st_size if path.exists() else 0,
        spdx=spdx,
        license_label=info.label if info else spdx,
        attribution_required=bool(info and info.attribution_required),
        attribution=fields.get("Attribution", ""),
        source_url=fields.get("Source-URL", ""),
        provider=fields.get("Provider", ""),
        retrieved_at=fields.get("Retrieved-At", retrieved_at),
        duplicate_of=relative,
    )


def _quarantined_twin(root: Path, digest: str) -> Path | None:
    """A quarantined copy of the same bytes, if one exists."""

    for media, fields in _iter_sidecars(root):
        if fields.get("SHA256") != digest or not media.is_file():
            continue
        if is_quarantined(fields.get("SPDX-License-Identifier", UNKNOWN_SPDX), fields["Class"]):
            return media
    return None


def stage_asset(
    project: Project,
    *,
    class_name: str,
    license_text: str,
    source_url: str = "",
    attribution: str = "",
    provider: str = "",
    local_file: Path | None = None,
    url: str | None = None,
    expected_sha256: str | None = None,
    retrieved_at: str | None = None,
    allow_noncommercial: bool = False,
    opener: Callable[..., object] = urllib.request.urlopen,
) -> StagedAsset:
    """Copy or download one asset into the project, with its sidecar.

    Deduplicates by SHA256, promotes a previously quarantined copy of the same bytes out of
    quarantine, refuses licences that forbid commercial use or derivatives, and aborts before
    writing inside ``assets/`` when the project budget would be exceeded. Passing
    ``expected_sha256`` skips the transfer entirely when those bytes are already staged.
    """

    class_name = resolve_asset_class(class_name)
    if class_name not in (*ASSET_CLASSES, QUARANTINE_CLASS):
        raise LedgerError(
            f"unknown asset class {class_name!r}; use one of {', '.join(ASSET_CLASSES)}"
        )
    if (local_file is None) == (url is None):
        raise LedgerError("provide exactly one of local_file or url")

    info = classify_license(license_text)
    if info is None:
        class_name = QUARANTINE_CLASS
        spdx = UNKNOWN_SPDX
        label = f"unknown licence ({license_text or 'none given'})"
        attribution_required = False
    else:
        if not info.commercial_ok and not allow_noncommercial:
            raise LicensePolicyError(
                f"{info.label} forbids commercial use and cannot go into a deliverable; "
                "pass allow_noncommercial=True only for personal, non-commercial work"
            )
        if not info.derivatives_ok:
            raise LicensePolicyError(
                f"{info.label} forbids derivatives, and any rendered deliverable is a derivative; "
                "pick a licence that allows adaptation"
            )
        if class_name == MUSIC_CLASS and project.budget.require_cc0_music and info.spdx != CC0_SPDX:
            raise LicensePolicyError(
                f"budget.require_cc0_music is set, so only {CC0_SPDX} music may be staged; "
                f"{info.label} was refused"
            )
        spdx, label, attribution_required = info.spdx, info.label, info.attribution_required

    budget = project.budget
    now = retrieved_at or _now()
    staged_paths = _staged_by_hash(project.root)
    if expected_sha256:
        known = staged_paths.get(expected_sha256.lower())
        if known:
            return _existing_staged(project, known, expected_sha256.lower(), now)

    staging_dir = Path(tempfile.mkdtemp(prefix="media-studio-stage-"))
    try:
        if url is not None:
            incoming = _download(url, staging_dir, opener, budget.max_asset_bytes)
        else:
            assert local_file is not None
            incoming = Path(local_file).expanduser()
            if not incoming.is_file():
                raise LedgerError(f"no such file: {incoming}")

        size = incoming.stat().st_size
        if size > budget.max_asset_bytes:
            raise QuotaError(
                f"{size} bytes exceeds budget.max_asset_bytes ({budget.max_asset_bytes}); "
                "raise the budget or pick a smaller asset"
            )

        digest = sha256_of(incoming)
        duplicate_relative = staged_paths.get(digest)
        if duplicate_relative:
            return _existing_staged(project, duplicate_relative, digest, now)

        projected = _project_bytes(project.root) + size
        if projected > budget.max_project_bytes:
            raise QuotaError(
                f"staging would put the project at {projected} bytes, over "
                f"budget.max_project_bytes ({budget.max_project_bytes})"
            )

        twin = _quarantined_twin(project.root, digest)
        if twin is not None:
            twin.unlink(missing_ok=True)
            sidecar_path(twin).unlink(missing_ok=True)

        target_dir = project.root / "assets" / class_name
        target_dir.mkdir(parents=True, exist_ok=True)
        filename = _safe_name(incoming.name if local_file is not None else str(url))
        destination = target_dir / filename
        if destination.exists() and sha256_of(destination) != digest:
            destination = target_dir / f"{digest[:8]}-{filename}"
        if url is not None:
            try:
                incoming.replace(destination)
            except OSError as error:
                # The staging directory lives in the system temp, which is often a different
                # filesystem from the project (tmpfs against a home volume), and renaming across
                # devices fails with EXDEV. A move copies and then unlinks instead.
                if error.errno != errno.EXDEV:
                    raise
                shutil.move(str(incoming), str(destination))
        else:
            shutil.copy2(incoming, destination)
    finally:
        shutil.rmtree(staging_dir, ignore_errors=True)

    staged = StagedAsset(
        path=destination,
        relative=str(destination.relative_to(project.root)),
        class_name=class_name,
        sha256=digest,
        size_bytes=destination.stat().st_size,
        spdx=spdx,
        license_label=label,
        attribution_required=attribution_required,
        attribution=attribution,
        source_url=source_url,
        provider=provider,
        retrieved_at=now,
        duplicate_of=None,
    )
    sidecar_path(destination).write_text(sidecar_text(staged), encoding="utf-8")
    return staged


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


__all__ = [
    "ASSET_CLASSES",
    "ASSET_CLASS_ALIASES",
    "CC0_SPDX",
    "CREDITS_NAME",
    "DOWNLOAD_TIMEOUT_SECONDS",
    "INDEX_NAME",
    "LICENCE_FOOTER",
    "LICENSE_TABLE",
    "MUSIC_CLASS",
    "QUARANTINE_CLASS",
    "SIDECAR_ORDER",
    "STAGING_CLASS_FOR_KIND",
    "UNSAFE_NAME",
    "USER_AGENT",
    "AssetIndex",
    "AssetRecord",
    "LedgerError",
    "LicenseInfo",
    "LicensePolicyError",
    "Quota",
    "QuotaError",
    "StagedAsset",
    "Totals",
    "_existing_staged",
    "_iter_sidecars",
    "_now",
    "_project_bytes",
    "_quarantined_twin",
    "_quota",
    "_safe_name",
    "_staged_by_hash",
    "build_index",
    "classify_license",
    "is_quarantined",
    "render_credits",
    "resolve_asset_class",
    "sha256_of",
    "sidecar_text",
    "stage_asset",
    "write_index_and_credits",
]
