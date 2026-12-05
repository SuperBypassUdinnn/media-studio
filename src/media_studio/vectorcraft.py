"""Headless VectorCraft vector & portal mask authoring via CraftAppAdapter.

Purpose:
    Automates VectorCraft v0.25+ geometric shapes, Pathfinder portals, SVG paths,
    and isolated stroke/fill layers via ``CraftAppAdapter("vectorcraft")``.

Data & Logic Flow:
    ``VectorArtSpec`` -> ``build_vector_commands`` -> ``CraftAppAdapter.run_commands``
    with ``safe_mode=True`` -> exported SVG asset for EffectCraft ``edit.pasteSvg``.

Key Components:
    - ``VectorCraftError`` / ``VectorArtSpec``
    - ``build_vector_commands`` / ``render_vector_asset`` / ``materialize_scene_svg``
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from media_studio.craft_adapter import CraftAppAdapter, CraftError, CraftUnavailableError

PORTAL_PRESETS = frozenset({"sparkle", "ring", "arch", "rounded_rect", "pill", "burst", "diamond"})


class VectorCraftError(CraftError):
    """Raised when building or exporting a VectorCraft vector asset fails."""


@dataclass(frozen=True)
class VectorArtSpec:
    """Declarative vector illustration and portal mask specification."""

    width: int = 400
    height: int = 400
    shapes: Sequence[Mapping[str, Any]] = ()
    paths: Sequence[Mapping[str, Any] | str] = ()
    portal_preset: str | None = None
    safe_mode: bool = True
    fill: str | Mapping[str, Any] | None = "#6366F1"
    stroke: str | Mapping[str, Any] | None = None
    stroke_width: float = 2.0
    scale: float | None = None
    name: str = "VectorArt"
    background: str | None = None
    save_project: Path | None = None
    commands: Sequence[Mapping[str, Any]] = ()


def _vc(cmd_id: str, params: dict[str, Any]) -> dict[str, Any]:
    return {"id": cmd_id, "params": params}


def _new_art(fill: Any, stroke: Any, weight: float) -> dict[str, Any]:
    def _p(v: Any) -> dict[str, Any]:
        if v is None or (isinstance(v, str) and v.strip().lower() in ("", "none")):
            return {"none": True}
        return dict(v) if isinstance(v, Mapping) else {"color": str(v)}

    f_obj, s_obj = _p(fill), _p(stroke)
    extra = {"weight": float(weight)} if "none" not in s_obj else {}
    return _vc("appearance.setNewArt", {"fill": f_obj, "stroke": s_obj, **extra})


def _cbox(cx: float, cy: float, r: float) -> dict[str, float]:
    return {"x": cx - r, "y": cy - r, "width": r * 2.0, "height": r * 2.0}


def _shape_command(s: Mapping[str, Any], dw: float, dh: float) -> dict[str, Any]:
    kind, g = str(s.get("kind") or "rectangle").strip().lower(), s.get
    rot = {"rotation": float(s["rotation"])} if "rotation" in s else {}
    w, h, mr = float(g("width", dw * 0.5)), float(g("height", dh * 0.5)), min(dw, dh)
    cx, cy = float(g("cx", dw * 0.5)), float(g("cy", dh * 0.5))
    x, y = float(g("x", 0.0)), float(g("y", 0.0))
    if kind in ("rectangle", "rect"):
        rv = g("radius", g("corner_radius"))
        rad = {"radius": float(rv)} if rv is not None else {}
        return _vc("shape.rectangle", {"x": x, "y": y, "width": w, "height": h, **rad, **rot})
    if kind in ("ellipse", "circle"):
        box = {"x": x, "y": y, "width": w, "height": h}
        if "cx" in s and "cy" in s and ("radius" in s or "r" in s):
            box = _cbox(cx, cy, float(g("radius", g("r", 40.0))))
        return _vc("shape.ellipse", {**box, **rot})
    if kind == "polygon":
        rp, sd = float(g("radius", mr * 0.35)), int(g("sides", 6))
        return _vc("shape.polygon", {"cx": cx, "cy": cy, "radius": rp, "sides": sd, **rot})
    if kind == "star":
        r1 = float(g("radius1", g("outer_radius", mr * 0.4)))
        r2 = float(g("radius2", g("inner_radius", r1 * 0.45)))
        p = {"cx": cx, "cy": cy, "radius1": r1, "radius2": r2, "points": int(g("points", 5))}
        return _vc("shape.star", {**p, **rot})
    if kind == "line":
        p = {"x1": float(g("x1", 0.0)), "y1": float(g("y1", 0.0))}
        p |= {"x2": float(g("x2", dw)), "y2": float(g("y2", dh))}
        return _vc("shape.line", p)
    if kind == "path":
        p: dict[str, Any] = {"closed": bool(g("closed", True))}
        if "d" in s:
            p["d"] = str(s["d"])
        if "anchors" in s:
            p["anchors"] = list(s["anchors"])
        return _vc("path.create", p)
    raise VectorCraftError(f"Unsupported VectorCraft shape kind: {kind!r}")


def _portal_commands(spec: VectorArtSpec, preset: str) -> list[dict[str, Any]]:
    w, h = float(spec.width), float(spec.height)
    cx, cy, e, aw = w * 0.5, h * 0.5, min(w, h), w * 0.6
    hdr = [
        _vc("layer.new", {"name": f"Portal_{preset}"}),
        _new_art(spec.fill, spec.stroke, spec.stroke_width),
    ]
    bool_op: str | None = None
    if preset == "sparkle":
        st = {"cx": cx, "cy": cy, "radius1": e * 0.45, "radius2": e * 0.13, "points": 4}
        body = [_vc("shape.star", st), _vc("shape.ellipse", _cbox(cx, cy, e * 0.16))]
        bool_op = "unite"
    elif preset == "ring":
        c1, c2 = _cbox(cx, cy, e * 0.44), _cbox(cx, cy, e * 0.24)
        body, bool_op = [_vc("shape.ellipse", c1), _vc("shape.ellipse", c2)], "minusFront"
    elif preset == "arch":
        ax, ry = cx - aw * 0.5, h * 0.1 + aw * 0.5
        top = _vc("shape.ellipse", {"x": ax, "y": h * 0.1, "width": aw, "height": aw})
        bot_p = {"x": ax, "y": ry, "width": aw, "height": max(20.0, h * 0.9 - ry)}
        body, bool_op = [top, _vc("shape.rectangle", bot_p)], "unite"
    elif preset in ("rounded_rect", "pill"):
        rx, ry = (w * 0.08, h * 0.08) if preset == "rounded_rect" else (w * 0.06, h * 0.2)
        rad = e * (0.16 if preset == "rounded_rect" else 0.3)
        rp = {"x": rx, "y": ry, "width": w - 2 * rx, "height": h - 2 * ry, "radius": rad}
        body = [_vc("shape.rectangle", rp)]
    elif preset == "burst":
        st = {"cx": cx, "cy": cy, "radius1": e * 0.46, "radius2": e * 0.33, "points": 10}
        body = [_vc("shape.star", st)]
    else:
        body = [_vc("shape.polygon", {"cx": cx, "cy": cy, "radius": e * 0.44, "sides": 4})]
    tail = [_vc("select.all", {}), _vc(f"object.pathfinder.{bool_op}", {})] if bool_op else []
    return [*hdr, *body, *tail]


def build_vector_commands(
    spec: VectorArtSpec, *, include_file_new: bool = True
) -> list[dict[str, Any]]:
    """Compile a ``VectorArtSpec`` into ordered VectorCraft commands."""

    if int(spec.width) <= 0 or int(spec.height) <= 0:
        raise VectorCraftError(f"width and height must be positive, got {spec.width}x{spec.height}")
    cmds: list[dict[str, Any]] = []
    if include_file_new:
        np: dict[str, Any] = {"width": int(spec.width), "height": int(spec.height)}
        np |= {"units": "Pixels", "title": spec.name}
        if spec.background in ("transparent", "white"):
            np["backgroundContents"] = spec.background
        cmds.append(_vc("file.new", np))
    if spec.portal_preset:
        preset = spec.portal_preset.strip().lower().replace("-", "_")
        if preset not in PORTAL_PRESETS:
            raise VectorCraftError(f"Unknown portal_preset {spec.portal_preset!r}")
        cmds.extend(_portal_commands(spec, preset))

    norm_paths = [{"kind": "path", **({"d": p} if isinstance(p, str) else p)} for p in spec.paths]
    active_layer: str | None = None
    for item in [*spec.shapes, *norm_paths]:
        if (ln := item.get("layer")) and str(ln) != active_layer:
            active_layer = str(ln)
            cmds.append(_vc("layer.new", {"name": active_layer}))
        sw = float(item.get("stroke_width", spec.stroke_width))
        cmds.append(_new_art(item.get("fill", spec.fill), item.get("stroke", spec.stroke), sw))
        cmds.append(_shape_command(item, float(spec.width), float(spec.height)))

    cmds.extend(dict(raw_cmd) for raw_cmd in spec.commands)
    if spec.save_project is not None:
        cmds.append(_vc("file.saveAs", {"path": str(spec.save_project), "format": "vectorcraft"}))
    return cmds


def _check_roots(path: Path, roots: Sequence[Path], label: str) -> None:
    if roots and not any(path.resolve().is_relative_to(Path(r).resolve()) for r in roots):
        raise VectorCraftError(f"{label} path {path} is outside configured automation roots")


def render_vector_asset(
    spec: VectorArtSpec,
    output_svg: Path,
    *,
    source_file: Path | None = None,
    adapter: CraftAppAdapter | None = None,
    read_roots: Sequence[Path] = (),
    write_roots: Sequence[Path] = (),
) -> Path:
    """Author or export a VectorCraft SVG via ``CraftAppAdapter`` with ``--safe-mode``."""

    active, out_path = adapter or CraftAppAdapter("vectorcraft"), Path(output_svg)
    _check_roots(out_path, write_roots, "output")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    extra = ["--scale", str(spec.scale)] if spec.scale is not None else []
    src = Path(source_file) if source_file is not None else None
    try:
        if src is not None:
            _check_roots(src, read_roots, "source")
            if not src.is_file():
                raise VectorCraftError(f"VectorCraft source file not found: {src}")
        has_edits = bool(spec.shapes or spec.paths or spec.portal_preset or spec.commands)
        cmds = (
            build_vector_commands(spec, include_file_new=src is None)
            if (src is None or has_edits)
            else []
        )
        run_kw: dict[str, Any] = {"input_path": src, "output_path": out_path}
        run_kw |= {"extra_args": extra, "safe_mode": bool(spec.safe_mode)}
        active.run_commands(cmds, **run_kw)
    except CraftUnavailableError:
        raise
    except CraftError as exc:
        raise VectorCraftError(str(exc)) from exc
    return out_path


def materialize_scene_svg(
    layer: Mapping[str, Any],
    scratch: Path,
    *,
    width: int,
    height: int,
    base_dir: Path | None = None,
    index: int = 0,
    adapter: CraftAppAdapter | None = None,
) -> str:
    """Materialize a ``type: "vectorcraft"`` scene layer and return its SVG markup."""

    g, raw_src, dim = layer.get, layer.get("source_file") or layer.get("path"), min(width, height)
    cand = Path(str(raw_src)) if raw_src else None
    src = cand if (cand is None or cand.is_absolute() or base_dir is None) else (base_dir / cand)
    kw: dict[str, Any] = {"width": int(g("artboard_width", g("width", dim)))}
    kw |= {"height": int(g("artboard_height", g("height", dim))), "fill": g("fill", "#6366F1")}
    kw |= {"shapes": tuple(g("shapes") or ()), "paths": tuple(g("paths") or ())}
    kw |= {"portal_preset": str(layer["portal_preset"]) if g("portal_preset") else None}
    kw |= {"safe_mode": bool(g("safe_mode", True)), "stroke": g("stroke")}
    kw |= {"stroke_width": float(g("stroke_width", 2.0)), "commands": tuple(g("commands") or ())}
    if "vector_scale" in layer:
        kw["scale"] = float(layer["vector_scale"])
    spec = VectorArtSpec(**kw)
    key = f"{index}:{spec.width}x{spec.height}:{spec.portal_preset}:{len(spec.shapes)}:{src}"
    out = scratch / f"vectorcraft_{index:02d}_{hashlib.sha256(key.encode()).hexdigest()[:10]}.svg"
    svg_file = render_vector_asset(spec, out, source_file=src, adapter=adapter)
    return svg_file.read_text(encoding="utf-8")
