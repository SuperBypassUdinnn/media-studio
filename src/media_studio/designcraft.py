"""Headless DesignCraft multi-column editorial layout and PDF/X-4 adapter.

Purpose:
    Automates multi-page editorial poster, lookbook, and PDF/X-4 + PNG layout
    authoring via ``CraftAppAdapter("designcraft")``, including variant-driven
    design rendering that writes ``out/reports/<slug>-design-qc.json``.

Data & Logic Flow:
    ``DesignCraftSpec`` / ``render_design_designcraft`` ->
    ``build_editorial_commands`` ->
    ``CraftAppAdapter.run_commands`` -> exported PDF/PNG editorial layout ->
    blank-canvas guard (PDF header / /Font / pdftotext / PIL) ->
    ``design-qc.json`` report.

Key Components:
    - ``DesignCraftError`` / ``DesignCraftSpec``
    - ``build_editorial_commands`` / ``export_editorial_layout``
    - ``render_design_designcraft``: variant-driven DesignCraft editorial rendering
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from media_studio.craft_adapter import CraftAppAdapter, CraftError, CraftUnavailableError
from media_studio.manifest import Project, VariantSpec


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


def _designcraft_variants(project: Project, variant_id: str | None) -> list[VariantSpec]:
    """Resolve the variants to render, falling back to a single editorial A4 variant."""
    if project.design and project.design.variants:
        variants = [v for v in project.design.variants if variant_id is None or v.id == variant_id]
        if variant_id is not None and not variants:
            raise DesignCraftError(f"no variant {variant_id!r} in project.yaml")
        return variants
    return [
        VariantSpec(
            id="editorial",
            template="editorial",
            width=595,
            height=842,
            headline=project.title,
            subhead="",
        )
    ]


def _designcraft_frame_commands(
    variant: VariantSpec, palette: dict[str, str]
) -> list[dict[str, Any]]:
    """Build non-empty DesignCraft ``frame.create`` commands for one variant's words."""

    width, height = variant.width, variant.height
    margin = round(min(width, height) * 0.06)
    headline_box = [margin, margin, width - margin, margin + round(height * 0.10)]
    subhead_box = [
        margin,
        margin + round(height * 0.12),
        width - margin,
        margin + round(height * 0.20),
    ]
    cmds: list[dict[str, Any]] = []
    if variant.headline:
        cmds.append(
            {
                "id": "frame.create",
                "params": {
                    "rect": headline_box,
                    "content": "text",
                    "text": variant.headline,
                },
            }
        )
    if variant.subhead:
        cmds.append(
            {
                "id": "frame.create",
                "params": {
                    "rect": subhead_box,
                    "content": "text",
                    "text": variant.subhead,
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


def _pdf_is_non_blank(path: Path) -> bool:
    """Return True when a rendered PDF exists, has a %PDF header, and carries real content."""

    if not path.is_file():
        return False
    if path.read_bytes()[:5] != b"%PDF-":
        return False
    text = path.read_text(encoding="utf-8", errors="ignore")
    if "/Font" in text:
        return True
    completed = subprocess.run(
        ["pdftotext", str(path), "-"], capture_output=True, text=True, check=False
    )
    return completed.returncode == 0 and bool(completed.stdout.strip())


def render_design_designcraft(
    project: Project,
    variant_id: str | None = None,
    *,
    adapter: CraftAppAdapter | None = None,
) -> dict[str, Any]:
    """Render every matching design variant via DesignCraft and write ``design-qc.json``.

    Each variant produces a non-blank PDF/PNG under ``out/design/<variant-id>.pdf``.
    A blank or missing output marks the variant ``ok=False`` and is recorded as a
    problem; the CLI fails non-zero when any variant fails.
    """

    variants = _designcraft_variants(project, variant_id)
    report_dir = project.root / "out" / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f"{project.slug}-design-qc.json"

    results: list[dict[str, Any]] = []
    problems: list[str] = []

    for variant in variants:
        out_pdf = project.root / "out" / "design" / f"{variant.id}.pdf"
        spec = DesignCraftSpec(
            title=variant.headline or project.title,
            preset="A4",
            columns=1,
            pages=1,
            gutter=16.0,
            scale=2.0,
            pdf_x4=True,
            commands=_designcraft_frame_commands(variant, {}),
        )
        try:
            export_editorial_layout(spec, out_pdf, adapter=adapter)
        except (DesignCraftError, CraftError) as exc:
            results.append(
                {
                    "id": variant.id,
                    "size": [variant.width, variant.height],
                    "export": {"pdf": str(out_pdf.relative_to(project.root))},
                    "problems": [str(exc)],
                    "ok": False,
                }
            )
            problems.append(f"{variant.id}: {exc}")
            continue

        if not _pdf_is_non_blank(out_pdf):
            results.append(
                {
                    "id": variant.id,
                    "size": [variant.width, variant.height],
                    "export": {"pdf": str(out_pdf.relative_to(project.root))},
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
                "export": {"pdf": str(out_pdf.relative_to(project.root))},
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
