"""Headless MaterialCraft procedural PBR texture map synthesis adapter.

Purpose:
    Synthesizes 8/16/32-bit PBR material graphs (albedo, roughness, metallic,
    normal) for Blender 5.3.0 custom shaders via ``CraftAppAdapter("materialcraft")``.

Data & Logic Flow:
    ``MaterialCraftSpec`` -> ``materialcraft-cli new`` -> optional parameter
    edits -> ``materialcraft-cli export`` -> PBR texture directory.

Key Components:
    - ``MaterialCraftError`` / ``MaterialCraftSpec``
    - ``synthesize_pbr_material``
"""

from __future__ import annotations

import tempfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from media_studio.craft_adapter import CraftAppAdapter, CraftError, CraftUnavailableError, _run_proc


class MaterialCraftError(CraftError):
    """Raised when MaterialCraft PBR package creation or export fails."""


@dataclass(frozen=True)
class MaterialCraftSpec:
    """Declarative PBR graph synthesis spec for MaterialCraft v0.4+."""

    name: str = "HeroMaterial"
    template: str = "pbr"
    size: int = 1024
    depth: int = 16
    format: str = "png"
    source_sbs: Path | None = None
    inputs: Mapping[str, object] = field(default_factory=dict)


def synthesize_pbr_material(
    spec: MaterialCraftSpec,
    output_dir: Path,
    *,
    save_package: Path | None = None,
    adapter: CraftAppAdapter | None = None,
) -> Path:
    """Generate and export procedural 16-bit PBR maps into ``output_dir``."""

    active = adapter or CraftAppAdapter("materialcraft")
    cli = str(active.resolve_binary())
    if spec.depth not in (8, 16, 32):
        raise MaterialCraftError(f"depth must be 8, 16, or 32, got {spec.depth}")
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix="ms-materialcraft-") as tmp:
            if spec.source_sbs is not None:
                sbs = Path(spec.source_sbs)
                if not sbs.is_file():
                    raise MaterialCraftError(f"MaterialCraft package not found: {sbs}")
            else:
                sbs = Path(save_package) if save_package else Path(tmp) / f"{spec.name}.sbs"
                sbs.parent.mkdir(parents=True, exist_ok=True)
                _run_proc(
                    [
                        cli,
                        "new",
                        spec.template,
                        str(sbs),
                        "--size",
                        str(int(spec.size)),
                        "--name",
                        spec.name,
                    ],
                    active.default_timeout,
                    "materialcraft-cli",
                )
            exp_argv = [
                cli,
                "export",
                str(sbs),
                str(out_dir),
                "--format",
                spec.format,
                "--depth",
                str(int(spec.depth)),
                "--size",
                str(int(spec.size)),
            ]
            for k, v in spec.inputs.items():
                exp_argv.extend(["--set", f"{k}={v}"])
            _run_proc(exp_argv, active.default_timeout, "materialcraft-cli")
    except CraftUnavailableError:
        raise
    except CraftError as exc:
        raise MaterialCraftError(str(exc)) from exc
    return out_dir
