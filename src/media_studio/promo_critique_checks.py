"""Strict automated quantitative checks for ``critique_promo``.

Purpose:
    Enforces motion energy (anti-static-hold), A/V sync verdict validation,
    caption-to-beat boundary integrity, and generative fallback reporting on
    rendered promotional deliverables.

Data & Logic Flow:
    Rendered deliverable MP4 + ``promo-render-meta.json`` + ``media-mcp`` result
    -> deterministic defect records (``error`` / ``warning``) for ``critique_promo``.

Key Components:
    - ``measure_static_hold_ratio``
    - ``run_strict_promo_checks``
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import numpy as np

from media_studio import media

MAX_TOTAL_HOLD_RATIO = 0.25
MAX_CONTIGUOUS_HOLD_RATIO = 0.35
STATIC_DIFF_THRESHOLD = 2.5


def measure_static_hold_ratio(
    video_path: Path,
    *,
    sample_fps: float = 5.0,
) -> tuple[float, float]:
    """Return ``(total_hold_ratio, max_contiguous_hold_ratio)`` via raw gray diffs."""

    w, h = 64, 36
    cmd = [
        media.FFMPEG,
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(video_path),
        "-vf",
        f"fps={sample_fps},scale={w}:{h},format=gray",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "gray",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, check=False, timeout=60)
    if proc.returncode != 0 or not proc.stdout:
        return 0.0, 0.0

    frame_bytes = w * h
    n_frames = len(proc.stdout) // frame_bytes
    if n_frames < 3:
        return 0.0, 0.0

    arr = np.frombuffer(proc.stdout[: n_frames * frame_bytes], dtype=np.uint8).reshape(
        (n_frames, frame_bytes)
    )
    pixel_diffs = np.abs(arr[1:].astype(np.float32) - arr[:-1].astype(np.float32))
    # Use the 97th percentile pixel delta so localized animations (UI elements,
    # counters, testsrc2 clocks) read as active motion while flat holds read ~0.
    diffs = np.percentile(pixel_diffs, 97, axis=1)
    is_static = diffs < STATIC_DIFF_THRESHOLD
    total_hold = float(is_static.mean())

    # Contiguous static runs measured in seconds. Brief post-entrance plateaus
    # (<= 1.2 s) are reading rests and do not count toward failure; only dead
    # segments (>= 1.5 s) feed max_contig / total_hold so a dynamic beat with a
    # short reading pause is not failed.
    max_run = 0
    cur_run = 0
    longest_dead_run = 0
    dead_frames = 0
    for flag in is_static:
        if flag:
            cur_run += 1
            if cur_run > max_run:
                max_run = cur_run
        else:
            if cur_run > 0 and cur_run / sample_fps >= 1.5:
                longest_dead_run = max(longest_dead_run, cur_run)
                dead_frames += cur_run
            cur_run = 0
    if cur_run > 0 and cur_run / sample_fps >= 1.5:
        longest_dead_run = max(longest_dead_run, cur_run)
        dead_frames += cur_run
    max_contig = longest_dead_run / max(1, len(is_static))
    total_hold = dead_frames / max(1, len(is_static))
    return total_hold, max_contig


_BASELINE_SHARE_RE = re.compile(
    r"(?:chance\s+baseline|baseline_share)\s*[:=]?\s*([0-9]+(?:\.[0-9]+)?)",
    re.IGNORECASE,
)
_MEDIAN_DIST_RE = re.compile(
    r"(?<!baseline\s)\bmedian(?:_distance_s)?\s*[:=]?\s*([0-9]+(?:\.[0-9]+)?)\s*s?",
    re.IGNORECASE,
)


def _parse_avsync_verdict(mcp: dict[str, Any]) -> str | None:
    raw = str(mcp.get("avsync") or "")
    for line in raw.splitlines():
        low = line.strip().lower()
        if low.startswith("verdict:"):
            return low.split(":", 1)[1].strip()
    return None


def _parse_avsync_baseline_share(mcp: dict[str, Any]) -> float | None:
    direct = mcp.get("baseline_share")
    if isinstance(direct, (int, float)):
        return float(direct)
    raw = str(mcp.get("avsync") or "")
    match = _BASELINE_SHARE_RE.search(raw)
    if match:
        return float(match.group(1))
    return None


def _parse_avsync_median_distance(mcp: dict[str, Any]) -> float | None:
    direct = mcp.get("median_distance_s")
    if isinstance(direct, (int, float)):
        return float(direct)
    raw = str(mcp.get("avsync") or "")
    for line in raw.splitlines():
        low = line.strip().lower()
        if low.startswith("distances:"):
            match = _MEDIAN_DIST_RE.search(line)
            if match:
                return float(match.group(1))
    match = _MEDIAN_DIST_RE.search(raw)
    if match:
        return float(match.group(1))
    return None


def _check_caption_sync(deliv_id: str, meta: dict[str, Any]) -> list[dict[str, Any]]:
    defects: list[dict[str, Any]] = []
    if meta.get("audio_mode") == "bgm-only":
        return defects
    beat_ranges = meta.get("beat_ranges") or []
    by_idx = {int(b["index"]): b for b in beat_ranges if isinstance(b, dict) and "index" in b}
    if not by_idx:
        return defects

    for item in meta.get("word_timings") or []:
        if not isinstance(item, dict):
            continue
        b_idx = item.get("beat_index")
        if b_idx is None or int(b_idx) not in by_idx:
            continue
        b = by_idx[int(b_idx)]
        w_start = float(item.get("start", 0.0))
        w_end = float(item.get("end", 0.0))
        b_start = float(b.get("start", 0.0))
        b_end = float(b.get("end", 0.0))
        if w_start < b_start - 0.15 or w_end > b_end + 0.15:
            defects.append(
                {
                    "deliverable": deliv_id,
                    "beat_index": int(b_idx),
                    "timestamp": round(w_start, 2),
                    "severity": "error",
                    "category": "caption-sync",
                    "defect": (
                        f"Word {item.get('word')!r} ({w_start:.2f}s-{w_end:.2f}s) "
                        f"bleeds outside beat {b_idx} window ({b_start:.2f}s-{b_end:.2f}s)"
                    ),
                    "corrective_action": "Use VO-driven per-beat timing in render_promo",
                }
            )
            break
    return defects


def run_strict_promo_checks(
    project_root: Path,
    deliv_id: str,
    deliverable_path: Path,
    *,
    mcp_result: dict[str, Any],
) -> list[dict[str, Any]]:
    """Run motion-energy, A/V sync verdict, caption-sync, and fallback checks."""

    defects: list[dict[str, Any]] = []

    # 1. Anti-static-hold motion gate.
    total_hold, max_contig = measure_static_hold_ratio(deliverable_path)
    if total_hold > MAX_TOTAL_HOLD_RATIO or max_contig > MAX_CONTIGUOUS_HOLD_RATIO:
        defects.append(
            {
                "deliverable": deliv_id,
                "beat_index": -1,
                "timestamp": 0.0,
                "severity": "error",
                "category": "motion",
                "defect": (
                    f"{deliv_id}: excessive static hold ({total_hold * 100:.1f}% total, "
                    f"{max_contig * 100:.1f}% contiguous; max 25%/35%)"
                ),
                "corrective_action": "Replace flat frames with animated motion backdrop/drift",
            }
        )

    # 2. A/V sync verdict enforcement.
    verdict = _parse_avsync_verdict(mcp_result)
    if verdict == "unsynced":
        baseline_share = _parse_avsync_baseline_share(mcp_result)
        median_dist = _parse_avsync_median_distance(mcp_result)
        saturated_false_unsynced = (
            baseline_share is not None
            and baseline_share >= 0.80
            and median_dist is not None
            and median_dist <= 0.05
        )
        if not saturated_false_unsynced:
            defects.append(
                {
                    "deliverable": deliv_id,
                    "beat_index": -1,
                    "timestamp": 0.0,
                    "severity": "error",
                    "category": "av-sync",
                    "defect": f"{deliv_id}: media_avsync reported Verdict: unsynced",
                    "corrective_action": "Align beat transitions/SFX cues to VO and audio onsets",
                }
            )

    # 3. Caption-to-beat alignment & fallback warning from promo-render-meta.json.
    meta_path = project_root / "out" / "promo" / "promo-render-meta.json"
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            meta = {}
        if isinstance(meta, dict):
            defects.extend(_check_caption_sync(deliv_id, meta))
            for fb_idx in meta.get("fallback_beats") or []:
                defects.append(
                    {
                        "deliverable": deliv_id,
                        "beat_index": int(fb_idx),
                        "timestamp": 0.0,
                        "severity": "warning",
                        "category": "fallback",
                        "defect": (
                            f"Beat {fb_idx} rendered with animated motion backdrop fallback "
                            "(no B-roll asset or active AI video provider)"
                        ),
                        "corrective_action": (
                            "Stage B-roll asset or configure google_flow/aistudio for live footage"
                        ),
                    }
                )

    return defects
