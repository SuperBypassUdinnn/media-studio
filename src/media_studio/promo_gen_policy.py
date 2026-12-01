"""AI video generation guardrails for Promo v2 planning.

Purpose
-------
Centralize the eligibility decision for AI video generation (for example Veo
3.1 Lite B-roll) inside promo plans. Motion-first promotional pipelines must
not spawn generative video calls by default; generation is permitted only for
explicit, low-risk modes such as a single solid-object clip (for chroma keying
into a timeline overlay layer) or a narrative/educational scene when no local
or stock asset matches the beat.

Data & Logic Flow
-----------------
validate_video_gen_request(promo_style, audio_mode, gen_mode,
                          has_local_or_stock) -> GenPolicyVerdict

The function is pure: no I/O, no randomness, fail-closed. Anything not
explicitly allowed is denied with a reason and an empty prompt suffix. The
only allowed paths are:

1. gen_mode == "solid_object" -> allowed, with an enforced solid chroma-green
   prompt suffix so the rendered clip can be keyed into an overlay layer.
2. gen_mode == "narrative_scene" with promo_style in ("narrative",
   "education", "storytelling") and has_local_or_stock == False -> allowed,
   with a narrative-scene prompt suffix.

Every other combination (including gen_mode is None) is denied.

Key Components
--------------
- GenPolicyVerdict: frozen dataclass carrying the allow/deny decision, a
  human-readable reason, and an enforced prompt suffix appended to generation
  prompts when the request is allowed.
- validate_video_gen_request: the single policy entry point, delegated to by
  plan_promo when it considers embedding a generative B-roll prompt in a beat.
"""

from __future__ import annotations

from dataclasses import dataclass

SOLID_CHROMA_SUFFIX = "solid green #00FF00 chroma key background"
NARRATIVE_SCENE_SUFFIX = "cinematic narrative scene, locked-off camera, even lighting"

_ALLOWED_NARRATIVE_STYLES = ("narrative", "education", "storytelling")


@dataclass(frozen=True)
class GenPolicyVerdict:
    """Outcome of an AI video generation eligibility check."""

    allowed: bool
    reason: str
    enforced_prompt_suffix: str


def validate_video_gen_request(
    promo_style: str,
    audio_mode: str,
    gen_mode: str | None,
    has_local_or_stock: bool,
) -> GenPolicyVerdict:
    """Decide whether an AI video generation request is permitted by policy.

    Fail-closed: every combination that is not explicitly allowed is denied.
    ``audio_mode`` is part of the request context (beat-locked audio modes such
    as ``bgm-only`` must not spawn VO-driven generation in later revisions) and
    is deliberately not a gating input in this version.
    """
    if gen_mode is None:
        return GenPolicyVerdict(
            allowed=False,
            reason="video generation disabled: no gen_mode set on the beat",
            enforced_prompt_suffix="",
        )

    if gen_mode == "solid_object":
        reason = (
            "solid object generation allowed: single object on a solid chroma background for keying"
        )
        return GenPolicyVerdict(
            allowed=True,
            reason=reason,
            enforced_prompt_suffix=SOLID_CHROMA_SUFFIX,
        )

    if gen_mode == "narrative_scene":
        if has_local_or_stock:
            reason = (
                "narrative scene generation denied: a local or stock asset is "
                "available, use it instead"
            )
            return GenPolicyVerdict(
                allowed=False,
                reason=reason,
                enforced_prompt_suffix="",
            )
        if promo_style in _ALLOWED_NARRATIVE_STYLES:
            return GenPolicyVerdict(
                allowed=True,
                reason="narrative scene generation allowed: no local or stock match",
                enforced_prompt_suffix=NARRATIVE_SCENE_SUFFIX,
            )
        return GenPolicyVerdict(
            allowed=False,
            reason=f"narrative scene generation denied for promo_style {promo_style!r}",
            enforced_prompt_suffix="",
        )

    return GenPolicyVerdict(
        allowed=False,
        reason=f"gen_mode {gen_mode!r} is not an allowed video generation mode",
        enforced_prompt_suffix="",
    )
