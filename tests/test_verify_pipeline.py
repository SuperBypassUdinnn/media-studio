"""Tests for the verify_pipeline staged-aware fast gate.

Purpose:
    Verifies the staged-aware gating semantics of ``scripts/verify_pipeline.py``:
    docs-only commits skip pytest and vulture in fast mode, fast mode deselects
    the dominant SFX bundle smoke test, vulture is scoped to staged Python
    files, and full mode stays byte-for-byte unchanged.

Data & Logic Flow:
    ``--staged`` paths -> ``code_touched`` triage -> pytest and vulture gates
    run or skip -> aggregate exit status. Tests drive ``main()`` with fake
    ``run_check`` / ``run_dead_code`` runners, plus one real subprocess run of
    the docs-only skip path against the script itself.

Key Components:
    - ``code_touched`` semantics (full-tree vs staged triage, root configs)
    - ``build_pytest_cmd`` (fast deselect, full marker selection)
    - ``_run_main`` helper (fake runner capture of checks and dead-code cmds)
    - end-to-end subprocess proof of the docs-only skip path
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "verify_pipeline.py"

_spec = importlib.util.spec_from_file_location("verify_pipeline_under_test", SCRIPT_PATH)
assert _spec is not None and _spec.loader is not None
verify_pipeline = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(verify_pipeline)

SFX_TEST_ID = "tests/test_sfx_world_class.py::test_bundled_sfx_has_all_four_world_class_layers"


def _run_main(
    monkeypatch: Any, argv: list[str], capsys: Any
) -> tuple[list[str], list[list[str]], str]:
    """Run verify_pipeline.main() with fake runners.

    Returns (run_check labels, run_dead_code commands, captured stdout).
    """

    checks: list[str] = []
    dead_code_cmds: list[list[str]] = []

    def fake_run_check(cmd: list[str], cwd: Any = None, name: str = "") -> bool:
        checks.append(name or " ".join(cmd))
        return True

    def fake_run_dead_code(
        cmd: list[str], cwd: Any = None, name: str = "", block: bool = False
    ) -> bool:
        dead_code_cmds.append(cmd)
        return False

    monkeypatch.setattr(verify_pipeline, "run_check", fake_run_check)
    monkeypatch.setattr(verify_pipeline, "run_dead_code", fake_run_dead_code)
    monkeypatch.setattr(sys, "argv", ["verify_pipeline.py", *argv])
    assert verify_pipeline.main() == 0
    output = capsys.readouterr().out
    return checks, dead_code_cmds, output


def test_code_touched_semantics() -> None:
    """Full-tree mode (None) always gates; docs-only paths do not; code paths do."""

    assert verify_pipeline.code_touched(None) is True
    assert verify_pipeline.code_touched([]) is False
    assert verify_pipeline.code_touched(["README.md", "docs/ARCHITECTURE.md"]) is False
    assert verify_pipeline.code_touched([".superpowers/sdd/plan.md"]) is False
    assert verify_pipeline.code_touched(["src/media_studio/promo_v2.py"]) is True
    assert verify_pipeline.code_touched(["tests/test_promo_v2.py"]) is True
    assert verify_pipeline.code_touched(["scripts/verify_pipeline.py"]) is True
    assert verify_pipeline.code_touched(["pyproject.toml"]) is True
    assert verify_pipeline.code_touched(["whitelist.py"]) is True
    assert verify_pipeline.code_touched(["submodules/x/pyproject.toml"]) is False
    assert verify_pipeline.code_touched(["docs/guide.md", "src/media_studio/x.py"]) is True


def test_build_pytest_cmd_fast_deselects_sfx_and_keeps_other_smoke_files() -> None:
    """Fast mode pins the smoke files, deselecting only the dominant SFX test."""

    cmd = verify_pipeline.build_pytest_cmd("py", fast_mode=True)
    assert "tests/test_sfx_world_class.py" in cmd
    assert cmd[cmd.index("--deselect") + 1] == SFX_TEST_ID
    assert "tests/test_main.py" in cmd
    assert cmd.count("--deselect") == 1


def test_build_pytest_cmd_full_mode_unchanged() -> None:
    """Full mode keeps marker selection, no deselect, and optional xdist."""

    cmd = verify_pipeline.build_pytest_cmd("py", fast_mode=False)
    assert "--deselect" not in cmd
    assert "not slow and not network" in cmd
    assert cmd[cmd.index("not slow and not network") - 1] == "-m"
    assert "pytest" in cmd


def test_main_skips_pytest_and_vulture_for_docs_only_staged(monkeypatch: Any, capsys: Any) -> None:
    """Fast + --staged docs-only files runs ruff and doc drift but no pytest/vulture."""

    checks, dead_code_cmds, output = _run_main(
        monkeypatch,
        ["--fast", "--staged", "README.md", "docs/ARCHITECTURE.md"],
        capsys,
    )
    assert "ruff check" in checks
    assert "ruff format" in checks
    assert "doc drift check" in checks
    assert "pytest" not in checks
    assert dead_code_cmds == []
    assert "[INFO] No staged code files; skipping pytest and vulture." in output


def test_main_fast_staged_py_outside_code_dirs_skips_both_gates(
    monkeypatch: Any, capsys: Any
) -> None:
    """A .py file outside code dirs skips both gates; vulture must not run anyway."""

    checks, dead_code_cmds, output = _run_main(
        monkeypatch, ["--fast", "--staged", "docs/snippet.py"], capsys
    )
    assert "pytest" not in checks
    assert dead_code_cmds == []
    assert "[INFO] No staged code files; skipping pytest and vulture." in output


def test_main_fast_staged_code_runs_pytest_and_scopes_vulture(
    monkeypatch: Any, capsys: Any
) -> None:
    """Fast + --staged code files runs the deselecting pytest and staged vulture."""

    staged = [
        "docs/notes.md",
        "src/media_studio/promo_v2.py",
        "tests/test_promo_v2.py",
        "whitelist.py",
    ]
    checks, dead_code_cmds, output = _run_main(monkeypatch, ["--fast", "--staged", *staged], capsys)
    assert "pytest" in checks
    assert len(dead_code_cmds) == 1
    vulture_cmd = dead_code_cmds[0]
    assert "src/media_studio/promo_v2.py" in vulture_cmd
    assert "tests/test_promo_v2.py" in vulture_cmd
    assert "src" not in vulture_cmd
    assert vulture_cmd.count("whitelist.py") == 1
    assert "[INFO] No staged code files" not in output


def test_main_fast_staged_root_config_only_skips_vulture(monkeypatch: Any, capsys: Any) -> None:
    """pyproject.toml alone triggers the code gates, but no .py file stages vulture."""

    checks, dead_code_cmds, output = _run_main(
        monkeypatch, ["--fast", "--staged", "pyproject.toml"], capsys
    )
    assert "pytest" in checks
    assert dead_code_cmds == []
    assert "[INFO] No staged Python files; skipping vulture." in output


def test_main_full_mode_ignores_staged_skip(monkeypatch: Any, capsys: Any) -> None:
    """Full mode keeps pytest and the whole-tree blocking vulture scan."""

    checks, dead_code_cmds, _ = _run_main(monkeypatch, ["--staged", "README.md"], capsys)
    assert "pytest" in checks
    assert len(dead_code_cmds) == 1
    assert "src" in dead_code_cmds[0] and "tests" in dead_code_cmds[0]


def test_main_fast_without_staged_keeps_whole_tree_vulture(monkeypatch: Any, capsys: Any) -> None:
    """Direct --fast without --staged behaves exactly as before (whole-tree scan)."""

    checks, dead_code_cmds, _ = _run_main(monkeypatch, ["--fast"], capsys)
    assert "pytest" in checks
    assert len(dead_code_cmds) == 1
    assert "src" in dead_code_cmds[0]


def test_e2e_docs_only_staged_skip_path_runs_real_script() -> None:
    """End-to-end: the real script with docs-only staged paths skips the heavy gates."""

    proc = subprocess.run(
        [
            sys.executable,
            "scripts/verify_pipeline.py",
            "--fast",
            "--staged",
            "README.md",
            "docs/ARCHITECTURE.md",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0, combined
    assert "[INFO] No staged code files; skipping pytest and vulture." in proc.stdout
    assert "[*] Running pytest" not in proc.stdout
    assert "Dead-code scan" not in proc.stdout
    assert "[PASS] ruff check" in proc.stdout
