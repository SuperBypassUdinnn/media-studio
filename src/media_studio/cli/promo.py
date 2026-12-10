"""Promotional video orchestration CLI group."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

from media_studio.manifest import ManifestError, load_project
from media_studio.promo import (
    DEFAULT_ASPECTS,
    DEFAULT_DELIVERABLES,
    PromoError,
    critique_promo,
    load_promo_plan,
    plan_promo,
    qc_promo,
    render_promo,
)

from .common import EXIT_FAILURE, EXIT_OK


def register_promo_parser(subparsers: argparse._SubParsersAction) -> None:
    """Register the ``promo`` command group."""

    parser = subparsers.add_parser("promo", help="dual-aspect promotional video orchestration")
    sub = parser.add_subparsers(dest="promo_command", required=True)

    plan_parser = sub.add_parser("plan", help="decompose script into typed promo beats")
    plan_parser.add_argument("project", help="project directory or slug")
    plan_parser.add_argument("--script", required=True, help="script text or path to .txt file")
    plan_parser.add_argument(
        "--aspect",
        default=",".join(DEFAULT_ASPECTS),
        help="comma-separated aspect ratios (default: 9:16,16:9)",
    )
    plan_parser.add_argument(
        "--duration",
        type=float,
        default=30.0,
        help="target promo duration in seconds (default: 30.0)",
    )
    plan_parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="output path for promo-plan.json (default: <project>/out/promo/promo-plan.json)",
    )
    plan_parser.add_argument(
        "--audio-mode",
        choices=["vo+bgm", "bgm-only"],
        default="vo+bgm",
        help="audio track mode: vo+bgm or bgm-only (default: vo+bgm)",
    )
    plan_parser.add_argument(
        "--style",
        choices=["motion", "narrative", "education", "storytelling"],
        default="motion",
        help="presentation style: motion, narrative, education, storytelling (default: motion)",
    )
    plan_parser.add_argument(
        "--composer",
        choices=["v1", "v2"],
        default="v1",
        help="composer engine version: v1 or v2 (default: v1)",
    )
    plan_parser.add_argument(
        "--validate",
        action="store_true",
        help="validate the generated plan against schemas/promo-plan-v2.schema.json",
    )
    plan_parser.set_defaults(func=cmd_promo_plan)

    render_parser = sub.add_parser("render", help="render promo deliverables from a plan")
    render_parser.add_argument("project", help="project directory or slug")
    render_parser.add_argument(
        "--plan",
        type=Path,
        default=None,
        help="path to promo-plan.json (default: <project>/out/promo/promo-plan.json)",
    )
    render_parser.add_argument(
        "--auto",
        action="store_true",
        help="bypass storyboard/quota gate and render deliverables",
    )
    render_parser.add_argument(
        "--max-gen-calls",
        type=int,
        default=6,
        help="maximum generative calls allowed (default: 6)",
    )
    render_parser.add_argument(
        "--force",
        action="store_true",
        help="overwrite existing deliverables",
    )
    render_parser.add_argument(
        "--deliverables",
        default=",".join(DEFAULT_DELIVERABLES),
        help="comma-separated deliverable ids (default: reel-9x16,master-16x9)",
    )
    render_parser.add_argument(
        "--tts-engine",
        default="auto",
        help="TTS engine override (auto, edge, piper, kokoro, espeak-ng)",
    )
    render_parser.add_argument(
        "--fps",
        type=int,
        default=30,
        help="deliverable frame rate in fps (default: 30; use 60 for high-motion output)",
    )
    render_parser.add_argument(
        "--beat",
        default=None,
        help="beat index(es) to (re)render: --beat 2, --beat 0,2, or --beat 1-3",
    )
    render_parser.add_argument(
        "--composer",
        choices=["v1", "v2"],
        default=None,
        help="composer engine override: v1 or v2 (default: from plan)",
    )
    render_parser.set_defaults(func=cmd_promo_render)

    qc_parser = sub.add_parser("qc", help="verify promo deliverables and generate contact sheets")
    qc_parser.add_argument("project", help="project directory or slug")
    qc_parser.add_argument(
        "--deliverables",
        default=",".join(DEFAULT_DELIVERABLES),
        help="comma-separated deliverable ids (default: reel-9x16,master-16x9)",
    )
    qc_parser.add_argument(
        "--no-media-mcp",
        action="store_true",
        help="skip optional media-mcp verification hook",
    )
    qc_parser.add_argument(
        "--json",
        action="store_true",
        help="emit the QC report as JSON to stdout",
    )
    qc_parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="write the QC report JSON to this path",
    )
    qc_parser.set_defaults(func=cmd_promo_qc)

    critique_parser = sub.add_parser(
        "critique", help="critique rendered promo deliverables for visual defects"
    )
    critique_parser.add_argument("project", help="project directory or slug")
    critique_parser.add_argument(
        "--plan",
        type=Path,
        default=None,
        help="path to promo-plan.json (default: <project>/out/promo/promo-plan.json)",
    )
    critique_parser.add_argument(
        "--deliverables",
        default=",".join(DEFAULT_DELIVERABLES),
        help="comma-separated deliverable ids (default: reel-9x16,master-16x9)",
    )
    critique_parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="write the structured JSON report to this path",
    )
    critique_parser.add_argument(
        "--numbered",
        action="store_true",
        help="show a leading # row-number column in the table",
    )
    critique_parser.add_argument(
        "--json",
        action="store_true",
        help="emit the critique report as JSON to stdout instead of the defect table",
    )
    critique_parser.set_defaults(func=cmd_promo_critique)

    schema_parser = sub.add_parser("schema", help="print or export Promo Plan v2 JSON schema")
    schema_parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="write schema JSON to this path instead of stdout",
    )
    schema_parser.set_defaults(func=cmd_promo_schema)

    validate_parser = sub.add_parser(
        "validate", help="validate a promo-plan.json file against Promo Plan v2 schema"
    )
    validate_parser.add_argument("plan", type=Path, help="path to promo-plan.json")
    validate_parser.set_defaults(func=cmd_promo_validate)


def _read_script_arg(value: str) -> str:
    if "\n" not in value and len(value) < 256:
        try:
            candidate = Path(value)
            if candidate.is_file():
                return candidate.read_text(encoding="utf-8")
        except OSError:
            pass
    return value


def _split_csv(value: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in value.split(",") if item.strip())


def _parse_beats(value: str | None) -> tuple[int, ...] | None:
    """Parse a ``--beat`` value into sorted unique beat indices.

    Accepts ``--beat 2``, ``--beat 0,2``, or ``--beat 1-3``. Returns ``None`` when
    no value is given (meaning every beat renders fresh).
    """

    if value is None:
        return None
    indices: set[int] = set()
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            start_str, end_str = part.split("-", 1)
            start = int(start_str.strip())
            end = int(end_str.strip())
            if end < start:
                raise ValueError(f"invalid beat range {part!r}: end is before start")
            indices.update(range(start, end + 1))
        else:
            indices.add(int(part))
    return tuple(sorted(indices))


def cmd_promo_plan(args: argparse.Namespace) -> int:
    try:
        project = load_project(args.project)
        script_text = _read_script_arg(args.script)
        aspects = _split_csv(args.aspect)
        out_path = args.out or (project.root / "out" / "promo" / "promo-plan.json")
        plan = plan_promo(
            project,
            script=script_text,
            aspects=aspects,
            out_path=out_path,
            target_duration=args.duration,
            audio_mode=getattr(args, "audio_mode", "vo+bgm"),
            promo_style=getattr(args, "style", "motion"),
            composer=getattr(args, "composer", "v1"),
        )
        if getattr(args, "validate", False):
            from media_studio.promo_schema import assert_valid_promo_plan_v2

            assert_valid_promo_plan_v2(plan)
    except (PromoError, ManifestError, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILURE

    print(
        f"planned {len(plan.beats)} beats ({plan.total_duration:.1f}s, "
        f"estimated_gen_calls={plan.estimated_gen_calls}) -> {out_path}"
    )
    return EXIT_OK


def cmd_promo_render(args: argparse.Namespace) -> int:
    try:
        project = load_project(args.project)
        plan_path = args.plan or (project.root / "out" / "promo" / "promo-plan.json")
        plan = load_promo_plan(plan_path)
        if getattr(args, "composer", None):
            plan = replace(plan, composer=args.composer)
        deliverables = _split_csv(args.deliverables)
        beats = _parse_beats(args.beat)
        result = render_promo(
            project,
            plan,
            auto=args.auto,
            max_gen_calls=args.max_gen_calls,
            force=args.force,
            deliverables=deliverables,
            tts_engine=args.tts_engine,
            fps=args.fps,
            beats=beats,
        )
    except (PromoError, ManifestError, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILURE

    if result.gated:
        print(f"gated: storyboard written to {result.storyboard} (re-run with --auto to render)")
        return EXIT_OK

    for deliv_id, path in result.deliverables.items():
        print(f"rendered {deliv_id}: {path}")
    return EXIT_OK


def cmd_promo_qc(args: argparse.Namespace) -> int:
    try:
        project = load_project(args.project)
        deliverables = _split_csv(args.deliverables)
        report = qc_promo(
            project,
            deliverables=deliverables,
            use_media_mcp=not args.no_media_mcp,
        )
    except (PromoError, ManifestError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILURE

    print(json.dumps(report, indent=2))
    if args.out is not None:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return EXIT_OK if report.get("ok") else EXIT_FAILURE


def _print_critique_table(report: dict[str, Any], *, numbered: bool = False) -> None:
    """Print the defects of a critique report as a fixed-width table."""

    defects = report.get("defects") or []
    headers = (
        ["#", "Deliverable", "Beat", "Time", "Severity", "Defect", "Corrective Action"]
        if numbered
        else ["Deliverable", "Beat", "Time", "Severity", "Defect", "Corrective Action"]
    )
    rows: list[list[str]] = []
    for index, defect in enumerate(defects, 1):
        row = [
            str(index) if numbered else "",
            str(defect.get("deliverable", "-")),
            str(defect.get("beat_index", "-")),
            f"{float(defect.get('timestamp') or 0.0):.2f}",
            str(defect.get("severity", "-")),
            str(defect.get("defect", "")),
            str(defect.get("corrective_action", "")),
        ]
        if not numbered:
            row.pop(0)
        rows.append(row)

    if not rows:
        print("No defects found — critique passed.")
        return

    columns = zip(headers, *rows, strict=False)
    widths = [max(len(str(cell)) for cell in column) for column in columns]

    def render_row(cells: list[str]) -> str:
        return " | ".join(cell.ljust(width) for cell, width in zip(cells, widths, strict=False))

    print(render_row(headers))
    print("-+-".join("-" * width for width in widths))
    for row in rows:
        print(render_row(row))

    summary = report.get("summary") or {}
    errors = int(summary.get("errors", 0))
    warnings = int(summary.get("warnings", 0))
    status = "PASSED" if report.get("ok") else "FAILED"
    print(
        f"critique: {errors} errors, {warnings} warnings — {status} "
        f"({'no defects' if not defects else len(defects)} defect(s))"
    )


def cmd_promo_critique(args: argparse.Namespace) -> int:
    try:
        project = load_project(args.project)
        plan_path = args.plan or (project.root / "out" / "promo" / "promo-plan.json")
        plan = load_promo_plan(plan_path) if plan_path.is_file() else None
        deliverables = _split_csv(args.deliverables)
        report = critique_promo(project, plan=plan, deliverables=deliverables)
    except (PromoError, ManifestError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_FAILURE

    if args.out is not None:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        _print_critique_table(report, numbered=args.numbered)
    return EXIT_OK if report.get("ok") else EXIT_FAILURE


def cmd_promo_schema(args: argparse.Namespace) -> int:
    from media_studio.promo_schema import load_promo_v2_schema

    payload = json.dumps(load_promo_v2_schema(), indent=2) + "\n"
    if args.out is not None:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(payload, encoding="utf-8")
        print(f"wrote schema -> {out_path}")
    else:
        print(payload, end="")
    return EXIT_OK


def cmd_promo_validate(args: argparse.Namespace) -> int:
    from media_studio.promo_schema import validate_promo_plan_v2

    plan_path = Path(args.plan)
    if not plan_path.is_file():
        print(f"error: plan file not found: {plan_path}", file=sys.stderr)
        return EXIT_FAILURE
    try:
        data = json.loads(plan_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        print(f"error: failed to parse plan JSON: {error}", file=sys.stderr)
        return EXIT_FAILURE
    errors = validate_promo_plan_v2(data)
    if errors:
        for err in errors:
            print(f"error: {err}", file=sys.stderr)
        return EXIT_FAILURE
    print(f"valid promo-plan-v2: {plan_path}")
    return EXIT_OK
