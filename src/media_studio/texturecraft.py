"""Headless TextureCraft 3D mesh texture baking and GLB/USD export adapter.

Purpose:
    Automates 3D mesh texture set baking and ``.glb`` / ``.usd`` mesh export
    feeding ``stage_3d.py`` via ``CraftAppAdapter("texturecraft")``.

Data & Logic Flow:
    ``TextureCraftSpec`` -> ``bake_mesh_textures`` ->
    ``CraftAppAdapter.run_commands`` -> baked mesh / texture set outputs.

Key Components:
    - ``TextureCraftError`` / ``TextureCraftSpec``
    - ``bake_mesh_textures``
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from media_studio.craft_adapter import CraftAppAdapter, CraftError, CraftUnavailableError


class TextureCraftError(CraftError):
    """Raised when TextureCraft mesh baking or export fails."""


@dataclass(frozen=True)
class TextureCraftSpec:
    """Declarative mesh texture baking spec for TextureCraft v0.6+."""

    source_mesh: Path
    export_format: str = "glb"
    size: int = 1024
    preset: str = "OpenPBR (separate maps)"
    export_textures_dir: Path | None = None


def bake_mesh_textures(
    spec: TextureCraftSpec,
    output_mesh: Path,
    *,
    adapter: CraftAppAdapter | None = None,
) -> Path:
    """Export a textured ``.glb``/``.usd`` mesh (and optional maps) via TextureCraft."""

    active = adapter or CraftAppAdapter("texturecraft")
    active.resolve_binary()
    src = Path(spec.source_mesh)
    if not src.is_file():
        raise TextureCraftError(f"Source mesh/project not found: {src}")
    fmt = spec.export_format.strip().lower()
    if fmt not in ("obj", "glb", "usda", "usdc", "usdz"):
        raise TextureCraftError(f"Unsupported mesh export format: {spec.export_format!r}")
    out_mesh = Path(output_mesh)
    out_mesh.parent.mkdir(parents=True, exist_ok=True)
    cmds: list[dict[str, Any]] = [
        {"id": "file.exportMesh", "params": {"path": str(out_mesh), "format": fmt}}
    ]
    if spec.export_textures_dir is not None:
        tdir = Path(spec.export_textures_dir)
        tdir.mkdir(parents=True, exist_ok=True)
        cmds.append(
            {
                "id": "file.exportTextures",
                "params": {"dir": str(tdir), "preset": spec.preset, "size": int(spec.size)},
            }
        )
    try:
        for cmd in cmds:
            active.run_commands([cmd], input_path=src)
    except CraftUnavailableError:
        raise
    except CraftError as exc:
        raise TextureCraftError(str(exc)) from exc
    return out_mesh
