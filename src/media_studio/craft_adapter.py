"""Dialect-aware headless CLI and MCP adapter for Storytold Craft applications.

Purpose: Shared subprocess/command driver for Storytold Craft Suite + EffectCraft/FilmCraft.
Data & Logic Flow: ``CRAFT_DIALECTS`` -> ``CraftAppAdapter`` -> ``CraftCommandResult``.
Key Components: ``CraftError``, ``CraftUnavailableError``, ``CraftCliDialect``, ``CraftAppAdapter``.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class CraftError(RuntimeError):
    """Raised when a Craft CLI invocation fails or receives invalid input."""


class CraftUnavailableError(CraftError):
    """Raised when the requested Craft CLI binary cannot be resolved on disk."""


@dataclass(frozen=True)
class CraftCliDialect:
    """CLI and MCP flag conventions for one Storytold Craft application."""

    app: str
    cli_name: str
    script_format: str
    project_suffix: str | None = None
    commands_args: tuple[str, ...] = ("commands",)
    mcp_read_root_flag: str | None = "--automation-read-root"
    mcp_write_root_flag: str | None = "--automation-write-root"
    mcp_connect_flag: str = "--connect"
    supports_safe_mode: bool = False
    supports_no_system_fonts: bool = False
    extra_before_output: bool = False


@dataclass(frozen=True)
class CraftCommandResult:
    """Outcome of a single ``CraftAppAdapter.run_commands`` invocation."""

    ok: bool
    returncode: int
    argv: list[str]
    stdout: str
    stderr: str
    parsed: Any = None


def _mk(
    a: str,
    fmt: str,
    suf: str | None,
    fl: str = "",
    c: str = "--connect",
    *,
    extra_before_output: bool = False,
) -> CraftCliDialect:
    r = None if "nr" in fl else ("--read-root" if "sr" in fl else "--automation-read-root")
    w = None if "nr" in fl else ("--write-root" if "sr" in fl else "--automation-write-root")
    cmds = ("commands", "--json") if "j" in fl else ("commands",)
    return CraftCliDialect(
        a,
        f"{a}-cli",
        fmt,
        suf,
        cmds,
        r,
        w,
        c,
        "sf" in fl,
        "nf" in fl,
        extra_before_output,
    )


CRAFT_DIALECTS: dict[str, CraftCliDialect] = {
    "soundcraft": _mk("soundcraft", "soundcraft_script", ".scraft", "j"),
    "figcraft": _mk("figcraft", "figcraft_run", ".figcraft", "j,nf", "--attach"),
    "vectorcraft": _mk("vectorcraft", "vectorcraft_cmds", ".vcraft", "sf"),
    "photocraft": _mk("photocraft", "photocraft_run", ".pcraft", "j", "--bridge"),
    "designcraft": _mk("designcraft", "designcraft_cmd", ".designcraft", extra_before_output=True),
    "materialcraft": _mk("materialcraft", "material_positional", ".sbs", "sr", "--bridge"),
    "texturecraft": _mk("texturecraft", "material_positional", ".tcraft", "sr", "--bridge"),
    "anicraft": _mk("anicraft", "anicraft_json_array", ".anicraft", "", "--bridge"),
    "lightcraft": _mk("lightcraft", "lightcraft_kv", None, "j,nr"),
    "effectcraft": _mk("effectcraft", "effectcraft_run", ".ecproj", "j", "--bridge"),
    "filmcraft": _mk("filmcraft", "filmcraft_run", ".fcproj", "j,nr", "--bridge"),
}
_PKEYS = {"anicraft_json_array": "cmd", "lightcraft_kv": "command", "figcraft_run": "command"}
_OUT_FLAGS = {"figcraft_run": "--out", "photocraft_run": "--out", "anicraft_json_array": "--save"}
_EXT_MAP = {"soundcraft_script": ".txt", "filmcraft_run": ".jsonl"}


def _norm(entry: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    cid = str(entry.get("id") or entry.get("command") or entry.get("cmd") or "").strip()
    if not cid:
        raise CraftError("Command entry missing 'id', 'command', or 'cmd' key")
    p = entry.get("params")
    if p is not None and not isinstance(p, dict):
        raise CraftError(f"Command '{cid}' params must be a dict, got {type(p).__name__}")
    return cid, p or {}


def _parse_output(text: str) -> Any:
    if not (s := text.strip()):
        return None
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        rows, ok = [], False
        for t in filter(None, map(str.strip, s.splitlines())):
            try:
                rows.append(json.loads(t))
                ok = True
            except json.JSONDecodeError:
                rows.append({"raw": t})
        return rows if ok else None


def _run_proc(argv: list[str], timeout: int, label: str) -> subprocess.CompletedProcess[str]:
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise CraftError(f"{label} timed out after {timeout}s") from exc
    if proc.returncode != 0:
        raw = proc.stderr if proc.stderr.strip() else proc.stdout
        tail = "\n".join([x.strip() for x in raw.splitlines() if x.strip()][-8:])[-400:]
        raise CraftError(f"{label} failed (exit {proc.returncode}): {tail or 'unknown error'}")
    return proc


def _opt(argv: list[str], flag: str, val: str | None) -> None:
    if val is not None:
        argv.extend([flag, val])


def _cmd_flags(fmt: str, norm: list[tuple[str, dict[str, Any]]]) -> list[str]:
    out: list[str] = []
    for c, p in norm:
        if fmt == "lightcraft_kv":
            kv = [f"{k}={v if isinstance(v, str) else json.dumps(v)}" for k, v in p.items()]
            out += [c, *kv]
        elif fmt in {"soundcraft_script", "designcraft_cmd"}:
            out += ["--cmd", f"{c}={json.dumps(p)}" if p else c]
        else:
            out += ["--cmd", c, *(["--params", json.dumps(p)] if p else [])]
    return out


class CraftAppAdapter:
    """Shared dialect-aware driver for a Storytold Craft CLI application."""

    def __init__(
        self,
        dialect: str | CraftCliDialect,
        cli_path: str | Path | None = None,
        *,
        default_timeout: int = 120,
        opt_root: Path | None = None,
    ) -> None:
        d = CRAFT_DIALECTS.get(dialect) if isinstance(dialect, str) else dialect
        if d is None:
            raise CraftError(f"Unknown Craft dialect: {dialect!r}")
        self.dialect, self._explicit_cli_path = d, cli_path
        self.default_timeout, self._opt_root = default_timeout, opt_root
        self._commands_cache: list[dict[str, Any]] | None = None
        self._def_in = "sample" if d.app == "materialcraft" else "builtin:material_ball"

    def resolve_binary(self) -> Path:
        """Locate the CLI executable via override, env var, PATH, or ~/.local/opt."""
        d, exp = self.dialect, self._explicit_cli_path
        env = os.environ.get(f"MS_{d.app.upper()}_BIN")
        for c in filter(None, [exp] if exp is not None else [env, d.cli_name]):
            if (p := Path(c)).is_file():
                return p
            if found := shutil.which(str(c)):
                return Path(found)
        if exp is not None:
            raise CraftUnavailableError(f"{d.cli_name} override missing: {exp}")
        opt = self._opt_root or Path.home() / ".local" / "opt"
        for m in sorted(opt.glob(f"{d.app}-*/bin/{d.cli_name}"), reverse=True):
            if m.is_file():
                return m
        raise CraftUnavailableError(f"{d.cli_name} not found on PATH or under {opt}")

    def _base(self, safe_mode: bool = False, no_system_fonts: bool = False) -> list[str]:
        try:
            argv = [str(self.resolve_binary())]
        except CraftUnavailableError:
            if self._explicit_cli_path is not None:
                raise
            argv = [self.dialect.cli_name]
        d = self.dialect
        argv += ["--safe-mode"] if safe_mode and d.supports_safe_mode else []
        argv += ["--no-system-fonts"] if no_system_fonts and d.supports_no_system_fonts else []
        return argv

    def is_available(self) -> bool:
        """Return True when the underlying CLI binary can be resolved."""
        try:
            return bool(self.resolve_binary())
        except CraftUnavailableError:
            return False

    def version(self) -> str:
        """Probe ``<cli> --version`` and return its first non-empty line."""
        proc = _run_proc([str(self.resolve_binary()), "--version"], 15, self.dialect.cli_name)
        text = proc.stdout + "\n" + proc.stderr
        if lines := [s for ln in text.splitlines() if (s := ln.strip())]:
            return lines[0]
        raise CraftError(f"{self.dialect.cli_name} --version returned empty output")

    def list_commands(self, *, refresh: bool = False) -> list[dict[str, Any]]:
        """Retrieve and cache the engine command catalog."""
        if not refresh and self._commands_cache is not None:
            return self._commands_cache
        out = _run_proc([str(self.resolve_binary()), *self.dialect.commands_args], 30, "cmd").stdout
        parsed = _parse_output(out)
        parsed = parsed.get("commands") if isinstance(parsed, dict) else parsed
        if not isinstance(parsed, list):
            rows = [s.split(None, 1) for ln in out.splitlines() if (s := ln.strip())]
            parsed = [{"id": p[0], "label": p[1] if len(p) > 1 else ""} for p in rows]
        self._commands_cache = [x for x in parsed if isinstance(x, dict)]
        return self._commands_cache

    def build_script_payload(self, commands: Sequence[dict[str, Any]]) -> str:
        """Serialize commands into the script payload format expected by this dialect."""
        norm, fmt = [_norm(e) for e in commands], self.dialect.script_format
        if fmt == "soundcraft_script":
            return "".join(f"{c} {json.dumps(p)}\n" for c, p in norm)
        key = _PKEYS.get(fmt, "id")
        if fmt in {"lightcraft_kv", "filmcraft_run"}:
            return "".join(f"{json.dumps({key: c, 'params': p})}\n" for c, p in norm)
        return json.dumps([{key: c, "params": p} for c, p in norm])

    def build_mcp_argv(
        self,
        *,
        read_roots: Sequence[Path] = (),
        write_roots: Sequence[Path] = (),
        connect: str | None = None,
        safe_mode: bool = False,
        no_system_fonts: bool = False,
    ) -> list[str]:
        """Build an ``mcp`` stdio server argv with sandbox and bridge options."""
        d, argv = self.dialect, [*self._base(safe_mode, no_system_fonts), "mcp"]
        if connect:
            idx = len(argv) - 1 if d.app == "filmcraft" else len(argv)
            argv[idx:idx] = [d.mcp_connect_flag, connect]
        for fl, rts in ((d.mcp_read_root_flag, read_roots), (d.mcp_write_root_flag, write_roots)):
            argv += [x for r in rts for x in (fl, str(r))] if fl else []
        return argv

    def build_run_argv(
        self,
        commands: Sequence[dict[str, Any]],
        *,
        input_path: Path | None = None,
        output_path: Path | None = None,
        script_path: Path | None = None,
        extra_args: Sequence[str] = (),
        safe_mode: bool = False,
        no_system_fonts: bool = False,
    ) -> list[str]:
        """Build a dialect-appropriate command-execution argv."""
        norm, d = [_norm(e) for e in commands], self.dialect
        fmt, argv = d.script_format, self._base(safe_mode, no_system_fonts)
        in_s, out_s, scr_s = (str(x) if x else None for x in (input_path, output_path, script_path))
        if fmt == "soundcraft_script":
            argv += ["script", scr_s] if scr_s else ["run", *_cmd_flags(fmt, norm)]
            _opt(argv, "--in", in_s)
            _opt(argv, "--save" if out_s and out_s.endswith(".scraft") else "--bounce", out_s)
            return [*argv, *extra_args]
        if fmt == "material_positional":
            if scr_s or len(norm) > 1:
                return [*argv, "batch", scr_s or "-", *extra_args]
            if not norm:
                raise CraftError(f"{d.app} requires at least one command")
            argv += ["run", in_s or self._def_in, norm[0][0]]
            argv += [json.dumps(norm[0][1])] if norm[0][1] else []
            _opt(argv, "-o", out_s)
            return [*argv, *extra_args]
        if fmt in {"effectcraft_run", "filmcraft_run"}:
            ec = fmt == "effectcraft_run"
            save = [] if out_s else ["--save"]
            argv += ["--project", in_s, *save] if in_s else ["--empty" if ec else "--demo"]
            _opt(argv, "--save-as", out_s)
            return [*argv, "run", *(["--commands"] if ec else []), scr_s or "-", *extra_args]
        argv.append("run")
        if fmt == "photocraft_run":
            argv += [in_s] if in_s else ["--new", "{}"]
        elif fmt == "anicraft_json_array":
            argv.append(in_s or "--sample")
        elif fmt == "lightcraft_kv":
            argv += ["--import", in_s] if in_s else ["--demo"]
        else:
            _opt(argv, "--in", in_s)
        if fmt in {"figcraft_run", "anicraft_json_array"}:
            argv.append(scr_s or "-")
        elif scr_s and fmt in {"lightcraft_kv", "vectorcraft_cmds"}:
            argv += ["--script" if fmt == "lightcraft_kv" else "--commands", scr_s]
        else:
            argv += _cmd_flags(fmt, norm)
        out_fl = _OUT_FLAGS.get(fmt) or ("--export" if fmt.endswith(("_cmds", "_cmd")) else None)
        if out_s and not out_fl:
            raise CraftError(f"{d.app} run does not accept output_path; use an export command")
        if out_s and d.extra_before_output:
            argv.extend(extra_args)
            _opt(argv, out_fl or "", out_s)
            return argv
        _opt(argv, out_fl or "", out_s)
        return [*argv, *extra_args]

    def run_commands(
        self,
        commands: Sequence[dict[str, Any]],
        *,
        input_path: Path | None = None,
        output_path: Path | None = None,
        extra_args: Sequence[str] = (),
        timeout: int | None = None,
        safe_mode: bool = False,
        no_system_fonts: bool = False,
    ) -> CraftCommandResult:
        """Execute commands headlessly against the Craft CLI and parse its output."""
        self.resolve_binary()
        d, fmt = self.dialect, self.dialect.script_format
        wait = self.default_timeout if timeout is None else timeout
        j_fmts = {"figcraft_run", "anicraft_json_array", "effectcraft_run"}
        multi = len(commands) > 1 and fmt in {"vectorcraft_cmds", "material_positional"}
        ext = _EXT_MAP.get(fmt) or (".json" if fmt in j_fmts or multi else None)
        with tempfile.TemporaryDirectory(prefix=f"ms-{d.app}-") as tmp:
            scr = Path(tmp) / f"script{ext}" if ext else None
            if scr is not None:
                body = self.build_script_payload(commands)
                if fmt == "material_positional":
                    doc = {"open": str(input_path or self._def_in), "steps": json.loads(body)}
                    body = json.dumps({**doc, "save": str(output_path)} if output_path else doc)
                scr.write_text(body, encoding="utf-8")
            io_kw = {"input_path": input_path, "output_path": output_path, "script_path": scr}
            fl_kw = {"safe_mode": safe_mode, "no_system_fonts": no_system_fonts}
            argv = self.build_run_argv(commands, extra_args=extra_args, **io_kw, **fl_kw)
            proc = _run_proc(argv, wait, d.cli_name)
        res = _parse_output(proc.stdout)
        return CraftCommandResult(True, proc.returncode, argv, proc.stdout, proc.stderr, res)


def probe_installed_craft_suite() -> dict[str, dict[str, Any]]:
    """Return a non-throwing availability and version map across ``CRAFT_DIALECTS``."""
    out: dict[str, dict[str, Any]] = {}
    for app, d in CRAFT_DIALECTS.items():
        out[app] = {"available": False, "cli": d.cli_name, "path": None, "version": None}
        out[app]["project_suffix"] = d.project_suffix
        try:
            ad = CraftAppAdapter(d)
            out[app].update(path=str(ad.resolve_binary()), available=True, version=ad.version())
        except CraftError as exc:
            if not isinstance(exc, CraftUnavailableError):
                out[app]["error"] = str(exc)
    return out
