"""Compatibility snapshot tests for refactored media-studio public import surfaces."""

from __future__ import annotations

from media_studio import effectcraft, mlt, promo, svg_kit


def test_promo_effectcraft_svg_kit_and_mlt_public_surfaces() -> None:
    for attr in (
        "PromoError",
        "PromoBeat",
        "PromoPlan",
        "PromoRenderResult",
        "LAYOUT_ZONE_BOXES",
        "check_layout_collisions",
        "resolve_layout_placement",
        "compute_beat_cache_key",
        "get_cached_beat",
        "put_cached_beat",
        "export_otio_timeline",
        "export_mlt_timeline",
        "save_promo_plan",
        "load_promo_plan",
        "plan_promo",
        "render_promo",
        "qc_promo",
        "critique_promo",
    ):
        assert hasattr(promo, attr), f"promo missing {attr}"

    for attr in (
        "EffectCraftError",
        "MotionResult",
        "CompRenderResult",
        "check_installation",
        "EffectCraftRunner",
        "build_ecp",
        "render",
        "calc_spring",
        "render_promo_preset",
        "render_amv_preset",
        "title_sequence",
        "lyric_overlay",
        "logo_reveal",
        "lower_third",
        "motion_project",
        "scaffold_spec",
        "new_composition",
    ):
        assert hasattr(effectcraft, attr), f"effectcraft missing {attr}"

    for attr in (
        "SvgError",
        "taper_path",
        "arc_path",
        "build_spec",
        "write_svg",
        "render_png",
        "check_safe_area",
        "TraceResult",
        "trace",
        "CompareReport",
        "compare",
    ):
        assert hasattr(svg_kit, attr), f"svg_kit missing {attr}"

    for attr in (
        "frames",
        "Clip",
        "ClipPlacement",
        "place_clips",
        "timeline_seconds",
        "AudioPlan",
        "Title",
        "Timeline",
        "to_decibels",
        "AudioSegment",
        "envelope_at",
        "level_segments",
        "ducking_from_speech",
        "kdenlive_profile_name",
    ):
        assert hasattr(mlt, attr), f"mlt missing {attr}"
