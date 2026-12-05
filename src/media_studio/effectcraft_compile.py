"""Legacy EffectCraft spec compiler (.ecp/.ecproj) and render wrapper.

Purpose:
    Validates motion spec dictionaries, compiles layers and keyframed tracks
    into EffectCraft ``.ecproj`` project files, and renders them via
    ``EffectCraftRunner``.

Data & Logic Flow:
    Motion spec dict -> ``build_ecp`` / ``_compile_spec_to_ecproj`` ->
    ``render`` -> ``MotionResult``.

Key Components:
    - ``_validate_spec`` / ``build_ecp`` / ``_compile_spec_to_ecproj`` / ``render``
"""

from __future__ import annotations

import json
import logging
import subprocess
import time
from pathlib import Path
from typing import Any

from media_studio.effectcraft_runner import (
    EFFECTCRAFT,
    EffectCraftError,
    EffectCraftRunner,
    MotionResult,
    check_installation,
)

logger = logging.getLogger(__name__)


def _e_get(name: str, default):
    import sys as _sys

    mod = _sys.modules.get("media_studio.effectcraft")
    return getattr(mod, name, default) if mod is not None else default


def _kf_cmds(layer_name: str, keyframes: dict[str, Any]) -> list[dict[str, Any]]:
    from media_studio.effectcraft_motion import _keyframe_commands

    return _keyframe_commands(layer_name, keyframes)


def _validate_spec(spec: dict) -> None:
    if not isinstance(spec, dict):
        raise EffectCraftError("motion spec must be a dict")
    for key in ("width", "height", "fps", "duration"):
        if key in spec and not isinstance(spec[key], (int, float)):
            raise EffectCraftError(f"motion spec {key} must be a number")


def build_ecp(spec: dict, output_path: Path) -> Path:
    """Serialise a motion-graphics spec as an EffectCraft JSON document."""
    _validate_spec(spec)

    project = {
        "version": "1.0",
        "composition": {
            "width": int(spec.get("width", 1280)),
            "height": int(spec.get("height", 720)),
            "fps": float(spec.get("fps", 30.0)),
            "duration": float(spec.get("duration", 3.0)),
        },
        "layers": list(spec.get("layers", [])),
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(project, indent=2) + "\n", encoding="utf-8")
    return output_path


def _compile_spec_to_ecproj(spec_path: Path, ecproj_path: Path) -> None:
    """Compile a high-level spec dictionary into a native .ecproj project."""
    ecproj_path.parent.mkdir(parents=True, exist_ok=True)
    spec_data = json.loads(spec_path.read_text(encoding="utf-8"))
    comp_info = spec_data.get("composition", {})

    width = int(comp_info.get("width", 1280))
    height = int(comp_info.get("height", 720))
    fps = float(comp_info.get("fps", 30.0))
    duration = float(comp_info.get("duration", 3.0))

    cmds: list[dict[str, Any]] = [
        {
            "id": "comp.new",
            "params": {
                "name": "Main",
                "width": width,
                "height": height,
                "fps": fps,
                "duration": duration,
            },
        }
    ]

    for layer in spec_data.get("layers", []):
        ltype = layer.get("type")
        params = layer.get("params", {})
        if ltype == "text":
            text_params: dict[str, Any] = {
                "text": params.get("text", ""),
                "size": float(params.get("font_size", 64.0)),
            }
            if layer.get("name"):
                text_params["name"] = layer["name"]
            # Comp-space anchor: [x, y] in pixels. Without it EffectCraft centres the layer.
            if params.get("position") is not None:
                text_params["position"] = [float(v) for v in params["position"]]
            if params.get("fill") is None and params.get("color") is not None:
                col_val = params["color"]
                if not (
                    isinstance(col_val, str) and col_val.startswith("{") and col_val.endswith("}")
                ):
                    text_params["fill"] = col_val
            for optional in (
                "fill",
                "font",
                "justify",
                "tracking",
                "stroke",
                "strokeWidth",
                "box",
            ):
                if params.get(optional) is not None:
                    text_params[optional] = params[optional]
            cmds.append({"id": "layer.newText", "params": text_params})
            layer_name = text_params.get("name")
            if layer_name and params.get("keyframes"):
                cmds.extend(_kf_cmds(layer_name, params["keyframes"]))
            # Apply outer glow when the layer requests it (AMV cyber titles,
            # etc.). glow_intensity is recorded in the spec; the engine's
            # outerGlow command carries no intensity parameter, so it is
            # applied at the default strength.
            if params.get("glow"):
                layer_name = text_params.get("name")
                if layer_name:
                    cmds.append({"id": "layer.style.outerGlow", "params": {"layers": [layer_name]}})
        elif ltype == "image":
            image_path = params.get("path")
            if image_path:
                cmds.append(
                    {
                        "id": "file.import",
                        "params": {
                            "paths": [image_path],
                            "addToComp": True,
                        },
                    }
                )
        elif ltype == "solid":
            solid_params: dict[str, Any] = {"name": layer.get("name", "Solid")}
            for optional in ("color", "width", "height"):
                if params.get(optional) is not None:
                    solid_params[optional] = params[optional]
            cmds.append({"id": "layer.newSolid", "params": solid_params})
            layer_name = solid_params.get("name", "Solid")
            if params.get("position") is not None and not params.get("keyframes", {}).get(
                "position"
            ):
                cmds.append(
                    {
                        "id": "layer.setTransform",
                        "params": {
                            "layers": [layer_name],
                            "prop": "position",
                            "value": params["position"],
                        },
                    }
                )
            if params.get("keyframes"):
                cmds.extend(_kf_cmds(layer_name, params["keyframes"]))
            if params.get("opacity") is not None and not params.get("keyframes", {}).get("opacity"):
                layer_name = solid_params.get("name", "Solid")
                raw_op = float(params["opacity"])
                opacity_val = raw_op * 100.0 if raw_op <= 1.0 else raw_op
                cmds.append(
                    {
                        "id": "layer.setTransform",
                        "params": {
                            "layers": [layer_name],
                            "prop": "opacity",
                            "value": opacity_val,
                        },
                    }
                )

    runner = _e_get("EffectCraftRunner", EffectCraftRunner)()
    runner.run_commands(cmds, empty=True, save_as=ecproj_path)


def render(
    project_path: Path,
    output: Path,
    *,
    fps: float = 30.0,
    transparent: bool = True,
) -> MotionResult:
    """Run ``effectcraft render`` on a project file and return the output path.

    Handles both native ``.ecproj`` projects and spec JSON files automatically.
    """
    _e_get("check_installation", check_installation)()

    # If project_path is a legacy spec (.ecp or json missing schema), compile to native .ecproj
    actual_project = project_path
    is_spec = project_path.suffix in (".ecp", ".json")
    if not is_spec and project_path.exists():
        try:
            content = project_path.read_text(encoding="utf-8")
            data = json.loads(content)
            if isinstance(data, dict) and "schema" not in data:
                is_spec = True
        except Exception:
            pass

    if is_spec:
        compiled_proj = project_path.with_name(project_path.stem + "_compiled.ecproj")
        try:
            _compile_spec_to_ecproj(project_path, compiled_proj)
            actual_project = compiled_proj
        except Exception as exc:
            logger.warning("Failed to compile spec to ecproj: %s; trying raw file", exc)

    cmd = [
        str(_e_get("EFFECTCRAFT", EFFECTCRAFT)),
        "--project",
        str(actual_project),
        "render",
        "--out",
        str(output),
        "--fps",
        str(fps),
    ]

    if transparent:
        cmd.extend(["--format", "prores", "--channels", "rgba", "--prores", "4444"])
    else:
        cmd.extend(["--format", "h264", "--channels", "rgb"])

    start_time = time.monotonic()
    completed = _e_get("subprocess", subprocess).run(cmd, capture_output=True, text=True)
    elapsed = time.monotonic() - start_time

    ok = completed.returncode == 0 and output.exists()
    report: dict[str, Any] = {
        "tool": "effectcraft",
        "binary": str(_e_get("EFFECTCRAFT", EFFECTCRAFT)),
        "project": str(project_path),
        "output": str(output),
        "returncode": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
        "duration_sec": elapsed,
        "ok": ok,
        "problems": [],
    }

    if completed.returncode != 0:
        report["problems"].append(f"effectcraft exited {completed.returncode}")
        if completed.stderr:
            report["problems"].append(completed.stderr.strip().splitlines()[-1])
    if not output.exists():
        report["problems"].append(f"no output written: {output}")

    report_path = output.with_suffix(".json")
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    return MotionResult(
        output=output,
        ecp_path=project_path,
        report_path=report_path,
        report=report,
    )
