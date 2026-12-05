"""Headless LightCraft photo/RAW color development and grading adapter.

Purpose:
    Applies filmic presets and develop slider adjustments to product stills or
    RAW photos before EffectCraft/FilmCraft compositing via
    ``CraftAppAdapter("lightcraft")``.

Data & Logic Flow:
    Source still/RAW + ``LightCraftSpec`` -> ``lightcraft-cli render``
    (``--preset`` / ``--set`` sliders) -> color-graded PNG/JPG/TIFF/PSD.

Key Components:
    - ``LightCraftError`` / ``LightCraftSpec``
    - ``grade_still``
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from media_studio.craft_adapter import CraftAppAdapter, CraftError, CraftUnavailableError, _run_proc


class LightCraftError(CraftError):
    """Raised when LightCraft photo/RAW development or render fails."""


@dataclass(frozen=True)
class LightCraftSpec:
    """Declarative color-grading spec for LightCraft v0.22+."""

    preset: str | None = None
    exposure: float | None = None
    contrast: float | None = None
    saturation: float | None = None
    size: int | None = None
    quality: int = 94
    controls: Mapping[str, object] = field(default_factory=dict)


def grade_still(
    source: Path,
    output: Path,
    *,
    spec: LightCraftSpec | None = None,
    adapter: CraftAppAdapter | None = None,
) -> Path:
    """Develop and color-grade one still/RAW file via ``lightcraft-cli render``."""

    active = adapter or CraftAppAdapter("lightcraft")
    cli = str(active.resolve_binary())
    src, dst = Path(source), Path(output)
    if not src.is_file():
        raise LightCraftError(f"Source image/RAW not found: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    cfg = spec or LightCraftSpec()
    argv = [
        cli,
        "render",
        str(src),
        "-o",
        str(dst),
        "--quality",
        str(max(1, min(100, int(cfg.quality)))),
    ]
    if cfg.preset:
        argv.extend(["--preset", cfg.preset])
    if cfg.size is not None:
        argv.extend(["--size", str(int(cfg.size))])
    sliders: dict[str, object] = {}
    if cfg.exposure is not None:
        sliders["light.exposure"] = float(cfg.exposure)
    if cfg.contrast is not None:
        sliders["light.contrast"] = float(cfg.contrast)
    if cfg.saturation is not None:
        sliders["color.saturation"] = float(cfg.saturation)
    sliders.update(cfg.controls)
    for k, v in sliders.items():
        argv.extend(["--set", f"{k}={v}"])
    try:
        _run_proc(argv, active.default_timeout, "lightcraft-cli")
    except CraftUnavailableError:
        raise
    except CraftError as exc:
        raise LightCraftError(str(exc)) from exc
    return dst
