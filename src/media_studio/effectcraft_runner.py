"""Headless EffectCraft CLI runner, command execution, and composition rendering.

Purpose:
    Implements ``EffectCraftRunner``, ``EffectCraftError``, result dataclasses,
    and CLI availability checks on top of ``CraftAppAdapter("effectcraft")``.

Data & Logic Flow:
    Engine commands / ``.ecproj`` path -> ``EffectCraftRunner.exec`` /
    ``run_commands`` / ``render_comp`` -> ``CompRenderResult``.

Key Components:
    - ``EffectCraftError`` / ``MotionResult`` / ``CompRenderResult``
    - ``check_installation`` / ``EffectCraftRunner``
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from media_studio.craft_adapter import CraftAppAdapter, CraftError, CraftUnavailableError

logger = logging.getLogger(__name__)
EFFECTCRAFT = shutil.which("effectcraft-cli") or shutil.which("effectcraft")


def _subproc():
    return _e_get("subprocess", subprocess)


def _e_get(name: str, default):
    import sys as _sys

    mod = _sys.modules.get("media_studio.effectcraft")
    return getattr(mod, name, default) if mod is not None else default


class EffectCraftError(RuntimeError):
    """Raised when EffectCraft is unavailable, a project is malformed, or a render fails."""


@dataclass(frozen=True)
class MotionResult:
    """Outcome of one EffectCraft render pass."""

    output: Path
    """Rendered motion-graphics file (alpha channel where supported)."""

    ecp_path: Path
    """Generated or target EffectCraft project file (``.ecproj`` or legacy ``.ecp``)."""

    report_path: Path
    """JSON report written beside the output."""

    report: dict[str, Any]
    """Machine-readable report (duration, fps, resolution, checks, problems)."""

    @property
    def ok(self) -> bool:
        return bool(self.report.get("ok", False)) and self.output.exists()


@dataclass(frozen=True)
class CompRenderResult:
    """Outcome of a :meth:`EffectCraftRunner.render_comp` run (design 5.9)."""

    output: Path
    """Rendered composition file."""

    render_path: str
    """``gpu`` or ``cpu``: the path that actually produced the output."""

    gpu_requested: bool
    """Whether a GPU render was attempted (``auto`` or ``on`` mode)."""

    render_seconds: float
    """Wall-clock time of the successful render attempt (including fallback)."""

    duration_seconds: float | None
    """Composition duration from the engine info, or None when unreadable."""

    alpha_coverage: float | None
    """Mean alpha 0..1 for RGBA renders, None for RGB or unmeasurable output."""

    report_path: Path
    """JSON report written beside the output (``<output>.render.json``)."""

    @property
    def ok(self) -> bool:
        return self.output.exists()


def check_installation(cli_path: str | Path | None = None) -> Path:
    """Raise :class:`EffectCraftError` if ``effectcraft-cli`` is not on ``PATH``."""
    target = cli_path if cli_path is not None else _e_get("EFFECTCRAFT", EFFECTCRAFT)
    if target is None:
        hint = (
            "effectcraft is not on PATH (effectcraft-cli missing). Please install EffectCraft:\n"
            "  Binary tarball: https://github.com/storytold/effectcraft/releases\n"
            "  Extract to ~/.local/opt/effectcraft-0.19.0/bin/ and symlink into "
            "~/.local/bin/effectcraft-cli.\n"
            "Run 'ms doctor' to verify."
        )
        raise EffectCraftError(hint)
    try:
        return CraftAppAdapter("effectcraft", cli_path=target).resolve_binary()
    except CraftUnavailableError as exc:
        raise EffectCraftError(
            f"effectcraft is not on PATH (effectcraft-cli missing): {exc}"
        ) from exc


class EffectCraftRunner:
    """Headless driver for EffectCraft 0.19.0+."""

    def __init__(self, cli_path: str | Path | None = None, default_timeout: int = 60):
        self.cli_path = _e_get("check_installation", check_installation)(cli_path)
        self.default_timeout = default_timeout
        self._commands_cache: list[dict[str, Any]] | None = None
        self._adapter = CraftAppAdapter(
            "effectcraft", cli_path=self.cli_path, default_timeout=default_timeout
        )

    def get_commands_catalog(self, cached: bool = True) -> list[dict[str, Any]]:
        """Retrieve the catalog of engine commands supported by EffectCraft."""
        if cached and self._commands_cache is not None:
            return self._commands_cache
        try:
            catalog = self._adapter.list_commands(refresh=not cached)
        except CraftError as exc:
            raise EffectCraftError(str(exc)) from exc
        if cached:
            self._commands_cache = catalog
        return catalog

    def inspect(self, project_path: Path) -> dict[str, Any]:
        """Inspect project structure and active composition via 'info --json'."""
        if not project_path.exists():
            raise EffectCraftError(f"Project not found: {project_path}")

        argv = [str(self.cli_path), "info", "--project", str(project_path), "--json"]
        proc = _subproc().run(argv, capture_output=True, text=True, check=True)
        return json.loads(proc.stdout)

    def exec(
        self,
        command_id: str,
        params: dict[str, Any] | None = None,
        project_path: Path | None = None,
        save: bool = True,
        save_as: Path | None = None,
        empty: bool = False,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        """Execute one engine command via 'exec'."""
        argv = [str(self.cli_path)]
        if project_path:
            argv.extend(["--project", str(project_path)])
            if save:
                argv.append("--save")
        elif empty:
            argv.append("--empty")

        if save_as:
            argv.extend(["--save-as", str(save_as)])

        argv.extend(["exec", command_id])
        if params is not None:
            argv.extend(["--params", json.dumps(params)])

        effective_timeout = timeout or self.default_timeout
        proc = _subproc().run(argv, capture_output=True, text=True, timeout=effective_timeout)
        if proc.returncode != 0:
            raise EffectCraftError(
                f"Command '{command_id}' failed ({proc.returncode}): {proc.stderr.strip()}"
            )

        try:
            return json.loads(proc.stdout) if proc.stdout.strip() else {}
        except json.JSONDecodeError:
            return {"raw": proc.stdout.strip()}

    def run_commands(
        self,
        commands: list[dict[str, Any]],
        project_path: Path | None = None,
        save: bool = True,
        save_as: Path | None = None,
        empty: bool = False,
        timeout: int | None = None,
    ) -> list[dict[str, Any]]:
        """Run multiple commands sequentially using 'run --commands -'."""
        argv = [str(self.cli_path)]
        if project_path:
            argv.extend(["--project", str(project_path)])
            if save:
                argv.append("--save")
        elif empty:
            argv.append("--empty")

        if save_as:
            argv.extend(["--save-as", str(save_as)])

        argv.extend(["run", "--commands", "-"])

        stdin_content = self._adapter.build_script_payload(commands)
        effective_timeout = timeout or (self.default_timeout * max(1, len(commands)))
        proc = _subproc().run(
            argv,
            input=stdin_content,
            capture_output=True,
            text=True,
            timeout=effective_timeout,
        )
        if proc.returncode != 0:
            raise EffectCraftError(
                f"run_commands failed ({proc.returncode}): {proc.stderr.strip()}"
            )

        results: list[dict[str, Any]] = []
        for line in proc.stdout.strip().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                results.append(json.loads(line))
            except json.JSONDecodeError:
                results.append({"raw": line})
        return results

    def render_comp(
        self,
        project_path: Path,
        output_file: Path,
        comp: str | None = None,
        format: str = "prores",
        channels: str = "rgba",
        prores_profile: str = "4444",
        fps: float = 30.0,
        timeout: int = 180,
        gpu: str = "auto",
    ) -> CompRenderResult:
        """Render a composition to disk, defaulting to transparent ProRes 4444.

        ``gpu`` selects the render path (design 5.9): ``auto`` tries the GPU
        first and falls back to CPU, ``on`` is GPU-only, ``off`` is CPU-only.
        The returned result carries the render path, render time, composition
        duration, and (for RGBA) mean alpha coverage; a sidecar report is
        written next to the output.
        """
        if gpu not in ("auto", "on", "off"):
            raise EffectCraftError(f"invalid gpu mode {gpu!r}; use auto, on, or off")
        if not project_path.exists():
            raise EffectCraftError(f"Project not found: {project_path}")

        output_file.parent.mkdir(parents=True, exist_ok=True)
        base = [
            str(self.cli_path),
            "--project",
            str(project_path),
            "render",
            "--out",
            str(output_file),
            "--format",
            format,
            "--channels",
            channels,
            "--fps",
            str(fps),
        ]
        if comp:
            base.extend(["--comp", comp])
        if format == "prores":
            base.extend(["--prores", prores_profile])

        # `--gpu` is a global option, so it goes before the subcommand.
        attempts: list[tuple[str, list[str]]] = []
        if gpu in ("auto", "on"):
            attempts.append(("gpu", [*base[:3], "--gpu", *base[3:]]))
        if gpu in ("auto", "off"):
            attempts.append(("cpu", base))

        started = time.monotonic()
        last_error: EffectCraftError | None = None
        render_path = "cpu"
        for label, argv in attempts:
            try:
                proc = _subproc().run(argv, capture_output=True, text=True, timeout=timeout)
            except subprocess.TimeoutExpired:
                last_error = EffectCraftError(f"render timed out after {timeout}s ({label})")
                continue
            if proc.returncode == 0 and output_file.exists():
                render_path = label
                break
            detail = proc.stderr.strip() or f"no output written to {output_file}"
            last_error = EffectCraftError(
                f"render failed ({label}, exit {proc.returncode}): {detail}"
            )
        else:
            assert last_error is not None
            raise last_error
        render_seconds = round(time.monotonic() - started, 3)

        duration = self._comp_duration(project_path)
        alpha = self._alpha_coverage(output_file) if channels == "rgba" else None
        result = CompRenderResult(
            output=output_file,
            render_path=render_path,
            gpu_requested=gpu in ("auto", "on"),
            render_seconds=render_seconds,
            duration_seconds=duration,
            alpha_coverage=alpha,
            report_path=output_file.with_suffix(".render.json"),
        )
        result.report_path.write_text(
            json.dumps(
                {
                    "tool": "effectcraft",
                    "project": str(project_path),
                    "comp": comp,
                    "output": str(output_file),
                    "format": format,
                    "channels": channels,
                    "fps": fps,
                    "gpuMode": gpu,
                    "renderPath": render_path,
                    "gpuRequested": result.gpu_requested,
                    "renderSeconds": render_seconds,
                    "durationSeconds": duration,
                    "alphaCoverage": alpha,
                    "ok": result.ok,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        return result

    def _comp_duration(self, project_path: Path) -> float | None:
        """Composition duration from the engine's info, or None when unreadable."""
        try:
            data = self.inspect(project_path)
        except Exception:
            return None
        duration = (data.get("activeComp") or {}).get("duration")
        try:
            return float(duration) if duration is not None else None
        except (TypeError, ValueError):
            return None

    def _alpha_coverage(self, output: Path, timeout: int = 120) -> float | None:
        """Mean alpha of a rendered file as 0..1, via alphaextract + signalstats.

        Normalised per frame by YMAX so 8- and 12-bit alpha decode identically.
        Returns None when ffmpeg cannot measure the file.
        """
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-i",
            str(output),
            "-vf",
            "alphaextract,signalstats,metadata=print",
            "-f",
            "null",
            "-",
        ]
        try:
            proc = _subproc().run(cmd, capture_output=True, text=True, timeout=timeout)
        except (subprocess.TimeoutExpired, OSError):
            return None
        if proc.returncode != 0:
            return None
        stderr = proc.stderr
        yavgs = [float(v) for v in re.findall(r"YAVG[=:]\s*([0-9.]+)", stderr)]
        ymaxs = [float(v) for v in re.findall(r"YMAX[=:]\s*([0-9.]+)", stderr)]
        if not yavgs:
            return None
        ratios: list[float] = []
        for index, yavg in enumerate(yavgs):
            ymax = ymaxs[index] if index < len(ymaxs) else 255.0
            if ymax <= 0:
                continue
            ratios.append(yavg / ymax)
        if not ratios:
            return None
        return round(min(sum(ratios) / len(ratios), 1.0), 4)

    def render_frame(
        self,
        project_path: Path,
        output_png: Path,
        seconds: float = 0.0,
        comp: str | None = None,
        transparent: bool = True,
        scale: float = 1.0,
        timeout: int = 15,
    ) -> Path:
        """Render a single frame to PNG with transparent alpha background."""
        if not project_path.exists():
            raise EffectCraftError(f"Project not found: {project_path}")

        output_png.parent.mkdir(parents=True, exist_ok=True)
        argv = [
            str(self.cli_path),
            "--project",
            str(project_path),
            "render-frame",
            "--time",
            str(seconds),
            "--out",
            str(output_png),
            "--scale",
            str(scale),
        ]
        if comp:
            argv.extend(["--comp", comp])
        if transparent:
            argv.append("--transparent")

        proc = _subproc().run(argv, capture_output=True, text=True, timeout=timeout)
        if proc.returncode != 0 or not output_png.exists():
            raise EffectCraftError(
                f"Frame render failed ({proc.returncode}): {proc.stderr.strip()}"
            )
        return output_png
