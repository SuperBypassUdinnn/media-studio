"""Experimental AniCraft SVG shape-tween animation adapter.

Purpose:
    Automates vector shape-tween morphing from SVG inputs into lossless alpha
    APNG / WebP / PNG-sequence assets via ``CraftAppAdapter("anicraft")``,
    strictly gated behind ``experimental=True``.

Data & Logic Flow:
    ``AniCraftSpec(experimental=True)`` -> ``build_tween_commands`` ->
    ``CraftAppAdapter.run_commands`` -> ``anicraft-cli apng|webp|render-seq``.

Key Components:
    - ``AniCraftError`` / ``AniCraftSpec``
    - ``build_tween_commands`` / ``render_vector_tween``
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from media_studio.craft_adapter import CraftAppAdapter, CraftError, CraftUnavailableError, _run_proc


class AniCraftError(CraftError):
    """Raised when AniCraft experimental gating or animation export fails."""


@dataclass(frozen=True)
class AniCraftSpec:
    """Declarative shape-tween animation spec for AniCraft v0.3+."""

    svg_path: Path | None = None
    width: int = 1080
    height: int = 1080
    fps: int = 30
    format: Literal["apng", "webp", "png-seq"] = "apng"
    experimental: bool = False


def build_tween_commands(spec: AniCraftSpec) -> list[dict[str, Any]]:
    """Build AniCraft command sequence for importing and animating an SVG."""

    if not spec.experimental:
        raise AniCraftError("AniCraft integration requires experimental=True")
    cmds: list[dict[str, Any]] = [
        {
            "cmd": "file.new",
            "params": {"width": int(spec.width), "height": int(spec.height), "fps": int(spec.fps)},
        }
    ]
    if spec.svg_path is not None:
        cmds.append({"cmd": "file.import", "params": {"path": str(spec.svg_path)}})
    return cmds


def render_vector_tween(
    spec: AniCraftSpec,
    output: Path,
    *,
    source_file: Path | None = None,
    adapter: CraftAppAdapter | None = None,
) -> Path:
    """Export an animated alpha ``apng``, ``webp``, or PNG sequence via AniCraft."""

    if not spec.experimental:
        raise AniCraftError("AniCraft integration requires experimental=True")
    active = adapter or CraftAppAdapter("anicraft")
    cli = str(active.resolve_binary())
    out_path = Path(output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fmt = str(spec.format).lower()
    if fmt not in ("apng", "webp", "png-seq"):
        raise AniCraftError(f"Unsupported AniCraft format: {spec.format!r}")
    cmds = build_tween_commands(spec)
    try:
        with tempfile.TemporaryDirectory(prefix="ms-anicraft-") as tmp:
            doc = Path(source_file) if source_file else Path(tmp) / "tween.anicraft"
            if source_file is None:
                active.run_commands(cmds, output_path=doc)
            if fmt == "png-seq":
                _run_proc(
                    [cli, "render-seq", "--out", str(out_path), str(doc)],
                    active.default_timeout,
                    "anicraft-cli",
                )
            else:
                _run_proc(
                    [cli, fmt, "--out", str(out_path), str(doc)],
                    active.default_timeout,
                    "anicraft-cli",
                )
    except CraftUnavailableError:
        raise
    except CraftError as exc:
        raise AniCraftError(str(exc)) from exc
    return out_path


def materialize_scene_layer(
    layer: dict[str, Any],
    scratch: Path,
    *,
    width: int = 1080,
    height: int = 1080,
    fps: float = 30.0,
    base_dir: Path | None = None,
    index: int = 0,
    adapter: CraftAppAdapter | None = None,
) -> Path:
    """Materialize an experimental ``type: "anicraft"`` scene layer to APNG/WebP."""

    raw_svg = layer.get("svg_path") or layer.get("path")
    cand = Path(str(raw_svg)) if raw_svg else None
    svg_p = cand if (cand is None or cand.is_absolute() or base_dir is None) else (base_dir / cand)
    fmt = str(layer.get("format") or "apng").lower()
    spec = AniCraftSpec(
        svg_path=svg_p,
        width=int(layer.get("width", width)),
        height=int(layer.get("height", height)),
        fps=round(float(layer.get("fps", fps))),
        format="webp" if fmt == "webp" else "apng",
        experimental=bool(layer.get("experimental", False)),
    )
    out = scratch / f"anicraft_{index:02d}.{'webp' if spec.format == 'webp' else 'png'}"
    return render_vector_tween(spec, out, adapter=adapter)
