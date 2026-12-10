"""TDD tests for Promotional / Ad visual, audio, sync, and critique upgrades.

All tests run 100% offline using local FFmpeg fixtures and monkeypatched
external engines where appropriate.
"""

from __future__ import annotations

import json
import logging
import subprocess
from pathlib import Path

import pytest
import yaml

from media_studio.effectcraft import PROMO_MOTION_PRESETS, _compile_spec_to_ecproj
from media_studio.html_motion import HtmlMotionError, HtmlMotionResult
from media_studio.manifest import load_project
from media_studio.promo import PromoBeat, PromoPlan, critique_promo, plan_promo
from media_studio.tts import TtsResult, WordTiming


def _ffmpeg_wav(path: Path, duration: float, freq: int = 330) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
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
            f"sine=frequency={freq}:sample_rate=48000:duration={duration}",
            "-af",
            "volume=-16dB",
            "-c:a",
            "pcm_s16le",
            str(path),
        ],
        check=True,
    )


def _ffmpeg_solid_mp4(path: Path, width: int, height: int, duration: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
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
            f"color=c=0x1e293b:s={width}x{height}:r=30:duration={duration}",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:sample_rate=48000:duration={duration}",
            "-af",
            "volume=-14dB",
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
            "-b:a",
            "128k",
            "-shortest",
            str(path),
        ],
        check=True,
    )


def _make_project(tmp_path: Path, *, with_svg_logo: bool = True) -> Path:
    root = tmp_path / "supapulse"
    for rel in ("assets/design", "assets/video", "assets/audio", "out/video", "out/promo"):
        (root / rel).mkdir(parents=True, exist_ok=True)

    assets_map: dict[str, str] = {}
    if with_svg_logo:
        logo_svg = root / "assets" / "design" / "supapulse-logo.svg"
        logo_svg.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
            '<rect width="64" height="64" rx="12" fill="#8B5CF6"/></svg>\n',
            encoding="utf-8",
        )
        assets_map["logo"] = "assets/design/supapulse-logo.svg"

    manifest = {
        "slug": "supapulse",
        "title": "SupaPulse",
        "status": "draft",
        "deliverables": [
            {
                "id": "reel-9x16",
                "kind": "video",
                "container": "mp4",
                "resolution": "1080x1920",
                "fps": 30,
                "duration": 20.0,
                "loudness_lufs": -14.0,
            },
            {
                "id": "master-16x9",
                "kind": "video",
                "container": "mp4",
                "resolution": "1920x1080",
                "fps": 30,
                "duration": 20.0,
                "loudness_lufs": -14.0,
            },
        ],
        "brand": {
            "palette": {
                "primary": "#080B11",
                "secondary": "#1E293B",
                "accent": "#8B5CF6",
                "ink": "#F8FAFC",
            },
            "fonts": {"heading": "Inter", "body": "Inter"},
            "voice": {"engine": "edge", "voice_id": "en-US-AndrewNeural", "rate": "+0%"},
        },
        "assets": assets_map,
    }
    (root / "project.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
    return root


# ---------------------------------------------------------------------------
# 1. Backdrop, Logo Resolution & Adaptive Theme
# ---------------------------------------------------------------------------


def test_backdrop_luminance_and_logo_resolution(tmp_path: Path) -> None:
    from media_studio.promo_backdrop import (
        adaptive_theme_for,
        hex_luminance,
        logo_to_data_uri,
        resolve_brand_logo,
    )

    assert hex_luminance("#080B11") < 0.1
    assert hex_luminance("#F8FAFC") > 0.85
    assert adaptive_theme_for("#080B11") == "dark"
    assert adaptive_theme_for("#F8FAFC") == "light"

    root = _make_project(tmp_path, with_svg_logo=True)
    project = load_project(root)
    logo_path = resolve_brand_logo(project)
    assert logo_path is not None
    assert logo_path.name == "supapulse-logo.svg"
    uri = logo_to_data_uri(logo_path)
    assert uri is not None and uri.startswith("data:image/svg+xml;base64,")


def test_render_motion_backdrop_uses_html_and_falls_back_cleanly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from media_studio.promo_backdrop import render_motion_backdrop

    calls: list[dict[str, object]] = []

    def _fake_html(
        template: str,
        *,
        output: Path,
        params: dict,
        width: int,
        height: int,
        fps: int,
        duration: float,
        transparent: bool,
        **_kw,
    ):
        calls.append({"template": template, "params": params, "transparent": transparent})
        _ffmpeg_solid_mp4(output, width, height, duration)
        return HtmlMotionResult(
            output=output,
            template=template,
            frames=round(duration * fps),
            fps=fps,
            width=width,
            height=height,
            transparent=transparent,
            duration=duration,
        )

    monkeypatch.setattr("media_studio.promo_backdrop.render_html_motion", _fake_html)
    out = tmp_path / "bg.mp4"
    render_motion_backdrop(
        out,
        primary="#080B11",
        secondary="#1E293B",
        accent="#8B5CF6",
        ink="#F8FAFC",
        width=640,
        height=360,
        duration=1.0,
        fps=30,
        beat_kind="hook",
        logo_data_uri="data:image/svg+xml;base64,PHN2Zz4=",
        brand_title="SupaPulse",
    )
    assert out.is_file() and out.stat().st_size > 1000
    assert len(calls) == 0

    out_html = tmp_path / "bg_html.mp4"
    render_motion_backdrop(
        out_html,
        primary="#080B11",
        secondary="#1E293B",
        accent="#8B5CF6",
        ink="#F8FAFC",
        width=1080,
        height=1920,
        duration=2.0,
        fps=30,
        beat_kind="hook",
        logo_data_uri="data:image/svg+xml;base64,PHN2Zz4=",
        brand_title="SupaPulse",
        use_html=True,
    )
    assert out_html.is_file()
    assert calls[0]["template"] == "promo-backdrop"
    assert calls[0]["transparent"] is False
    assert calls[0]["params"]["theme"] == "dark"
    assert calls[0]["params"]["lockup_mode"] == "hook"

    def _fail_html(*_a, **_kw):
        raise HtmlMotionError("playwright absent")

    monkeypatch.setattr("media_studio.promo_backdrop.render_html_motion", _fail_html)
    out_fb = tmp_path / "bg_fb.mp4"
    render_motion_backdrop(
        out_fb,
        primary="#080B11",
        secondary="#1E293B",
        accent="#8B5CF6",
        ink="#F8FAFC",
        width=640,
        height=360,
        duration=1.0,
        fps=30,
        use_html=True,
    )
    assert out_fb.is_file()


def test_captions_group_words_breaks_on_pause_gap_without_punctuation() -> None:
    from media_studio.captions import group_words

    words = [
        WordTiming("one", 6.2, 6.4),
        WordTiming("hub", 6.5, 6.8),
        WordTiming("Prioritize", 7.7, 8.2),
        WordTiming("what", 8.3, 8.6),
    ]
    chunks = group_words(words, max_words=3, max_chars=24)
    texts = [c.text for c in chunks]
    assert texts == ["one hub", "Prioritize what"]


# ---------------------------------------------------------------------------
# 2. VO-Driven Per-Beat Audio Sync & Auto-Bed
# ---------------------------------------------------------------------------


def test_synthesize_per_beat_vo_drives_durations_and_locks_captions(tmp_path: Path) -> None:
    from media_studio.promo_audio import synthesize_per_beat_vo

    root = _make_project(tmp_path)
    project = load_project(root)
    plan = plan_promo(
        project,
        script="Hook one. Problem two. Demo three. Proof four. CTA five.",
        target_duration=20.0,
    )

    durations_by_call = [1.5, 2.2, 3.0, 2.0, 1.8]
    call_idx = 0

    def _fake_tts(text: str, *, output: Path, words_out: Path | None = None, **_kw) -> TtsResult:
        nonlocal call_idx
        dur = durations_by_call[call_idx]
        call_idx += 1
        _ffmpeg_wav(output, dur)
        first_word = text.split()[0]
        timings = [WordTiming(first_word, 0.1, dur - 0.1)]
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
            engine="mock",
            voice="mock",
            duration=dur,
            words=tuple(timings),
        )

    result = synthesize_per_beat_vo(
        plan,
        synthesize_fn=_fake_tts,
        scratch=tmp_path / "scratch",
        voice="en-US-AndrewNeural",
        engine="edge",
        rate="+0%",
        breathing_tail=0.45,
    )
    assert call_idx == 5
    assert result.vo_wav.is_file()
    assert len(result.effective_beats) == 5
    # Beat 0 starts at 0.0 and lasts 1.5 + 0.45 = 1.95s; Beat 1 word must start >= 1.95s.
    assert result.effective_beats[0].duration == pytest.approx(1.95, abs=0.05)
    assert result.beat_starts[1] == pytest.approx(1.95, abs=0.05)
    beat_1_word = next(w for w in result.words if w.word == "Problem")
    assert beat_1_word.start >= result.beat_starts[1]
    assert beat_1_word.end <= result.beat_starts[1] + result.effective_beats[1].duration


def test_build_auto_music_bed_creates_looped_ambient_wav(tmp_path: Path) -> None:
    from media_studio.promo_audio import build_auto_music_bed

    bed = build_auto_music_bed(tmp_path / "scratch", total_duration=7.5)
    assert bed is not None
    assert bed.is_file() and bed.stat().st_size > 1000


# ---------------------------------------------------------------------------
# 3. EffectCraft Presets & Copy Extraction
# ---------------------------------------------------------------------------


def test_effectcraft_presets_fixed_contrast_drift_and_fill_forwarding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # hook-pill must sit cleanly below wrapped 3-line title at y=0.42.
    hook_layers = PROMO_MOTION_PRESETS["promo-hook-slam"]["layers"]
    hook_pill = next(layer for layer in hook_layers if layer.get("name") == "hook-pill")
    assert hook_pill["params"]["position"][1] >= 0.62

    # cta-endcard pill must use {accent} (high contrast), not {primary} on {primary}.
    cta_layers = PROMO_MOTION_PRESETS["promo-cta-endcard"]["layers"]
    pill = next(layer for layer in cta_layers if layer.get("name") == "cta-pill")
    assert pill["params"]["color"] == "{accent}"

    # Verify _compile_spec_to_ecproj forwards text color as fill when fill is omitted.
    captured_cmds: list[dict] = []

    class _FakeRunner:
        def run_commands(self, cmds, **_kw):
            captured_cmds.extend(cmds)
            return []

    monkeypatch.setattr("media_studio.effectcraft.EffectCraftRunner", lambda: _FakeRunner())
    spec = {
        "composition": {"width": 1080, "height": 1920, "fps": 30.0, "duration": 3.0},
        "layers": [
            {
                "type": "text",
                "name": "cta",
                "params": {"text": "Start now", "font_size": 60, "color": "#8B5CF6"},
            }
        ],
    }
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    _compile_spec_to_ecproj(spec_path, tmp_path / "out.ecproj")
    text_cmds = [c for c in captured_cmds if c["id"] == "layer.newText"]
    assert text_cmds and text_cmds[0]["params"].get("fill") == "#8B5CF6"


def test_promo_html_copy_has_no_hardcoded_generic_placeholders(tmp_path: Path) -> None:
    from media_studio.promo import _beat_html_params

    root = _make_project(tmp_path)
    project = load_project(root)

    demo_beat = PromoBeat(
        kind="demo",
        text="Prioritize what users actually want with live voting boards.",
        duration=4.0,
        template="saas-feature-card",
    )
    demo_params = _beat_html_params(
        project,
        demo_beat,
        placement={"anchor_y": 0.45, "scale": 1.0, "zone": "hero-center"},
        logo_data_uri="data:image/svg+xml;base64,PHN2Zz4=",
    )
    assert "Standard" not in str(demo_params["feature"])
    assert "Learn more" not in str(demo_params["target"])
    assert demo_params["theme"] == "dark"
    assert demo_params["logo_uri"] == "data:image/svg+xml;base64,PHN2Zz4="

    proof_beat = PromoBeat(
        kind="proof",
        text="Ship 94% faster with automated changelog updates.",
        duration=3.5,
        template="metric-counter",
    )
    proof_params = _beat_html_params(
        project,
        proof_beat,
        placement={"anchor_y": 0.45, "scale": 1.0, "zone": "hero-center"},
        logo_data_uri=None,
    )
    assert proof_params["value"] == 94
    assert proof_params["sub"] != "Key Metric"


# ---------------------------------------------------------------------------
# 4. Strict Blocking `critique_promo` Checks
# ---------------------------------------------------------------------------


def test_critique_promo_blocks_static_hold_and_caption_bleed_and_unsynced_av(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _make_project(tmp_path)
    _ffmpeg_solid_mp4(root / "out" / "video" / "reel-9x16.mp4", 1080, 1920, 3.0)
    _ffmpeg_solid_mp4(root / "out" / "video" / "master-16x9.mp4", 1920, 1080, 3.0)

    plan = PromoPlan(
        project_slug="supapulse",
        aspects=("9:16", "16:9"),
        script="Hook one. CTA two.",
        beats=(
            PromoBeat(kind="hook", text="Hook one.", duration=1.5),
            PromoBeat(kind="cta", text="CTA two.", duration=1.5),
        ),
        estimated_gen_calls=0,
        references=(),
        total_duration=3.0,
    )
    # Write render meta showing caption bleed from beat 0 into beat 1 + fallback warning.
    (root / "out" / "promo" / "promo-render-meta.json").write_text(
        json.dumps(
            {
                "total_duration": 3.0,
                "fallback_beats": [0],
                "beat_ranges": [
                    {"index": 0, "kind": "hook", "start": 0.0, "end": 1.5, "text": "Hook one."},
                    {"index": 1, "kind": "cta", "start": 1.5, "end": 3.0, "text": "CTA two."},
                ],
                "word_timings": [
                    {"word": "Hook", "start": 0.1, "end": 0.5, "beat_index": 0},
                    {"word": "one.", "start": 1.8, "end": 2.2, "beat_index": 0},
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "media_studio.promo._run_media_mcp_checks",
        lambda _p: {"available": True, "status": "ok", "avsync": "Verdict: unsynced"},
    )

    report = critique_promo(load_project(root), plan=plan)
    assert report["ok"] is False
    categories = {d["category"] for d in report["defects"]}
    assert "motion" in categories
    assert "av-sync" in categories
    assert "caption-sync" in categories
    assert "fallback" in categories


def test_storyboard_scales_custom_scene_1_to_1_for_aspect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from media_studio import promo_storyboard

    root = _make_project(tmp_path)
    project = load_project(root)
    calls: list[dict[str, object]] = []

    def _fake_render_custom_scene_frame(
        scene_spec: dict[str, object],
        output_png: Path,
        **kwargs: object,
    ) -> Path:
        calls.append({"scene": scene_spec, **kwargs})
        output_png.parent.mkdir(parents=True, exist_ok=True)
        w = int(kwargs.get("width", 960))
        h = int(kwargs.get("height", 540))
        from PIL import Image

        Image.new("RGBA", (w, h), (15, 23, 42, 255)).save(output_png)
        return output_png

    monkeypatch.setattr(
        "media_studio.effectcraft_scene.render_custom_scene_frame",
        _fake_render_custom_scene_frame,
    )
    plan = PromoPlan(
        project_slug=project.slug,
        aspects=("9:16",),
        script="Hook.",
        beats=(
            PromoBeat(
                kind="hook",
                text="Hook.",
                duration=2.5,
                layout_zone="center",
                scene={"stage": {"background": "#0B1020"}, "layers": []},
            ),
        ),
        references=(),
        estimated_gen_calls=0,
        total_duration=2.5,
    )
    out = root / "out" / "promo" / "storyboard.png"
    promo_storyboard.render_real_storyboard(project, plan, out)
    assert len(calls) == 1
    assert calls[0]["canonical_width"] == 1080
    assert calls[0]["canonical_height"] == 1920
    assert calls[0]["width"] == 540
    assert calls[0]["height"] == 960


def test_storyboard_logs_custom_scene_failure_without_silent_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog
) -> None:
    from media_studio import promo_storyboard

    root = _make_project(tmp_path)
    project = load_project(root)

    def _failing_render_custom_scene_frame(*_args, **_kwargs) -> None:
        raise RuntimeError("boom custom scene")

    monkeypatch.setattr(
        "media_studio.effectcraft_scene.render_custom_scene_frame",
        _failing_render_custom_scene_frame,
    )
    plan = PromoPlan(
        project_slug=project.slug,
        aspects=("9:16",),
        script="Hook.",
        beats=(
            PromoBeat(
                kind="hook",
                text="Hook.",
                duration=2.5,
                layout_zone="center",
                scene={"stage": {"background": "#0B1020"}, "layers": []},
            ),
        ),
        references=(),
        estimated_gen_calls=0,
        total_duration=2.5,
    )
    out = root / "out" / "promo" / "storyboard.png"
    with caplog.at_level(logging.WARNING, logger="media_studio.promo_storyboard"):
        promo_storyboard.render_real_storyboard(project, plan, out)
    assert out.is_file()
    assert any("custom scene preview failed" in record.getMessage() for record in caplog.records)
