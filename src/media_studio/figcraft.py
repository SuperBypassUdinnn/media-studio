"""Headless FigCraft UI card authoring and rendering via CraftAppAdapter.

Purpose:
    Automates FigCraft v0.19+ UI card composition and export on top of
    ``CraftAppAdapter("figcraft")``, syncing ``project.yaml`` brand tokens
    into Light/Dark variable modes and outputting ``--no-system-fonts`` PNG/SVG.

Data & Logic Flow:
    ``FigCraftCardSpec`` -> ``resolve_theme_tokens`` -> ``build_ui_card_commands``
    -> ``CraftAppAdapter.run_commands`` -> ``figcraft-cli render`` / ``export``.

Key Components:
    - ``FigCraftError`` / ``FigCraftCardSpec``
    - ``resolve_theme_tokens`` / ``build_ui_card_commands``
    - ``render_ui_card`` / ``materialize_scene_layer``
"""

from __future__ import annotations

import hashlib
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from media_studio.craft_adapter import CraftAppAdapter, CraftError, CraftUnavailableError, _run_proc
from media_studio.promo_backdrop import hex_luminance


class FigCraftError(CraftError):
    """Raised when building, rendering, or exporting a FigCraft UI card fails."""


@dataclass(frozen=True)
class FigCraftCardSpec:
    """Declarative UI card specification for FigCraft v0.19+."""

    title: str = ""
    subtitle: str = ""
    body: str = ""
    items: Sequence[str] = ()
    theme: Literal["dark", "light"] = "dark"
    palette: Mapping[str, str] = field(default_factory=dict)
    font_family: str = "Inter"
    width: int = 640
    height: int = 400
    scale: float = 2.0
    format: Literal["png", "svg"] = "png"
    no_system_fonts: bool = True
    corner_radius: float = 24.0
    padding: float = 36.0
    gap: float = 14.0
    transparent: bool = True
    node_name: str = "Card"
    collection_name: str = "BrandTheme"


def _is_light(hex_color: str) -> bool:
    return bool(hex_color) and hex_luminance(hex_color) >= 0.45


def _pick(pal: Mapping[str, str], keys: tuple[str, ...], want_light: bool, default: str) -> str:
    for key in keys:
        if (val := pal.get(key, "")) and _is_light(val) == want_light:
            return val
    return default


def resolve_theme_tokens(palette: Mapping[str, str] | None = None) -> dict[str, dict[str, str]]:
    """Map ``project.yaml`` brand palette entries into Light and Dark variable modes."""

    p = {str(k): str(v) for k, v in (palette or {}).items() if v}
    g = p.get
    bd_d = g("border_dark") or g("secondary") or g("border") or "#1E293B"

    def _pair(k: str, l_fb: str, d_fb: str) -> dict[str, str]:
        return {"Light": g(f"{k}_light") or g(k) or l_fb, "Dark": g(f"{k}_dark") or g(k) or d_fb}

    return {
        "surface": {
            "Light": g("surface_light") or _pick(p, ("surface", "primary"), True, "#F4F7FC"),
            "Dark": g("surface_dark") or _pick(p, ("surface", "primary"), False, "#0B1020"),
        },
        "border": {"Light": g("border_light") or g("border") or "#E2E8F0", "Dark": bd_d},
        "ink": {
            "Light": g("ink_light") or _pick(p, ("ink",), False, "#0F172A"),
            "Dark": g("ink_dark") or _pick(p, ("ink", "text"), True, "#F8FAFC"),
        },
        "muted": _pair("muted", "#475569", "#94A3B8"),
        "accent": _pair("accent", "#6366F1", "#8B5CF6"),
    }


def _validate_spec(spec: FigCraftCardSpec) -> tuple[str, str]:
    theme, fmt = str(spec.theme).strip().lower(), str(spec.format).strip().lower()
    if theme not in ("dark", "light"):
        raise FigCraftError(f"theme must be 'dark' or 'light', got {spec.theme!r}")
    if fmt not in ("png", "svg", "jpg", "webp"):
        raise FigCraftError(f"format must be png/svg/jpg/webp, got {spec.format!r}")
    if int(spec.width) <= 0 or int(spec.height) <= 0:
        raise FigCraftError(f"width and height must be positive, got {spec.width}x{spec.height}")
    if float(spec.scale) <= 0.0:
        raise FigCraftError(f"scale must be positive, got {spec.scale}")
    return theme, fmt


def _fc(command: str, params: dict[str, Any]) -> dict[str, Any]:
    return {"command": command, "params": params}


def _txt(name: str, text: str, w: float, font: str, sz: int, wt: int, var: str) -> dict[str, Any]:
    p = {"fontFamily": font, "fontSize": sz, "fontWeight": wt, "fill": {"$var": var}}
    return {
        "type": "text",
        "name": name,
        "text": text,
        "width": w,
        "props": {**p, "textAutoResize": "height"},
    }


def build_ui_card_commands(spec: FigCraftCardSpec) -> list[dict[str, Any]]:
    """Compile a ``FigCraftCardSpec`` into ordered FigCraft ``run`` commands."""

    theme, _ = _validate_spec(spec)
    tokens, cw = resolve_theme_tokens(spec.palette), max(80.0, float(spec.width) - 2 * spec.padding)
    font, h, col = str(spec.font_family or "Inter"), int(spec.height), spec.collection_name
    bar_p = {"cornerRadius": 3, "fill": {"$var": "accent"}}
    bar = {"type": "rectangle", "name": "AccentBar", "width": max(48, round(spec.width * 0.12))}
    children: list[dict[str, Any]] = [{**bar, "height": 6, "props": bar_p}]
    rows = (
        (spec.subtitle, "Subtitle", 0.042, 600, "accent"),
        (spec.title, "Title", 0.08, 700, "ink"),
        (spec.body, "Body", 0.045, 400, "muted"),
    )
    for txt, nm, ratio, wt, vn in rows:
        if txt:
            children.append(_txt(nm, str(txt), cw, font, max(13, round(h * ratio)), wt, vn))
    for i, item in enumerate(spec.items):
        children.append(
            _txt(f"Item_{i}", f"- {item}", cw, font, max(13, round(h * 0.042)), 500, "ink")
        )
    bg: Any = "#00000000" if spec.transparent else {"$var": "surface"}
    fp: dict[str, Any] = {"layout": "vertical", "padding": float(spec.padding)}
    fp |= {"gap": float(spec.gap), "cornerRadius": float(spec.corner_radius)}
    fp |= {"fill": {"$var": "surface"}, "stroke": {"$var": "border"}, "strokeWeight": 1.5}
    frame: dict[str, Any] = {"type": "frame", "name": spec.node_name, "x": 0, "y": 0}
    frame |= {"width": int(spec.width), "height": h, "props": fp, "children": children}
    v_cmds = [
        _fc("variable.create", {"collection": col, "name": k, "type": "color", "values": v})
        for k, v in tokens.items()
    ]
    return [
        _fc("page.setBackground", {"color": bg}),
        _fc("variable.createCollection", {"name": col, "modes": ["Light", "Dark"]}),
        *v_cmds,
        _fc("node.create", frame),
        _fc("variable.setMode", {"collection": col, "mode": theme.capitalize()}),
    ]


def _invoke_output(
    adapter: CraftAppAdapter, proj: Path, out: Path, *, fmt: str, scale: float, no_sys: bool
) -> None:
    cli = str(adapter.resolve_binary())
    tail = ["export", "--format", "svg"] if fmt == "svg" else ["render", "--scale", str(scale)]
    argv = [cli, *(["--no-system-fonts"] if no_sys else []), *tail, "--out", str(out), str(proj)]
    _run_proc(argv, adapter.default_timeout, adapter.dialect.cli_name)


def render_ui_card(
    spec: FigCraftCardSpec,
    output: Path,
    *,
    source_file: Path | None = None,
    save_project: Path | None = None,
    adapter: CraftAppAdapter | None = None,
) -> Path:
    """Render or export a FigCraft UI card to PNG or SVG via ``CraftAppAdapter``."""

    _, fmt = _validate_spec(spec)
    active, out_path = adapter or CraftAppAdapter("figcraft"), Path(output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    no_sys, scale = bool(spec.no_system_fonts), float(spec.scale)
    if source_file is not None:
        proj = Path(source_file)
        if not proj.is_file():
            raise FigCraftError(f"FigCraft source file not found: {proj}")
        _invoke_output(active, proj, out_path, fmt=fmt, scale=scale, no_sys=no_sys)
        return out_path

    cmds = build_ui_card_commands(spec)
    try:
        with tempfile.TemporaryDirectory(prefix="ms-figcraft-proj-") as tmp:
            proj = Path(save_project) if save_project else Path(tmp) / "card.figcraft"
            proj.parent.mkdir(parents=True, exist_ok=True)
            active.run_commands(cmds, output_path=proj, no_system_fonts=no_sys)
            _invoke_output(active, proj, out_path, fmt=fmt, scale=scale, no_sys=no_sys)
    except CraftUnavailableError:
        raise
    except CraftError as exc:
        raise FigCraftError(str(exc)) from exc
    return out_path


def materialize_scene_layer(
    layer: Mapping[str, Any],
    scratch: Path,
    *,
    width: int,
    height: int,
    base_dir: Path | None = None,
    index: int = 0,
    adapter: CraftAppAdapter | None = None,
) -> Path:
    g = layer.get
    raw_src = g("source_file") or g("path")
    cand = Path(str(raw_src)) if raw_src else None
    src = cand if (cand is None or cand.is_absolute() or base_dir is None) else (base_dir / cand)
    sc_raw = g("dpr", g("render_scale"))
    if sc_raw is None and isinstance(g("scale"), (int, float)) and not isinstance(g("scale"), bool):
        sc_raw = g("scale")
    cw = int(g("card_width", g("width", max(520, round(width * 0.52)))))
    ch = int(g("card_height", g("height", max(320, round(height * 0.48)))))
    kw: dict[str, Any] = {
        k: float(layer[k]) for k in ("corner_radius", "padding", "gap") if k in layer
    }
    kw |= {"title": str(g("title") or ""), "subtitle": str(g("subtitle") or "")}
    kw |= {"body": str(g("body") or ""), "items": tuple(str(x) for x in (g("items") or ()))}
    kw |= {"theme": str(g("theme") or "dark"), "palette": dict(g("palette") or {})}
    kw |= {"font_family": str(g("font_family") or "Inter"), "width": cw, "height": ch}
    kw |= {"scale": float(sc_raw if sc_raw is not None else 2.0)}
    kw |= {"no_system_fonts": bool(g("no_system_fonts", True))}
    kw |= {"transparent": bool(g("transparent", True))}
    spec = FigCraftCardSpec(**kw)
    key = f"{index}:{spec.title}:{spec.theme}:{cw}x{ch}:{spec.scale}:{src}"
    save_p = Path(str(layer["save_project"])) if g("save_project") else None
    out = scratch / f"figcraft_{index:02d}_{hashlib.sha256(key.encode()).hexdigest()[:10]}.png"
    return render_ui_card(spec, out, source_file=src, save_project=save_p, adapter=adapter)
