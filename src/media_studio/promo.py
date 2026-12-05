"""Backward-compatible facade for promo planning, rendering, QC, and critique.

Purpose:
    Preserves the full ``media_studio.promo`` API and monkeypatch surface
    across modularized components (``promo_types``, ``promo_planner``,
    ``promo_qc``, ``legacy.promo_v1``, and ``legacy.promo_v1_clips``).

Data & Logic Flow:
    Callers import from ``media_studio.promo`` -> delegated to submodules.

Key Components:
    Re-exports ``PromoBeat``, ``PromoPlan``, ``PromoRenderResult``,
    ``plan_promo``, ``render_promo``, ``qc_promo``, and ``critique_promo``.
"""

from __future__ import annotations

import inspect
import os
import shutil
import subprocess
import tempfile
from dataclasses import replace

from media_studio import (
    audio,
    media,
    promo_audio,
    promo_backdrop,
    promo_critique_checks,
    promo_storyboard,
    video,
)
from media_studio.captions import CaptionsError, extract_word_timestamps, render_captions
from media_studio.effectcraft import EffectCraftError, render_promo_preset
from media_studio.gen.base import GenError, GenRequest
from media_studio.gen.pipeline import generate_asset
from media_studio.html_motion import HtmlMotionError, render_html_motion
from media_studio.legacy.promo_v1 import render_promo
from media_studio.legacy.promo_v1_clips import (
    _DEFAULT_PAD_AUDIO,
    _DEFAULT_SOLID_CLIP,
    _aspect_for_deliverable,
    _beat_html_params,
    _composite_overlay,
    _mix_vo_and_music,
    _mux_video_and_audio,
    _normalize_clip,
    _pad_audio,
    _render_backdrop_clip,
    _render_solid_clip,
    _resolve_music_path,
    _resolve_reference_paths,
    _value_from_text,
)
from media_studio.mlt import Clip, Timeline
from media_studio.promo_gen_policy import validate_video_gen_request
from media_studio.promo_planner import (
    _beat_durations,
    _collect_references,
    _split_script_segments,
    _visual_asset_candidates,
    _write_storyboard,
    export_mlt_timeline,
    export_otio_timeline,
    load_promo_plan,
    plan_promo,
    save_promo_plan,
)
from media_studio.promo_qc import (
    _extract_beat_cuts,
    _invoke_media_mcp_checks,
    _layout_defects,
    _pacing_defects,
    _probe_video_color,
    _run_media_mcp_checks,
    critique_promo,
    qc_promo,
)
from media_studio.promo_types import (
    _SENTENCE_SPLIT,
    BEAT_KINDS,
    BEAT_MAX_SECONDS,
    BEAT_MIN_SECONDS,
    DEFAULT_ASPECTS,
    DEFAULT_DELIVERABLES,
    DELIVERABLE_ASPECT_MAP,
    LAYOUT_ZONE_BOXES,
    SCRATCH_ROOT,
    TEXT_DENSITY_MAX_WPS,
    PromoBeat,
    PromoError,
    PromoPlan,
    PromoRenderResult,
    _external_reference,
    _rational_time,
    _rects_overlap,
    _sha256_of_file,
    _time_range,
    check_layout_collisions,
    compute_beat_cache_key,
    get_cached_beat,
    put_cached_beat,
    resolve_layout_placement,
)
from media_studio.reframe import ASPECTS, OUTPUT_SIZE, reframe_video, safe_zone_for
from media_studio.see import SeeError, peek
from media_studio.sfx import SfxCue, SfxError, mix_transition_sfx
from media_studio.transitions import TransitionError, apply_transition
from media_studio.tts import TtsError, WordTiming, synthesize_speech

__all__ = [
    "ASPECTS",
    "BEAT_KINDS",
    "BEAT_MAX_SECONDS",
    "BEAT_MIN_SECONDS",
    "DEFAULT_ASPECTS",
    "DEFAULT_DELIVERABLES",
    "DELIVERABLE_ASPECT_MAP",
    "LAYOUT_ZONE_BOXES",
    "OUTPUT_SIZE",
    "SCRATCH_ROOT",
    "TEXT_DENSITY_MAX_WPS",
    "_DEFAULT_PAD_AUDIO",
    "_DEFAULT_SOLID_CLIP",
    "_SENTENCE_SPLIT",
    "CaptionsError",
    "Clip",
    "EffectCraftError",
    "GenError",
    "GenRequest",
    "HtmlMotionError",
    "PromoBeat",
    "PromoError",
    "PromoPlan",
    "PromoRenderResult",
    "SeeError",
    "SfxCue",
    "SfxError",
    "Timeline",
    "TransitionError",
    "TtsError",
    "WordTiming",
    "_aspect_for_deliverable",
    "_beat_durations",
    "_beat_html_params",
    "_collect_references",
    "_composite_overlay",
    "_external_reference",
    "_extract_beat_cuts",
    "_invoke_media_mcp_checks",
    "_layout_defects",
    "_mix_vo_and_music",
    "_mux_video_and_audio",
    "_normalize_clip",
    "_pacing_defects",
    "_pad_audio",
    "_probe_video_color",
    "_rational_time",
    "_rects_overlap",
    "_render_backdrop_clip",
    "_render_solid_clip",
    "_resolve_music_path",
    "_resolve_reference_paths",
    "_run_media_mcp_checks",
    "_sha256_of_file",
    "_split_script_segments",
    "_time_range",
    "_value_from_text",
    "_visual_asset_candidates",
    "_write_storyboard",
    "apply_transition",
    "audio",
    "check_layout_collisions",
    "compute_beat_cache_key",
    "critique_promo",
    "export_mlt_timeline",
    "export_otio_timeline",
    "extract_word_timestamps",
    "generate_asset",
    "get_cached_beat",
    "inspect",
    "load_promo_plan",
    "media",
    "mix_transition_sfx",
    "os",
    "peek",
    "plan_promo",
    "promo_audio",
    "promo_backdrop",
    "promo_critique_checks",
    "promo_storyboard",
    "put_cached_beat",
    "qc_promo",
    "reframe_video",
    "render_captions",
    "render_html_motion",
    "render_promo",
    "render_promo_preset",
    "replace",
    "resolve_layout_placement",
    "safe_zone_for",
    "save_promo_plan",
    "shutil",
    "subprocess",
    "synthesize_speech",
    "tempfile",
    "validate_video_gen_request",
    "video",
]
