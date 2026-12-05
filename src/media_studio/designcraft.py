"""Headless DesignCraft multi-column editorial layout and PDF/X-4 adapter.

Purpose:
    Automates multi-page editorial poster, lookbook, and PDF/X-4 + PNG layout
    authoring via ``CraftAppAdapter("designcraft")``.

Data & Logic Flow:
    ``DesignCraftSpec`` -> ``build_editorial_commands`` ->
    ``CraftAppAdapter.run_commands`` -> exported PDF/PNG editorial layout.

Key Components:
    - ``DesignCraftError`` / ``DesignCraftSpec``
    - ``build_editorial_commands`` / ``export_editorial_layout``
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from media_studio.craft_adapter import CraftAppAdapter, CraftError, CraftUnavailableError


class DesignCraftError(CraftError):
    """Raised when editorial layout authoring or export in DesignCraft fails."""


@dataclass(frozen=True)
class DesignCraftSpec:
    """Declarative multi-column editorial document spec for DesignCraft v0.22+."""

    title: str = "Editorial"
    preset: str = "A4"
    columns: int = 2
    pages: int = 1
    gutter: float = 16.0
    scale: float = 2.0
    pdf_x4: bool = False
    source_file: Path | None = None
    commands: Sequence[dict[str, Any]] = ()


def build_editorial_commands(spec: DesignCraftSpec) -> list[dict[str, Any]]:
    """Compile a ``DesignCraftSpec`` into ordered DesignCraft ``run`` commands."""

    if int(spec.columns) <= 0 or int(spec.pages) <= 0:
        raise DesignCraftError("columns and pages must be positive integers")
    cmds: list[dict[str, Any]] = []
    if spec.source_file is None:
        cmds.append(
            {
                "id": "file.new",
                "params": {
                    "preset": str(spec.preset),
                    "pages": int(spec.pages),
                    "columns": int(spec.columns),
                    "gutter": float(spec.gutter),
                    "title": str(spec.title),
                },
            }
        )
    cmds.extend(dict(c) for c in spec.commands)
    return cmds


def export_editorial_layout(
    spec: DesignCraftSpec,
    output: Path,
    *,
    adapter: CraftAppAdapter | None = None,
) -> Path:
    """Create or open a DesignCraft document and export PDF/X-4 or PNG."""

    active = adapter or CraftAppAdapter("designcraft")
    active.resolve_binary()
    out_path = Path(output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmds = build_editorial_commands(spec)
    extra: list[str] = ["--scale", str(float(spec.scale))]
    if spec.pdf_x4 and out_path.suffix.lower() == ".pdf":
        extra.extend(["--pdf-options", json.dumps({"standard": "PDF/X-4"})])
    src = Path(spec.source_file) if spec.source_file is not None else None
    if src is not None and not src.is_file():
        raise DesignCraftError(f"DesignCraft source file not found: {src}")
    try:
        active.run_commands(cmds, input_path=src, output_path=out_path, extra_args=extra)
    except CraftUnavailableError:
        raise
    except CraftError as exc:
        raise DesignCraftError(str(exc)) from exc
    return out_path
