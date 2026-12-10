"""Headless PhotoCraft raster/PSD layer compositing adapter.

Purpose:
    Automates non-destructive raster/PSD thumbnail compositing and format
    conversion via ``CraftAppAdapter("photocraft")``, including variant-driven
    design rendering that writes ``out/reports/<slug>-design-qc.json``.

Data & Logic Flow:
    ``PhotoCraftSpec`` / ``render_design_photocraft`` ->
    ``build_composite_commands`` ->
    ``CraftAppAdapter.run_commands`` -> exported PNG thumbnail ->
    blank-canvas guard (PIL) -> ``design-qc.json`` report.

Key Components:
    - ``PhotoCraftError`` / ``PhotoCraftSpec``
    - ``build_composite_commands`` / ``composite_thumbnail`` / ``convert_image``
    - ``render_design_photocraft``: variant-driven PhotoCraft design rendering
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from media_studio.craft_adapter import CraftAppAdapter, CraftError, CraftUnavailableError, _run_proc
from media_studio.manifest import Project, VariantSpec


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


def _photocraft_variants(project: Project, variant_id: str | None) -> list[VariantSpec]:
    """Resolve the variants to render, falling back to a single thumbnail variant."""
    if project.design and project.design.variants:
        variants = [v for v in project.design.variants if variant_id is None or v.id == variant_id]
        if variant_id is not None and not variants:
            raise PhotoCraftError(f"no variant {variant_id!r} in project.yaml")
        return variants
    return [
        VariantSpec(
            id="thumbnail",
            template="thumbnail",
            width=1280,
            height=720,
            headline=project.title,
            subhead="",
        )
    ]


def _photocraft_type_commands(
    variant: VariantSpec, palette: dict[str, str]
) -> list[dict[str, Any]]:
    """Build non-empty PhotoCraft ``type.create`` commands for one variant's words."""

    ink = palette.get("ink", "#FFFFFF")
    accent = palette.get("accent", "#6366F1")
    width, height = variant.width, variant.height
    headline_size = max(round(height * 0.08), 24)
    subhead_size = max(round(height * 0.04), 16)
    cmds: list[dict[str, Any]] = []
    if variant.headline:
        cmds.append(
            {
                "id": "type.create",
                "params": {
                    "x": round(width * 0.10),
                    "y": round(height * 0.18),
                    "text": variant.headline,
                    "font": "Inter",
                    "size": headline_size,
                    "color": ink,
                },
            }
        )
    if variant.subhead:
        cmds.append(
            {
                "id": "type.create",
                "params": {
                    "x": round(width * 0.10),
                    "y": round(height * 0.34),
                    "text": variant.subhead,
                    "font": "Inter",
                    "size": subhead_size,
                    "color": accent,
                },
            }
        )
    return cmds


def _png_is_non_blank(path: Path, expected_size: tuple[int, int]) -> bool:
    """Return True when a rendered PNG exists, matches the expected size, and is not blank."""

    if not path.is_file():
        return False
    with Image.open(path) as im:
        im = im.convert("RGB")
        if im.size != expected_size:
            return False
        arr = np.asarray(im)
        if float(arr.std()) <= 4.0:
            return False
        unique_colors = len(np.unique(arr.reshape(-1, arr.shape[-1]), axis=0))
        if unique_colors <= 8:
            return False
    return True


def render_design_photocraft(
    project: Project,
    variant_id: str | None = None,
    *,
    adapter: CraftAppAdapter | None = None,
) -> dict[str, Any]:
    """Render every matching design variant via PhotoCraft and write ``design-qc.json``.

    Each variant produces a non-blank PNG under ``out/design/<variant-id>.png``.
    A blank or missing output marks the variant ``ok=False`` and is recorded as a
    problem; the CLI fails non-zero when any variant fails.
    """

    variants = _photocraft_variants(project, variant_id)
    report_dir = project.root / "out" / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f"{project.slug}-design-qc.json"

    palette = project.brand.palette or {}
    results: list[dict[str, Any]] = []
    problems: list[str] = []

    for variant in variants:
        out_png = project.root / "out" / "design" / f"{variant.id}.png"
        spec = PhotoCraftSpec(
            title=variant.headline or project.title,
            width=variant.width,
            height=variant.height,
            background=palette.get("primary", "#0B1020"),
            commands=_photocraft_type_commands(variant, palette),
        )
        try:
            composite_thumbnail(spec, out_png, adapter=adapter)
        except (PhotoCraftError, CraftError) as exc:
            results.append(
                {
                    "id": variant.id,
                    "size": [variant.width, variant.height],
                    "export": {"png": str(out_png.relative_to(project.root))},
                    "problems": [str(exc)],
                    "ok": False,
                }
            )
            problems.append(f"{variant.id}: {exc}")
            continue

        if not _png_is_non_blank(out_png, (variant.width, variant.height)):
            results.append(
                {
                    "id": variant.id,
                    "size": [variant.width, variant.height],
                    "export": {"png": str(out_png.relative_to(project.root))},
                    "problems": [f"{variant.id}: rendered output is blank or missing"],
                    "ok": False,
                }
            )
            problems.append(f"{variant.id}: rendered output is blank or missing")
            continue

        results.append(
            {
                "id": variant.id,
                "size": [variant.width, variant.height],
                "export": {"png": str(out_png.relative_to(project.root))},
                "problems": [],
                "ok": True,
            }
        )

    ok = not problems and all(item["ok"] for item in results)
    report = {
        "project": project.slug,
        "variants": results,
        "report_path": str(report_path),
        "problems": problems,
        "ok": ok,
    }
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report
