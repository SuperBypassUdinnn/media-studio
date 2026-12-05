"""Backward-compatible facade re-exporting modularized EffectCraft helpers.

Purpose:
    Preserves the full ``media_studio.effectcraft`` API and test monkeypatch
    surface across ``effectcraft_runner``, ``effectcraft_compile``,
    ``effectcraft_presets``, ``effectcraft_motion``, and ``effectcraft_templates``.

Data & Logic Flow:
    Callers import from ``media_studio.effectcraft`` -> delegated to submodules.

Key Components:
    Re-exports ``EffectCraftRunner``, ``EffectCraftError``, ``MotionResult``,
    ``CompRenderResult``, ``render``, preset renderers, and template builders.
"""

from __future__ import annotations

import subprocess

from media_studio.effectcraft_compile import (
    _compile_spec_to_ecproj,
    _validate_spec,
    build_ecp,
    render,
)
from media_studio.effectcraft_motion import (
    _ease_back_out,
    _ease_expo_out,
    _ease_linear,
    _ease_value,
    _expand_eased_keyframes,
    _fit_promo_text,
    _keyframe_commands,
    _keyframe_path,
    _keyframe_value,
    _promo_fonts,
    _promo_keyframe,
    _promo_palette,
    _resolve_font_role,
    _resolve_token,
    _scale_keyframe_positions,
    _scale_promo_params,
    calc_spring,
    render_amv_preset,
    render_promo_preset,
)
from media_studio.effectcraft_presets import (
    AMV_MOTION_PRESETS,
    PROMO_DEFAULT_FONT,
    PROMO_DEFAULT_PALETTE,
    PROMO_MOTION_PRESETS,
)
from media_studio.effectcraft_runner import (
    EFFECTCRAFT,
    CompRenderResult,
    EffectCraftError,
    EffectCraftRunner,
    MotionResult,
    check_installation,
)
from media_studio.effectcraft_templates import (
    MOTION_TEMPLATES,
    _text_layer,
    logo_reveal,
    lower_third,
    lyric_overlay,
    motion_project,
    new_composition,
    scaffold_spec,
    title_sequence,
)

__all__ = [
    "AMV_MOTION_PRESETS",
    "EFFECTCRAFT",
    "MOTION_TEMPLATES",
    "PROMO_DEFAULT_FONT",
    "PROMO_DEFAULT_PALETTE",
    "PROMO_MOTION_PRESETS",
    "CompRenderResult",
    "EffectCraftError",
    "EffectCraftRunner",
    "MotionResult",
    "_compile_spec_to_ecproj",
    "_ease_back_out",
    "_ease_expo_out",
    "_ease_linear",
    "_ease_value",
    "_expand_eased_keyframes",
    "_fit_promo_text",
    "_keyframe_commands",
    "_keyframe_path",
    "_keyframe_value",
    "_promo_fonts",
    "_promo_keyframe",
    "_promo_palette",
    "_resolve_font_role",
    "_resolve_token",
    "_scale_keyframe_positions",
    "_scale_promo_params",
    "_text_layer",
    "_validate_spec",
    "build_ecp",
    "calc_spring",
    "check_installation",
    "logo_reveal",
    "lower_third",
    "lyric_overlay",
    "motion_project",
    "new_composition",
    "render",
    "render_amv_preset",
    "render_promo_preset",
    "scaffold_spec",
    "subprocess",
    "title_sequence",
]
