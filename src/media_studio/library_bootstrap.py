"""Production library bootstrap: populates ``~/.local/share/media-studio/library/``.

Purpose:
  Generate and register SVG icons, CC0 BGM tracks, UI/cinema SFX WAVs, and 33x33x33
  .cube LUTs into the asset library catalog so ``ms library bootstrap`` leaves the
  library clean and populated across all four categories, online and offline.

Data & Logic Flow:
  1. ``bootstrap_library`` delegates to ``library_bootstrap_audio._run_bootstrap``, which
     stages assets under ``root / "_bootstrap_tmp"``, validates each (SVG parses, WAV is
     PCM-16 48k, cube has ``LUT_3D_SIZE 33``), registers via ``library.register_asset``;
     idempotency skips name+sha256 already in catalog.
  2. The staging directory is removed, leaving ``root`` populated and clean.

Key Components:
  - ``BootstrapReport`` (defined in ``library_bootstrap_core``): per-category counts plus
    ``added`` for idempotency checks.
  - ``library_bootstrap_assets``: SVG (bundled primitives + online Iconify pack) and LUT
    generation/registration.
  - ``library_bootstrap_audio``: BGM (online CC0 sourcing + synthesized fallback) and SFX
    synthesis/registration, plus ``_run_bootstrap`` orchestration.

"""

from __future__ import annotations

from pathlib import Path

from media_studio import library
from media_studio.library_bootstrap_audio import _run_bootstrap
from media_studio.library_bootstrap_core import BootstrapReport

LIBRARY_ROOT: Path = library.LIBRARY_ROOT

MIN_SVG = 20
MIN_BGM = 5
MIN_SFX = 40
MIN_LUT = 15


def bootstrap_library(
    root: Path = LIBRARY_ROOT,
    *,
    offline: bool = False,
    include_categories: tuple[str, ...] = ("svg", "bgm", "sfx", "lut"),
) -> BootstrapReport:
    """Bootstrap the asset library across SVG, BGM, SFX, and LUT categories."""

    return _run_bootstrap(root, offline=offline, include_categories=include_categories)
