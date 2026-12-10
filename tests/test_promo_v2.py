"""Tests for Promo v2 master composer, FilmCraft assembly, and critique checks."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from media_studio import promo_critique_checks
from media_studio.cli import main
from media_studio.critique import VISION_RUBRIC_AXES, evaluate_vision_critique
from media_studio.manifest import Project, load_project
from media_studio.promo import (
    PromoBeat,
    PromoPlan,
    PromoRenderResult,
    render_promo,
)
from media_studio.promo_v2 import render_promo_v2
from media_studio.tts import TtsResult, WordTiming


def _engine_available(*names: str) -> bool:
    """Return True when one of the given engine binaries is on PATH."""

    return any(shutil.which(name) is not None for name in names)


# The full-render tests drive real FilmCraft and EffectCraft subprocesses, so they need
# both host binaries. The conftest stubs the binaries to /bin/true when absent, which is
# enough for Python-side logic but cannot produce a real render.
NEEDS_RENDER_ENGINES = pytest.mark.skipif(
    not (
        _engine_available("filmcraft-cli", "filmcraft")
        and _engine_available("effectcraft-cli", "effectcraft")
    ),
    reason="full promo render needs filmcraft-cli and effectcraft-cli",
)


def test_evaluate_vision_critique_accepts_ok_without_passed() -> None:
    scores = {axis: 4 for axis in VISION_RUBRIC_AXES}
    assert evaluate_vision_critique({"ok": True, "scores": scores}) is True
    assert evaluate_vision_critique({"passed": True, "scores": scores}) is True
    assert evaluate_vision_critique({"ok": False, "scores": scores}) is False
    assert evaluate_vision_critique({}) is False


def _make_v2_project(tmp_path: Path, slug: str = "v2-demo") -> Path:
    """Create a minimal promo project with a synthesized BGM asset."""

    root = tmp_path / slug
    for rel in ("assets/video", "assets/audio", "assets/design", "out/video", "out/promo"):
        (root / rel).mkdir(parents=True, exist_ok=True)

    bgm_path = root / "assets" / "audio" / "bgm.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=220:sample_rate=48000:duration=6.0",
            "-af",
            "volume=-14dB",
            "-c:a",
            "pcm_s16le",
            str(bgm_path),
        ],
        check=True,
    )

    manifest = {
        "slug": slug,
        "title": "V2 Demo",
        "status": "draft",
        "deliverables": [
            {
                "id": "master-16x9",
                "kind": "video",
                "container": "mp4",
                "resolution": "1920x1080",
                "fps": 30,
                "duration": 4.0,
                "loudness_lufs": -14.0,
            }
        ],
        "brand": {
            "palette": {
                "primary": "#0F172A",
                "secondary": "#1E293B",
                "accent": "#38BDF8",
                "ink": "#F8FAFC",
            },
            "fonts": {"heading": "Noto Sans", "body": "Noto Sans"},
            "voice": {"engine": "espeak-ng", "voice_id": "en-US", "rate": "+0%"},
        },
        "assets": {
            "music": "assets/audio/bgm.wav",
        },
    }
    (root / "project.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
    return root


def test_critique_checks_allow_empty_word_timings_in_bgm_only_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    meta_dir = tmp_path / "out" / "promo"
    meta_dir.mkdir(parents=True)
    (meta_dir / "promo-render-meta.json").write_text(
        '{"audio_mode":"bgm-only","fallback_beats":[],"beat_ranges":[{"index":0,"start":0.0,"end":2.0}],"word_timings":[]}'
    )
    dummy_mp4 = tmp_path / "out" / "video" / "master-16x9.mp4"
    dummy_mp4.parent.mkdir(parents=True)
    dummy_mp4.write_bytes(b"mp4")

    monkeypatch.setattr(promo_critique_checks, "measure_static_hold_ratio", lambda p: (0.05, 0.10))
    defects = promo_critique_checks.run_strict_promo_checks(
        tmp_path, "master-16x9", dummy_mp4, mcp_result={"avsync": "verdict: synced"}
    )
    assert defects == []


def test_promo_v2_render_gated_when_auto_is_false(tmp_path: Path) -> None:
    root = _make_v2_project(tmp_path)
    project = load_project(root)
    beats = (
        PromoBeat(kind="hook", text="Hook statement", duration=2.0),
        PromoBeat(kind="cta", text="Try it now", duration=2.0),
    )
    plan = PromoPlan(
        project_slug=project.slug,
        aspects=("16:9",),
        script="Hook statement Try it now",
        beats=beats,
        estimated_gen_calls=0,
        references=(),
        total_duration=4.0,
        audio_mode="bgm-only",
        composer="v2",
    )

    result = render_promo_v2(
        project, plan, auto=False, force=True, deliverables=("master-16x9",), fps=30
    )
    assert result.gated is True
    assert result.storyboard is not None and result.storyboard.is_file()
    assert result.deliverables == {}


@NEEDS_RENDER_ENGINES
def test_promo_v2_bgm_only_assembly_and_export(tmp_path: Path) -> None:
    root = _make_v2_project(tmp_path)
    project = load_project(root)
    beats = (
        PromoBeat(kind="hook", text="Launch fast", duration=2.0, transition="spin_3d"),
        PromoBeat(kind="cta", text="Get started today", duration=2.0, transition="cross_dissolve"),
    )
    plan = PromoPlan(
        project_slug=project.slug,
        aspects=("16:9",),
        script="Launch fast Get started today",
        beats=beats,
        estimated_gen_calls=0,
        references=(),
        total_duration=4.0,
        audio_mode="bgm-only",
        composer="v2",
    )

    result = render_promo_v2(
        project, plan, auto=True, force=True, deliverables=("master-16x9",), fps=30
    )
    assert result.gated is False
    assert "master-16x9" in result.deliverables
    final_mp4 = result.deliverables["master-16x9"]
    assert final_mp4.is_file() and final_mp4.stat().st_size > 0

    fcproj_path = root / "out" / "promo" / "master-16x9.fcproj"
    assert fcproj_path.is_file()

    meta_path = root / "out" / "promo" / "promo-render-meta.json"
    assert meta_path.is_file()
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["audio_mode"] == "bgm-only"
    assert meta["composer"] == "v2"
    assert len(meta["beat_ranges"]) == 2
    assert meta["word_timings"] == []

    otio_path = root / "out" / "promo" / "timeline.otio.json"
    assert otio_path.is_file()


@NEEDS_RENDER_ENGINES
def test_promo_v2_vo_plus_bgm_pipeline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _make_v2_project(tmp_path)
    project = load_project(root)
    beats = (
        PromoBeat(kind="hook", text="Hello world", duration=2.0),
        PromoBeat(kind="cta", text="Join us", duration=2.0),
    )
    plan = PromoPlan(
        project_slug=project.slug,
        aspects=("16:9",),
        script="Hello world Join us",
        beats=beats,
        estimated_gen_calls=0,
        references=(),
        total_duration=4.0,
        audio_mode="vo+bgm",
        composer="v2",
    )

    def _fake_tts(
        text: str, *, output: Path, words_out: Path | None = None, **_kw: object
    ) -> TtsResult:
        subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:sample_rate=48000:duration=1.5",
                "-af",
                "volume=-16dB",
                "-c:a",
                "pcm_s16le",
                str(output),
            ],
            check=True,
        )
        first_word = text.split()[0]
        timings = [WordTiming(first_word, 0.1, 1.4)]
        wpath = words_out or output.with_suffix(".json")
        wpath.write_text(
            json.dumps([{"word": t.word, "start": t.start, "end": t.end} for t in timings]),
            encoding="utf-8",
        )
        sidecar = output.with_suffix(output.suffix + ".license")
        sidecar.write_text("SPDX-License-Identifier: CC0-1.0\n", encoding="utf-8")
        return TtsResult(
            audio_path=output,
            words_path=wpath,
            sidecar_path=sidecar,
            duration=1.5,
            engine="mock",
            voice="mock",
            words=tuple(timings),
        )

    monkeypatch.setattr("media_studio.promo_v2.synthesize_speech", _fake_tts)

    result = render_promo_v2(
        project, plan, auto=True, force=True, deliverables=("master-16x9",), fps=30
    )
    assert result.gated is False
    assert "master-16x9" in result.deliverables
    final_mp4 = result.deliverables["master-16x9"]
    assert final_mp4.is_file()

    meta_path = root / "out" / "promo" / "promo-render-meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["audio_mode"] == "vo+bgm"
    assert meta["composer"] == "v2"
    assert len(meta["word_timings"]) > 0


def test_render_promo_delegates_to_promo_v2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _make_v2_project(tmp_path)
    project = load_project(root)
    beats = (PromoBeat(kind="hook", text="Delegate test", duration=2.0),)
    plan_v2 = PromoPlan(
        project_slug=project.slug,
        aspects=("16:9",),
        script="Delegate test",
        beats=beats,
        estimated_gen_calls=0,
        references=(),
        total_duration=2.0,
        composer="v2",
    )

    delegated = []

    def _mock_render_promo_v2(proj: Project, p: PromoPlan, **kwargs: object) -> PromoRenderResult:
        delegated.append((proj.slug, p.composer))
        return PromoRenderResult(gated=False, storyboard=None, deliverables={}, qc={}, notes=())

    import media_studio.promo_v2

    monkeypatch.setattr(media_studio.promo_v2, "render_promo_v2", _mock_render_promo_v2)

    render_promo(project, plan_v2, auto=True)
    assert delegated == [(project.slug, "v2")]

    # Also test delegation when audio_mode == "bgm-only"
    delegated.clear()
    plan_bgm = replace(plan_v2, composer="v1", audio_mode="bgm-only")
    render_promo(project, plan_bgm, auto=True)
    assert len(delegated) == 1


def test_cli_promo_plan_and_render_options(tmp_path: Path) -> None:
    root = _make_v2_project(tmp_path)
    out_plan = root / "out" / "promo" / "custom-plan.json"

    # Plan with --audio-mode, --style, and --composer
    exit_code = main(
        [
            "promo",
            "plan",
            str(root),
            "--script",
            "Fast hook. Cool feature. Buy now.",
            "--audio-mode",
            "bgm-only",
            "--style",
            "motion",
            "--composer",
            "v2",
            "--out",
            str(out_plan),
        ]
    )
    assert exit_code == 0
    assert out_plan.is_file()

    plan_data = json.loads(out_plan.read_text(encoding="utf-8"))
    assert plan_data["audio_mode"] == "bgm-only"
    assert plan_data["promo_style"] == "motion"
    assert plan_data["composer"] == "v2"

    # Render with --composer override
    gated_code = main(
        [
            "promo",
            "render",
            str(root),
            "--plan",
            str(out_plan),
            "--composer",
            "v2",
        ]
    )
    assert gated_code == 0
    storyboard = root / "out" / "promo" / "storyboard.png"
    assert storyboard.is_file()


def test_promo_v2_rejects_empty_beats(tmp_path: Path) -> None:
    root = _make_v2_project(tmp_path)
    project = load_project(root)
    plan = PromoPlan(
        project_slug=project.slug,
        aspects=("16:9",),
        script="",
        beats=(),
        estimated_gen_calls=0,
        references=(),
        total_duration=0.0,
        composer="v2",
    )
    from media_studio.promo import PromoError

    with pytest.raises(PromoError, match="promo plan has no beats"):
        render_promo_v2(project, plan, auto=True)


def test_promo_v2_guards_existing_deliverable_unless_forced(tmp_path: Path) -> None:
    root = _make_v2_project(tmp_path)
    project = load_project(root)
    deliv_file = root / "out" / "video" / "master-16x9.mp4"
    deliv_file.write_bytes(b"existing")

    beats = (PromoBeat(kind="hook", text="Existing guard", duration=2.0),)
    plan = PromoPlan(
        project_slug=project.slug,
        aspects=("16:9",),
        script="Existing guard",
        beats=beats,
        estimated_gen_calls=0,
        references=(),
        total_duration=2.0,
        composer="v2",
    )
    from media_studio.promo import PromoError

    with pytest.raises(PromoError, match="deliverable already exists"):
        render_promo_v2(project, plan, auto=True, force=False, deliverables=("master-16x9",))


@NEEDS_RENDER_ENGINES
def test_promo_v2_svg_and_template_card_overlay_rendering(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _make_v2_project(tmp_path)
    project = load_project(root)

    beats = (
        PromoBeat(
            kind="hook",
            text="SVG Icon Hook",
            duration=2.0,
            svg_queries=("shield",),
        ),
        PromoBeat(
            kind="demo",
            text="Feature Card Demo",
            duration=2.0,
            template="saas-feature-card",
        ),
    )
    plan = PromoPlan(
        project_slug=project.slug,
        aspects=("16:9",),
        script="SVG Icon Hook Feature Card Demo",
        beats=beats,
        estimated_gen_calls=0,
        references=(),
        total_duration=4.0,
        audio_mode="bgm-only",
        composer="v2",
    )

    svg_dummy = tmp_path / "shield.svg"
    svg_dummy.write_text("<svg><circle r='10'/></svg>", encoding="utf-8")

    from media_studio.svg_acquire import SvgAcquireResult

    svg_calls = []
    card_calls = []

    monkeypatch.setattr(
        "media_studio.svg_acquire.acquire_svg_asset",
        lambda query, dest_dir, **_kw: (
            svg_calls.append(query)
            or SvgAcquireResult(path=svg_dummy, format="svg", source="mock", traced=False)
        ),
    )

    def _mock_render_svg_assembly(svg_markup: str, output: Path, **_kw: object) -> Path:
        output.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=green:s=320x240:d=1.0", str(output)],
            check=True,
            capture_output=True,
        )
        return output

    monkeypatch.setattr(
        "media_studio.effectcraft_svg.render_svg_assembly_comp",
        _mock_render_svg_assembly,
    )

    def _mock_render_html_motion(template: str, output: Path, **_kw: object) -> None:
        card_calls.append(template)
        output.parent.mkdir(parents=True, exist_ok=True)
        # Create a tiny valid mp4/mov
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=blue:s=320x240:d=1.0", str(output)],
            check=True,
            capture_output=True,
        )

    monkeypatch.setattr(
        "media_studio.html_motion.render_html_motion",
        _mock_render_html_motion,
    )

    def _mock_render_3d_card(card_paths: list[Path], output: Path, **_kw: object) -> Path:
        output.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=purple:s=320x240:d=1.0", str(output)],
            check=True,
            capture_output=True,
        )
        return output

    monkeypatch.setattr(
        "media_studio.effectcraft_3d.render_3d_card_scene",
        _mock_render_3d_card,
    )

    result = render_promo_v2(
        project, plan, auto=True, force=True, deliverables=("master-16x9",), fps=30
    )
    assert result.gated is False
    assert svg_calls == ["shield"]
    assert card_calls == ["saas-feature-card"]


@NEEDS_RENDER_ENGINES
def test_promo_v2_dual_deliverable_distinct_paths_and_v2_v3_layering(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _make_v2_project(tmp_path)
    # Add second deliverable reel-9x16
    manifest_path = root / "project.yaml"
    manifest_data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    manifest_data["deliverables"].append(
        {
            "id": "reel-9x16",
            "kind": "video",
            "container": "mp4",
            "resolution": "1080x1920",
            "fps": 30,
            "duration": 4.0,
            "loudness_lufs": -14.0,
        }
    )
    manifest_path.write_text(yaml.safe_dump(manifest_data), encoding="utf-8")
    project = load_project(root)

    beats = (
        PromoBeat(
            kind="hook",
            text="First Beat Hook",
            duration=2.0,
            template="saas-feature-card",
            svg_queries=("zap",),
            transition="whip_pan_left",
        ),
        PromoBeat(
            kind="cta",
            text="Second Beat CTA",
            duration=2.0,
            preset="promo-hook-slam",
            transition="cross_dissolve",
        ),
    )
    plan = PromoPlan(
        project_slug=project.slug,
        aspects=("16:9", "9:16"),
        script="First Beat Hook Second Beat CTA",
        beats=beats,
        estimated_gen_calls=0,
        references=(),
        total_duration=4.0,
        audio_mode="bgm-only",
        composer="v2",
    )

    captured_assemblies: dict[str, list] = {}

    import media_studio.promo_v2

    orig_build = media_studio.promo_v2.build_promo_v2_fcproj

    def _spy_build(project_slug, target_fcproj, beat_media, audio_path, **kw):
        deliv_id = target_fcproj.stem
        captured_assemblies[deliv_id] = list(beat_media)
        return orig_build(project_slug, target_fcproj, beat_media, audio_path, **kw)

    monkeypatch.setattr(media_studio.promo_v2, "build_promo_v2_fcproj", _spy_build)

    svg_dummy = tmp_path / "zap.svg"
    svg_dummy.write_text("<svg><path d='M0 0h10v10H0z'/></svg>", encoding="utf-8")

    from media_studio.svg_acquire import SvgAcquireResult

    monkeypatch.setattr(
        "media_studio.svg_acquire.acquire_svg_asset",
        lambda query, dest_dir, **_kw: SvgAcquireResult(
            path=svg_dummy, format="svg", source="mock", traced=False
        ),
    )

    def _mock_video(output: Path, color: str = "red") -> Path:
        output.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c={color}:s=320x240:d=1.0", str(output)],
            check=True,
            capture_output=True,
        )
        return output

    monkeypatch.setattr(
        "media_studio.effectcraft_svg.render_svg_assembly_comp",
        lambda svg_markup, output, **_kw: _mock_video(output, "green"),
    )
    monkeypatch.setattr(
        "media_studio.html_motion.render_html_motion",
        lambda template, output, **_kw: _mock_video(output, "blue"),
    )
    monkeypatch.setattr(
        "media_studio.effectcraft_3d.render_3d_card_scene",
        lambda card_paths, output, **_kw: _mock_video(output, "purple"),
    )
    from media_studio.effectcraft import MotionResult

    monkeypatch.setattr(
        "media_studio.effectcraft.render_promo_preset",
        lambda preset_name, output, **_kw: MotionResult(
            output=_mock_video(output, "orange"),
            ecp_path=output,
            report_path=output,
            report={},
        ),
    )

    result = render_promo_v2(
        project,
        plan,
        auto=True,
        force=True,
        deliverables=("master-16x9", "reel-9x16"),
        fps=30,
    )
    assert result.gated is False
    assert "master-16x9" in captured_assemblies
    assert "reel-9x16" in captured_assemblies

    all_media_paths: set[Path] = set()

    for deliv_id in ("master-16x9", "reel-9x16"):
        media_list = captured_assemblies[deliv_id]
        assert len(media_list) == 2

        # Beat 0 has template (V2) + SVG (layered to V3)
        b0 = media_list[0]
        assert b0.index == 0
        assert f"{deliv_id}-b00-backdrop.mp4" in b0.backdrop_path.name
        assert b0.overlay_path is not None
        assert f"{deliv_id}-b00-v2_card3d.mov" in b0.overlay_path.name
        assert b0.title_path is not None
        assert f"{deliv_id}-b00-v3_svg.mov" in b0.title_path.name
        all_media_paths.add(b0.backdrop_path)
        all_media_paths.add(b0.overlay_path)
        all_media_paths.add(b0.title_path)

        # Beat 1 has preset (V3)
        b1 = media_list[1]
        assert b1.index == 1
        assert f"{deliv_id}-b01-backdrop.mp4" in b1.backdrop_path.name
        assert b1.title_path is not None
        assert f"{deliv_id}-b01-v3_preset.mov" in b1.title_path.name
        all_media_paths.add(b1.backdrop_path)
        all_media_paths.add(b1.title_path)

    # Prove every beat across both deliverables got distinct, un-clobbered paths
    assert len(all_media_paths) == 10  # 3 paths for b0 + 2 paths for b1 = 5 per deliv * 2 delivs


@NEEDS_RENDER_ENGINES
def test_promo_v2_stage_3d_blender_mesh_pass_routing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _make_v2_project(tmp_path)
    mesh_path = root / "assets" / "video" / "perfume.glb"
    mesh_path.write_bytes(b"glTF")

    manifest_path = root / "project.yaml"
    manifest_data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    manifest_data["assets"]["flacon-mesh"] = "assets/video/perfume.glb"
    manifest_path.write_text(yaml.safe_dump(manifest_data), encoding="utf-8")
    project = load_project(root)

    beats = (
        PromoBeat(
            kind="demo",
            text="Luxury Scent",
            duration=2.0,
            model_asset="flacon-mesh",
        ),
    )
    plan = PromoPlan(
        project_slug=project.slug,
        aspects=("16:9",),
        script="Luxury Scent",
        beats=beats,
        estimated_gen_calls=0,
        references=(),
        total_duration=2.0,
        audio_mode="bgm-only",
        composer="v2",
    )

    blender_calls = []
    card_calls = []

    def _mock_stage_still(spec, output_png, **kw):
        blender_calls.append(spec)
        output_png.parent.mkdir(parents=True, exist_ok=True)
        # Write valid png
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=c=gold:s=320x240:d=1.0",
                "-vframes",
                "1",
                str(output_png),
            ],
            check=True,
            capture_output=True,
        )
        return output_png

    monkeypatch.setattr("media_studio.stage_3d.render_3d_stage_still", _mock_stage_still)

    def _mock_render_3d_card(card_paths: list[Path], output: Path, **_kw: object) -> Path:
        card_calls.append(card_paths)
        output.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=purple:s=320x240:d=1.0", str(output)],
            check=True,
            capture_output=True,
        )
        return output

    monkeypatch.setattr(
        "media_studio.effectcraft_3d.render_3d_card_scene",
        _mock_render_3d_card,
    )

    result = render_promo_v2(
        project,
        plan,
        auto=True,
        force=True,
        deliverables=("master-16x9",),
        fps=30,
    )
    assert result.gated is False
    assert len(blender_calls) == 1
    assert blender_calls[0].model_path == mesh_path
    assert len(card_calls) == 1
    assert "blender.png" in card_calls[0][0].name


def test_transition_effect_map_coverage() -> None:
    from media_studio.promo_v2_filmcraft import TRANSITION_EFFECT_MAP

    assert TRANSITION_EFFECT_MAP["whip_pan_left"] == "whip"
    assert TRANSITION_EFFECT_MAP["whip_pan_right"] == "whip"
    assert TRANSITION_EFFECT_MAP["flip_motion"] == "flip_motion"
    assert TRANSITION_EFFECT_MAP["slide_up"] == "slide"
    assert TRANSITION_EFFECT_MAP["flash_white"] == "flash"
    assert TRANSITION_EFFECT_MAP["light_leak_warm"] == "light_leak"
    assert TRANSITION_EFFECT_MAP["cross_dissolve"] == "cross_dissolve"


def test_critique_checks_suppress_unsynced_when_inconclusive_or_saturated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dummy_mp4 = tmp_path / "out" / "video" / "master-16x9.mp4"
    dummy_mp4.parent.mkdir(parents=True)
    dummy_mp4.write_bytes(b"mp4")
    monkeypatch.setattr(promo_critique_checks, "measure_static_hold_ratio", lambda _p: (0.05, 0.10))

    # 1. Inconclusive verdict must not trigger blocking av-sync error.
    defects_inc = promo_critique_checks.run_strict_promo_checks(
        tmp_path,
        "master-16x9",
        dummy_mp4,
        mcp_result={"avsync": "Verdict: inconclusive"},
    )
    assert not any(d["category"] == "av-sync" and d["severity"] == "error" for d in defects_inc)

    # 2. Saturated chance baseline (>= 0.80) with tight median (<= 0.05s) must not block.
    saturated_txt = (
        "Distances: median 0.029s, p90 0.0627s\n"
        "Baseline median: 0.0364s (enrichment z=+0.65)\n"
        "Share of cuts on an onset: 0.875 (chance baseline 0.9469)\n"
        "Verdict: unsynced"
    )
    defects_sat = promo_critique_checks.run_strict_promo_checks(
        tmp_path,
        "master-16x9",
        dummy_mp4,
        mcp_result={"avsync": saturated_txt},
    )
    assert not any(d["category"] == "av-sync" and d["severity"] == "error" for d in defects_sat)

    # 3. Genuine unsynced (sparse baseline) must still block.
    unsynced_txt = (
        "Distances: median 0.230s, p90 0.410s\n"
        "Baseline median: 0.180s (enrichment z=-0.50)\n"
        "Share of cuts on an onset: 0.0 (chance baseline 0.3333)\n"
        "Verdict: unsynced"
    )
    defects_bad = promo_critique_checks.run_strict_promo_checks(
        tmp_path,
        "master-16x9",
        dummy_mp4,
        mcp_result={"avsync": unsynced_txt},
    )
    assert any(d["category"] == "av-sync" and d["severity"] == "error" for d in defects_bad)


def test_critique_promo_forwards_beat_ranges_cuts_to_media_mcp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from media_studio.promo import critique_promo

    root = _make_v2_project(tmp_path)
    video_path = root / "out" / "video" / "master-16x9.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=1920x1080:rate=30:duration=3.0",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000:duration=3.0",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-color_range",
            "tv",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-c:a",
            "aac",
            "-shortest",
            str(video_path),
        ],
        check=True,
    )
    (root / "out" / "promo" / "promo-render-meta.json").write_text(
        json.dumps(
            {
                "audio_mode": "bgm-only",
                "beat_ranges": [
                    {"index": 0, "start": 0.0, "end": 1.0},
                    {"index": 1, "start": 1.0, "end": 2.0},
                    {"index": 2, "start": 2.0, "end": 3.0},
                ],
                "word_timings": [],
            }
        ),
        encoding="utf-8",
    )

    seen_calls: list[tuple[Path, list[float] | None]] = []

    def _fake_mcp(path: Path, *, cuts: list[float] | None = None) -> dict[str, object]:
        seen_calls.append((path, cuts))
        return {"available": True, "status": "ok", "avsync": "Verdict: synced"}

    monkeypatch.setattr("media_studio.promo._run_media_mcp_checks", _fake_mcp)
    monkeypatch.setattr(promo_critique_checks, "measure_static_hold_ratio", lambda _p: (0.05, 0.10))

    report = critique_promo(load_project(root), deliverables=("master-16x9",))
    assert report["ok"] is True
    assert seen_calls == [(video_path, [1.0, 2.0])]


def test_run_media_mcp_checks_forwards_cuts_only_when_provided(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys

    from media_studio.promo import _run_media_mcp_checks

    fake_mcp = tmp_path / "fake-mcp"
    py_dir = fake_mcp / "media" / ".venv" / "bin"
    py_dir.mkdir(parents=True)
    (py_dir / "python").symlink_to(sys.executable)
    (fake_mcp / "media" / "__init__.py").write_text("", encoding="utf-8")
    calls_log = tmp_path / "calls.jsonl"
    (fake_mcp / "media" / "server.py").write_text(
        "import json\n"
        "from pathlib import Path\n"
        f"LOG = Path({str(calls_log)!r})\n"
        "async def media_beats(source):\n"
        "    return 'ok'\n"
        "async def media_avsync(source, **kwargs):\n"
        "    with LOG.open('a', encoding='utf-8') as f:\n"
        "        f.write(json.dumps({'source': source, 'kwargs': kwargs}) + '\\n')\n"
        "    pad = 'Source: ' + ('x' * 500)\n"
        "    return ('# media_avsync\\n' + pad + '\\n'\n"
        "            'Distances: median 0.02s, p90 0.04s\\n'\n"
        "            'Baseline median: 0.03s (enrichment z=+1.20)\\n'\n"
        "            'Share of cuts on an onset: 1.0 (chance baseline 0.90)\\n'\n"
        "            'Verdict: synced')\n",
        encoding="utf-8",
    )

    monkeypatch.setenv("MEDIA_MCP_ROOT", str(fake_mcp))
    dummy = tmp_path / "demo.mp4"
    dummy.write_bytes(b"mp4")

    res_no_cuts = _run_media_mcp_checks(dummy)
    assert res_no_cuts["status"] == "ok"
    assert "Distances: median 0.02s" in res_no_cuts["avsync"]

    res_with_cuts = _run_media_mcp_checks(dummy, cuts=[1.0, 2.5])
    assert res_with_cuts["status"] == "ok"

    recorded = [json.loads(line) for line in calls_log.read_text(encoding="utf-8").splitlines()]
    assert recorded[0]["kwargs"] == {}
    assert recorded[1]["kwargs"] == {"cuts": [1.0, 2.5]}


def test_render_promo_v2_groups_continuous_world_beats(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _make_v2_project(tmp_path)
    project = load_project(root)
    plan = PromoPlan(
        project_slug=project.slug,
        aspects=("16:9",),
        script="Hook. Demo.",
        beats=(
            PromoBeat(
                kind="hook",
                text="Hook",
                duration=2.0,
                world_group="intro",
                scene={"stage": {"background": "#0B1020"}, "layers": []},
            ),
            PromoBeat(
                kind="demo",
                text="Demo",
                duration=2.5,
                world_group="intro",
                scene={"stage": {"background": "#F4F7FC"}, "layers": []},
            ),
        ),
        estimated_gen_calls=0,
        references=(),
        total_duration=4.5,
        audio_mode="bgm-only",
        promo_style="motion",
        composer="v2",
        continuous_world=True,
    )

    world_calls: list[int] = []
    captured_media: list[list[object]] = []

    def _fake_world(specs, output, **_kw):
        world_calls.append(len(specs))
        out = Path(output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"fake-world-mp4")
        return out

    def _fake_build_fcproj(_slug, out_fc, beat_media, _audio, **_kw):
        captured_media.append(list(beat_media))
        Path(out_fc).parent.mkdir(parents=True, exist_ok=True)
        Path(out_fc).write_text("{}", encoding="utf-8")
        return Path(out_fc)

    def _fake_export(_fc, out_mp4, **_kw):
        out = Path(out_mp4)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"fake-export-mp4")
        return out

    def _fake_encode(src, dst, **_kw):
        dst = Path(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(Path(src).read_bytes())
        return dst

    monkeypatch.setattr("media_studio.effectcraft_scene_world.render_continuous_world", _fake_world)
    monkeypatch.setattr("media_studio.promo_v2.build_promo_v2_fcproj", _fake_build_fcproj)
    monkeypatch.setattr("media_studio.promo_v2.export_promo_v2_fcproj", _fake_export)
    monkeypatch.setattr("media_studio.video.encode_with_loudness", _fake_encode)
    monkeypatch.setattr(
        "media_studio.video.qc_report",
        lambda *_a, **_k: {"ok": True, "checks": {}},
    )

    res = render_promo_v2(
        project, plan, auto=True, force=True, deliverables=("master-16x9",), fps=30
    )
    assert res.gated is False
    assert world_calls == [2]
    assert len(captured_media) == 1
    assert len(captured_media[0]) == 1
    assert "world-00-01.mp4" in captured_media[0][0].backdrop_path.name


def test_promo_plan_sfx_profile_and_snap_to_music_roundtrip_and_opt_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _make_v2_project(tmp_path)
    project = load_project(root)
    beats = (
        PromoBeat(kind="hook", text="Authored one", duration=1.73),
        PromoBeat(kind="cta", text="Authored two", duration=2.11),
    )
    plan = PromoPlan(
        project_slug=project.slug,
        aspects=("16:9",),
        script="Authored one. Authored two.",
        beats=beats,
        estimated_gen_calls=0,
        references=(),
        total_duration=3.84,
        audio_mode="bgm-only",
        composer="v2",
        sfx_profile="none",
        snap_to_music=False,
    )
    restored = PromoPlan.from_dict(plan.to_dict())
    assert restored.sfx_profile == "none"
    assert restored.snap_to_music is False

    def _fail_if_snapped(*_a, **_kw):
        raise AssertionError("snap_beats_to_music must not run when snap_to_music=False")

    monkeypatch.setattr("media_studio.promo_music_sfx.snap_beats_to_music", _fail_if_snapped)

    seen_profiles: list[str] = []
    orig_build_sfx = __import__(
        "media_studio.promo_music_sfx", fromlist=["build_sfx_cues"]
    ).build_sfx_cues

    def _spy_build_sfx(sync_plan, beat_seq, *, profile="minimal-saas", **kw):
        seen_profiles.append(profile)
        return orig_build_sfx(sync_plan, beat_seq, profile=profile, **kw)

    monkeypatch.setattr("media_studio.promo_music_sfx.build_sfx_cues", _spy_build_sfx)

    captured_durations: list[list[float]] = []

    def _fake_build_fcproj(_slug, out_fc, beat_media, _audio, **_kw):
        captured_durations.append([round(b.duration, 4) for b in beat_media])
        Path(out_fc).parent.mkdir(parents=True, exist_ok=True)
        Path(out_fc).write_text("{}", encoding="utf-8")
        return Path(out_fc)

    monkeypatch.setattr("media_studio.promo_v2.build_promo_v2_fcproj", _fake_build_fcproj)
    monkeypatch.setattr(
        "media_studio.promo_v2.export_promo_v2_fcproj",
        lambda _fc, out_mp4, **_kw: Path(out_mp4).write_bytes(b"mp4") or Path(out_mp4),
    )
    monkeypatch.setattr(
        "media_studio.video.encode_with_loudness",
        lambda src, dst, **_kw: Path(dst).write_bytes(Path(src).read_bytes()) or None,
    )
    monkeypatch.setattr(
        "media_studio.video.qc_report",
        lambda *_a, **_k: {"ok": True, "checks": {}},
    )

    res = render_promo_v2(
        project, restored, auto=True, force=True, deliverables=("master-16x9",), fps=30
    )
    assert res.gated is False
    assert seen_profiles == ["none"]
    assert captured_durations == [[1.73, 2.11]]
    meta = json.loads((root / "out" / "promo" / "promo-render-meta.json").read_text())
    assert meta["total_duration"] == pytest.approx(3.84, abs=1e-3)
    assert meta["sfx_count"] == 0


def test_render_promo_v2_dispatches_figcraft_vectorcraft_and_device_rig_beats(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from PIL import Image

    root = _make_v2_project(tmp_path)
    project = load_project(root)
    screen_png = root / "assets" / "ui_screen.png"
    screen_png.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", (320, 480), (15, 23, 42, 255)).save(screen_png)

    beat0 = PromoBeat(
        kind="feature",
        text="UI & Vector",
        duration=2.0,
        scene={
            "stage": {"background": "#0B1020"},
            "layers": [
                {"type": "figcraft", "title": "Sync Engine", "theme": "dark"},
                {"type": "vectorcraft", "portal_preset": "sparkle", "preserve_shape_colors": True},
            ],
        },
    )
    beat1 = PromoBeat(
        kind="hero",
        text="Phone Device",
        duration=2.0,
        blender_preset="curved-phone-ui",
        screen_texture_path="assets/ui_screen.png",
    )

    plan = PromoPlan(
        project_slug=project.slug,
        aspects=("16:9",),
        script="UI & Vector. Phone Device.",
        beats=(beat0, beat1),
        estimated_gen_calls=0,
        references=(),
        total_duration=4.0,
        audio_mode="bgm-only",
        composer="v2",
        snap_to_music=False,
    )

    seen_cmds: list[list[dict[str, object]]] = []
    seen_stage_specs: list[object] = []

    def _fake_scene_render(
        scene_spec, output, *, width=1920, height=1080, fps=60.0, duration=3.0, base_dir=None, **_kw
    ):
        from media_studio import effectcraft_scene

        seen_cmds.append(
            effectcraft_scene.build_custom_scene_commands(
                scene_spec,
                width=width,
                height=height,
                duration=duration,
                fps=fps,
                base_dir=base_dir,
                scratch=Path(output).parent / "sc",
            )
        )
        Path(output).parent.mkdir(parents=True, exist_ok=True)
        Path(output).write_bytes(b"scene-mp4")
        return Path(output)

    def _fake_3d_still(spec, output_png, **_kw):
        seen_stage_specs.append(spec)
        Path(output_png).parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (320, 180), (12, 18, 32, 255)).save(output_png)
        return Path(output_png)

    monkeypatch.setattr(
        "media_studio.figcraft.materialize_scene_layer",
        lambda *_a, **_k: screen_png,
    )
    monkeypatch.setattr(
        "media_studio.vectorcraft.materialize_scene_svg",
        lambda *_a, **_k: (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
            '<circle cx="50" cy="50" r="40" fill="#6366F1"/></svg>'
        ),
    )
    monkeypatch.setattr("media_studio.effectcraft_scene.render_custom_scene", _fake_scene_render)
    monkeypatch.setattr("media_studio.stage_3d.render_3d_stage_still", _fake_3d_still)
    monkeypatch.setattr(
        "media_studio.promo_backdrop.render_motion_backdrop",
        lambda out, **_kw: Path(out).write_bytes(b"bg-mp4") or Path(out),
    )
    monkeypatch.setattr(
        "media_studio.effectcraft_3d.render_3d_card_scene",
        lambda _img, out, **_kw: Path(out).write_bytes(b"card-mov") or Path(out),
    )
    monkeypatch.setattr(
        "media_studio.promo_v2.build_promo_v2_fcproj",
        lambda _s, out_fc, _bm, _au, **_kw: Path(out_fc).write_text("{}") or Path(out_fc),
    )
    monkeypatch.setattr(
        "media_studio.promo_v2.export_promo_v2_fcproj",
        lambda _fc, out_mp4, **_kw: Path(out_mp4).write_bytes(b"mp4") or Path(out_mp4),
    )
    monkeypatch.setattr(
        "media_studio.video.encode_with_loudness",
        lambda src, dst, **_kw: Path(dst).write_bytes(Path(src).read_bytes()) or None,
    )
    monkeypatch.setattr(
        "media_studio.video.qc_report", lambda *_a, **_k: {"ok": True, "checks": {}}
    )

    res = render_promo_v2(
        project, plan, auto=True, force=True, deliverables=("master-16x9",), fps=30
    )
    assert res.gated is False
    assert len(seen_cmds) == 1
    assert any(c["id"] == "file.import" for c in seen_cmds[0])
    assert any(c["id"] == "edit.pasteSvg" for c in seen_cmds[0])
    assert len(seen_stage_specs) == 1
    assert seen_stage_specs[0].preset_geometry == "curved-phone-ui"
    assert seen_stage_specs[0].screen_texture_path == screen_png


def test_render_promo_v2_caches_custom_scene_and_persists_ecproj_and_qc_telemetry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _make_v2_project(tmp_path)
    project = load_project(root)
    plan = PromoPlan(
        project_slug=project.slug,
        aspects=("16:9",),
        script="Scene A. Scene B.",
        beats=(
            PromoBeat(
                kind="hook",
                text="Scene A",
                duration=2.0,
                scene={"stage": {"background": "#0B1020"}, "layers": []},
            ),
            PromoBeat(
                kind="cta",
                text="Scene B",
                duration=2.0,
                scene={"stage": {"background": "#1E293B"}, "layers": []},
            ),
        ),
        estimated_gen_calls=0,
        references=(),
        total_duration=4.0,
        audio_mode="bgm-only",
        composer="v2",
        snap_to_music=False,
    )

    render_calls: list[str] = []

    def _fake_scene_render(_scene, out, **_kw):
        out_p = Path(out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_bytes(b"scene-mp4-bytes")
        out_p.with_suffix(".ecproj").write_text('{"comp":"Main"}', encoding="utf-8")
        render_calls.append(out_p.name)
        return out_p

    monkeypatch.setattr("media_studio.effectcraft_scene.render_custom_scene", _fake_scene_render)
    monkeypatch.setattr(
        "media_studio.promo_v2.build_promo_v2_fcproj",
        lambda _s, out_fc, _bm, _au, **_kw: Path(out_fc).write_text("{}") or Path(out_fc),
    )
    monkeypatch.setattr(
        "media_studio.promo_v2.export_promo_v2_fcproj",
        lambda _fc, out_mp4, **_kw: (
            Path(out_mp4).write_bytes(b"h264-bt709-mp4") or Path(out_mp4),
            "gpu",
        ),
    )
    monkeypatch.setattr(
        "media_studio.promo_v2._needs_bt709_reencode",
        lambda _p: False,
    )
    monkeypatch.setattr(
        "media_studio.video.encode_with_loudness",
        lambda *_a, **_k: pytest.fail(
            "redundant encode_with_loudness must be skipped on single-pass export"
        ),
    )
    monkeypatch.setattr(
        "media_studio.video.qc_report",
        lambda *_a, **_k: {
            "ok": True,
            "checks": {},
            "engine_version": "0.21.0",
            "render_path": "gpu",
        },
    )

    res1 = render_promo_v2(
        project, plan, auto=True, force=True, deliverables=("master-16x9",), fps=60
    )
    assert res1.gated is False
    assert len(render_calls) == 2
    assert list((root / "out" / "promo" / "ecproj").glob("*.ecproj"))
    assert list((root / "out" / "promo" / "cache").glob("*.mp4"))

    # Second render with force=True (overwrite deliverable) hits beat cache (0 scene renders)
    render_calls.clear()
    res2 = render_promo_v2(
        project, plan, auto=True, force=True, deliverables=("master-16x9",), fps=60
    )
    assert res2.gated is False
    assert render_calls == []

    # Selective --beat 1 re-renders only beat 1 while hitting cache for beat 0
    res3 = render_promo_v2(
        project,
        plan,
        auto=True,
        force=True,
        beats=(1,),
        deliverables=("master-16x9",),
        fps=60,
    )
    assert res3.gated is False
    assert render_calls == ["master-16x9-b01-scene.mp4"]

    from media_studio.promo import qc_promo

    monkeypatch.setattr(
        "media_studio.promo.video.qc_report",
        lambda *_a, **_k: {
            "ok": True,
            "width": 1920,
            "height": 1080,
            "fps": 60.0,
            "checks": {"dimensions_match_aspect": True, "fps_at_least_30": True},
        },
    )
    monkeypatch.setattr(
        "media_studio.promo.peek",
        lambda *_a, **_k: type("R", (), {"sheet": root / "out" / "promo" / "s.png"})(),
    )
    qc = qc_promo(project, deliverables=("master-16x9",), use_media_mcp=False)
    deliv_qc = qc["deliverables"]["master-16x9"]
    assert deliv_qc["engine_version"]
    assert deliv_qc["render_path"] == "gpu"


def test_plan_promo_v2_assigns_choreography_camera_move(tmp_path: Path) -> None:
    """composer v2 assigns each beat's camera_move from BEAT_CAMERA_CHOREOGRAPHY."""
    from media_studio.manifest import Brand, Budget, Project
    from media_studio.promo_planner import BEAT_CAMERA_CHOREOGRAPHY, plan_promo

    project = Project(
        root=tmp_path / "proj",
        slug="proj",
        title="Proj",
        status="draft",
        deliverables=(),
        brand=Brand(),
        budget=Budget(),
        assets={},
        timeline=(),
        video=None,
        design=None,
        effects=(),
        raw={},
    )

    plan_v2 = plan_promo(
        project,
        script="Hook statement. Problem statement. Demo statement. Proof statement. CTA statement.",
        composer="v2",
    )
    assert [b.camera_move for b in plan_v2.beats] == [
        BEAT_CAMERA_CHOREOGRAPHY[b.kind] for b in plan_v2.beats
    ]
    assert plan_v2.beats[0].camera_move == "snap_zoom"
    assert plan_v2.beats[1].camera_move == "lateral_glide"
    assert plan_v2.beats[2].camera_move == "locked_drift"
    assert plan_v2.beats[3].camera_move == "crane_rise"
    assert plan_v2.beats[4].camera_move == "calm_settle"

    # composer v1 leaves camera_move unset
    plan_v1 = plan_promo(
        project,
        script="Hook statement. Problem statement. Demo statement. Proof statement. CTA statement.",
        composer="v1",
    )
    assert all(b.camera_move is None for b in plan_v1.beats)


def test_camera_move_target_returns_distinct_non_diagonal_vectors() -> None:
    """Each named choreography move yields a distinct, non-diagonal target vector."""
    from media_studio import effectcraft_3d

    moves = ("snap_zoom", "lateral_glide", "center_push", "calm_settle")
    results = [effectcraft_3d._camera_move_target(m, 960.0, 540.0) for m in moves]
    positions = [pos for pos, _ori in results]
    assert len({tuple(p) for p in positions}) == len(moves)
    # snap_zoom: strong Z push-in, no lateral drift (cx, cy preserved)
    assert effectcraft_3d._camera_move_target("snap_zoom", 960.0, 540.0)[0][:2] == [
        960.0,
        540.0,
    ]
    # lateral_glide: clean X slide with counter-tilt (orientation Y nonzero)
    _, ori = effectcraft_3d._camera_move_target("lateral_glide", 960.0, 540.0)
    assert ori[1] != 0.0


def test_render_promo_v2_dispatches_direct_figcraft_and_vectorcraft_beats(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Standard non-scene PromoBeat.figcraft and PromoBeat.vectorcraft wire through promo_v2."""
    from PIL import Image

    from media_studio.promo import compute_beat_cache_key

    root = _make_v2_project(tmp_path)
    project = load_project(root)
    fig_png = tmp_path / "figcraft_card.png"
    Image.new("RGBA", (640, 400), (15, 23, 42, 255)).save(fig_png)

    beat0 = PromoBeat(
        kind="feature",
        text="Branded FigCraft Card",
        duration=2.0,
        figcraft={"subtitle": "SaaS UI", "theme": "dark"},
        vectorcraft={"portal_preset": "sparkle", "extrusion": True},
    )
    beat1 = PromoBeat(
        kind="cta",
        text="Portal Vector Only",
        duration=2.0,
        vectorcraft="ring",
    )
    restored = PromoBeat.from_dict(beat0.to_dict())
    assert restored.figcraft == beat0.figcraft
    assert restored.vectorcraft == beat0.vectorcraft
    assert compute_beat_cache_key(
        project, beat0, 0, aspect="16:9", fps=30
    ) != compute_beat_cache_key(
        project,
        replace(beat0, figcraft={"subtitle": "Updated UI", "theme": "light"}),
        0,
        aspect="16:9",
        fps=30,
    )

    plan = PromoPlan(
        project_slug=project.slug,
        aspects=("16:9",),
        script="Branded FigCraft Card. Portal Vector Only.",
        beats=(beat0, beat1),
        estimated_gen_calls=0,
        references=(),
        total_duration=4.0,
        audio_mode="bgm-only",
        composer="v2",
        snap_to_music=False,
    )

    fig_layers: list[dict[str, object]] = []
    vec_layers: list[dict[str, object]] = []
    captured_media: list[list[object]] = []

    def _fake_fig(layer, _scratch, **_kw):
        fig_layers.append(dict(layer))
        return fig_png

    def _fake_vec(layer, vec_scratch, **_kw):
        beat_no = int(re.search(r"-b(\d{2})-", Path(vec_scratch).name).group(1))
        vec_layers.append((beat_no, dict(layer)))
        return (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
            '<circle cx="50" cy="50" r="40" fill="#38BDF8"/></svg>'
        )

    def _mock_video(output: Path, color: str = "purple") -> Path:
        output.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c={color}:s=320x240:d=1.0", str(output)],
            check=True,
            capture_output=True,
        )
        return output

    fig_scenes: list[tuple[dict[str, object], bool]] = []

    def _fake_custom_scene(scene_spec, output, *, transparent=False, **_kw):
        fig_scenes.append((dict(scene_spec), bool(transparent)))
        return _mock_video(Path(output), "navy")

    monkeypatch.setattr("media_studio.figcraft.materialize_scene_layer", _fake_fig)
    monkeypatch.setattr("media_studio.vectorcraft.materialize_scene_svg", _fake_vec)
    monkeypatch.setattr(
        "media_studio.promo_backdrop.render_motion_backdrop",
        lambda out, **_kw: Path(out).write_bytes(b"bg-mp4") or Path(out),
    )
    monkeypatch.setattr(
        "media_studio.effectcraft_scene.render_custom_scene",
        _fake_custom_scene,
    )
    monkeypatch.setattr(
        "media_studio.effectcraft_svg.render_svg_assembly_comp",
        lambda _svg, output, **_kw: _mock_video(Path(output), "cyan"),
    )
    monkeypatch.setattr(
        "media_studio.promo_v2.build_promo_v2_fcproj",
        lambda _s, out_fc, bm, _au, **_kw: (
            captured_media.append(list(bm)) or Path(out_fc).write_text("{}") or Path(out_fc)
        ),
    )
    monkeypatch.setattr(
        "media_studio.promo_v2.export_promo_v2_fcproj",
        lambda _fc, out_mp4, **_kw: Path(out_mp4).write_bytes(b"mp4") or Path(out_mp4),
    )
    monkeypatch.setattr(
        "media_studio.video.encode_with_loudness",
        lambda src, dst, **_kw: Path(dst).write_bytes(Path(src).read_bytes()) or None,
    )
    monkeypatch.setattr(
        "media_studio.video.qc_report", lambda *_a, **_k: {"ok": True, "checks": {}}
    )

    res = render_promo_v2(
        project, plan, auto=True, force=True, deliverables=("master-16x9",), fps=30
    )
    assert res.gated is False
    assert len(fig_layers) == 1
    assert fig_layers[0]["palette"]["accent"] == "#38BDF8"
    assert fig_layers[0]["font_family"] == "Noto Sans"
    assert len(fig_scenes) == 1
    f_scene, f_transp = fig_scenes[0]
    assert f_transp is True
    assert f_scene["stage"] == {"transparent": True}
    assert f_scene["layers"][0]["self_lit"] is True
    assert f_scene["layers"][0]["scale"] == [50.0, 50.0, 100.0]
    # Beat groups render concurrently (ThreadPoolExecutor), so the cross-beat
    # materialize_scene_svg call order is not a contract; the final assembly
    # order is preserved by pool.map. Assert the per-beat dispatch mapping.
    assert len(vec_layers) == 2
    vec_by_beat = dict(vec_layers)
    assert sorted(vec_by_beat) == [0, 1]
    assert vec_by_beat[0]["portal_preset"] == "sparkle"
    assert vec_by_beat[1]["portal_preset"] == "ring"
    assert all(v["fill"] == "#38BDF8" for v in vec_by_beat.values())
    assert len(captured_media) == 1
    b0, b1 = captured_media[0]
    assert b0.overlay_path is not None and "v2_figcraft" in b0.overlay_path.name
    assert b0.title_path is not None and "v3_vectorcraft" in b0.title_path.name
    assert b1.overlay_path is not None and "v2_vectorcraft" in b1.overlay_path.name
    assert b1.title_path is None

    from media_studio.effectcraft_scene_helpers import normalize_figcraft_layer

    empty_norm = normalize_figcraft_layer(
        PromoBeat(kind="hook", text="Hi", duration=1.5, figcraft={}), project
    )
    assert empty_norm is not None and empty_norm["type"] == "figcraft"


def test_storyboard_and_scene_enrichment_for_figcraft_and_vectorcraft(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Brand defaults flow into beat.scene craft layers and storyboard previews figcraft."""
    from PIL import Image

    from media_studio.effectcraft_scene_helpers import enrich_scene_craft_layers
    from media_studio.promo_storyboard import render_real_storyboard

    root = _make_v2_project(tmp_path)
    project = load_project(root)
    enriched = enrich_scene_craft_layers(
        {
            "stage": {"background": "#0B1020"},
            "layers": [
                {"type": "figcraft", "title": "Card"},
                {"type": "vectorcraft", "portal_preset": "sparkle"},
            ],
        },
        project,
    )
    assert enriched["layers"][0]["palette"]["accent"] == "#38BDF8"
    assert enriched["layers"][0]["font_family"] == "Noto Sans"
    assert enriched["layers"][1]["fill"] == "#38BDF8"

    fig_png = tmp_path / "sb_fig.png"
    Image.new("RGBA", (400, 260), (56, 189, 248, 255)).save(fig_png)
    monkeypatch.setattr("media_studio.figcraft.materialize_scene_layer", lambda *_a, **_k: fig_png)
    monkeypatch.setattr(
        "media_studio.promo_storyboard.render_motion_backdrop",
        lambda out, **_kw: (
            subprocess.run(
                ["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=#0F172A:s=320x180:d=0.6", str(out)],
                check=True,
                capture_output=True,
            )
            or Path(out)
        ),
    )
    sb_out = tmp_path / "storyboard.png"
    plan = PromoPlan(
        project_slug=project.slug,
        aspects=("16:9",),
        script="Card.",
        beats=(PromoBeat(kind="demo", text="Card", duration=2.0, figcraft=True),),
        estimated_gen_calls=0,
        references=(),
        total_duration=2.0,
        composer="v2",
    )
    rendered = render_real_storyboard(project, plan, sb_out)
    assert rendered.is_file() and rendered.stat().st_size > 1000


def _write_fake_mp4(output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=320x240:d=1.0",
            str(output),
        ],
        check=True,
        capture_output=True,
    )


def test_soundcraft_master_mounts_on_a2_with_audio_engine_soundcraft(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A valid non-silent SoundCraft master rides on A2 and audio_engine="soundcraft"."""

    root = _make_v2_project(tmp_path)
    project = load_project(root)
    plan = PromoPlan(
        project_slug=project.slug,
        aspects=("16:9",),
        script="Hook. CTA.",
        beats=(
            PromoBeat(
                kind="hook",
                text="Hook",
                duration=2.0,
                scene={"stage": {"background": "#0B1020"}, "layers": []},
            ),
            PromoBeat(
                kind="cta",
                text="CTA",
                duration=2.0,
                scene={"stage": {"background": "#1E293B"}, "layers": []},
            ),
        ),
        estimated_gen_calls=0,
        references=(),
        total_duration=4.0,
        audio_mode="bgm-only",
        composer="v2",
        continuous_world=True,
        snap_to_music=False,
    )

    master_wav = root / "out" / "promo" / "media" / "audio-soundcraft-master.wav"
    master_wav.parent.mkdir(parents=True, exist_ok=True)
    master_wav.write_bytes(b"RIFF....soundcraft-master")

    seen: dict[str, object] = {}

    def _fake_bounce(
        spec,
        *,
        session_path=None,
        master_wav_path=None,
        stems_dir=None,
        adapter=None,
        fallback_master=None,
    ):
        seen["session_path"] = session_path
        seen["stems_dir"] = stems_dir
        seen["fallback_master"] = fallback_master
        return master_wav_path, "soundcraft"

    def _fake_world(specs, output, **_kw):
        Path(output).parent.mkdir(parents=True, exist_ok=True)
        Path(output).write_bytes(b"fake-world-mp4")
        return Path(output)

    def _fake_build_fcproj(_slug, out_fc, beat_media, audio_path, **_kw):
        Path(out_fc).parent.mkdir(parents=True, exist_ok=True)
        Path(out_fc).write_text("{}", encoding="utf-8")
        seen["audio_path"] = audio_path
        seen["vo_path"] = _kw.get("vo_path")
        seen["sfx_path"] = _kw.get("sfx_path")
        return Path(out_fc)

    def _fake_export(_fc, out_mp4, **_kw):
        _write_fake_mp4(Path(out_mp4))
        return Path(out_mp4), "gpu"

    monkeypatch.setattr("media_studio.promo_audio_stems.bounce_soundcraft_master", _fake_bounce)
    monkeypatch.setattr("media_studio.effectcraft_scene_world.render_continuous_world", _fake_world)
    monkeypatch.setattr("media_studio.promo_v2.build_promo_v2_fcproj", _fake_build_fcproj)
    monkeypatch.setattr("media_studio.promo_v2.export_promo_v2_fcproj", _fake_export)
    monkeypatch.setattr("media_studio.promo_v2._needs_bt709_reencode", lambda _p: False)
    monkeypatch.setattr(
        "media_studio.video.qc_report", lambda *_a, **_k: {"ok": True, "checks": {}}
    )

    res = render_promo_v2(
        project, plan, auto=True, force=True, deliverables=("master-16x9",), fps=30
    )
    assert res.gated is False
    assert seen["audio_path"] == master_wav
    assert seen["vo_path"] is None
    assert seen["sfx_path"] is None
    meta = json.loads((root / "out" / "promo" / "promo-render-meta.json").read_text())
    assert meta["audio_engine"] == "soundcraft"
    assert meta["render_path"] == "gpu"


def test_soundcraft_failure_falls_back_to_ffmpeg_with_audio_engine_ffmpeg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A SoundCraft failure falls back to ffmpeg stems with audio_engine="ffmpeg"."""

    root = _make_v2_project(tmp_path)
    project = load_project(root)
    plan = PromoPlan(
        project_slug=project.slug,
        aspects=("16:9",),
        script="Hook. CTA.",
        beats=(
            PromoBeat(
                kind="hook",
                text="Hook",
                duration=2.0,
                scene={"stage": {"background": "#0B1020"}, "layers": []},
            ),
            PromoBeat(
                kind="cta",
                text="CTA",
                duration=2.0,
                scene={"stage": {"background": "#1E293B"}, "layers": []},
            ),
        ),
        estimated_gen_calls=0,
        references=(),
        total_duration=4.0,
        audio_mode="bgm-only",
        composer="v2",
        continuous_world=True,
        snap_to_music=False,
    )

    import media_studio.soundcraft as soundcraft_mod

    def _raise_bounce(*_a, **_k):
        raise soundcraft_mod.SoundCraftError("bounce failed")

    seen: dict[str, object] = {}

    def _fake_world(specs, output, **_kw):
        Path(output).parent.mkdir(parents=True, exist_ok=True)
        Path(output).write_bytes(b"fake-world-mp4")
        return Path(output)

    def _fake_build_fcproj(_slug, out_fc, beat_media, audio_path, **_kw):
        Path(out_fc).parent.mkdir(parents=True, exist_ok=True)
        Path(out_fc).write_text("{}", encoding="utf-8")
        seen["audio_path"] = audio_path
        seen["vo_path"] = _kw.get("vo_path")
        seen["sfx_path"] = _kw.get("sfx_path")
        return Path(out_fc)

    def _fake_export(_fc, out_mp4, **_kw):
        _write_fake_mp4(Path(out_mp4))
        return Path(out_mp4), "cpu"

    monkeypatch.setattr("media_studio.promo_audio_stems.bounce_soundcraft_master", _raise_bounce)
    monkeypatch.setattr("media_studio.effectcraft_scene_world.render_continuous_world", _fake_world)
    monkeypatch.setattr("media_studio.promo_v2.build_promo_v2_fcproj", _fake_build_fcproj)
    monkeypatch.setattr("media_studio.promo_v2.export_promo_v2_fcproj", _fake_export)
    monkeypatch.setattr("media_studio.promo_v2._needs_bt709_reencode", lambda _p: False)
    monkeypatch.setattr(
        "media_studio.video.qc_report", lambda *_a, **_k: {"ok": True, "checks": {}}
    )

    res = render_promo_v2(
        project, plan, auto=True, force=True, deliverables=("master-16x9",), fps=30
    )
    assert res.gated is False
    assert seen["vo_path"] is None
    assert seen["sfx_path"] is not None
    assert seen["audio_path"] is not None and seen["audio_path"].name == "audio-bgm.wav"
    meta = json.loads((root / "out" / "promo" / "promo-render-meta.json").read_text())
    assert meta["audio_engine"] == "ffmpeg"
    assert meta["render_path"] == "cpu"


def test_render_path_propagates_into_qc_report_and_meta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The render_path from export_promo_v2_fcproj reaches qc_report and promo-render-meta.json."""

    root = _make_v2_project(tmp_path)
    project = load_project(root)
    plan = PromoPlan(
        project_slug=project.slug,
        aspects=("16:9",),
        script="Hook. CTA.",
        beats=(
            PromoBeat(
                kind="hook",
                text="Hook",
                duration=2.0,
                scene={"stage": {"background": "#0B1020"}, "layers": []},
            ),
            PromoBeat(
                kind="cta",
                text="CTA",
                duration=2.0,
                scene={"stage": {"background": "#1E293B"}, "layers": []},
            ),
        ),
        estimated_gen_calls=0,
        references=(),
        total_duration=4.0,
        audio_mode="bgm-only",
        composer="v2",
        continuous_world=True,
        snap_to_music=False,
    )

    seen_qc: dict[str, object] = {}

    def _fake_world(specs, output, **_kw):
        Path(output).parent.mkdir(parents=True, exist_ok=True)
        Path(output).write_bytes(b"fake-world-mp4")
        return Path(output)

    def _fake_build_fcproj(_slug, out_fc, beat_media, audio_path, **_kw):
        Path(out_fc).parent.mkdir(parents=True, exist_ok=True)
        Path(out_fc).write_text("{}", encoding="utf-8")
        return Path(out_fc)

    def _fake_export(_fc, out_mp4, **_kw):
        _write_fake_mp4(Path(out_mp4))
        return Path(out_mp4), "cpu"

    def _fake_qc(
        _deliv,
        *,
        expected_duration=None,
        target_lufs=None,
        engine=None,
        render_path=None,
        **_k,
    ):
        seen_qc["render_path"] = render_path
        return {"ok": True, "checks": {}, "render_path": render_path}

    monkeypatch.setattr(
        "media_studio.promo_audio_stems.bounce_soundcraft_master",
        lambda *a, **k: (None, "ffmpeg"),
    )
    monkeypatch.setattr("media_studio.effectcraft_scene_world.render_continuous_world", _fake_world)
    monkeypatch.setattr("media_studio.promo_v2.build_promo_v2_fcproj", _fake_build_fcproj)
    monkeypatch.setattr("media_studio.promo_v2.export_promo_v2_fcproj", _fake_export)
    monkeypatch.setattr("media_studio.promo_v2._needs_bt709_reencode", lambda _p: False)
    monkeypatch.setattr("media_studio.video.qc_report", _fake_qc)

    res = render_promo_v2(
        project, plan, auto=True, force=True, deliverables=("master-16x9",), fps=30
    )
    assert res.gated is False
    assert seen_qc["render_path"] == "cpu"
    meta = json.loads((root / "out" / "promo" / "promo-render-meta.json").read_text())
    assert meta["render_path"] == "cpu"
