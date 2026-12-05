"""Tests for Promo v2 master composer, FilmCraft assembly, and critique checks."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from media_studio import promo_critique_checks
from media_studio.cli import main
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
