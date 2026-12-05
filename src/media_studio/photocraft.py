"""Headless PhotoCraft raster/PSD layer compositing adapter.

Purpose:
    Automates non-destructive raster/PSD thumbnail compositing and format
    conversion via ``CraftAppAdapter("photocraft")``.

Data & Logic Flow:
    ``PhotoCraftSpec`` -> ``build_composite_commands`` ->
    ``CraftAppAdapter.run_commands`` -> exported PNG/JPG/WebP/PSD thumbnail.

Key Components:
    - ``PhotoCraftError`` / ``PhotoCraftSpec``
    - ``build_composite_commands`` / ``composite_thumbnail`` / ``convert_image``
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from media_studio.craft_adapter import CraftAppAdapter, CraftError, CraftUnavailableError, _run_proc


class PhotoCraftError(CraftError):
    """Raised when a PhotoCraft raster compositing or conversion step fails."""


@dataclass(frozen=True)
class PhotoCraftSpec:
    """Declarative thumbnail/cover compositing spec for PhotoCraft v0.23+."""

    title: str = ""
    width: int = 1280
    height: int = 720
    background: str = "#0B1020"
    source_file: Path | None = None
    overlay_layers: Sequence[dict[str, Any]] = ()
    quality: int = 92
    use_gpu: bool = False
    commands: Sequence[dict[str, Any]] = ()


def build_composite_commands(spec: PhotoCraftSpec) -> list[dict[str, Any]]:
    """Build ordered PhotoCraft engine commands from ``PhotoCraftSpec``."""

    if int(spec.width) <= 0 or int(spec.height) <= 0:
        raise PhotoCraftError(f"width/height must be positive, got {spec.width}x{spec.height}")
    cmds: list[dict[str, Any]] = []
    if spec.source_file is None:
        cmds.append(
            {
                "id": "file.new",
                "params": {
                    "width": int(spec.width),
                    "height": int(spec.height),
                    "background": str(spec.background),
                    "name": spec.title or "Thumbnail",
                },
            }
        )
    for idx, layer in enumerate(spec.overlay_layers):
        name = str(layer.get("name") or f"Overlay_{idx:02d}")
        cmds.append({"id": "layer.new.layer", "params": {"name": name}})
    cmds.extend(dict(c) for c in spec.commands)
    return cmds


def composite_thumbnail(
    spec: PhotoCraftSpec,
    output: Path,
    *,
    adapter: CraftAppAdapter | None = None,
) -> Path:
    """Author or composite a thumbnail/cover via ``photocraft-cli run``."""

    active = adapter or CraftAppAdapter("photocraft")
    active.resolve_binary()
    out_path = Path(output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmds = build_composite_commands(spec)
    extra = ["--quality", str(max(1, min(100, int(spec.quality))))]
    extra.append("--gpu" if spec.use_gpu else "--no-gpu")
    src = Path(spec.source_file) if spec.source_file is not None else None
    if src is not None and not src.is_file():
        raise PhotoCraftError(f"PhotoCraft source file not found: {src}")
    try:
        active.run_commands(cmds, input_path=src, output_path=out_path, extra_args=extra)
    except CraftUnavailableError:
        raise
    except CraftError as exc:
        raise PhotoCraftError(str(exc)) from exc
    return out_path


def convert_image(
    source: Path,
    output: Path,
    *,
    adapter: CraftAppAdapter | None = None,
) -> Path:
    """Convert between ``.pcraft``, ``.psd``, PNG, JPG, and WebP via ``photocraft-cli convert``."""

    active = adapter or CraftAppAdapter("photocraft")
    cli = str(active.resolve_binary())
    src, dst = Path(source), Path(output)
    if not src.is_file():
        raise PhotoCraftError(f"Source file not found: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    _run_proc([cli, "convert", str(src), str(dst)], active.default_timeout, "photocraft-cli")
    return dst
