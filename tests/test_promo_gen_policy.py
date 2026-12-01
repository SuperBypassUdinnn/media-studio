"""Tests for the AI video generation guardrails in promo_gen_policy.

All tests are pure and offline: they exercise validate_video_gen_request
directly with no I/O, no network, and no external engines.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from media_studio.manifest import load_project
from media_studio.promo import plan_promo
from media_studio.promo_gen_policy import validate_video_gen_request


def _make_minimal_project(tmp_path: Path, *, with_visual_asset: bool = False) -> Path:
    root = tmp_path / "minimal-promo"
    for rel in ("assets/video", "assets/audio", "out/video", "out/promo"):
        (root / rel).mkdir(parents=True, exist_ok=True)

    assets_map: dict[str, str] = {}
    if with_visual_asset:
        (root / "assets" / "video" / "stock.mp4").write_bytes(b"fake-stock")
        assets_map["stock-clip"] = "assets/video/stock.mp4"

    manifest = {
        "slug": "minimal-promo",
        "title": "Minimal Promo",
        "status": "draft",
        "deliverables": [
            {
                "id": "reel-9x16",
                "kind": "video",
                "container": "mp4",
                "resolution": "1080x1920",
                "fps": 30,
                "duration": 4.0,
                "loudness_lufs": -14.0,
            },
        ],
        "brand": {
            "palette": {"primary": "#0F172A", "accent": "#38BDF8", "ink": "#F8FAFC"},
            "fonts": {"heading": "Noto Sans", "body": "Noto Sans"},
            "references": {
                "product": ["product-hero"],
                "spokesperson": ["host-front"],
                "style_board": ["mood-01"],
            },
            "voice": {"engine": "espeak-ng", "voice_id": "en-US", "rate": "+0%"},
            "safe_zones": {
                "reel_9x16": {"top": 220, "bottom": 380, "left": 60, "right": 140},
            },
        },
        "assets": assets_map,
    }
    (root / "project.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
    return root


def test_blocks_video_gen_by_default_in_motion_promo():
    verdict = validate_video_gen_request(
        promo_style="motion", audio_mode="bgm-only", gen_mode=None, has_local_or_stock=False
    )
    assert verdict.allowed is False


def test_allows_solid_object_video_gen_with_chroma_suffix():
    verdict = validate_video_gen_request(
        promo_style="motion",
        audio_mode="bgm-only",
        gen_mode="solid_object",
        has_local_or_stock=False,
    )
    assert verdict.allowed is True
    assert (
        "#00FF00" in verdict.enforced_prompt_suffix
        or "solid green" in verdict.enforced_prompt_suffix.lower()
    )


def test_allows_narrative_scene_only_when_no_local_or_stock():
    denied = validate_video_gen_request(
        promo_style="storytelling",
        audio_mode="vo+bgm",
        gen_mode="narrative_scene",
        has_local_or_stock=True,
    )
    assert denied.allowed is False
    allowed = validate_video_gen_request(
        promo_style="education",
        audio_mode="vo+bgm",
        gen_mode="narrative_scene",
        has_local_or_stock=False,
    )
    assert allowed.allowed is True


def test_plan_promo_defaults_block_video_gen(tmp_path: Path) -> None:
    root = _make_minimal_project(tmp_path, with_visual_asset=False)
    project = load_project(root)

    plan = plan_promo(
        project,
        script="Hook. Problem. Demo. Proof. CTA.",
    )

    assert plan.audio_mode == "vo+bgm"
    assert plan.promo_style == "motion"
    assert plan.composer == "v1"
    assert plan.estimated_gen_calls == 0
    assert all(b.gen_prompt is None for b in plan.beats)


def test_plan_promo_allow_video_gen_emits_broll_prompts(tmp_path: Path) -> None:
    root = _make_minimal_project(tmp_path, with_visual_asset=False)
    project = load_project(root)

    plan = plan_promo(
        project,
        script="Hook. Problem. Demo. Proof. CTA.",
        allow_video_gen=True,
    )

    assert plan.estimated_gen_calls >= 1
    assert any(b.gen_prompt is not None for b in plan.beats)
    for beat in plan.beats:
        if beat.gen_prompt is not None:
            # Every allowed request records the policy mode it was granted under,
            # so a render-time re-check can replay the same decision.
            assert beat.gen_mode == "solid_object"
            assert f"{project.title} {beat.kind} b-roll:" in beat.gen_prompt
