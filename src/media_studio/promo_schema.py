"""Promo Plan v2 JSON Schema Loading and Structural Validation.

Purpose:
    Provides formal validation of ``PromoPlan`` v2 documents against
    ``schemas/promo-plan-v2.schema.json`` for CLI validation and pre-render
    contract enforcement.

Data & Logic Flow:
    JSON/dict plan payload -> ``load_promo_v2_schema`` (enum & contract extraction)
    -> ``validate_promo_plan_v2`` -> list of human-readable error strings.

Key Components:
    - ``SCHEMA_PATH``: Canonical path to ``schemas/promo-plan-v2.schema.json``.
    - ``load_promo_v2_schema``: Reads the formal JSON schema dict.
    - ``validate_promo_plan_v2`` / ``assert_valid_promo_plan_v2``: Validates
      top-level plan fields, beat invariants, and ``scene.layers[]`` entries.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from media_studio.effectcraft_scene import SUPPORTED_LAYER_TYPES

SCHEMA_PATH = (
    Path(__file__).resolve().parent.parent.parent / "schemas" / "promo-plan-v2.schema.json"
)


def load_promo_v2_schema() -> dict[str, Any]:
    """Load and parse ``schemas/promo-plan-v2.schema.json``."""

    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def _enum_from_schema(
    schema: dict[str, Any], *keys: str, fallback: tuple[str, ...]
) -> tuple[str, ...]:
    node: Any = schema
    for k in keys:
        node = node.get(k, {}) if isinstance(node, dict) else {}
    vals = node.get("enum") if isinstance(node, dict) else None
    if isinstance(vals, list) and vals:
        return tuple(str(v) for v in vals)
    return fallback


def _validate_scene(
    scene: Any, prefix: str, layer_types: tuple[str, ...], errors: list[str]
) -> None:
    if not isinstance(scene, dict):
        errors.append(f"{prefix}: scene must be an object")
        return
    for obj_key in ("stage", "camera", "text_animator", "color_sweep", "color_wave"):
        if obj_key in scene and scene[obj_key] is not None and not isinstance(scene[obj_key], dict):
            errors.append(f"{prefix}.scene.{obj_key}: must be an object")
    if (
        "lights" in scene
        and scene["lights"] is not None
        and (
            not isinstance(scene["lights"], list)
            or not all(isinstance(item, dict) for item in scene["lights"])
        )
    ):
        errors.append(f"{prefix}.scene.lights: must be an array of objects")
    if "layers" in scene and scene["layers"] is not None:
        layers = scene["layers"]
        if not isinstance(layers, list):
            errors.append(f"{prefix}.scene.layers: must be a list")
            return
        for l_idx, layer in enumerate(layers):
            lp = f"{prefix}.scene.layers[{l_idx}]"
            if not isinstance(layer, dict):
                errors.append(f"{lp}: must be an object")
                continue
            ltype = layer.get("type")
            if not isinstance(ltype, str) or ltype.lower() not in layer_types:
                errors.append(f"{lp}.type: {ltype!r} is not one of {', '.join(layer_types)}")
            for opt_obj in ("text_animator", "color_sweep", "color_wave", "animate"):
                if (
                    opt_obj in layer
                    and layer[opt_obj] is not None
                    and not isinstance(layer[opt_obj], dict)
                ):
                    errors.append(f"{lp}.{opt_obj}: must be an object")


def validate_promo_plan_v2(plan_or_dict: Any) -> list[str]:
    """Validate a PromoPlan (or dict) against ``schemas/promo-plan-v2.schema.json``."""

    data = plan_or_dict.to_dict() if hasattr(plan_or_dict, "to_dict") else plan_or_dict
    if not isinstance(data, dict):
        return ["promo plan must be a JSON object"]

    schema = load_promo_v2_schema()
    props = schema.get("properties", {})
    audio_modes = _enum_from_schema(
        schema, "properties", "audio_mode", fallback=("vo+bgm", "bgm-only")
    )
    styles = _enum_from_schema(
        schema,
        "properties",
        "promo_style",
        fallback=("motion", "narrative", "education", "storytelling"),
    )
    composers = _enum_from_schema(schema, "properties", "composer", fallback=("v1", "v2"))
    sfx_profiles = _enum_from_schema(
        schema,
        "properties",
        "sfx_profile",
        fallback=("minimal-saas", "luxury-cinematic", "kinetic-amv", "none"),
    )
    layer_types = _enum_from_schema(
        schema,
        "properties",
        "beats",
        "items",
        "properties",
        "scene",
        "properties",
        "layers",
        "items",
        "properties",
        "type",
        fallback=tuple(sorted(SUPPORTED_LAYER_TYPES)),
    )

    errors: list[str] = []
    slug = data.get("project_slug")
    if not isinstance(slug, str) or not slug.strip():
        errors.append("promo plan: project_slug is required and must be a non-empty string")

    for field, allowed in (
        ("audio_mode", audio_modes),
        ("promo_style", styles),
        ("composer", composers),
        ("sfx_profile", sfx_profiles),
    ):
        if field in data and data[field] is not None:
            val = data[field]
            if not isinstance(val, str) or val not in allowed:
                errors.append(f"promo plan: {field} {val!r} is not one of {', '.join(allowed)}")

    for bfield in ("continuous_world", "snap_to_music"):
        if bfield in data and data[bfield] is not None and not isinstance(data[bfield], bool):
            errors.append(f"promo plan: {bfield} must be a boolean")

    if (
        "beat_grid" in data
        and data["beat_grid"] is not None
        and not isinstance(data["beat_grid"], (list, dict))
    ):
        errors.append("promo plan: beat_grid must be an array, object, or null")

    if "total_duration" in data and data["total_duration"] is not None:
        td = data["total_duration"]
        if not isinstance(td, (int, float)) or isinstance(td, bool) or td <= 0:
            errors.append(f"promo plan: total_duration must be > 0, got {td!r}")

    beats = data.get("beats")
    if not isinstance(beats, list) or not beats:
        if "beats" in props:
            errors.append("promo plan: beats must be a non-empty list")
        return errors

    for idx, beat in enumerate(beats):
        bp = f"promo plan: beats[{idx}]"
        if not isinstance(beat, dict):
            errors.append(f"{bp}: must be an object")
            continue
        if not isinstance(beat.get("kind"), str) or not beat["kind"].strip():
            errors.append(f"{bp}.kind: required non-empty string")
        if "text" not in beat or not isinstance(beat.get("text"), str):
            errors.append(f"{bp}.text: required string")
        dur = beat.get("duration")
        if not isinstance(dur, (int, float)) or isinstance(dur, bool) or dur <= 0:
            errors.append(f"{bp}.duration: must be a positive number, got {dur!r}")
        if beat.get("scene") is not None:
            _validate_scene(beat["scene"], bp, layer_types, errors)

    return errors


def assert_valid_promo_plan_v2(plan_or_dict: Any) -> None:
    """Raise ``ValueError`` if ``plan_or_dict`` fails Promo Plan v2 schema validation."""

    errors = validate_promo_plan_v2(plan_or_dict)
    if errors:
        raise ValueError("; ".join(errors))
