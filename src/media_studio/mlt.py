"""Backward-compatible facade re-exporting legacy MLT/Kdenlive builders.

Purpose:
    Preserves all historical ``media_studio.mlt`` imports after moving the MLT
    implementation under ``src/media_studio/legacy/``.

Data & Logic Flow:
    Callers import from ``mlt`` or ``legacy.mlt`` -> delegated to
    ``legacy.mlt_timeline``, ``legacy.mlt_kdenlive``, ``legacy.mlt_audio``,
    and ``legacy.mlt_xml``.

Key Components:
    Re-exports ``Timeline``, ``Clip``, ``AudioPlan``, ``Title``, ``frames``,
    and Kdenlive constants.
"""

from __future__ import annotations

from media_studio.legacy.mlt_audio import (
    AudioSegment,
    _title_document,
    ducking_from_speech,
    envelope_at,
    level_segments,
    to_decibels,
)
from media_studio.legacy.mlt_kdenlive import (
    KDENLIVE_DOCUMENT_VERSION,
    KDENLIVE_SEQUENCE_ENTRY_OUT,
    KDENLIVE_SEQUENCE_FOLDER,
    KDENLIVE_SEQUENCE_FOLDER_NAME,
    KDENLIVE_SEQUENCE_TYPE,
    KDENLIVE_TITLE_TYPE,
    KDENLIVE_TRACK_HEIGHT,
)
from media_studio.legacy.mlt_timeline import (
    DEFAULT_TRANSITION,
    MLT_VERSION,
    AudioPlan,
    Clip,
    ClipPlacement,
    Timeline,
    Title,
    place_clips,
    timeline_seconds,
)
from media_studio.legacy.mlt_xml import (
    DEFAULT_DUCK_LEVEL,
    KDENLIVE_PROFILE_PRESETS,
    SILENCE_DB,
    frames,
    kdenlive_profile_name,
)

__all__ = [
    "DEFAULT_DUCK_LEVEL",
    "DEFAULT_TRANSITION",
    "KDENLIVE_DOCUMENT_VERSION",
    "KDENLIVE_PROFILE_PRESETS",
    "KDENLIVE_SEQUENCE_ENTRY_OUT",
    "KDENLIVE_SEQUENCE_FOLDER",
    "KDENLIVE_SEQUENCE_FOLDER_NAME",
    "KDENLIVE_SEQUENCE_TYPE",
    "KDENLIVE_TITLE_TYPE",
    "KDENLIVE_TRACK_HEIGHT",
    "MLT_VERSION",
    "SILENCE_DB",
    "AudioPlan",
    "AudioSegment",
    "Clip",
    "ClipPlacement",
    "Timeline",
    "Title",
    "_title_document",
    "ducking_from_speech",
    "envelope_at",
    "frames",
    "kdenlive_profile_name",
    "level_segments",
    "place_clips",
    "timeline_seconds",
    "to_decibels",
]
