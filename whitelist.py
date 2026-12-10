"""Vulture whitelist - deliberate false positives, one rationale group per entry.

Purpose:
    Mark symbols that are alive outside static-analysis reach so vulture does
    not report them as dead code.

Data & Logic Flow:
    ``scripts/verify_pipeline.py`` passes this file to vulture alongside the
    scanned paths; each bare name below marks that symbol as live.

Key Components:
    - public API surface (audio, adapters, runner methods)
    - module configuration constants and serialized dataclass fields
    - pytest fixtures and signature-mirror stub parameters
"""

# --- Public API surface -----------------------------------------------------
# media_studio.audio.remove_silence: public audio helper consumed by CLI flows
# and external scripts; kept as part of the stable audio module surface.
remove_silence

# media_studio.effectcraft_scene_helpers.materialize_card_png: exported card
# renderer listed in the module's public surface docstring.
materialize_card_png

# media_studio.photocraft.convert_image: Tier 2 adapter public operation.
convert_image

# media_studio.design_checks.check_variant / media_studio.design.check_variant:
# public variant validation wrapper kept on the design facade for external callers.
check_variant

# media_studio.filmcraft.FilmCraftRunner.describe_command: public runner API
# mirroring the EffectCraft runner command-description surface.
describe_command

# media_studio.stage_3d.render_3d_stage_still matte_mov: optional keyword of
# the public 3D stage render entrypoint (matte video underlay).
matte_mov

# --- Module configuration constants ----------------------------------------
# Constants that name on-disk locations, thresholds, and wire formats. They
# document the module contract and are consumed by operators and tests via the
# module namespace, not by static call sites.
FORBIDDEN_BOILERPLATE
XLINK_NAMESPACE
DEFAULT_LEDGER_PATH
DEPRECATED_VIDEO_WIRE_KEYS
CATALOG_PATH
MIN_SVG
MIN_BGM
MIN_SFX
MIN_LUT
SHADER_SLOTS
NATRON

# --- Dataclass fields consumed via serialization ---------------------------
# Fields of report/spec dataclasses that are populated by constructors and
# read through dataclasses.asdict()/JSON serialization, never by attribute
# access in Python code.
duration_sec
render_time_ms
transition_out
subtitles
velocity_curve
key_to_fill_ratio
volumetric_fog

# --- Legacy facade methods -------------------------------------------------
# media_studio.legacy.mlt_timeline: behavior-preserving split of the former
# MLT monolith; these transforms remain part of the legacy timeline surface.
_substitute_title_fonts
_substitute_scene_font
_flatten_for_kdenlive

# --- pytest fixtures (runner-managed) --------------------------------------
# Autouse or usefixtures-referenced fixtures; pytest invokes them by name, so
# no static call site exists.
_stub_engine_binaries
_mock_ffmpeg
_reset_nvenc_cache
isolated_credentials

# --- Signature-mirror stubs ------------------------------------------------
# Local subprocess.run replacements mirror the real signature; capture_output
# is accepted for call compatibility and intentionally unread.
capture_output

# tests/test_video_cutout.py: SAM 2 API-shape stubs. The parameters mirror the
# real sam2 method signatures that production code calls by keyword.
offload_video_to_cpu
inference_state
obj_id
