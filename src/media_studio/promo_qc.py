"""Promo quality-control report, contact-sheet extraction, and critique gates.

Purpose:
    Runs FFprobe, EBU R128 loudness, contact-sheet inspection, layout/pacing
    checks, and media-mcp signal analytics (motion/OCR/AV-sync/IQA) on promos.

Data & Logic Flow:
    Rendered promo deliverables + ``PromoPlan`` -> ``qc_promo`` /
    ``critique_promo`` -> structured QC / defect dictionaries.

Key Components:
    - ``qc_promo`` / ``critique_promo``
    - ``_run_media_mcp_checks`` / ``_layout_defects`` / ``_pacing_defects``
"""

from __future__ import annotations

import inspect
import json
import os
import subprocess
from pathlib import Path
from typing import Any

from media_studio import media, promo_critique_checks, video
from media_studio.legacy.promo_v1_clips import _aspect_for_deliverable
from media_studio.manifest import Project
from media_studio.promo_planner import load_promo_plan
from media_studio.promo_types import (
    BEAT_MAX_SECONDS,
    BEAT_MIN_SECONDS,
    DEFAULT_DELIVERABLES,
    LAYOUT_ZONE_BOXES,
    TEXT_DENSITY_MAX_WPS,
    PromoBeat,
    PromoError,
    PromoPlan,
    _rects_overlap,
)
from media_studio.reframe import OUTPUT_SIZE, safe_zone_for
from media_studio.see import SeeError, peek


def _p_get(name: str, default):
    import sys as _sys

    mod = _sys.modules.get("media_studio.promo")
    return getattr(mod, name, default) if mod is not None else default


def _extract_beat_cuts(meta_path: Path) -> list[float] | None:
    """Return non-zero beat start timestamps from ``promo-render-meta.json``."""

    if not meta_path.is_file():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(meta, dict):
        return None
    beat_ranges = meta.get("beat_ranges")
    if not isinstance(beat_ranges, list):
        return None
    cuts: list[float] = []
    for item in beat_ranges:
        if not isinstance(item, dict) or item.get("start") is None:
            continue
        try:
            start = float(item["start"])
        except (TypeError, ValueError):
            continue
        if start > 0.0:
            cuts.append(start)
    return cuts or None


def _invoke_media_mcp_checks(path: Path, *, cuts: list[float] | None) -> dict[str, Any]:
    """Call ``_run_media_mcp_checks``, forwarding ``cuts`` when accepted and present."""

    fn = _p_get("_run_media_mcp_checks", _run_media_mcp_checks)
    if cuts:
        params = inspect.signature(fn).parameters
        if "cuts" in params or any(
            param.kind is inspect.Parameter.VAR_KEYWORD for param in params.values()
        ):
            return fn(path, cuts=cuts)
    return fn(path)


def _run_media_mcp_checks(path: Path, *, cuts: list[float] | None = None) -> dict[str, Any]:
    """Best-effort hook for media-mcp AV-sync verification when available."""

    sub_root = Path(__file__).resolve().parents[2] / "submodules" / "media-mcp"
    default_root = (
        str(sub_root)
        if (sub_root / "media" / ".venv" / "bin" / "python").is_file()
        and (sub_root / "media" / "server.py").is_file()
        else str(Path.home() / ".clone" / "Github" / "SuperBypassUdinnn" / "media-mcp")
    )
    media_mcp_root = Path(os.environ.get("MEDIA_MCP_ROOT", default_root))
    python_bin = media_mcp_root / "media" / ".venv" / "bin" / "python"
    server_py = media_mcp_root / "media" / "server.py"
    if not python_bin.is_file() or not server_py.is_file():
        return {"available": False, "status": "unavailable", "reason": "media-mcp not installed"}

    probe_script = (
        "import asyncio, json, sys\n"
        "from media import server\n"
        "async def run():\n"
        "    await server.media_beats(sys.argv[1])\n"
        "    cuts = json.loads(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2] else None\n"
        "    if cuts is not None:\n"
        "        res = await server.media_avsync(sys.argv[1], cuts=cuts)\n"
        "    else:\n"
        "        res = await server.media_avsync(sys.argv[1])\n"
        "    print(res)\n"
        "asyncio.run(run())\n"
    )
    argv = [str(python_bin), "-c", probe_script, str(path)]
    if cuts:
        argv.append(json.dumps([float(c) for c in cuts]))
    try:
        completed = subprocess.run(
            argv,
            cwd=str(media_mcp_root),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        return {"available": True, "status": "error", "error": str(error)}

    if completed.returncode != 0:
        return {
            "available": True,
            "status": "error",
            "error": (completed.stderr or completed.stdout or "").strip()[-400:],
        }
    return {
        "available": True,
        "status": "ok",
        "avsync": completed.stdout.strip()[-4000:],
    }


def qc_promo(
    project: Project,
    *,
    deliverables: tuple[str, ...] = DEFAULT_DELIVERABLES,
    use_media_mcp: bool = True,
) -> dict[str, Any]:
    """Run FFprobe/LUFS QC and ``ms see`` contact-sheet verification on promo deliverables."""

    if not deliverables:
        raise PromoError("deliverables must not be empty")

    expected_by_id = {d.id: d.duration for d in project.deliverables}
    meta_duration: float | None = None
    meta_composer = "promo"
    meta_engine_ver: str | None = None
    meta_render_path: str | None = None
    meta_path = project.root / "out" / "promo" / "promo-render-meta.json"
    if meta_path.is_file():
        try:
            meta_payload = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(meta_payload, dict):
                if meta_payload.get("total_duration"):
                    meta_duration = float(meta_payload["total_duration"])
                if meta_payload.get("composer") == "v2":
                    meta_composer = "promo_v2"
                meta_engine_ver = meta_payload.get("engine_version")
                meta_render_path = meta_payload.get("render_path")
        except Exception:
            meta_duration = None
    results: dict[str, Any] = {}
    all_ok = True

    for deliv_id in deliverables:
        path = project.root / "out" / "video" / f"{deliv_id}.mp4"
        if not path.is_file():
            raise PromoError(f"missing deliverable: {path}")

        expected_dur = meta_duration if meta_duration is not None else expected_by_id.get(deliv_id)
        report = _p_get("video", video).qc_report(
            path,
            expected_duration=expected_dur,
            target_lufs=project.loudness_lufs,
            engine=meta_composer,
        )
        if not report.get("engine_version"):
            report["engine_version"] = meta_engine_ver or meta_composer
        if not report.get("render_path"):
            report["render_path"] = meta_render_path or "unknown"
        aspect = _aspect_for_deliverable(project, deliv_id)
        exp_w, exp_h = OUTPUT_SIZE[aspect]
        dim_ok = report["width"] == exp_w and report["height"] == exp_h
        fps_ok = float(report["fps"] or 0.0) >= 30.0
        report["checks"]["dimensions_match_aspect"] = dim_ok
        report["checks"]["fps_at_least_30"] = fps_ok
        report["ok"] = bool(all(report["checks"].values()))

        sheet_path = project.root / "out" / "promo" / f"{deliv_id}-sheet.png"
        try:
            peek_res = _p_get("peek", peek)(path, sheet_path, columns=4, rows=3, width=320)
            report["contact_sheet"] = str(peek_res.sheet) if peek_res.sheet else None
        except SeeError as error:
            raise PromoError(f"ms see failed on {path}: {error}") from error

        if use_media_mcp:
            beat_cuts = _extract_beat_cuts(meta_path)
            inv = _p_get("_invoke_media_mcp_checks", _invoke_media_mcp_checks)
            report["media_mcp"] = inv(path, cuts=beat_cuts)

        if not report["ok"]:
            all_ok = False
        results[deliv_id] = report

    return {"project": project.slug, "ok": all_ok, "deliverables": results}


def _probe_video_color(path: Path) -> dict[str, str | None]:
    """Report ``color_range``, ``color_space`` and ``pix_fmt`` of the first video stream."""

    completed = _p_get("media", media).run_command(
        [
            _p_get("media", media).FFPROBE,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=color_range,color_space,pix_fmt",
            "-of",
            "json",
            str(path),
        ],
        label=f"ffprobe color {path.name}",
    )
    try:
        payload = json.loads(completed.stdout or "{}")
    except json.JSONDecodeError:
        return {}
    streams = payload.get("streams") or []
    return streams[0] if streams else {}


def _layout_defects(
    deliverable_id: str,
    beat: PromoBeat,
    idx: int,
    timestamp: float,
    *,
    aspect: str,
    width: int,
    height: int,
) -> list[dict[str, Any]]:
    """Return layout/safe-zone defect dicts for one beat on one deliverable."""

    zone_name = beat.layout_zone or "hero-center"
    boxes = LAYOUT_ZONE_BOXES.get(zone_name, LAYOUT_ZONE_BOXES["hero-center"])
    safe = safe_zone_for(aspect, width, height)

    card = {
        "top": round(boxes["card"]["top"] * height),
        "bottom": round(boxes["card"]["bottom"] * height),
        "left": round(boxes["card"]["left"] * width),
        "right": round(boxes["card"]["right"] * width),
    }
    caption = {
        "top": round(boxes["caption"]["top"] * height),
        "bottom": round(boxes["caption"]["bottom"] * height),
        "left": round(boxes["caption"]["left"] * width),
        "right": round(boxes["caption"]["right"] * width),
    }

    defects: list[dict[str, Any]] = []

    if _rects_overlap(card, caption):
        overlap_w = max(
            0, min(card["right"], caption["right"]) - max(card["left"], caption["left"])
        )
        overlap_h = max(
            0, min(card["bottom"], caption["bottom"]) - max(card["top"], caption["top"])
        )
        overlap_px = overlap_w * overlap_h
        defects.append(
            {
                "deliverable": deliverable_id,
                "beat_index": idx,
                "timestamp": timestamp,
                "severity": "error",
                "category": "layout",
                "defect": f"Card bounding box intersects caption band by {overlap_px} pixels",
                "corrective_action": (
                    "Shift card_anchor_y up or reduce card_scale to clear safe zone"
                ),
            }
        )

    bottom_limit = height - safe["bottom"]
    if card["top"] < safe["top"]:
        defects.append(
            {
                "deliverable": deliverable_id,
                "beat_index": idx,
                "timestamp": timestamp,
                "severity": "error",
                "category": "layout",
                "defect": f"Card intrudes into top safe zone ({safe['top']}px)",
                "corrective_action": "Shift card anchor Y down into the safe zone",
            }
        )
    if card["bottom"] > bottom_limit:
        defects.append(
            {
                "deliverable": deliverable_id,
                "beat_index": idx,
                "timestamp": timestamp,
                "severity": "error",
                "category": "layout",
                "defect": f"Card intrudes into bottom safe zone ({safe['bottom']}px)",
                "corrective_action": "Shift card anchor Y up into the safe zone",
            }
        )

    return defects


def _pacing_defects(
    deliverable_id: str,
    beat: PromoBeat,
    idx: int,
    timestamp: float,
) -> list[dict[str, Any]]:
    """Return pacing/text-density defect dicts for one beat."""

    defects: list[dict[str, Any]] = []
    duration = beat.duration
    words = len(beat.text.split())
    wps = words / duration if duration > 0 else float("inf")

    if wps > TEXT_DENSITY_MAX_WPS:
        defects.append(
            {
                "deliverable": deliverable_id,
                "beat_index": idx,
                "timestamp": timestamp,
                "severity": "warning",
                "category": "pacing",
                "defect": f"High text density ({wps:.1f} wps)",
                "corrective_action": "Extend beat duration or trim text",
            }
        )
    if duration < BEAT_MIN_SECONDS or duration > BEAT_MAX_SECONDS:
        defects.append(
            {
                "deliverable": deliverable_id,
                "beat_index": idx,
                "timestamp": timestamp,
                "severity": "warning",
                "category": "pacing",
                "defect": (
                    f"Pacing anomaly: {duration}s beat outside {BEAT_MIN_SECONDS}s-"
                    f"{BEAT_MAX_SECONDS}s"
                ),
                "corrective_action": "Adjust beat duration to fall within 1.0s-12.0s",
            }
        )

    return defects


def critique_promo(
    project: Project,
    *,
    plan: PromoPlan | None = None,
    deliverables: tuple[str, ...] = DEFAULT_DELIVERABLES,
) -> dict[str, Any]:
    """Critique rendered promo deliverables for visual, color, pacing and A/V defects.

    Evaluates every beat of ``plan`` against each deliverable's aspect and
    resolution (safe-zone compliance and card/caption collisions), inspects each
    deliverable with ffprobe for BT.709 limited-range color metadata
    (``color_range=tv``, ``color_space=bt709``, ``pix_fmt=yuv420p``), checks
    pacing/text density per beat, and runs the optional media-mcp A/V sync hook
    per deliverable. Returns a structured defect report: ``project``, ``ok``
    (no error-severity defects), ``defects`` and ``summary`` counts.

    When ``plan`` is not given it is loaded from
    ``<project.root>/out/promo/promo-plan.json`` if present; beat-level checks
    are then skipped entirely when no plan is available.
    """

    if not deliverables:
        raise PromoError("deliverables must not be empty")

    defects: list[dict[str, Any]] = []

    if plan is None:
        plan_path = project.root / "out" / "promo" / "promo-plan.json"
        if plan_path.is_file():
            plan = load_promo_plan(plan_path)

    for deliv_id in deliverables:
        path = project.root / "out" / "video" / f"{deliv_id}.mp4"
        aspect = _aspect_for_deliverable(project, deliv_id)
        width, height = OUTPUT_SIZE[aspect]

        if not path.is_file():
            defects.append(
                {
                    "deliverable": deliv_id,
                    "beat_index": -1,
                    "timestamp": 0.0,
                    "severity": "error",
                    "category": "missing",
                    "defect": f"Deliverable not found: {path}",
                    "corrective_action": "Render the missing deliverable before critique",
                }
            )
            continue

        color = _probe_video_color(path)
        color_range = color.get("color_range")
        color_space = color.get("color_space")
        pix_fmt = color.get("pix_fmt")
        compliant = color_range == "tv" and color_space == "bt709" and pix_fmt == "yuv420p"
        if not compliant:
            defects.append(
                {
                    "deliverable": deliv_id,
                    "beat_index": -1,
                    "timestamp": 0.0,
                    "severity": "error",
                    "category": "color",
                    "defect": (
                        f"{deliv_id}: non-compliant color metadata "
                        f"(range={color_range}, space={color_space}, pix_fmt={pix_fmt}); "
                        "expected tv/bt709/yuv420p"
                    ),
                    "corrective_action": (
                        "Re-encode with -color_range tv -color_space bt709 "
                        "-color_trc bt709 -pix_fmt yuv420p"
                    ),
                }
            )

        beat_cuts = _extract_beat_cuts(project.root / "out" / "promo" / "promo-render-meta.json")
        mcp = _p_get("_invoke_media_mcp_checks", _invoke_media_mcp_checks)(path, cuts=beat_cuts)
        if mcp.get("status") == "error":
            tail = str(mcp.get("error", ""))[:200]
            defects.append(
                {
                    "deliverable": deliv_id,
                    "beat_index": -1,
                    "timestamp": 0.0,
                    "severity": "warning",
                    "category": "av-sync",
                    "defect": f"A/V sync check failed: {tail}" if tail else "A/V sync check failed",
                    "corrective_action": (
                        "Verify transition cuts align with music onsets and re-render if needed"
                    ),
                }
            )
        defects.extend(
            _p_get("promo_critique_checks", promo_critique_checks).run_strict_promo_checks(
                project.root, deliv_id, path, mcp_result=mcp
            )
        )

        if plan is not None:
            cursor = 0.0
            for idx, beat in enumerate(plan.beats):
                defects.extend(
                    _layout_defects(
                        deliv_id, beat, idx, cursor, aspect=aspect, width=width, height=height
                    )
                )
                defects.extend(_pacing_defects(deliv_id, beat, idx, cursor))
                cursor += beat.duration

    errors = sum(1 for defect in defects if defect["severity"] == "error")
    warnings = sum(1 for defect in defects if defect["severity"] == "warning")
    ok = errors == 0

    return {
        "project": project.slug,
        "ok": ok,
        "defects": defects,
        "summary": {"errors": errors, "warnings": warnings, "critique_passed": ok},
    }
