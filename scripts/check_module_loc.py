"""Check Python module line counts against the 600-LOC modularity ceiling.

Purpose:
    Reports any Python source module under target directories whose line count
    exceeds ``--max-lines`` (default 600), supporting CI enforcement and
    refactor tracking.

Data & Logic Flow:
    Target directory paths -> recursive ``*.py`` scan -> line-count comparison
    against ceiling -> tabular stdout summary and optional non-zero exit.

Key Components:
    - ``scan_python_modules``: Returns sorted ``(lines, path)`` over-limit rows.
    - ``main``: CLI entrypoint supporting ``--max-lines``, ``--strict``, and
      custom root paths.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

DEFAULT_ROOTS = (
    Path("src/media_studio"),
    Path("submodules/media-mcp/media"),
)


def scan_python_modules(
    roots: tuple[Path, ...] | list[Path],
    *,
    max_lines: int = 600,
    ignore_names: set[str] | None = None,
) -> tuple[list[tuple[int, Path]], list[tuple[int, Path]]]:
    """Return ``(all_counts, over_limit)`` sorted descending by line count."""

    all_rows: list[tuple[int, Path]] = []
    over: list[tuple[int, Path]] = []
    skip = ignore_names or set()
    for root in roots:
        if not root.exists():
            continue
        for py in sorted(root.rglob("*.py")):
            if any(part in {"__pycache__", ".venv", ".git"} for part in py.parts):
                continue
            if py.name in skip:
                continue
            count = len(py.read_text(encoding="utf-8").splitlines())
            all_rows.append((count, py))
            if count > max_lines:
                over.append((count, py))
    all_rows.sort(reverse=True)
    over.sort(reverse=True)
    return all_rows, over


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check Python module LOC against 600-LOC ceiling.")
    parser.add_argument("paths", nargs="*", type=Path, help="Directories to scan")
    parser.add_argument("--max-lines", type=int, default=600, help="Maximum allowed LOC per file")
    parser.add_argument("--strict", action="store_true", help="Exit 1 if any file exceeds limit")
    args = parser.parse_args(argv)

    roots = tuple(args.paths) if args.paths else DEFAULT_ROOTS
    all_rows, over = scan_python_modules(roots, max_lines=args.max_lines)
    print(
        f"scanned {len(all_rows)} Python files (ceiling={args.max_lines} LOC); "
        f"{len(over)} over limit"
    )
    for count, path in over:
        print(f"  {count:5d}  {path}")
    if args.strict and over:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
